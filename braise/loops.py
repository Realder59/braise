"""Les boucles : combien de temps elles durent, où les couper, et sur quels pas reposer les morceaux."""

from __future__ import annotations

import itertools
import math

import numpy as np

from .params import MAX_SHIFT, MAX_STEPS
from .stretch import RATE, attacks

SOFT = 0.66 * 1.3  # ce que joue un pad dont le niveau est au maximum, sans accent
MUTE = 1e-3  # en dessous, un son est vide
SEAM = round(0.0004 * RATE)  # le temps que met un pad à s'ouvrir : chaque morceau déborde d'autant sur le suivant
LEAD = 0.03 * RATE  # une attaque plus tôt que cela est celle du début
REST = 128  # du silence après chaque morceau : c'est lui que le pad éteint, et non la fin du son


def near(beats: float) -> float:
    """Le nombre de temps que voulait durer une boucle : des mesures entières si elle en est tout près, sinon la
    puissance de deux la plus proche."""
    bars = round(beats / 4)
    if 1 <= bars <= MAX_STEPS and abs(beats - 4 * bars) < 0.02 * beats:
        return 4.0 * bars
    return 2.0 ** min(6, max(-2, round(float(np.log2(max(beats, 1e-6))))))


def level_for(peak: float) -> float:
    """Le niveau d'un pad pour qu'un son ramené à sa pleine crête rejoue aussi fort qu'il l'était."""
    return float(min(1.0, np.sqrt(peak / SOFT)))


def full(x: np.ndarray, loudest: float = 1.0) -> tuple[np.ndarray, float]:
    """Un son amené à cette crête, et celle qu'il avait."""
    peak = float(np.abs(x).max()) if len(x) else 0.0
    return (x * (loudest / peak) if peak > 0 else x), peak


def even(size: int, parts: int) -> list[int]:
    """Les bords de `parts` morceaux égaux."""
    return [math.ceil(size * k / parts) for k in range(parts + 1)]  # le moteur part au premier échantillon qui suit


def at_attacks(x: np.ndarray, most: int) -> list[int]:
    """Les bords de morceaux qui commencent chacun par une attaque : les `most` plus fortes s'il y en a trop."""
    found = attacks(x)
    if (found > LEAD).sum() >= most:
        found = attacks(x, most=most - int((found <= LEAD).sum() == 0))
    return [0, *found[found > LEAD][: most - 1].tolist(), len(x)]  # le premier morceau part du début, attaque ou pas


def pieces(x: np.ndarray, edges: list[int], loop: bool) -> list[tuple[int, np.ndarray]]:
    """Les morceaux entre ces bords, chacun avec son début ; ceux qui sont muets sont laissés. Joués à la suite, ils se
    fondent l'un dans l'autre. `loop` : le dernier mène au premier."""
    more = np.concatenate((x, x[:SEAM] if loop else np.zeros((SEAM, 2), x.dtype), np.zeros((REST, 2), x.dtype)))
    fall = np.linspace(1.0, 0.0, SEAM, endpoint=False, dtype=np.float32)[:, None]
    out = []
    for a, b in itertools.pairwise(edges):
        if b - a < SEAM or np.abs(x[a:b]).max() < MUTE:
            continue
        y = np.zeros((b - a + SEAM + REST, 2), np.float32)
        y[: b - a + SEAM] = more[a : b + SEAM]
        y[b - a : b - a + SEAM] *= fall
        out.append((a, y))
    return out


def _lasts(step: int, late: bool, swing: float) -> float:
    """Ce que dure le pas qu'entame un coup décalé : le sien s'il est en retard, celui d'avant s'il est en avance."""
    return 1.0 + swing if (step if late else step - 1) % 2 == 0 else 1.0 - swing


def place_of(step: int, shift: int, swing: float) -> float:
    """Où tombe un coup posé sur ce pas, avec ce décalage en centièmes. `swing` : de combien un pas sur deux est
    retardé, en part de pas."""
    return step + swing * (step % 2) + 0.01 * shift * _lasts(step, shift > 0, swing)


def step_for(at: float, swing: float) -> tuple[int, int]:
    """Le pas où poser un coup qui tombe à cet endroit (en pas), et son décalage en centièmes : le motif a beau avoir du
    swing, le coup reste où il était."""

    def off(i: int) -> float:
        by = at - place_of(i, 0, swing)
        return by / _lasts(i, by > 0, swing)

    best = min(range(max(0, int(at) - 1), int(at) + 3), key=lambda i: abs(off(i)))
    return best, min(MAX_SHIFT, max(-MAX_SHIFT, round(100 * off(best))))


def on_the_grid(edges: list[int], steps: float, swing: float) -> list[int]:
    """Les mêmes bords, avancés d'un centième de pas au plus, pour que le motif rejoue chaque morceau pile à sa place.
    `steps` : ce que dure la boucle."""
    long = edges[-1] / steps
    out = [edges[0]]
    for edge in edges[1:-1]:
        step, shift = step_for(edge / long, swing)
        if place_of(step, shift, swing) * long > edge and shift > -MAX_SHIFT:
            shift -= 1  # jamais après l'attaque : elle serait entamée
        out.append(math.ceil(place_of(step, shift, swing) * long))
    return [*out, edges[-1]]
