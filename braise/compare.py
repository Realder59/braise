"""Comparer un morceau à un titre qu'on admire : l'équilibre des graves et des aigus, la largeur, le relief.

Les deux sont ramenés au même niveau avant d'être comparés : ce qui compte est la forme du son, pas son volume. Seuls
les passages où presque tout joue sont lus, sinon une longue introduction fausserait tout. Rien n'est gardé du titre de
référence.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .words import comma, known, tr

RATE = 48000
SIZE = 8192
MOST = 15 * 60  # secondes lues au plus
ZONES = (
    ("Infra", 25, 50),
    ("Graves", 50, 120),
    ("Bas-médiums", 120, 400),
    ("Médiums", 400, 2000),
    ("Présence", 2000, 6000),
    ("Aigus", 6000, 16000),
)
known(*(name for name, _, _ in ZONES))
BANDS = 25.0 * 2.0 ** (np.arange(29) / 3)  # des tiers d'octave, de 25 Hz à 16 kHz
CLOSE = 1.5  # en dB : en dessous, on ne fait pas la différence


@dataclass(frozen=True)
class Portrait:
    """Ce qui se mesure d'un morceau fini : son niveau, son relief et son équilibre."""

    level: float  # le niveau perçu, en LUFS
    relief: float  # de combien les crêtes dépassent ce niveau, en dB
    bands: np.ndarray  # l'énergie de chaque tiers d'octave, en dB, la moyenne étant à zéro
    zones: np.ndarray  # la même chose pour chaque zone
    width: np.ndarray  # par zone, ce qui diffère entre gauche et droite, en dB sous ce qui est commun


def portrait(x: np.ndarray) -> Portrait:
    """Mesure un morceau, pour le poser à côté d'un autre."""
    from .loud import loudness, peaks

    level = loudness(x)
    if len(x) < 2 * SIZE or level <= -70:
        raise ValueError(tr("ce son est trop court ou silencieux"))
    n = len(x) // SIZE
    power = np.array([float((x[k * SIZE : (k + 1) * SIZE].astype(np.float64) ** 2).sum()) for k in range(n)])
    smooth = np.convolve(power, np.ones(min(n, 17)) / min(n, 17), "same")  # environ trois secondes
    full = np.flatnonzero(smooth >= 0.4 * np.quantile(smooth, 0.95))
    window, common, apart = np.hanning(SIZE), np.zeros(SIZE // 2 + 1), np.zeros(SIZE // 2 + 1)
    for k in full:
        part = x[k * SIZE : (k + 1) * SIZE]
        common += np.abs(np.fft.rfft(window * (part[:, 0] + part[:, 1]) * 0.5)) ** 2
        apart += np.abs(np.fft.rfft(window * (part[:, 0] - part[:, 1]) * 0.5)) ** 2
    hz = np.fft.rfftfreq(SIZE, 1 / RATE)

    def db(v: float) -> float:
        return 10 * np.log10(v + 1e-12)

    def between(
        spectrum: np.ndarray, lo: float, hi: float
    ) -> float:  # les bords d'une bande étroite tombent entre deux mesures
        total = np.concatenate([[0.0], np.cumsum(spectrum)])
        return np.interp(hi, hz - hz[1] / 2, total[:-1]) - np.interp(lo, hz - hz[1] / 2, total[:-1])

    both = common + apart
    bands = np.array([db(between(both, f * 2 ** (-1 / 6), f * 2 ** (1 / 6))) for f in BANDS])
    middle = bands[(BANDS > 80) & (BANDS < 9000)].mean()
    return Portrait(
        level,
        20 * float(np.log10(max(1e-9, peaks(x).max()))) - level,
        bands - middle,
        np.array([db(between(both, lo, hi)) for _, lo, hi in ZONES]) - middle,
        np.array([db(between(apart, lo, hi)) - db(between(common, lo, hi)) for _, lo, hi in ZONES]),
    )


def read(path: str | Path) -> Portrait:
    """Le portrait d'un fichier audio."""
    from .pads import decode

    return portrait(decode(Path(path), RATE * MOST))


def _n(v: float) -> str:
    return comma(f"{abs(v):.1f}")


def advice(mine: Portrait, other: Portrait) -> list[str]:
    """Ce qui sépare le morceau de la référence, du plus gros écart au plus petit."""
    said = []
    gaps = mine.zones - other.zones
    for k in sorted(range(len(ZONES)), key=lambda k: -abs(gaps[k])):
        if abs(gaps[k]) >= CLOSE:
            zone, by = tr(ZONES[k][0]), _n(gaps[k])
            said.append(
                tr("{zone} : {by} dB de plus que la référence", zone=zone, by=by)
                if gaps[k] > 0
                else tr("{zone} : {by} dB de moins que la référence", zone=zone, by=by)
            )
    gap = mine.relief - other.relief
    if abs(gap) >= CLOSE:
        by = _n(gap)
        said.append(
            tr("Relief : tes coups dépassent plus, de {by} dB ; la référence est plus serrée", by=by)
            if gap > 0
            else tr("Relief : tes coups dépassent moins, de {by} dB ; la référence respire davantage", by=by)
        )
    high = slice(3, 6)  # la largeur des graves n'apprend rien : ils sont presque toujours au centre
    gap = float((np.clip(mine.width[high], -40, 6) - np.clip(other.width[high], -40, 6)).mean())
    if abs(gap) >= 2 * CLOSE:
        said.append(
            tr("Stéréo : ton morceau est plus large que la référence")
            if gap > 0
            else tr("Stéréo : ton morceau est plus étroit que la référence")
        )
    gap = mine.level - other.level
    if abs(gap) >= CLOSE:
        by = _n(gap)
        said.append(
            tr("Volume : ton fichier sort {by} dB plus fort", by=by)
            if gap > 0
            else tr("Volume : ton fichier sort {by} dB plus bas", by=by)
        )
    return said or [tr("Les deux se ressemblent beaucoup : même équilibre, même relief, même largeur")]
