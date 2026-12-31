"""Les machines imaginaires : cinq façons de fabriquer un son, à la place des oscillateurs du synthé.

Chacune remplit un petit tampon, à deux fois la fréquence d'échantillonnage, pour une voix. Le filtre, les contours et
le reste du synthé viennent après, les mêmes pour toutes. Cinq boutons par machine : `a` leurs valeurs au début du
tampon, `b` à la fin. `out[0]` est la voix de gauche ; `out[1]`, une autre version du même son, n'est calculée que si la
stéréo est ouverte.
"""

from __future__ import annotations

import math

import numpy as np
from numba import njit

from .bricks import _J, TAU, _noise, _osc4, _svf, _wrap

Q_OWN = 40  # les premières cases d'une voix sont au synthé (voir dsp.py), la suite à la machine
Q_SIZE = Q_OWN + 64
MODES = 20  # ce qui vibre dans la ferraille
FRAMES, LEVELS, WAVE = 12, 10, 4096


@njit(**_J)
def _roam(q, k, rng, r, step):
    """Un hasard lent et souple, de -1 à 1, qui change de but à chaque tour. Trois cases."""
    if q[k + 1] == 0.0 and q[k + 2] == 0.0:  # la première fois
        q[k + 1], q[k + 2] = _noise(rng, r), _noise(rng, r)
    q[k] += step
    if q[k] >= 1.0:
        q[k] = _wrap(q[k])
        q[k + 1], q[k + 2] = q[k + 2], _noise(rng, r)
    x = q[k]
    return q[k + 1] + (q[k + 2] - q[k + 1]) * x * x * (3.0 - 2.0 * x)


# --- Givre : trois ondes pures qui se secouent l'une l'autre -------------------------------------------------------


@njit(**_J)
def _detent(ratio):
    """Tout près d'un rapport juste, on y est : le son se fige au lieu de battre."""
    near = math.floor(2.0 * ratio + 0.5) * 0.5
    return near if abs(ratio - near) < 0.018 * ratio else ratio


@njit(**_J)
def _givre(q, a, b, inc, n, sr2, wide, fresh, out):
    """Rapport, Gel, Éclat, Cristal, Fêlure."""
    c, ml, mr, xs, fl, fr, burst = Q_OWN, Q_OWN + 1, Q_OWN + 2, Q_OWN + 3, Q_OWN + 4, Q_OWN + 5, Q_OWN + 6
    if fresh:
        q[burst] = 1.0
    ratio = _detent(b[0])
    high = 3.53 * ratio
    top = inc[n - 1]
    # l'aigu gèle moins fort que le grave, et jamais au point de se replier
    keyed = min(1.7, max(0.35, (0.0055 / top) ** 0.36))
    most = max(0.0, (0.62 / top - 1.0) / ratio - 1.0)
    glass = 1.0 if high * top < 0.40 else max(0.0, 1.0 - (high * top - 0.40) * 12.0)
    calm = min(1.0, 0.0055 / (ratio * top))  # la fêlure aussi
    kb = math.exp(-1.0 / (sr2 * 0.16))
    for i in range(n):
        s = (i + 1.0) / n
        gel, eclat = a[1] + (b[1] - a[1]) * s, a[2] + (b[2] - a[2]) * s
        crist, crack = (a[3] + (b[3] - a[3]) * s) * glass, (a[4] + (b[4] - a[4]) * s) * calm
        q[burst] *= kb
        index = min(most, keyed * (8.0 * gel * gel + 7.0 * eclat * q[burst]))
        q[c] = _wrap(q[c] + inc[i])
        q[xs] = _wrap(q[xs] + min(0.49, inc[i] * high))
        q[ml] = _wrap(q[ml] + min(0.49, inc[i] * ratio))
        x = 1.5 * crist * math.sin(TAU * q[xs])
        # la réinjection prend la moyenne de deux échantillons : elle durcit l'onde sans se mettre à siffler
        y = math.sin(TAU * q[ml] + 1.35 * crack * q[fl])
        q[fl] = 0.5 * (q[fl] + y)
        out[0, i] = 0.36 * math.sin(TAU * q[c] + index * y + x)
        if wide:
            q[mr] = _wrap(q[mr] + min(0.49, inc[i] * ratio * 1.0017))
            y = math.sin(TAU * (q[mr] + 0.5) + 1.35 * crack * q[fr])
            q[fr] = 0.5 * (q[fr] + y)
            out[1, i] = 0.36 * math.sin(TAU * q[c] + index * y - x)


# --- Gorge : des cordes vocales, et la forme d'une bouche ------------------------------------------------------------

# Les résonances d'une voix d'homme grave : bouche fermée, « ou », « o », « a », « è », « i ». Fréquences, puis forces
# en dB
_MOUTH = np.array(
    [
        [230.0, 900.0, 2200.0, 2900.0],
        [330.0, 640.0, 2350.0, 2700.0],
        [410.0, 760.0, 2400.0, 2650.0],
        [610.0, 1050.0, 2250.0, 2500.0],
        [410.0, 1600.0, 2400.0, 2800.0],
        [255.0, 1750.0, 2600.0, 3050.0],
    ]
)
_FORCE = np.array(
    [
        [0.0, -26.0, -40.0, -44.0],
        [0.0, -17.0, -32.0, -32.0],
        [0.0, -10.0, -22.0, -23.0],
        [0.0, -6.0, -11.0, -13.0],
        [0.0, -11.0, -12.0, -15.0],
        [0.0, -24.0, -17.0, -22.0],
    ]
)
_WIDTH = np.array([62.0, 84.0, 125.0, 150.0])
_THROATS = np.array([0.0, -0.0062, 0.0071])


@njit(**_J)
def _gorge(q, a, b, inc, n, sr2, rng, r, wide, fresh, out):
    """Voyelle, Taille, Râle, Souffle, Foule."""
    ph, half, late, growl, low, z = Q_OWN, Q_OWN + 3, Q_OWN + 6, Q_OWN + 15, Q_OWN + 18, Q_OWN + 20
    f0 = inc[n - 1] * sr2
    at = min(4.999, 5.0 * b[0])
    v = int(at)
    at -= v
    # quatre résonances en parallèle, une fois de chaque côté
    gl, rl, al = q[Q_OWN + 36 : Q_OWN + 44], q[Q_OWN + 44 : Q_OWN + 52], q[Q_OWN + 52 : Q_OWN + 60]
    for j in range(4):
        hz = _MOUTH[v, j] * (_MOUTH[v + 1, j] / _MOUTH[v, j]) ** at / b[1]
        force = 10.0 ** ((_FORCE[v, j] + at * (_FORCE[v + 1, j] - _FORCE[v, j])) / 20.0)
        for side in range(2 if wide else 1):
            x = min(0.42 * sr2, hz * (1.0 + 0.035 * side * (1 if j % 2 == 0 else -1)))
            if j == 0 and x < f0:
                x = f0  # une voix ouvre la bouche quand elle monte au-dessus de sa première résonance
            gl[j + 4 * side] = math.tan(math.pi * x / sr2)
            rl[j + 4 * side] = min(1.2, _WIDTH[j] * (1.0 + 0.5 * b[3]) / x + 0.012)
            al[j + 4 * side] = force * (1.0 if j % 2 == 0 else -1.0)
    crowd = b[4]
    count = 3 if crowd > 1e-4 or a[4] > 1e-4 else 1
    turn = n / sr2
    for g in range(3):  # aucune gorge ne tient une note parfaitement droite : deux hasards, un lent et un qui tremble
        q[late + 6 + g] = (
            0.0035 * (1.0 + 0.8 * crowd) * _roam(q, late + 3 * g, rng, r, turn * (3.1 + 0.9 * g))
            if g < 2
            else -0.7 * q[late + 6]
        )
    shake = 1.0 + 0.45 * b[2] * _roam(q, growl, rng, r, 34.0 * turn)
    klow = 1.0 - math.exp(-TAU * min(0.4 * sr2, 1.6 * f0) / sr2)
    # une note dont une harmonique tombe pile sur une résonance sortirait trois fois plus fort : on compense, pas tout à
    # fait
    heard = 0.0
    for h in range(1, 13):
        re, im = 0.34, 0.0
        for j in range(4):
            w = math.tan(math.pi * min(0.45, h * inc[n - 1])) / gl[j]
            c, d = 1.0 - w * w, rl[j] * w
            y = 3.1 * al[j] * rl[j] * w / (c * c + d * d)
            re += y * d
            im += y * c
        heard += (re * re + im * im) / (h * h * (1.0 + (h / 1.6) ** 2))
    level = 0.62 * (0.30 / (heard + 0.02)) ** 0.40
    for i in range(n):
        s = (i + 1.0) / n
        rale, air, many = a[2] + (b[2] - a[2]) * s, a[3] + (b[3] - a[3]) * s, a[4] + (b[4] - a[4]) * s
        xl = xr = 0.0
        for g in range(count):
            d = inc[i] * (1.0 + _THROATS[g] * (0.4 + many) + q[late + 6 + g])
            q[ph + g] = _wrap(q[ph + g] + d)
            q[half + g] = _wrap(q[half + g] + 0.5 * d)
            # le râle : les replis au-dessus des cordes vocales battent une octave plus bas
            x = (1.0 - 0.3 * rale) * _osc4(0, q[ph + g], d, 0.5) + 1.25 * rale * _osc4(0, q[half + g], 0.5 * d, 0.5)
            xl += x * (1.0 if g == 0 else 0.8 * many * (0.35 if g == 2 else 1.0))
            xr += x * (1.0 - 0.5 * many if g == 0 else 0.8 * many * (0.35 if g == 1 else 1.0))
        gain = shake / (1.0 + 0.45 * many)
        breath = 1.7 * air * _noise(rng, r) * (0.35 + 0.65 * q[ph])
        xl = xl * gain * (1.0 - 0.55 * air) + breath
        q[low] += klow * (xl - q[low])
        y = 0.34 * q[low]
        for j in range(4):
            _, bp, _ = _svf(q, z + 2 * j, xl, gl[j], rl[j])
            y += 3.1 * al[j] * rl[j] * bp
        out[0, i] = level * y
        if wide:
            xr = xr * gain * (1.0 - 0.55 * air) - breath
            q[low + 1] += klow * (xr - q[low + 1])
            y = 0.34 * q[low + 1]
            for j in range(4):
                _, bp, _ = _svf(q, z + 8 + 2 * j, xr, gl[4 + j], rl[4 + j])
                y += 3.1 * al[4 + j] * rl[4 + j] * bp
            out[1, i] = level * y


# --- Essaim : neuf ondes qui volent ensemble, et deux plus bas
# ---------------------------------------------------------

_SCATTER = np.array([0.0, -0.110, 0.107, 0.064, -0.061, -0.023, 0.021, -0.148, 0.143, -0.017, 0.019])
_SIDE = np.array([2, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1])  # 0 à gauche, 1 à droite, 2 au milieu


@njit(**_J)
def _essaim(q, a, b, inc, n, sr2, rng, r, wide, fresh, out):
    """Nuée, Nombre, Agitation, Creux, Voile."""
    ph, path, low = Q_OWN, Q_OWN + 11, Q_OWN + 44
    if q[Q_OWN + 48] == 0.0:  # la première fois, chacune part d'où elle veut
        q[Q_OWN + 48] = 1.0
        for j in range(11):
            q[ph + j] = 0.5 + 0.5 * _noise(rng, r)
    wild = 1.4 * b[2] * b[2]  # jusqu'à près d'un ton et demi
    pace = (0.5 + 2.2 * b[2]) * n / sr2
    f0 = inc[n - 1] * sr2
    dark = b[4]
    k = 1.0 - math.exp(-TAU * min(0.35 * sr2, f0 * 2.0 ** (7.5 - 7.0 * dark) + 40.0) / sr2)
    spread = b[0] * b[0]
    out[0, :n] = 0.0
    out[1, :n] = 0.0
    for j in range(11):
        side = _SIDE[j]
        if side == 1 and not wide:
            continue
        deep = j >= 9
        if deep and a[3] <= 1e-4 and b[3] <= 1e-4:
            continue
        roam = _roam(q, path + 3 * j, rng, r, pace * (0.8 + 0.05 * j))
        ratio = 2.0 ** ((_SCATTER[j] * spread * 7.4 + wild * roam) / 12.0) * (0.5 if deep else 1.0)
        x0, x1 = (a[3], b[3]) if deep else (1.0, 1.0) if j == 0 else (a[1], b[1])
        for i in range(n):
            d = min(0.45, inc[i] * ratio)
            q[ph + j] = _wrap(q[ph + j] + d)
            y = _osc4(0, q[ph + j], d, 0.5) * (x0 + (x1 - x0) * (i + 1.0) / n)
            if side != 1:
                out[0, i] += y
            if side != 0 and wide:
                out[1, i] += y
    norm = 0.42 / math.sqrt(1.0 + 4.0 * b[1] * b[1] + b[3] * b[3]) * (1.0 + 0.75 * dark)
    for side in range(2 if wide else 1):
        for i in range(n):
            q[low + 2 * side] += k * (out[side, i] - q[low + 2 * side])
            q[low + 1 + 2 * side] += k * (q[low + 2 * side] - q[low + 1 + 2 * side])
            out[side, i] = norm * q[low + 1 + 2 * side]


# --- Marée : une onde qui se change en une autre
# -----------------------------------------------------------------------


def tides() -> np.ndarray:
    """Douze ondes, de la plus lisse à la plus étrange, chacune en dix versions de moins en moins aiguës."""
    n = np.arange(1, 513, dtype=float)
    hump = lambda c, w: np.exp(-0.5 * ((np.log2(n) - np.log2(c)) / w) ** 2)  # noqa: E731
    odd, saw = (n % 2 == 1).astype(float), 1 / n
    only = lambda **k: sum(v * (n == int(h[1:])) for h, v in k.items())  # noqa: E731
    looks = [
        only(h1=1),
        only(h1=1, h2=0.45, h3=0.12),
        odd / n**2,
        only(h1=1, h2=0.6, h4=0.5, h8=0.32, h16=0.16),
        saw * (0.12 + hump(3, 0.42)) * 2,
        saw * np.abs(np.sin(np.pi * n / 5)),
        saw * np.exp(-n / 26),
        odd * saw * (0.25 + 1.5 * hump(9, 0.5)),
        saw * (0.10 + 2.2 * hump(6, 0.32) + 1.9 * hump(17, 0.22)),
        only(h1=0.8, h3=0.5, h5=0.62, h8=0.5, h13=0.55, h21=0.42, h34=0.3, h55=0.2),
        saw**0.75 * np.abs(np.sin(np.pi * n * 0.318)) ** 3,
        saw**0.55 * (0.15 + hump(40, 0.6)),
    ]
    out = np.zeros((FRAMES, LEVELS, WAVE + 1))
    for f, look in enumerate(looks):
        shape = look / np.sqrt((look**2).sum() / 2)
        # un peu d'éparpillement entre les harmoniques aiguës : la crête reste basse, et l'on glisse d'une onde à
        # l'autre sans trou
        turn = 0.9 * np.sin(1.7 * n) * np.minimum(1, n / 12)
        for level in range(LEVELS):
            X = np.zeros(WAVE // 2 + 1, complex)
            h = 512 >> level
            X[1 : h + 1] = -0.5j * WAVE * (shape * np.exp(1j * turn))[:h]
            out[f, level, :WAVE] = np.fft.irfft(X, WAVE)
    out[:, :, WAVE] = out[:, :, 0]
    return out


@njit(**_J)
def _bend(ph, a):
    """Tord le temps à l'intérieur d'une période : pressé d'un côté, étiré de l'autre, sans aucun angle."""
    return _wrap(ph + 2.0 / TAU * math.atan2(a * math.sin(TAU * ph), 1.0 - a * math.cos(TAU * ph)))


@njit(**_J)
def _read(waves, frame, level, ph):
    f = int(frame)
    x = ph * WAVE
    i = min(WAVE - 1, int(x))
    x -= i
    one = waves[f, level, i] + x * (waves[f, level, i + 1] - waves[f, level, i])
    f2 = min(FRAMES - 1, f + 1)
    two = waves[f2, level, i] + x * (waves[f2, level, i + 1] - waves[f2, level, i])
    return one + (frame - f) * (two - one)


@njit(**_J)
def _maree(q, a, b, inc, n, sr2, rng, r, wide, fresh, waves, out):
    """Position, Courant, Pli, Remous, Abysse."""
    p1, p2, p3 = Q_OWN, Q_OWN + 1, Q_OWN + 2
    # le courant : deux dérives lentes, une de chaque côté
    pull0, pull1 = _roam(q, Q_OWN + 3, rng, r, 0.55 * n / sr2), _roam(q, Q_OWN + 6, rng, r, 0.47 * n / sr2)
    was0, was1 = q[Q_OWN + 9], q[Q_OWN + 10]
    end = FRAMES - 1.0
    now0 = min(end, max(0.0, end * (b[0] + 0.45 * b[1] * pull0)))
    now1 = min(end, max(0.0, end * (b[0] + 0.45 * b[1] * pull1 + 0.03)))
    if fresh or q[Q_OWN + 11] == 0.0:
        q[Q_OWN + 11] = 1.0
        was0, was1 = now0, now1
    q[Q_OWN + 9], q[Q_OWN + 10] = now0, now1
    d0, d1 = 0.74 * a[2], 0.74 * b[2]
    steep = (1.0 + max(d0, d1)) / (1.0 - max(d0, d1))
    top = inc[n - 1] * steep
    level, high = 0, 512.0
    while level < LEVELS - 1 and high * top > 0.70:
        level += 1
        high *= 0.5
    drift = 2.0 ** ((0.32 * b[3]) / 12.0)
    for i in range(n):
        s = (i + 1.0) / n
        f0, f1 = was0 + (now0 - was0) * s, was1 + (now1 - was1) * s
        d, stir, deep = d0 + (d1 - d0) * s, a[3] + (b[3] - a[3]) * s, a[4] + (b[4] - a[4]) * s
        q[p1] = _wrap(q[p1] + inc[i])
        q[p2] = _wrap(q[p2] + inc[i] * drift)
        q[p3] = _wrap(q[p3] + 0.5 * inc[i] / drift)
        one = _read(waves, f0, level, _bend(q[p1], d))
        two = _read(waves, f1, level, _bend(q[p2], d))
        low = deep * _read(waves, 0.35 * f0, level, q[p3])
        g = 0.26 / math.sqrt(1.0 + stir * stir + deep * deep)
        out[0, i] = g * (one + stir * two + low)
        if wide:
            out[1, i] = g * (
                _read(waves, f1, level, _bend(_wrap(q[p1] + 0.25), d))
                + stir * _read(waves, f0, level, _bend(_wrap(q[p2] + 0.5), d))
                + low
            )


# --- Ferraille : ce qui sonne quand on le frappe
# -------------------------------------------------------------------------


def _scrap() -> np.ndarray:
    """Où vibrent quatre objets, par rapport à leur note : une corde, une barre, une cloche, une tôle."""
    k = np.arange(1, MODES + 1, dtype=float)
    bar = ((k + 0.5) / 1.5) ** 2
    bell = np.array(
        [0.5, 1.0, 1.19, 1.5, 2.0, 2.51, 2.66, 3.01, 4.12, 4.9, 5.43, 6.8, 7.7, 8.2, 9.5, 10.9, 12.1, 13.4, 14.9, 16.6]
    )
    sheet = np.sort([(m * m + 0.62 * j * j) / 1.62 for m in range(1, 8) for j in range(1, 8)])[:MODES] ** 0.86
    return np.log2(np.array([k * np.sqrt(1 + 0.0004 * k * k), np.minimum(bar, 40 + k), bell, sheet]))


_OBJECTS = _scrap()


@njit(**_J)
def _ferraille(q, z, a, b, inc, n, sr2, rng, r, wide, fresh, amp, force, out):
    """Matière, Résonance, Dureté, Endroit, Frottement. `amp` : le contour du volume, qui tient l'archet ; `force` :
    celle du coup."""
    hit, slow, grain = Q_OWN, Q_OWN + 1, Q_OWN + 2
    if fresh:
        q[hit] = 0.0
    hard = b[2]
    long = 0.0002 + 0.0075 * (1.0 - hard) ** 2  # un maillet mou reste longtemps au contact
    at = min(2.999, 3.0 * b[0])
    o = int(at)
    at -= o
    f0 = inc[n - 1]
    size = max(3.0, min(long * sr2, 0.4 / f0))  # mais jamais assez pour étouffer la note elle-même
    push, rasp = 2.0 * force / size, 2.0 * hard * force / math.sqrt(size)
    total = kept = 0.0
    for j in range(MODES):
        ratio = 2.0 ** (_OBJECTS[o, j] + at * (_OBJECTS[o + 1, j] - _OBJECTS[o, j]))
        w = f0 * ratio
        spot = abs(math.sin(math.pi * (j + 1.0) * (0.04 + 0.46 * b[3]))) + 0.06
        g = spot / (1.0 + 0.22 * j * (1.0 - 0.8 * hard))
        if w > 0.21:  # au-delà de ce qu'on entend
            g *= max(0.0, 1.0 - (w - 0.21) * 30.0)
        ring = b[1] / (1.0 + 0.045 * j * (1.6 - hard) + (w * sr2 / 5200.0) ** 1.3)
        fade = math.exp(-1.0 / (sr2 * ring)) if w < 0.45 else 0.0
        z[0, j], z[1, j] = fade * math.cos(TAU * min(w, 0.45)), fade * math.sin(TAU * min(w, 0.45))
        z[4, j] = g
        total += g * g
        kept += g * g * ring
        z[5, j] = g * (1.0 if j % 2 == 0 else -1.0) * (1.0 if j % 3 else 0.55)
    norm = (0.70 - 0.40 * hard * hard) / math.sqrt(total + 1e-9)
    kgrain = 1.0 - math.exp(-TAU * (300.0 + 6500.0 * hard * hard) / sr2)
    # une longue résonance retient plus d'énergie : l'archet appuie d'autant moins
    press = 1.6 * amp * math.sqrt(total / (kept * sr2 + 1e-9))
    for i in range(n):
        s = (i + 1.0) / n
        rub = (a[4] + (b[4] - a[4]) * s) * press
        q[grain] += kgrain * (_noise(rng, r) - q[grain])
        x = rub * q[grain]
        if q[hit] < size:
            bump = 0.5 - 0.5 * math.cos(TAU * (q[hit] + 0.5) / size)
            hiss = _noise(rng, r)
            # le grain du choc n'est que dans l'aigu : deux coups ont la même force
            x += bump * (push + rasp * (hiss - q[slow]))
            q[slow] = hiss
            q[hit] += 1.0
        yl = yr = 0.0
        for j in range(MODES):
            re = z[0, j] * z[2, j] - z[1, j] * z[3, j] + x
            im = z[1, j] * z[2, j] + z[0, j] * z[3, j]
            z[2, j], z[3, j] = re, im
            yl += z[4, j] * im
            yr += z[5, j] * im
        out[0, i] = norm * yl
        if wide:
            out[1, i] = norm * yr
