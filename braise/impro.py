"""D'un passage joué en direct, un morceau : les mêmes sons au même moment, mais qui se retouche.

Les motifs restent ceux qu'on a lancés. Une mesure où la main a changé les notes (jouées au clavier, bouclées, modifiées
en route) devient un motif à elle. Les boutons, les effets de scène, la transposition et les coupures prises en cours de
mesure deviennent des mouvements ; les coupures d'une mesure entière, des cases de la grille.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from . import project
from .diary import Loops, Passage
from .pads import Pads
from .params import (
    A_MODE,
    G_FINE,
    G_FOLLOW,
    G_SWING,
    G_TEMPO,
    HIT,
    KEY_SCALE,
    KEY_TONIC,
    LOG_AGAIN,
    MAX_NOTES,
    MAX_SHIFT,
    MOVE_RES,
    MUTE0,
    N_DRUMS,
    N_FIELDS,
    N_GROUP,
    N_MOVES,
    N_PAGES,
    N_PARAMS,
    N_PATTERNS,
    N_ROWS,
    N_STEPS,
    N_TRACKS,
    P_LEN,
    P_ODDS,
    P_SHIFT,
    P_TIE,
    P_VEL,
    PAD0,
    PAD_STRIDE,
    PARAMS,
    S_ARP,
    S_VOICES,
    ST_END,
    ST_GROUND,
    ST_SHIFT,
    ST_STUTTER,
    SYNTHS,
    T_PADS,
    offset,
)
from .scales import NAMES, grounded, ungrounded
from .song import Points, Song, can_move, is_steps, simplify, tidy

PAUSE = 1 / 32  # en mesures : un bouton immobile plus longtemps a attendu, puis sauté ; en dessous, il glissait
CLOSE = 0.004  # de combien un mouvement peut s'écarter du geste, en part de la course du bouton
GRAIN = 1e4  # un fichier garde l'instant d'un point au dix-millième de mesure


# --- ce que joue une mesure ---------------------------------------------------------------------


@dataclass
class Bar:
    """Une mesure telle qu'elle a sonné : les pas de chaque rangée, et le chemin des gestes bouclés."""

    cells: np.ndarray  # (pas, rangée, champ)
    loops: Loops

    def __post_init__(self) -> None:
        self.cells[self.cells[..., P_VEL] == 0] = 0  # un silence n'a rien à dire de plus
        self.loops = {i: y for i, y in sorted(self.loops.items()) if y.any()}
        self.notes = self.cells.tobytes()
        self.moves = b"".join(bytes(str(i), "ascii") + y.tobytes() for i, y in self.loops.items())
        self.key = self.notes + self.moves


def looped(loops: Loops, at: int, steps: int) -> Loops:
    """Ce que font des gestes bouclés pendant autant de pas, à partir du pas `at` de leur motif."""
    cells = np.arange(at * MOVE_RES, (at + steps) * MOVE_RES)
    return {i: y[cells % len(y)] for i, y in loops.items()}


class Sheet:
    """Un motif, et ce qu'il joue mesure après mesure."""

    def __init__(self, cells: np.ndarray, loops: Loops) -> None:
        self.cells, self.loops = cells, loops  # (rangée, pas, champ)
        self._bars: dict[int, Bar] = {}

    def bar(self, at: int) -> Bar:
        """La mesure qu'il joue quand il en est au pas `at` : chaque rangée a sa longueur, et tourne à son rythme."""
        if at not in self._bars:
            sizes = np.array([project.length(row) for row in self.cells])
            steps = np.arange(at, at + N_STEPS)[:, None]
            out = self.cells[np.arange(N_ROWS)[None, :], steps % sizes].copy()
            every = out[..., P_ODDS] - 100  # « une fois sur n », si c'est positif
            sure = every > 0
            missed = sure & (steps // sizes % np.where(sure, every, 1) != every - 1)
            out[missed, P_VEL] = 0
            out[sure, P_ODDS] = 0
            out[..., P_LEN] = 0
            self._bars[at] = Bar(out, looped(self.loops, at, N_STEPS))
        return self._bars[at]


def written(bars: list[Bar]) -> Sheet:
    """Un motif neuf, où ces mesures se suivent."""
    cells, size = project.empty_patterns()[0], len(bars) * N_STEPS
    for k, bar in enumerate(bars):
        for s, row in zip(*np.nonzero(bar.cells[..., P_VEL]), strict=True):
            cells[row, k * N_STEPS + s] = bar.cells[s, row]
    for row in cells:
        project.set_length(row, size)
    loops: Loops = {}
    for i in sorted({i for bar in bars for i in bar.loops})[:N_MOVES]:
        loops[i] = np.concatenate([bar.loops.get(i, np.zeros(N_STEPS * MOVE_RES)) for bar in bars])
    return Sheet(cells, loops)


# --- des mesures aux motifs ---------------------------------------------------------------------


def originals(passage: Passage, bars: list[Bar], first: int) -> dict[int, Sheet]:
    """Les motifs lancés, chacun dans l'état où il a le plus joué."""
    where = defaultdict(list)
    for b, bar in enumerate(bars):
        step = passage.steps[first + b * N_STEPS]
        where[step.pattern].append((step, bar))
    out = {}
    for pattern, played in where.items():
        best: np.ndarray | None = None
        same: list[Loops] = []
        for cells, _ in passage.sheets.get(pattern, ()):
            sheet = Sheet(cells, {})
            alike = [step.loops for step, bar in played if sheet.bar(step.at).notes == bar.notes]
            if len(alike) > len(same):
                best, same = cells, alike
        if best is not None:
            usual = Counter(map(id, same)).most_common(1)[0][0]
            out[pattern] = Sheet(best, next(loops for loops in same if id(loops) == usual))
    return out


def arrange(bars: list[Bar], sheets: dict[int, Sheet]) -> tuple[list[int], dict[int, Sheet]] | None:
    """La suite des motifs qui rejoue exactement ces mesures : les originaux tant qu'ils suffisent, des neufs ailleurs.

    None si les motifs n'y suffisent pas. Un motif qui se suit continue, il ne repart pas : c'est ce que fait le moteur.
    """
    sheets, chain = dict(sheets), []
    after = (max(sheets, default=-1) // N_GROUP + 1) * N_GROUP  # les neufs à part, dans le groupe d'après
    free = [n for n in (*range(after, N_PATTERNS), *range(after)) if n not in sheets]
    starts: dict[bytes, list[int]] = defaultdict(list)
    for n, sheet in sheets.items():
        starts[sheet.bar(0).key].append(n)
    now, at, b = -1, 0, 0
    while b < len(bars):
        key, run = bars[b].key, 1
        again = next((n for n in starts.get(key, ()) if n != now), None)
        if now >= 0 and sheets[now].bar(at + N_STEPS).key == key:
            at += N_STEPS
        elif again is not None:
            now, at = again, 0
        elif not free:
            return None
        else:
            while run < N_PAGES and b + run < len(bars) and bars[b + run].key not in {key, *starts}:
                run += 1
            now, at = free.pop(0), (run - 1) * N_STEPS
            sheets[now] = written(bars[b : b + run])
            starts[sheets[now].bar(0).key].append(now)
        chain += [now] * run
        b += run
    return chain, {n: sheets[n] for n in set(chain)}


def packed(bars: list[Bar]) -> tuple[list[int], dict[int, Sheet]]:
    """Le même travail sans rien garder des originaux : quatre mesures par motif. Le plus long morceau y tient toujours."""
    chain: list[int] = []
    sheets: dict[int, Sheet] = {}
    seen: dict[bytes, int] = {}
    for b in range(0, len(bars), N_PAGES):
        part = bars[b : b + N_PAGES]
        n = seen.setdefault(b"".join(bar.key for bar in part), len(seen))
        if n not in sheets:
            sheets[n] = written(part)
        chain += [n] * len(part)
    return chain, sheets


# --- les notes jouées à la main -------------------------------------------------------------------


class Curves:
    """Où était chaque bouton à chaque instant."""

    def __init__(self, passage: Passage, first: float, end: float) -> None:
        self.start = passage.knobs.copy()
        self.moved: dict[int, tuple[list[float], list[float]]] = {}
        for when, index, value in passage.turns:
            if when <= first:
                self.start[index] = value
            elif when < end:
                times, values = self.moved.setdefault(index, ([], []))
                times.append(when)
                values.append(value)

    def at(self, index: int, when: float) -> float:
        """Sa valeur à cet instant."""
        times, values = self.moved.get(index, ((), ()))
        k = bisect_right(times, when)
        return values[k - 1] if k else float(self.start[index])


@dataclass
class Note:
    """Une note jouée à la main, calée sur la grille : ses pas, de la frappe au relâchement, et son écart au premier."""

    note: int
    vel: int
    start: int
    end: int
    off: int
    at: float  # l'instant exact de la frappe, puis du relâchement
    gone: float = math.inf


def by_hand(passage: Passage, first: int, count: int, late: float, loose: bool) -> dict[int, list[Note]]:
    """Les notes de la main, rangée par rangée. `late` : le retard de la sortie, en pas : on joue sur ce qu'on entend."""
    out: dict[int, list[Note]] = defaultdict(list)
    down: dict[tuple[int, int], Note] = {}

    def let_go(key: tuple[int, int], at: float) -> None:
        if note := down.pop(key, None):
            note.gone = at
            note.end = min(count - 1, max(note.start, math.floor(at - 0.5)))

    for when, row, pitch, vel in passage.notes:
        at = when - first - (0.0 if vel >= LOG_AGAIN else late)
        let_go((row, pitch), at)
        n = round(at)
        if vel and 0 <= n < count:
            off = round(100 * (at - n)) if loose and vel < LOG_AGAIN else 0
            down[row, pitch] = Note(pitch, vel % LOG_AGAIN, n, n, min(MAX_SHIFT, max(-MAX_SHIFT, off)), at)
            out[row].append(down[row, pitch])
    for key in list(down):
        let_go(key, float(count))
    return out


class Hand:
    """Écrit les notes de la main dans les pas entendus, comme le bouton rouge les écrit dans un motif."""

    def __init__(self, cells: np.ndarray, curves: Curves, first: int) -> None:
        self.cells, self.curves, self.first = cells, curves, first

    def _is(self, index: int, s: int) -> bool:
        return self.curves.at(index, self.first + s) > 0.5

    def write(self, row: int, notes: list[Note]) -> None:
        """Toutes les notes d'une rangée, dans l'ordre où elles ont été jouées."""
        first = notes[0].start
        if row < N_DRUMS or (row >= T_PADS and self._mode(row, first) == HIT):
            for x in notes:
                self._strike(row, x)
        elif row in SYNTHS and any(self._is(i + offset(row), first) for i in (S_VOICES, S_ARP)):
            self._chords(row, notes)
        else:
            self._line(row, notes)

    def _mode(self, row: int, s: int) -> int:
        return int(self.curves.at(PAD0 + (row - T_PADS) * PAD_STRIDE + A_MODE, self.first + s))

    def _strike(self, row: int, x: Note) -> None:
        cell = self.cells[x.start, row]
        cell[P_VEL], cell[P_TIE], cell[P_ODDS], cell[P_SHIFT] = x.vel, 0, 0, x.off

    def _put(self, row: int, s: int, notes: Iterable[int], vel: int, off: int = 0) -> None:
        """Pose un pas entier. La transposition et le sol s'ajouteront en jouant : la main, elle, n'en dépend pas."""
        cell = self.cells[s, row]
        cell[:] = 0
        cell[P_VEL], cell[P_SHIFT] = vel, off
        if row < T_PADS:
            shift, ground = self._moved(row, s)
            project.set_notes(cell, [_within(row, ungrounded(n, *ground) - shift) for n in notes])

    def _moved(self, row: int, s: int) -> tuple[int, tuple[int, int, str]]:
        """Ce que subit une ligne à ce pas : sa transposition, et le sol qu'elle suit."""
        at, line = self.first + s, row - N_DRUMS
        by = int(self.curves.at(ST_GROUND, at)) if self._is(G_FOLLOW + line, s) else 0
        key = max(0, int(self.curves.at(KEY_TONIC, at))), NAMES[int(self.curves.at(KEY_SCALE, at))]
        return int(self.curves.at(ST_SHIFT + line, at)), (by, *key)

    def _line(self, row: int, notes: list[Note]) -> None:
        """Une seule note à la fois : la dernière jouée l'emporte. Sur une ligne mélodique, l'autre y glisse."""
        mine: set[int] = set()
        for x, after in zip(notes, [*notes[1:], None], strict=True):
            slides = after is not None and after.at < x.gone  # l'autre est partie avant qu'on lâche celle-ci
            end = x.end if after is None else after.start - 1 if slides else min(x.end, after.start - 1)
            if x.start and x.start - 1 not in mine:  # ce que jouait le motif ne glisse pas vers la main
                self.cells[x.start - 1, row, P_TIE] = 0
            self._put(row, x.start, [x.note], x.vel, x.off)
            mine.add(x.start)
            for s in range(x.start + 1, end + 1):
                if self.cells[s, row, P_VEL]:  # le motif reprend la main
                    slides = False
                    break
                self.cells[s - 1, row, P_TIE] = 1
                self._put(row, s, [x.note], 1)
                mine.add(s)
            if slides and row < T_PADS and end >= x.start:
                self.cells[end, row, P_TIE] = 1

    def _chords(self, row: int, notes: list[Note]) -> None:
        """Plusieurs notes à la fois, par-dessus celles du motif."""
        before: set[int] = set()
        for s in range(min(x.start for x in notes), 1 + max(x.end for x in notes)):
            held = [x for x in notes if x.start <= s <= x.end]
            if not held:
                before = set()
                continue
            fresh, cell = [x for x in held if x.start == s], self.cells[s, row]
            shift, ground = self._moved(row, s)
            there = [grounded(n + shift, *ground) for n in project.notes_of(cell)]
            both = list(dict.fromkeys([*(x.note for x in reversed(held)), *there]))[:MAX_NOTES]
            vel = max([int(cell[P_VEL]), 1, *(x.vel for x in fresh)])
            self._put(row, s, both, vel, fresh[0].off if fresh else 0)
            if before & set(both) and not before & {x.note for x in fresh}:
                self.cells[s - 1, row, P_TIE] = 1  # celles qui durent restent tenues
            before = {x.note for x in held}


def unmute(cells: np.ndarray, curves: Curves, first: int, row: int, notes: list[Note]) -> set[int]:
    """Une percussion coupée se joue quand même à la main. Dans un morceau, une piste coupée se tait pour de bon : ces
    mesures-là ne seront pas coupées, et leur motif perd les coups qu'on n'a pas entendus."""
    mine = {x.start for x in notes}
    quiet = [curves.at(MUTE0 + row, first + s) > 0.5 for s in range(len(cells))]
    bars = {s // N_STEPS for s in mine if quiet[s]}
    for s, off in enumerate(quiet):
        if off and s // N_STEPS in bars and s not in mine:
            cells[s, row] = 0
    return bars


def _within(row: int, note: int) -> int:
    """La même note, à l'octave la plus proche que cette ligne sache jouer."""
    lo, hi = project.NOTE_RANGE[row]
    while note < lo:
        note += 12
    while note > hi:
        note -= 12
    return note


# --- les mouvements -------------------------------------------------------------------------------


def _bar_of(when: float, first: int) -> float:
    """Un instant, en mesures. Arrondi au-dessus : un geste fait juste après un pas ne doit pas l'attraper."""
    return math.ceil((when - first) / N_STEPS * GRAIN - 1e-6) / GRAIN


def lane(index: int, start: float, times: list[float], values: list[float], first: int) -> Points:
    """Le mouvement d'un bouton. Tourné d'un trait, il glisse ; après une pause, il saute."""
    q, steps = PARAMS[index], is_steps(index)
    points: Points = [(0.0, q.to_norm(start))]
    for when, value in zip(times, values, strict=True):
        bar, y = _bar_of(when, first), q.to_norm(value)
        if not steps and bar - points[-1][0] > PAUSE:
            points.append((bar, points[-1][1]))
        points.append((bar, y))
    return tidy(points if steps else simplify(points, CLOSE), steps)


def _silences(start: float, edges: list[float], values: list[float], opened: set[int]) -> list[tuple[float, float]]:
    """Quand une piste se tait, en mesures. Celles de `opened` ne se taisent plus : voir `unmute`."""
    out: list[tuple[float, float]] = []
    for a, b, off in zip(edges, edges[1:], [start, *values], strict=False):
        if off > 0.5:
            free = [float(k) for k in sorted(opened) if a < k + 1 and k < b]
            out += zip([a, *(k + 1.0 for k in free)], [*free, b], strict=True)
    return [(a, b) for a, b in out if b > a]


def cuts(
    start: float, times: list[float], values: list[float], first: int, bars: int, opened: set[int] | None = None
) -> tuple[np.ndarray, Points]:
    """Les coupures d'une piste : les mesures entières, et ce qui dépasse, en mouvement."""
    edges = [0.0, *(_bar_of(t, first) for t in times), float(bars)]
    whole, rest = np.zeros(bars, bool), []
    for a, b in _silences(start, edges, values, opened or set()):
        x, y = math.ceil(a), math.floor(b)
        whole[x:y] = True
        rest += [(a, b)] if x > y else [(a, float(x)), (float(y), b)]
    points: Points = [(0.0, 0.0)]
    for a, b in rest:
        if b > a:
            points += [(a, 1.0), (b, 0.0)]
    return whole, tidy(points, True) if len(points) > 1 else []


def _longest(curves: Curves, index: int, first: int, end: int) -> float:
    """Un morceau n'a qu'un tempo : celui qui a duré le plus."""
    times, values = curves.moved.get(index, ([], []))
    spent: Counter[float] = Counter()
    edges = [float(first), *times, float(end)]
    for a, b, value in zip(edges, edges[1:], [float(curves.start[index]), *values], strict=False):
        spent[value] += b - a  # type: ignore[assignment]  # un compteur accepte aussi des durées
    return spent.most_common(1)[0][0]


def _move(song: Song, params: np.ndarray, curves: Curves, first: int, opened: dict[int, set[int]]) -> None:
    """Pose les mouvements et les coupures du morceau, et les réglages dont il part."""
    end = first + song.size * N_STEPS
    params[:] = curves.start
    params[MUTE0:N_PARAMS] = params[ST_STUTTER:ST_END] = 0.0
    params[G_TEMPO], params[G_SWING] = (_longest(curves, i, first, end) for i in (G_TEMPO, G_SWING))
    for i in (G_FINE, KEY_TONIC, KEY_SCALE):
        params[i] = curves.at(i, end)
    for t in range(N_TRACKS):
        times, values = curves.moved.get(MUTE0 + t, ([], []))
        song.mute[: song.size, t], points = cuts(
            curves.start[MUTE0 + t], times, values, first, song.size, opened.get(t)
        )
        if points:
            song.lanes[MUTE0 + t] = points
    for index in range(MUTE0):
        times, values = curves.moved.get(index, ([], []))
        # la scène part toujours du repos : ce qu'elle tenait déjà au début est un mouvement, même immobile
        held = ST_STUTTER <= index < ST_END and curves.start[index] != 0.0
        if can_move(index) and (times or held):
            points = lane(index, curves.start[index], times, values, first)
            if held or len({y for _, y in points}) > 1:
                song.lanes[index] = points


# --- tout ensemble --------------------------------------------------------------------------------


def _heard(passage: Passage, first: int, count: int) -> np.ndarray:
    """Les pas entendus, à la suite. Une dernière mesure entamée finit dans le silence."""
    cells = np.zeros((count, N_ROWS, N_FIELDS), np.int16)
    for s, step in enumerate(passage.steps[first : first + count]):
        cells[s] = np.frombuffer(step.cells, np.int16).reshape(N_ROWS, N_FIELDS)
    return cells


def _loops(passage: Passage, first: int) -> Loops:
    """Le chemin des gestes bouclés pendant une mesure, pas par pas : ils ont pu changer au milieu."""
    out: Loops = {}
    for s, step in enumerate(passage.steps[first : first + N_STEPS]):
        for i, y in looped(step.loops, step.at, 1).items():
            out.setdefault(i, np.zeros(N_STEPS * MOVE_RES))[s * MOVE_RES : (s + 1) * MOVE_RES] = y
    return out


def compose(
    passage: Passage, bars: int, late: float = 0.0, loose: bool = False
) -> tuple[np.ndarray, np.ndarray, Song, Pads]:
    """Un projet entier, dont le morceau rejoue les `bars` dernières mesures de ce passage.

    `late` : le retard de la sortie audio, en secondes. `loose` : les notes de la main gardent leur rythme exact, au lieu
    de se caler sur le pas le plus proche.
    """
    bars = min(bars, passage.bars)
    skip, count = (passage.whole - bars) * N_STEPS, bars * N_STEPS
    first = passage.first + skip
    curves = Curves(passage, first, first + count)
    cells = _heard(passage, skip, count)
    hand = Hand(cells, curves, first)
    lag, opened = late * passage.tempo / 15.0, {}
    for row, notes in by_hand(passage, first, count, lag, loose).items():
        hand.write(row, notes)
        if row < N_DRUMS:
            opened[row] = unmute(cells, curves, first, row, notes)
    played = [Bar(cells[b * N_STEPS : (b + 1) * N_STEPS], _loops(passage, skip + b * N_STEPS)) for b in range(bars)]
    chain, sheets = arrange(played, originals(passage, played, skip)) or packed(played)
    params, patterns, song = project.default_params(), project.empty_patterns(), Song(chain)
    for n, sheet in sheets.items():
        patterns[n] = sheet.cells
        if sheet.loops:
            song.moves[n] = dict(sheet.loops)
    song.goals, song.macros = dict(passage.goals), dict(passage.macros)
    _move(song, params, curves, first, opened)
    return params, patterns, song, passage.pads or Pads()
