"""Les pistes lancées séparément : chacune peut jouer un autre motif que les autres, jusqu'à ce qu'on la rappelle."""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from .. import params as p

if TYPE_CHECKING:
    from .model import Model

DRUMS = tuple(range(p.N_DRUMS))
LINES = (p.T_BASS, p.T_BASS2, p.T_SYNTH, p.T_SYNTH2)


class Launch:
    """Qui joue quoi, côté fenêtre, et les pistes que visera le prochain motif lancé."""

    def __init__(self, model: Model) -> None:
        self.model, self.engine = model, model.engine
        self.armed: set[int] = set()  # les pistes choisies : elles seules prendront le motif qu'on lance
        self.count = 0  # combien de fois on a lancé quelque chose sur elles

    def go(self, tracks: Collection[int], pattern: int) -> None:
        """Lance ce motif sur ces pistes seulement. Là où il joue déjà à part, ou si les autres le jouent : elles les
        rejoignent."""
        own = {t: self.engine.alone(t) for t in tracks}
        back = set(own.values()) == {pattern} or (pattern == self.model.pattern and set(own.values()) != {None})
        for t in tracks:
            self.engine.launch(t, None if back else pattern)
        self.model.show_again()

    def go_armed(self, pattern: int) -> bool:
        """Lance ce motif sur les pistes choisies. Rend False si aucune ne l'est : il est alors pour tout le monde."""
        if not self.armed:
            return False
        self.count += 1
        self.go(self.armed, pattern)
        return True

    def gather(self, tracks: Collection[int] = range(p.N_TRACKS)) -> None:
        """Ces pistes suivent de nouveau les autres."""
        there = [t for t in tracks if self.engine.alone(t) is not None]
        for t in there:
            self.engine.launch(t, None)
        if there:
            self.model.show_again()

    def arm(self, tracks: Collection[int]) -> bool:
        """Choisit ces pistes, ou les oublie si elles l'étaient toutes. Dit si elles sont choisies."""
        on = not self.armed.issuperset(tracks)
        self.armed = self.armed | set(tracks) if on else self.armed - set(tracks)
        return on

    def disarm(self) -> None:
        """Plus aucune piste n'est choisie : un motif lancé est de nouveau pour tout le monde."""
        self.armed = set()

    def waits(self, track: int) -> bool:
        """Cette piste attend-elle la barre pour changer de motif ?"""
        return self.engine.playing and self.engine.plays(track)[0] != self.model.of(track)


__all__ = ["DRUMS", "LINES", "Launch"]
