"""La mémoire du jeu : ce que le moteur a noté pendant qu'on jouait, passage par passage.

Un passage va d'un départ de la lecture à son arrêt, tant que c'est la main qui choisit les motifs. Le moteur en écrit le
journal lui-même : chaque ligne porte l'instant exact où le son a changé. Ici, on le lit au fil de l'eau et on le range ;
`impro.py` en fait un morceau.
"""

from __future__ import annotations

import time
from copy import copy
from typing import TYPE_CHECKING, NamedTuple

import numpy as np

from .params import (
    G_TEMPO,
    H_BRAKE,
    H_HUSH,
    H_THIN,
    H_THROW,
    LOG_ALONE,
    LOG_KNOB,
    LOG_NOTE,
    LOG_SONG,
    LOG_STAGE,
    LOG_START,
    LOG_STEP,
    LOG_STOP,
    LS_GROUND,
    LS_HOLD,
    LS_RES,
    LS_SHIFT,
    LS_SWEEP,
    MAX_BARS,
    MOVE_RES,
    N_CELLS,
    N_LOG,
    N_STEPS,
    N_TRACKS,
    ST_BRAKE,
    ST_END,
    ST_GROUND,
    ST_HUSH,
    ST_RES,
    ST_SHIFT,
    ST_STUTTER,
    ST_SWEEP,
    ST_THIN,
    ST_THROW,
    X_ALONE,
    X_LOGGED,
    owner_of,
)

if TYPE_CHECKING:
    from .engine import Engine
    from .pads import Pads
    from .song import Song

Loops = dict[int, np.ndarray]  # les gestes bouclés d'un motif : bouton -> écarts autour de sa position

SPARE = 16  # mesures gardées en plus de ce que tient un morceau : on n'oublie les plus vieilles que par paquets
KEPT = 12  # passages d'avant
SHORTEST = 2  # mesures : en dessous, un départ manqué ne prend la place de personne
VERSIONS = 8  # états d'un même motif qu'on retient, quand il change en jouant
BEAT = 4  # pas : une dernière mesure entamée ne compte que si elle en a joué autant


class Step(NamedTuple):
    """Un pas joué : ce qu'a lu chaque rangée, le motif et où il en était, les gestes qui tournaient."""

    cells: bytes
    pattern: int
    at: int
    loops: Loops


class Passage:
    """Ce qui s'est joué d'un départ à un arrêt. Les instants sont en pas depuis le départ."""

    def __init__(self, owner: object, knobs: np.ndarray, first: int = 0) -> None:
        self.owner = owner  # le projet qui jouait
        self.began = time.time()
        self.first = first  # le numéro du premier pas gardé
        self.steps: list[Step] = []
        self.knobs = knobs.copy()  # tous les réglages au premier pas gardé, scène comprise
        self.tempo = float(knobs[G_TEMPO])  # le dernier entendu
        self.turns: list[tuple[float, int, float]] = []  # (instant, réglage, valeur)
        self.notes: list[tuple[float, int, int, int]] = []  # (instant, rangée, note, force), voir LOG_NOTE
        self.sheets: dict[int, list[tuple[np.ndarray, int]]] = {}  # les états de chaque motif, et leurs mesures
        self.end: float | None = None  # l'instant de l'arrêt ; None tant que ça joue
        self.pads: Pads | None = None
        self.goals: dict[int, tuple[str, dict[int, float]]] = {}
        self.macros: dict[int, tuple[str, dict[int, float]]] = {}
        self._known: dict[bytes, bytes] = {}  # une boucle répète les mêmes pas : autant ne les garder qu'une fois

    @property
    def whole(self) -> int:
        """Toutes les mesures retenues. Celle qui joue encore n'est pas finie : elle ne compte pas."""
        full, rest = divmod(len(self.steps), N_STEPS)
        return full + (self.end is not None and rest >= BEAT)

    @property
    def bars(self) -> int:
        """Celles que tient un morceau."""
        return min(MAX_BARS, self.whole)

    def seconds(self, bars: int) -> float:
        """La durée d'autant de mesures."""
        return bars * 240.0 / self.tempo

    def frozen(self) -> Passage:
        """Le même, à l'abri de ce qui se joue ensuite."""
        out = copy(self)
        out.steps, out.turns, out.notes = list(self.steps), list(self.turns), list(self.notes)
        out.sheets = {k: list(v) for k, v in self.sheets.items()}
        out.knobs = self.knobs.copy()
        return out

    def add_step(self, step: Step) -> None:
        """Un pas de plus. Un morceau ne tient que `MAX_BARS` mesures : au-delà, les plus vieilles s'oublient."""
        self.steps.append(step._replace(cells=self._known.setdefault(step.cells, step.cells)))
        if len(self.steps) < (MAX_BARS + SPARE) * N_STEPS:
            return
        gone = SPARE * N_STEPS
        self.first += gone
        del self.steps[:gone]
        for when, index, value in self.turns:
            if when <= self.first:
                self.knobs[index] = value
        self.turns = [t for t in self.turns if t[0] > self.first]
        self.notes = [n for n in self.notes if n[0] > self.first - N_STEPS]
        self._known = {s.cells: s.cells for s in self.steps}

    def see(self, pattern: int, sheet: np.ndarray) -> None:
        """L'état d'un motif au début d'une mesure : il peut changer pendant qu'on joue."""
        seen = self.sheets.setdefault(pattern, [])
        for k, (known, count) in enumerate(seen):
            if np.array_equal(known, sheet):
                seen[k] = known, count + 1
                return
        if len(seen) >= VERSIONS:
            seen.remove(min(seen, key=lambda q: q[1]))
        seen.append((sheet.copy(), 1))


def staged(which: int, value: float) -> list[tuple[int, float]]:
    """Ce que la main fait à la scène, dit avec les réglages qu'un morceau sait faire bouger."""
    if which == LS_HOLD:
        hold = int(value)
        short = max((k + 1 for k in range(4) if hold >> k & 1), default=0)  # le plus court l'emporte
        others = ((ST_BRAKE, H_BRAKE), (ST_THROW, H_THROW), (ST_THIN, H_THIN), (ST_HUSH, H_HUSH))
        return [(ST_STUTTER, float(short)), *((index, float(hold & bit > 0)) for index, bit in others)]
    others = {LS_SWEEP: ST_SWEEP, LS_RES: ST_RES, LS_GROUND: ST_GROUND}
    return [(others.get(which, ST_SHIFT + which - LS_SHIFT), value)]


class Memory:
    """Lit le journal du moteur, et garde les derniers passages. Rien ne va sur le disque."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.past: list[Passage] = []  # du plus ancien au plus récent
        self.now: Passage | None = None
        self.read = int(engine.X[X_LOGGED])
        self.knobs = self._as_they_are()
        self._last: tuple[Song, Pads, object] | None = None  # le projet au tour d'avant
        self._loops: Loops = {}
        self.alone = self._apart()  # les pistes à part : le motif de chacune, et à quel pas elle l'a commencé
        self._turned: dict[tuple[int, int], tuple[np.ndarray, np.ndarray]] = {}  # leurs gestes, décalés

    def _apart(self) -> dict[int, tuple[int, int]]:
        return {t: self.engine.plays(t) for t in range(N_TRACKS) if self.engine.X[X_ALONE + t]}

    def _as_they_are(self) -> np.ndarray:
        knobs = self.engine.P.copy()
        knobs[ST_STUTTER:ST_END] = 0.0
        return knobs

    def latest(self) -> Passage | None:
        """Le passage en cours s'il a déjà une mesure, sinon le dernier fini."""
        if self.now and self.now.bars:
            return self.now
        return self.past[-1] if self.past else None

    def tick(self, song: Song, pads: Pads, owner: object) -> None:
        """À chaque tour de l'écran : range ce que le moteur a noté depuis le dernier."""
        if self.now and self.now.owner is not owner:  # un autre projet a pris la place en pleine lecture
            self._close()
        self._last = song, pads, owner
        total = int(self.engine.X[X_LOGGED])
        if total - self.read > N_LOG:  # l'écran s'est figé trop longtemps : mieux vaut deux passages qu'un seul troué
            self._close()
            self.knobs, self.alone = self._as_they_are(), self._apart()
        elif total > self.read:
            for line in self.engine.shared.LOG[np.arange(self.read, total) % N_LOG].tolist():
                self._hear(*line)
        self.read = total

    def _hear(self, when: float, what: float, a: float, b: float, c: float) -> None:
        if what == LOG_START:
            self.alone = {}
            self._open(0)
        elif what in (LOG_STOP, LOG_SONG):
            self.alone = {}
            self._close(when)
        elif what == LOG_ALONE:
            self.alone.pop(int(a), None)
            if b:
                self.alone[int(a)] = int(b) - 1, round(when) - int(c)
        elif what == LOG_KNOB:
            if not ST_STUTTER <= a < ST_END:
                self._turn(when, int(a), b)
        elif what == LOG_STAGE:
            if a == LS_GROUND:  # il ne change que sur un pas, et le moteur le note une poussière après
                when = round(when)
            for index, value in staged(int(a), b):
                self._turn(when, index, value)
        elif what == LOG_NOTE and self.now:
            self.now.notes.append((when, int(a), int(b), int(c)))
        elif what == LOG_STEP:
            self._step(int(when), int(a), int(b), int(c))

    def _turn(self, when: float, index: int, value: float) -> None:
        if self.knobs[index] != value:
            self.knobs[index] = value
            if self.now:
                self.now.turns.append((when, index, value))
                if index == G_TEMPO:
                    self.now.tempo = value

    def _step(self, n: int, pattern: int, at: int, page: int) -> None:
        if self.now is None and n % N_STEPS == 0:  # on revient du morceau, ou d'un autre projet
            self._open(n)
        if self.now is None or self._last is None:
            return
        if n % N_STEPS == 0:
            self.now.see(pattern, self.engine.PAT[pattern])
        loops = self._turning(self._last[0], n, pattern, at)
        if loops.keys() != self._loops.keys() or any(loops[i] is not self._loops[i] for i in loops):
            self._loops = loops
        self.now.add_step(Step(self.engine.shared.CELLS[page % N_CELLS].tobytes(), pattern, at, self._loops))

    def _turning(self, song: Song, n: int, pattern: int, at: int) -> Loops:
        """Les gestes qui tournent à ce pas : ceux du motif, et pour une piste à part, ceux du sien, là où elle en est."""
        moves = {i: y for i, y in song.moves.get(pattern, {}).items() if owner_of(i) not in self.alone}
        for t, (own, origin) in self.alone.items():
            for i, y in song.moves.get(own, {}).items():
                if owner_of(i) == t:
                    moves[i] = self._shifted(y, (n - origin - at) * MOVE_RES % len(y))
        # le sol n'est pas un geste comme les autres : la main le remplace, et le journal dit déjà celui qu'on entend
        return {i: y for i, y in moves.items() if not self.engine.HOLD[i] and i != ST_GROUND}

    def _shifted(self, y: np.ndarray, by: int) -> np.ndarray:
        """Le même geste, pris plus loin. Toujours le même objet pour le même décalage : la suite les compare ainsi."""
        if by == 0:
            return y
        return self._turned.setdefault((id(y), by), (y, np.roll(y, -by)))[1]

    def _open(self, first: int) -> None:
        self._close()
        self.now = Passage(self._last[2] if self._last else None, self.knobs, first)

    def _close(self, when: float | None = None) -> None:
        """Le passage est fini : à cet instant, ou après son dernier pas si rien ne l'a dit."""
        passage, self.now = self.now, None
        self._turned = {}
        if passage is None or self._last is None:
            return
        passage.end = float(passage.first + len(passage.steps)) if when is None else when
        self.dress(passage)
        if passage.bars >= SHORTEST:
            self.past.append(passage)
            del self.past[:-KEPT]

    def dress(self, passage: Passage) -> Passage:
        """Lui joint ce que le journal ne dit pas : les sons des pads, les fondus et les macros du projet."""
        if self._last:
            song, pads, _ = self._last
            passage.pads, passage.goals, passage.macros = pads.copy(), dict(song.goals), dict(song.macros)
        return passage
