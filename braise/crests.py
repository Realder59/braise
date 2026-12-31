"""Les crêtes que montrent les vu-mètres : le niveau du moment, celui qui reste affiché un instant, et le plus fort
depuis le départ."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

from .params import N_TRACKS

if TYPE_CHECKING:
    from .engine import Engine


OUT = (N_TRACKS, N_TRACKS + 1)  # à la suite des pistes, la sortie : gauche, puis droite
WAIT = 60  # combien de tours de l'écran le trait reste en haut avant de redescendre : une seconde et demie
FLOOR, CEILING = -48.0, 6.0  # ce que couvre un vu-mètre, en dB


def decibels(level: float) -> float:
    """Un niveau linéaire en décibels, sans descendre sous -100 dB."""
    return 20 * math.log10(max(level, 1e-5))


def height(level: float) -> float:
    """Jusqu'où monte un vu-mètre, de 0 à 1."""
    return min(1.0, max(0.0, (decibels(level) - FLOOR) / (CEILING - FLOOR)))


def before_rounding(out: np.ndarray) -> np.ndarray:
    """Ce qui arrivait à la sortie avant que le moteur en arrondisse les crêtes, au-dessus de 0,7 (voir la fin de
    `_mix_chunk`)."""
    return np.where(out > 0.7, 0.7 + 0.28 * np.arctanh(np.clip((out - 0.7) / 0.28, 0.0, 1 - 1e-6)), out)


class Crests:
    """Les crêtes à montrer : le niveau du moment, la marque qui retombe et le maximum atteint."""

    def __init__(self, engine: Engine) -> None:
        self.engine, self.playing = engine, False
        self.now, self.mark, self.top = (np.zeros(N_TRACKS + 2) for _ in range(3))
        self.age = np.zeros(N_TRACKS + 2, int)

    def tick(self) -> None:
        """À chaque tour de l'écran. Tout repart de zéro avec la lecture."""
        if self.engine.playing and not self.playing:
            self.clear()
        self.playing = self.engine.playing
        heard = self.engine.peaks()
        heard[N_TRACKS:] = before_rounding(heard[N_TRACKS:])
        self.now = np.maximum(heard, self.now * 0.86)
        self.top = np.maximum(self.top, heard)
        self.age = np.where(heard >= self.mark, 0, self.age + 1)
        self.mark = np.maximum(heard, np.where(self.age > WAIT, self.mark * 0.92, self.mark))

    def clear(self) -> None:
        """Oublie les crêtes atteintes."""
        self.mark[:] = self.top[:] = 0.0

    def highest(self, which: tuple[int, ...]) -> float | None:
        """La plus forte de ces crêtes depuis le départ, en dB et au dixième ; None si rien n'a sonné."""
        top = max(float(self.top[i]) for i in which)
        return round(decibels(top), 1) + 0.0 if top > 1e-3 else None
