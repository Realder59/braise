"""La finition d'un morceau exporté : le mettre au bon niveau, sans crête qui dépasse, et dire ce qu'il en est.

Rien de tout cela ne s'entend dans Braise : seul le fichier passe par ici. « Telle quelle » le laisse intact.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from .params import G_FINE
from .words import comma, known, tr

if TYPE_CHECKING:
    from .pads import Pads
    from .song import Song


@dataclass(frozen=True)
class Target:
    """Une destination, et le niveau qu'elle attend."""

    key: str
    french: str
    level: float | None  # le niveau perçu à atteindre, en LUFS ; rien : on ne touche pas au son
    peak: float  # la crête réelle à ne pas dépasser, en dB
    hint: str

    @property
    def name(self) -> str:
        """Le nom de la finition, dans la langue du moment."""
        return tr(self.french)

    @property
    def help(self) -> str:
        """Ce qu'elle fait au son, en une phrase."""
        return tr(self.hint)


TARGETS = {
    t.key: t
    for t in (
        Target(
            "soundcloud",
            "SoundCloud",
            -14.0,
            -1.0,
            "Le niveau que SoundCloud conseille ; les coups gardent tout leur relief",
        ),
        Target("club", "Club", -9.0, -1.0, "Fort et dense, pour jouer le fichier entre deux disques"),
        Target(
            "brut", "Telle quelle", None, 0.0, "Le son exact de Braise, sans rien y changer, pour le finir ailleurs"
        ),
    )
}
known(*(text for t in TARGETS.values() for text in (t.french, t.hint)))
MOST = 6.0  # au-delà, retenir les crêtes s'entendrait : le morceau reste un peu moins fort que prévu
# un morceau du moteur affiné arrive avec ses crêtes entières, que l'autre arrondit en jouant : il y a plus à retenir
MOST_WHOLE = 10.0
ROUND = 0.3  # l'arrondi s'arrête un peu au-dessus de la crête permise ; le limiteur ne garde que ce reste, en dB
MONO_LOSS = 4.0  # ce qu'un morceau peut perdre en mono sans qu'il y ait de quoi s'inquiéter


@dataclass(frozen=True)
class Report:
    """Ce que la finition a mesuré et changé."""

    target: Target
    level: float  # le niveau perçu du fichier, en LUFS
    peak: float  # sa crête réelle, en dB
    was: float  # la crête réelle avant la finition
    held: float  # ce qui a été retenu au plus fort, en dB
    mono: float  # ce que le morceau perd en mono, en dB

    def text(self) -> str:
        """Une ligne pour l'utilisateur."""

        def n(v: float) -> str:
            return comma(f"{v:.1f}").replace("-", "−")

        said = [f"{n(self.level)} LUFS", tr("crête {peak} dB", peak=n(self.peak))]
        if self.target.level is not None and self.level < self.target.level - 0.3:
            said[0] += tr(" au lieu de {level}, pour ne pas écraser les coups", level=n(self.target.level))
        if self.peak > 0.05:
            said[1] += tr(" (au-dessus de 0, le fichier peut saturer une fois converti)")
        if self.held >= 0.1:
            said.append(tr("{held} dB retenus au plus fort", held=n(self.held)))
        said.append(
            tr("solide en mono")
            if self.mono < MONO_LOSS
            else tr("attention, il perd {lost} dB en mono", lost=n(self.mono))
        )
        return ", ".join(said)


def _db(x: float) -> float:
    return 20 * float(np.log10(max(x, 1e-9)))


def master(
    params: np.ndarray, patterns: np.ndarray, song: Song, pads: Pads | None, target: Target | str, tail: float = 6.0
) -> tuple[np.ndarray, Report]:
    """Joue le morceau et le finit."""
    from .engine import render_offline

    target = TARGETS[target] if isinstance(target, str) else target
    whole = params[G_FINE] > 0.5 and target.level is not None
    return finish(render_offline(params, patterns, song, pads, tail=tail, whole=whole), target, whole)


def finish(audio: np.ndarray, target: Target | str, whole: bool = False) -> tuple[np.ndarray, Report]:
    """Le son fini, et son bulletin. Le son reçu n'est pas modifié.

    `whole` : ses crêtes sont entières. Elles sont alors arrondies ici, une seule fois et au niveau final. Arrondir en
    jouant puis limiter à l'export retenait deux fois le même coup ; ainsi, l'attaque du kick ressort davantage.
    """
    from . import loud  # Numba ne se charge qu'à la première finition

    target = TARGETS[target] if isinstance(target, str) else target
    top = loud.peaks(audio)
    level, was = loud.loudness(audio), _db(float(top.max(initial=0.0)))
    mono = level - loud.loudness(audio, mono=True) if level > -70 else 0.0
    if target.level is None or level <= -70:
        return audio, Report(target, level, was, was, 0.0, mono)
    ceiling = 10 ** ((target.peak - 0.1) / 20)
    most = (MOST_WHOLE if whole else MOST) + _db(ceiling) - was  # le volume au-delà duquel le limiteur retiendrait trop
    push = min(target.level - level, most)
    for _ in range(6):
        if whole:
            body = loud.soften(audio, 10 ** (push / 20), ceiling * 10 ** (ROUND / 20))
            curve = loud.limit(loud.peaks(body), 1.0, ceiling)
        else:
            body, curve = audio, loud.limit(top, 10 ** (push / 20), ceiling)
        out = body * curve[:, None]
        reached = loud.loudness(out)
        miss = target.level - reached
        if miss < 0.1 or push >= most:
            break
        # retenir les crêtes fait perdre un peu de niveau : on remonte d'autant, et un peu plus
        push = min(push + 1.4 * miss, most)
    held = was + push - _db(ceiling) if whole else push - _db(float(curve.min()))
    return out, Report(target, reached, _db(float(loud.peaks(out).max())), was, max(0.0, held), mono)
