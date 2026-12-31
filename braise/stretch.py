"""Étirer un son sans changer sa hauteur, et trouver ses attaques.

Deux façons d'étirer, chacune bonne là où l'autre échoue. Ce qui tient (nappes, basses, voix) passe par un vocodeur de
phase : le son est découpé en tranches qui se chevauchent, reposées plus loin ou plus près, chaque partiel gardant sa
phase d'une tranche à l'autre. Ce qui frappe ne supporte pas ce traitement, qui étale les coups : autour de chaque
attaque, le son est recopié tel quel, et c'est l'entre-deux qui s'étire davantage.
"""

from __future__ import annotations

import numpy as np

RATE = 48000
FRAME = 4096  # 85 ms : assez long pour séparer les partiels d'une basse
HOP = FRAME // 8
FLUX, STEP = 1024, 128  # l'analyse des attaques : des tranches courtes, tous les 2,7 ms
SEAM = 960  # vingt millisecondes pour fondre la fin d'une boucle dans son début
GAP = 0.05  # secondes au moins entre deux attaques
BEFORE, AFTER = FRAME // 2, FRAME // 2  # autour d'une attaque, ce qui se recopie sans s'étirer


def _spectra(x: np.ndarray, centers: np.ndarray, size: int) -> np.ndarray:
    """Les spectres de tranches centrées à ces instants ; hors du son, c'est le silence."""
    window = np.hanning(size + 1)[:-1, None]
    y = np.pad(x, ((size, size), (0, 0)))
    at = np.clip(centers, -size // 2, len(x) + size // 2) + size // 2
    return np.fft.rfft(y[at[:, None] + np.arange(size)] * window, axis=1)


def attacks(x: np.ndarray, least: float = 0.1, most: int | None = None) -> np.ndarray:
    """Les échantillons où une note ou un coup commence. `least` : la plus petite attaque retenue, en part de la plus
    grande ; `most` : combien en garder, les plus fortes."""
    if len(x) < FLUX:
        return np.zeros(0, int)
    centers = np.arange(0, len(x), STEP)
    level = np.zeros((len(centers), FLUX // 2 + 1))
    for a in range(0, len(centers), 2048):
        level[a : a + 2048] = np.abs(_spectra(x, centers[a : a + 2048], FLUX)).sum(axis=2)
    level = np.log1p(50.0 * level / max(1e-9, float(level.max())))
    rise = np.maximum(0.0, np.diff(level, axis=0, prepend=level[:1] * 0.0)).sum(axis=1)
    rise[-FLUX // 2 // STEP :] = 0.0  # un son coupé net à la fin n'attaque rien
    rise = np.convolve(rise, np.hanning(7) / np.hanning(7).sum(), "same")
    wide = int(0.1 * RATE / STEP)
    around = np.convolve(np.pad(rise, wide, "edge"), np.full(2 * wide + 1, 1.0 / (2 * wide + 1)), "valid")
    need, near = 1.3 * around + least * float(rise.max()), int(GAP * RATE / STEP)
    out: list[int] = []
    for k in np.flatnonzero(rise > need):
        if rise[k] == rise[max(0, k - near) : k + near + 1].max() and (not out or k - out[-1] > near):
            out.append(int(k))
    if most is not None:
        out = sorted(sorted(out, key=lambda k: -float(rise[k]))[:most])
    return np.array([_start(x, k * STEP) for k in out], int)


def _start(x: np.ndarray, near: int) -> int:
    """Remonte du sommet de l'attaque à son tout début : là où le niveau commence à monter."""
    a, b = max(0, near - FLUX), min(len(x), near + FLUX // 2)
    e = np.convolve(np.square(x[a:b]).sum(axis=1), np.full(48, 1 / 48), "same")
    top = int(np.argmax(e))
    low = e[: top + 1].min()
    quiet = np.flatnonzero(e[: top + 1] <= low + 0.05 * (e[top] - low))
    return a + int(quiet[-1]) if len(quiet) else a


def _vocode(x: np.ndarray, size: int, where: np.ndarray, struck: dict[int, int]) -> np.ndarray:
    """Le vocodeur de phase. `where` : l'instant du son que lit chaque tranche ; `struck` : les tranches où arrive une
    attaque, et son instant."""
    window = np.hanning(FRAME + 1)[:-1, None]
    out, weight = np.zeros((size + 3 * FRAME, 2)), np.zeros(size + 3 * FRAME)
    last = np.zeros((FRAME // 2 + 1, 2), complex)
    for a in range(0, len(where), 64):
        now, before = _spectra(x, where[a : a + 64], FRAME), _spectra(x, where[a : a + 64] - HOP, FRAME)
        for k in range(len(now)):
            y = now[k]
            # de combien la tranche d'avant avait tourné : celle-ci tourne d'autant, partiel par partiel
            turn = (last * before[k].conj()).sum(axis=1)
            size_of = np.abs(turn)
            turn = np.where(size_of > 1e-12, turn / np.maximum(size_of, 1e-12), 1.0)
            if (
                a + k in struck
            ):  # ce qui naît avec l'attaque se recopie tel quel ; ce qui tenait déjà continue de tourner
                turn[_born(x, struck[a + k])] = 1.0
            last = y = y * turn[_leaders(np.abs(y).sum(axis=1))][:, None]
            at = (a + k) * HOP + FRAME // 2
            out[at : at + FRAME] += np.fft.irfft(y, FRAME, axis=0) * window
            weight[at : at + FRAME] += window[:, 0] ** 2
    return out[FRAME : FRAME + size] / np.maximum(weight[FRAME : FRAME + size, None], 1e-6)


def _born(x: np.ndarray, attack: int) -> np.ndarray:
    """Les bandes où le son naît avec cette attaque, et non celles où il tenait déjà."""
    old, new = np.abs(_spectra(x, np.array([attack - FRAME // 2, attack + 3 * FRAME // 8]), FRAME)).sum(axis=2)
    near = np.hanning(7) / np.hanning(7).sum()
    return np.convolve(new, near, "same") > 1.6 * np.convolve(old, near, "same")


def _leaders(level: np.ndarray) -> np.ndarray:
    """Pour chaque bande, le sommet dont elle dépend : un partiel occupe plusieurs bandes, qui doivent tourner ensemble."""
    y = np.pad(level, 2)
    top = (y[2:-2] > y[:-4]) & (y[2:-2] > y[1:-3]) & (y[2:-2] >= y[3:-1]) & (y[2:-2] >= y[4:])
    peaks = np.flatnonzero(top)
    if not len(peaks):
        return np.arange(len(level))
    ends = np.append((peaks[:-1] + peaks[1:]) // 2 + 1, len(level))
    return np.repeat(peaks, np.diff(ends, prepend=0))


def _timing(hits: np.ndarray, length: int, size: int) -> tuple[np.ndarray, dict[int, int]]:
    """L'instant du son que lit chaque tranche de la sortie : à la vitesse d'origine autour des attaques, plus ou moins
    vite entre elles."""
    ratio = size / length
    marks = [(0.0, 0.0)]  # (dans la sortie, dans le son)
    starts: dict[int, int] = {}
    edges = np.concatenate(([0], hits, [length]))
    for i, t in enumerate(hits.tolist(), 1):
        out = round(t * ratio)
        left, right = (
            min(1.0, ratio) * float(edges[i] - edges[i - 1]),
            min(1.0, ratio) * float(edges[i + 1] - edges[i]),
        )
        early, late = min(BEFORE, 0.45 * left), min(AFTER, 0.45 * right)
        if out - early > marks[-1][0]:
            marks.append((out - early, t - early))
        marks.append((out + late, t + late))
        starts[int(np.ceil((out - early) / HOP))] = t
    marks.append((float(size), float(length)))
    marks.append((float(size + 2 * FRAME), float(length + 2 * FRAME)))
    to, from_ = np.array(marks).T
    frames = np.arange(0, size + FRAME, HOP)
    return np.round(np.interp(frames, to, from_)).astype(int), starts


def stretch(x: np.ndarray, size: int, loop: bool = True) -> np.ndarray:
    """Le même son, ramené à `size` échantillons, sans changer de hauteur. `loop` : il tourne en boucle, et sa fin
    précède donc son début."""
    if size == len(x) or not len(x):
        return x.copy()
    lead = min(len(x), 2 * FRAME) if loop else 0
    y = np.concatenate((x[len(x) - lead :], x, x[:lead])).astype(np.float64) if lead else x.astype(np.float64)
    ratio = size / len(x)
    before, total = round(lead * ratio), round(len(y) * ratio)
    out = _vocode(y, total, *_timing(attacks(y), len(y), total))
    if lead:  # la fin continue dans le début : ils se fondent, sinon la boucle claquerait à chaque tour
        fade = min(SEAM, size)
        rise = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, fade))[:, None]
        out[before : before + fade] *= rise
        out[before : before + fade] += (1.0 - rise) * out[before + size : before + size + fade]
    out = out[before : before + size]
    return np.pad(out, ((0, size - len(out)), (0, 0))).astype(np.float32)
