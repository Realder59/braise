"""Ce que la main fait pendant la lecture : les notes jouées, les boutons tournés, les gestes bouclés."""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from .. import project
from ..params import G_TEMPO, MAX_SHIFT, N_STEPS, N_TRACKS, P_SHIFT, P_TIE, track_of
from ..song import loop_gesture

if TYPE_CHECKING:
    from .model import Model


PAUSE = 1 / 8  # au-delà, en mesures, un bouton immobile a vraiment marqué une pause

FINEST = 1 / 64  # pas plus d'un point dans cet intervalle


class Take:
    """Un geste en cours d'enregistrement."""

    def __init__(self, rest: float, bar: float, y: float) -> None:
        self.rest, self.points, self.last = rest, [(bar, y)], bar

    def add(self, bar: float, y: float) -> None:
        """Le bouton est à `y` à cet instant : n'ajoute un point que s'il a bougé."""
        pts, self.last = self.points, bar
        if y == pts[-1][1]:
            return
        if bar - pts[-1][0] > PAUSE:
            pts.append((bar - FINEST, pts[-1][1]))
        if len(pts) > 1 and bar - pts[-2][0] < FINEST:
            pts[-1] = (bar, y)
        else:
            pts.append((bar, y))

    def so_far(self) -> list:
        """Le geste jusqu'à maintenant, pour le dessiner."""
        return [*self.points, (self.last, self.points[-1][1])]


class Loop:
    """Un geste en train de se faire, qui se rejouera à chaque tour du motif."""

    def __init__(self, pattern: int, steps: int, rest: float, before: np.ndarray | None) -> None:
        self.pattern, self.steps, self.rest, self.before = pattern, steps, rest, before
        self.points: list[tuple[float, float]] = []

    @property
    def moved(self) -> bool:
        """Le bouton a-t-il vraiment bougé ?"""
        return any(y != self.points[0][1] for _, y in self.points)

    def closed(self) -> np.ndarray:
        """Le geste refermé sur lui-même, prêt à tourner."""
        return loop_gesture(self.points, self.steps, self.rest, self.before)


class Recorder:
    """Écrit dans le motif ce que la main joue, calé sur le pas le plus proche.

    Une note jouée un peu en avance sonne tout de suite, et n'est écrite qu'une fois son pas passé :
    sinon le séquenceur la rejouerait aussitôt.
    """

    def __init__(self, model: Model) -> None:
        self.model = model
        self.late: list = []  # notes en avance sur leur pas
        self.down: dict = {}  # ce qui est tenu : [premier pas, dernier pas écrit, force]
        self.bar = -1  # la mesure où Cmd+Z reviendra
        # le motif de chaque piste aux dernières mesures, et le pas où elle l'a commencé
        self.played: dict[int, list[tuple[int, int]]] = {}

    @property
    def on(self) -> bool:
        """Ce qu'on joue s'écrit-il dans le motif ?"""
        m = self.model
        return m.recording and m.engine.playing and not m.engine.song_mode

    def heard(self) -> float:
        """L'instant du motif que l'oreille entend : la sortie audio a un peu de retard."""
        m = self.model
        return m.engine.clock - m.latency * float(m.P[G_TEMPO]) / 15.0

    def _where(self, n: int, row: int) -> tuple[int, int]:
        """Le motif joué au pas n, et le pas de cette rangée. Un motif choisi ne prend la main qu'à la barre."""
        m = self.model
        played = self.played.get(n // N_STEPS)
        pattern, origin = played[track_of(row)] if played else (m.of(row), n - n % N_STEPS)
        return pattern, (n - origin) % project.length(m.PAT[pattern, row])

    def press(self, row: int, notes: tuple, vel: int, ago: float = 0.0) -> None:
        """`ago` : depuis combien de secondes la note sonne déjà."""
        self.tick()
        if not self.on or self.model.engine.clock < 0:
            return
        if self.model.engine.repeat:  # la répétition est déjà sur la grille : elle s'écrit au fil des pas
            self.down[row, notes] = [None, int(self.model.engine.clock), vel]
            return
        heard = max(0.0, self.heard() - ago * float(self.model.P[G_TEMPO]) / 15.0)
        n = round(heard)
        self.down[row, notes] = [n, n, vel]
        off = min(MAX_SHIFT, max(-MAX_SHIFT, round(100 * (heard - n)))) if self.model.loose else 0
        self.late.append((n, row, notes, vel, False, off))
        self.tick()

    def release(self, row: int, notes: tuple) -> None:
        """Une note relâchée ne s'allonge plus."""
        self.tick()
        self.down.pop((row, notes), None)

    def tick(self) -> None:
        """À chaque tour de l'écran : écrit les notes en retard, et allonge celles qu'on tient."""
        m, now = self.model, self.model.engine.clock
        if not self.on or now < 0:
            self.late.clear()
            self.down.clear()
            self.played.clear()
            self.bar = -1
            return
        bar = int(now) // N_STEPS
        if bar not in self.played:
            self.played = {b: k for b, k in self.played.items() if b == bar - 1} | {
                bar: [m.engine.plays(t) for t in range(N_TRACKS)]
            }
        for key, hold in self.down.items():
            first, last, vel = hold
            if first is None:
                every = m.engine.repeat
                for n in range(last + 1, int(now) + 1):
                    if every and n % every == 0:
                        self.late.append((n, *key, vel, False, 0))
                hold[1] = int(now)
            elif (
                m.holds(key[0])
                and last - first < project.length(m.PAT[self._where(last, key[0])[0], key[0]]) - 1
                and self.heard() - last >= 1.5
            ):
                self.late.append((last + 1, *key, 1, True, 0))
                hold[1] = last + 1
        for note in [q for q in self.late if q[0] <= now]:
            self.late.remove(note)
            self._write(*note)

    def _write(self, n: int, row: int, notes: tuple, vel: int, longer: bool, off: int) -> None:
        m = self.model
        if n // N_STEPS != self.bar:  # Cmd+Z enlève un passage à la fois
            m.checkpoint()
            self.bar = n // N_STEPS
        if longer:
            pattern, s = self._where(n - 1, row)
            m.PAT[pattern, row, s, P_TIE] = 1
        pattern, s = self._where(n, row)
        if not longer:
            m.PAT[pattern, row, s, P_SHIFT] = off
        m.write_hit(pattern, row, s, notes, vel)
