"""Le sol qui bouge : une note tient, et l'accord change dessous. Le sol que tient la main, et la boucle qui le rejoue."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from .. import params as p
from ..scales import NOTE_NAMES, grounded
from ..words import tr

if TYPE_CHECKING:
    from .model import Model

LOWEST, COUNT = -4, 8  # les sols jouables, en degrés : de la quarte sous la tonique à celle du dessus
LOOP = p.MAX_STEPS  # pas : la boucle dure quatre mesures, même sur un motif d'une seule
BEAT = 4  # pas : ce qu'on boucle se cale sur le temps le plus proche
LINES = (p.T_BASS, p.T_BASS2, p.T_SYNTH, p.T_SYNTH2)


def follow_of(track: int) -> int:
    """Le réglage qui dit si cette ligne suit le sol."""
    return p.G_FOLLOW + track - p.N_DRUMS


class Ground:
    """Le sol, côté fenêtre : celui que tient la main, et celui que rejoue le motif."""

    def __init__(self, model: Model) -> None:
        self.model, self.engine = model, model.engine

    @property
    def held(self) -> int | None:
        """Celui que tient la main, même s'il attend encore la barre."""
        return self.engine.ground

    @property
    def heard(self) -> int:
        """Celui qu'on entend, ou qu'on entendra au départ."""
        return int(self.engine.X[p.X_GROUND]) if self.engine.playing else self.held or 0

    @property
    def used(self) -> bool:
        """Quelque chose le fait-il bouger : la main, une boucle, ou le morceau ?"""
        song = self.model.song
        looped = any(p.ST_GROUND in moves for moves in song.moves.values())
        return self.held is not None or looped or p.ST_GROUND in song.lanes

    def name(self, by: int) -> str:
        """La note sur laquelle il se pose."""
        tonic, scale = self.model.key
        return NOTE_NAMES[grounded(tonic + 60, by, tonic, scale) % 12]

    def go(self, by: int, later: bool) -> None:
        """Pose le sol sur ce degré, tout de suite ou à la barre. Une seconde fois : la main le lâche."""
        m = self.model
        m.key = m.key  # le moteur doit la connaître, et ne plus la deviner
        if m.looping and self.engine.playing and not self.engine.song_mode and self.engine.clock >= 0:
            self._write(by, later)
            by_hand = None
        else:
            moving = self.path() or (self.engine.song_mode and p.ST_GROUND in m.song.lanes)
            by_hand = None if self.held == by or not (by or moving) else by
        self.engine.hold_ground(by_hand, later and self.engine.playing)

    def let_go(self) -> None:
        """La main se retire : le sol revient à sa boucle, ou chez lui."""
        self.engine.hold_ground(None)

    # --- la boucle ---
    def path(self) -> list[int]:
        """Les sols de la boucle du motif affiché, pas par pas ; vide s'il n'en a pas."""
        return self._steps(self.model.gestures().get(p.ST_GROUND))

    @staticmethod
    def _steps(moves: np.ndarray | None) -> list[int]:
        q = p.PARAMS[p.ST_GROUND]
        return [] if moves is None else [round(float(y) * (q.hi - q.lo)) for y in moves[:: p.MOVE_RES]]

    def _write(self, by: int, later: bool) -> None:
        """Ajoute ce sol à la boucle du motif qui joue : il y tient jusqu'au changement suivant."""
        m, q = self.model, p.PARAMS[p.ST_GROUND]
        pattern, at = int(m.X[p.X_PATTERN]), self.engine.clock - float(m.X[p.X_ORIGIN])
        first = (int(at) // p.N_STEPS + 1) * p.N_STEPS if later else round(at / BEAT) * BEAT
        moves = m.song.moves.get(pattern, {})
        if p.ST_GROUND not in moves and len(moves) >= p.N_MOVES:
            m.hint.emit(tr("Un motif garde {n} gestes au plus : effaces-en un d'abord", n=p.N_MOVES))
            return
        path = self._steps(moves.get(p.ST_GROUND)) or [self.held or 0] * LOOP
        first %= len(path)
        end = next((s for s in range(first + 1, len(path)) if path[s] != path[s - 1]), len(path))
        path[first:end] = [by] * (end - first)
        m.checkpoint()
        if any(path):
            y = np.repeat(np.array(path) / (q.hi - q.lo), p.MOVE_RES)
            m.song.moves.setdefault(pattern, {})[p.ST_GROUND] = y
        else:
            m.song.moves.get(pattern, {}).pop(p.ST_GROUND, None)
        m.song_changed()

    def forget(self) -> None:
        """Efface la boucle du motif affiché."""
        if self.path():
            self.model.checkpoint()
            self.model.drop_gestures([p.ST_GROUND])

    # --- qui le suit ---
    def follows(self, track: int) -> bool:
        """Cette ligne suit-elle le sol ? Sinon, elle tient sa note."""
        return self.model.shown(follow_of(track)) > 0.5

    def toggle(self, track: int) -> None:
        """Attache une ligne au sol, ou la libère."""
        index = follow_of(track)
        self.model.touch(index)
        self.model.set_param(index, 0.0 if self.follows(track) else 1.0)
        self.model.let_go(index)
