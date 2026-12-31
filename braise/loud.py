"""Mesurer et tenir le niveau d'un morceau fini : niveau perçu, crête réelle, limiteur. Compilé par Numba, à 48 kHz.

Le niveau perçu suit la norme BS.1770 : le son passe dans deux filtres qui imitent l'oreille, puis on fait la moyenne
sans compter les silences ni les passages très calmes. La crête réelle est celle de l'onde que le haut-parleur dessine
entre deux échantillons.
"""

from __future__ import annotations

import math

import numpy as np

from .engine import use_cache

use_cache()

from numba import njit  # noqa: E402

RATE = 48000
_J = dict(nogil=True, cache=True, fastmath={"contract", "reassoc", "arcp", "nsz"}, error_model="numpy")
TAPS = 32
_t = np.arange(TAPS) - (TAPS / 2 - 1)
# entre deux échantillons, l'onde se lit en trois points : au quart, à la moitié, aux trois quarts
_BETWEEN = np.array(
    [
        np.sinc(_t - q) * np.interp(_t - q, np.linspace(-TAPS / 2, TAPS / 2, 801), np.kaiser(801, 7.0))
        for q in (0.25, 0.5, 0.75)
    ]
)
_BETWEEN /= _BETWEEN.sum(axis=1, keepdims=True)


@njit(**_J)
def _heard(x, mono):
    """L'énergie que l'oreille entend, par tranches d'un dixième de seconde ; `mono` : les deux côtés mêlés d'abord."""
    step = RATE // 10
    out = np.zeros(len(x) // step)
    for c in range(1 if mono else 2):
        a1 = a2 = b1 = b2 = 0.0
        for i in range(len(out) * step):
            v = 0.5 * (x[i, 0] + x[i, 1]) if mono else float(x[i, c])
            w = v + 1.69065929318241 * a1 - 0.73248077421585 * a2
            y = 1.53512485958697 * w - 2.69169618940638 * a1 + 1.19839281085285 * a2
            a2, a1 = a1, w
            w = y + 1.99004745483398 * b1 - 0.99007225036621 * b2
            y = w - 2.0 * b1 + b2
            b2, b1 = b1, w
            out[i // step] += y * y * (2.0 if mono else 1.0)
    return out / step


def loudness(x: np.ndarray, mono: bool = False) -> float:
    """Le niveau perçu, en LUFS. Un son vide, ou presque, vaut -70."""
    e = _heard(x, mono)
    if len(e) < 4:
        e = np.append(e, np.zeros(4 - len(e)))
    e = np.convolve(e, np.full(4, 0.25), "valid")  # des fenêtres de 400 ms, qui se recouvrent
    level = lambda v: -0.691 + 10 * math.log10(v + 1e-30)  # noqa: E731
    e = e[e > 10 ** ((-70 + 0.691) / 10)]
    if not len(e):
        return -70.0
    return level(e[e > e.mean() * 0.1].mean())


@njit(**_J)
def peaks(x):
    """Pour chaque échantillon, le plus haut que l'onde atteint jusqu'au suivant, des deux côtés."""
    n = len(x)
    out = np.zeros(n, np.float32)
    top = 0.0
    for i in range(n):
        out[i] = max(abs(x[i, 0]), abs(x[i, 1]))
        top = max(top, out[i])
    half = TAPS // 2
    for i in range(n - 1):
        # loin sous le sommet, une crête cachée ne change rien
        if max(out[i], abs(x[i + 1, 0]), abs(x[i + 1, 1])) < 0.35 * top:
            continue
        a, b = max(0, half - 1 - i), min(TAPS, n - i + half - 1)
        best = out[i]
        for q in range(3):
            left = right = 0.0
            for j in range(a, b):
                at = i + j - half + 1
                left += _BETWEEN[q, j] * x[at, 0]
                right += _BETWEEN[q, j] * x[at, 1]
            best = max(best, abs(left), abs(right))
        out[i] = best
    return out


@njit(**_J)
def soften(x, gain, high):
    """Monte le son, puis arrondit ce qui dépasserait `high`. Rien ne change à plus de trois décibels en dessous.

    La courbe est calculée à quatre fois la fréquence, entre les échantillons aussi, et seul ce qu'elle retire est
    ramené à 48 kHz : l'arrondi n'ajoute pas de sons parasites, et le reste du morceau n'est pas filtré.
    """
    n, half = len(x), TAPS // 2
    knee = 0.708 * high
    room = high - knee
    out = np.empty((n, 2), np.float32)
    for i in range(n):
        out[i, 0], out[i, 1] = gain * x[i, 0], gain * x[i, 1]
    for i in range(n - 1):
        a, b = max(0, half - 1 - i), min(TAPS, n - i + half - 1)
        for c in range(2):
            if gain * max(abs(x[i, c]), abs(x[i + 1, c])) < 0.5 * knee:
                continue
            for q in range(4):
                y = x[i, c] if q == 0 else 0.0
                for j in range(a, b if q > 0 else a):
                    y += _BETWEEN[q - 1, j] * x[i + j - half + 1, c]
                y *= gain
                if abs(y) <= knee:
                    continue
                less = knee + room * math.tanh((abs(y) - knee) / room) - abs(y)
                less = 0.25 * (less if y > 0.0 else -less)
                if q == 0:
                    out[i, c] += less
                for j in range(a, b if q > 0 else a):
                    out[i + j - half + 1, c] += less * _BETWEEN[q - 1, j]
    return out


@njit(**_J)
def _lowest(x, half):
    """Le plus petit voisin de chaque échantillon, à `half` près de chaque côté."""
    n = len(x)
    out, line = np.empty(n, np.float32), np.empty(n, np.int64)
    first = last = 0
    for i in range(n + half):
        if i < n:
            while last > first and x[line[last - 1]] >= x[i]:
                last -= 1
            line[last] = i
            last += 1
        at = i - half
        if at >= 0:
            while line[first] < at - half:
                first += 1
            out[at] = x[line[first]]
    return out


@njit(**_J)
def _mean(x, half):
    n = len(x)
    out = np.empty(n, np.float32)
    total = 0.0
    for i in range(-half, half + 1):
        total += x[min(n - 1, max(0, i))]
    for i in range(n):
        out[i] = total / (2 * half + 1)
        total += x[min(n - 1, i + half + 1)] - x[max(0, i - half)]
    return out


@njit(**_J)
def _needed(top, gain, ceiling):
    out = np.empty(len(top), np.float32)
    for i in range(len(top)):
        out[i] = min(1.0, ceiling / max(1e-9, top[i] * gain))
    return out


@njit(**_J)
def _release(x, seconds):
    k = 1.0 - math.exp(-1.0 / (seconds * RATE))
    g = 1.0
    for i in range(len(x)):
        g = min(x[i], g + k * (1.0 - g))
        x[i] = g


def limit(top: np.ndarray, gain: float, ceiling: float) -> np.ndarray:
    """Le volume à appliquer à chaque instant pour que rien ne dépasse, `top` étant les crêtes du son.

    Il voit venir les coups : il commence à baisser deux millisecondes et demie avant, en douceur, et remonte en
    quatre-vingts.
    """
    half = RATE // 800
    g = _needed(top, gain, ceiling)
    if g.min() >= 1.0:
        return np.full(len(top), gain, np.float32)
    g = _lowest(g, half)
    _release(g, 0.080)
    # la moyenne ne sort jamais de la fenêtre où le creux est tenu : au moment du coup, le volume est assez bas
    return _mean(_mean(g, half // 2), half - half // 2) * np.float32(gain)
