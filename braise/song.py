"""Le morceau : quel motif à chaque mesure, quelles pistes se taisent, comment bougent les boutons.

Un mouvement est une liste de points (mesure, position du bouton de 0 à 1) reliés par des droites.
Deux points à la même mesure font un saut : le second l'emporte à partir de cet instant.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

import numpy as np

from .params import (
    G_FINE,
    G_SWING,
    G_TEMPO,
    KEY_SCALE,
    KEY_TONIC,
    MAX_BARS,
    MAX_POINTS,
    MOVE_RES,
    N_MACROS,
    N_MOVES,
    N_PARAMS,
    N_TRACKS,
    PARAMS,
    ST_GROUND,
)

if TYPE_CHECKING:
    from .engine import Shared


Points = list[tuple[float, float]]


def can_move(index: int) -> bool:
    """Tous les boutons peuvent bouger, sauf ceux qui changeraient la durée des mesures. Les coupures aussi : la grille du
    morceau les donne par mesure entière, un mouvement les prend au milieu."""
    return index not in (G_TEMPO, G_SWING, G_FINE, KEY_TONIC, KEY_SCALE)


def value_at(points: Points, bar: float, steps: bool = False, before: bool = False) -> float:
    """La position du bouton à cet instant ; `before` donne la valeur juste avant un saut."""
    k = (bisect_left if before else bisect_right)(points, bar, key=lambda q: q[0])
    if k == 0:
        return points[0][1]
    if k == len(points) or steps:
        return points[k - 1][1]
    (x0, y0), (x1, y1) = points[k - 1], points[k]
    return y0 + (y1 - y0) * (bar - x0) / (x1 - x0)


def simplify(points: Points, tolerance: float) -> Points:
    """Le moins de points possible sans s'écarter de plus que la tolérance (Douglas-Peucker)."""
    if len(points) < 3:
        return list(points)
    keep, todo = {0, len(points) - 1}, [(0, len(points) - 1)]
    while todo:
        a, b = todo.pop()
        (x0, y0), (x1, y1) = points[a], points[b]
        worst, at = tolerance, -1
        for k in range(a + 1, b):
            x, y = points[k]
            line = y0 + (y1 - y0) * (x - x0) / (x1 - x0) if x1 > x0 else y0
            if abs(y - line) > worst:
                worst, at = abs(y - line), k
        if at >= 0:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [points[k] for k in sorted(keep)]


def tidy(points: Points, steps: bool = False, tolerance: float = 1e-6) -> Points:
    """Retire les points inutiles, puis simplifie davantage s'il en reste trop pour le moteur."""
    if steps:  # un choix reste en place jusqu'au point suivant : seuls les changements comptent
        out: Points = []
        for q in points:
            if out and out[-1][0] == q[0]:
                out.pop()
            if not out or out[-1][1] != q[1]:
                out.append(q)
        return out[:MAX_POINTS]
    out = simplify(points, tolerance)
    while len(out) > MAX_POINTS:
        tolerance = max(tolerance * 1.6, 1e-3)
        out = simplify(points, tolerance)
    return out


def is_steps(index: int) -> bool:
    """Ce réglage avance-t-il par crans ?"""
    return PARAMS[index].curve == "int"


def can_loop(index: int) -> bool:
    """Un geste bouclé bouge autour d'une position : les choix n'en ont pas. Le sol, lui, avance degré par degré."""
    return index == ST_GROUND or (can_move(index) and not is_steps(index))


def loop_gesture(points: Points, steps: int, rest: float, before: np.ndarray | None = None) -> np.ndarray:
    """Referme un geste sur une boucle de `steps` pas, en écarts autour de la position où la main l'a laissé.

    `points` : (pas depuis le début du motif, position du bouton). Ce que la main n'a pas touché garde le
    geste d'avant (`before`, en positions) ; sinon le bouton reste où on l'a lâché jusqu'au bout de la
    boucle, puis repart de `rest`, comme on vient de l'entendre.
    """
    n = steps * MOVE_RES
    t, x = np.array([q[0] for q in points]) * MOVE_RES, np.array([q[1] for q in points])
    first, last = int(np.ceil(t[0])), max(int(np.ceil(t[0])), int(np.floor(t[-1])))
    first = max(first, last - n + 1)
    out = np.empty(n)
    k = np.arange(last + 1, first + n)
    out[k % n] = before[k % n] if before is not None else np.where(k // n == last // n, x[-1], rest)
    k = np.arange(first, last + 1)
    out[k % n] = np.interp(k, t, x)
    return out - x[-1]


class Song:
    """Un morceau : la suite des motifs, les pistes coupées et les mouvements de boutons."""

    def __init__(self, chain: Sequence[int] | np.ndarray = ()) -> None:
        self.size = min(MAX_BARS, len(chain))
        self.chain = np.zeros(MAX_BARS, np.int64)
        self.chain[: self.size] = list(chain)[: self.size]
        self.mute = np.zeros((MAX_BARS, N_TRACKS), bool)
        self.lanes: dict[int, Points] = {}
        # les gestes bouclés : motif -> bouton -> écarts autour de sa position. Ces tableaux ne changent jamais
        self.moves: dict[int, dict[int, np.ndarray]] = {}
        # le second son de chaque ligne mélodique : piste -> (son nom, bouton -> position). Rien n'y change sur place
        self.goals: dict[int, tuple[str, dict[int, float]]] = {}
        # ce que pousse chaque macro : son rang -> (son nom, bouton -> de combien, en part de sa course). Rien n'y
        # change sur place
        self.macros: dict[int, tuple[str, dict[int, float]]] = {}

    def copy(self) -> Song:
        """Le même morceau, à l'abri de ce qui suit."""
        out = self.part(0, self.size, edges=False)
        out.moves = {pattern: dict(moves) for pattern, moves in self.moves.items()}
        out.goals, out.macros = dict(self.goals), dict(self.macros)
        return out

    # --- mesures ---
    def put(self, bar: int, pattern: int) -> None:
        """Pose un motif. Au-delà de la fin, le morceau s'allonge jusque-là avec ce même motif."""
        if 0 <= bar < MAX_BARS:
            if bar >= self.size:
                self.chain[self.size : bar + 1] = pattern
                self.mute[self.size : bar + 1] = False
                self.size = bar + 1
            self.chain[bar] = pattern

    def resize(self, size: int) -> None:
        """Allonge le morceau en répétant son dernier motif, ou le raccourcit."""
        size = min(MAX_BARS, max(0, size))
        if size < self.size:
            self.remove(size, self.size)
        elif self.size:
            self.put(size - 1, int(self.chain[self.size - 1]))

    def part(self, a: int, b: int, edges: bool = True) -> Song:
        """Les mesures a à b (exclue) dans un nouveau morceau, mouvements compris."""
        out = Song(self.chain[a:b])
        out.mute[: b - a] = self.mute[a:b]
        for index, pts in self.lanes.items():
            if not edges:
                out.lanes[index] = list(pts)
                continue
            steps = is_steps(index)
            out.lanes[index] = tidy(
                [
                    (0.0, value_at(pts, a, steps)),
                    *((x - a, y) for x, y in pts if a < x < b),
                    (float(b - a), value_at(pts, b, steps, before=True)),
                ],
                steps,
            )
        return out

    def remove(self, a: int, b: int) -> None:
        """Enlève les mesures de `a` à `b`."""
        a, b = max(0, a), min(self.size, b)
        if a < b:
            self._join(self.part(0, a), self.part(b, self.size))

    def insert(self, at: int, clip: Song, rest: Callable[[int], float]) -> None:
        """Insère des mesures. `rest(index)` : la position d'un bouton là où il n'a pas de mouvement."""
        at, clip = min(max(0, at), self.size), clip.copy()
        for index in clip.lanes.keys() - self.lanes.keys():
            self.lanes[index] = [(0.0, rest(index))]
        for index in self.lanes.keys() - clip.lanes.keys():
            clip.lanes[index] = [(0.0, value_at(self.lanes[index], at, is_steps(index), before=True))]
        self._join(self.part(0, at), clip, self.part(at, self.size))

    def _join(self, *parts: Song) -> None:
        full = [s for s in parts if s.size]
        lanes: dict[int, Points] = {}
        for index in sorted(full[0].lanes) if full else ():
            pts, at = [], 0
            for s in full:
                pts += [(x + at, y) for x, y in s.lanes[index]]
                pts.append((float(at + s.size), pts[-1][1]))
                at += s.size
            pts = tidy([q for q in pts if q[0] <= MAX_BARS], is_steps(index))
            while len(pts) > 1 and pts[-1][1] == pts[-2][1]:
                pts.pop()  # un palier final ne dit rien de plus que son premier point
            lanes[index] = pts
        full = full or [Song()]
        chain = np.concatenate([s.chain[: s.size] for s in full])[:MAX_BARS]
        mute = np.concatenate([s.mute[: s.size] for s in parts])[:MAX_BARS]
        self.size = len(chain)
        self.chain[:] = 0
        self.mute[:] = False
        self.chain[: self.size], self.mute[: self.size] = chain, mute
        self.lanes = lanes

    # --- mouvements ---
    def add_point(self, index: int, bar: float, y: float) -> int | None:
        """Ajoute un point et rend son rang, ou None si le mouvement est plein."""
        pts = self.lanes.setdefault(index, [])
        if len(pts) >= MAX_POINTS:
            return None
        k = bisect_right(pts, bar, key=lambda q: q[0])
        pts.insert(k, (float(bar), float(y)))
        return k

    def move_point(self, index: int, k: int, bar: float, y: float) -> None:
        """Déplace un point sans lui laisser doubler ses voisins."""
        pts = self.lanes[index]
        lo = pts[k - 1][0] if k else 0.0
        hi = pts[k + 1][0] if k + 1 < len(pts) else float(MAX_BARS)
        pts[k] = (min(hi, max(lo, float(bar))), min(1.0, max(0.0, float(y))))

    def drop_point(self, index: int, k: int) -> None:
        """Enlève un point d'un mouvement ; sans point, il n'y a plus de mouvement."""
        del self.lanes[index][k]
        if not self.lanes[index]:
            del self.lanes[index]

    def record(self, index: int, take: Points, rest: float) -> None:
        """Écrit un geste par-dessus le mouvement existant. `rest` : où était le bouton sans mouvement."""
        if not take:
            return
        a, b, steps = take[0][0], take[-1][0], is_steps(index)
        old = self.lanes.get(index)
        head = [q for q in old if q[0] < a] if old else [(0.0, rest)]
        head.append((a, value_at(old, a, steps, before=True) if old else rest))
        if not steps:
            take = simplify(take, 0.004)
        self.lanes[index] = tidy([*head, *take, *(q for q in (old or []) if q[0] > b)], steps)

    # --- vers le moteur ---
    def goal_table(self) -> np.ndarray:
        """Le second son de chaque ligne mélodique : la position de chaque bouton, ou -1."""
        table = np.full(N_PARAMS, -1.0)
        for _, goal in self.goals.values():
            table[list(goal)] = list(goal.values())
        return table

    def link_table(self) -> np.ndarray:
        """Ce que chaque macro pousse, bouton par bouton."""
        table = np.zeros((N_MACROS, N_PARAMS))
        for k, (_, links) in self.macros.items():
            table[k, list(links)] = list(links.values())
        return table

    def write(self, sh: Shared, bank: int) -> None:
        """Recopie le morceau dans une des deux banques de la mémoire partagée."""
        sh.SIZE[bank] = self.size
        sh.BARS[bank, :, 0] = self.chain
        sh.BARS[bank, :, 1:] = self.mute
        sh.COUNT[bank] = 0
        sh.MOVERS[bank] = 0
        for pattern, moves in self.moves.items():
            for j, (index, y) in enumerate(list(moves.items())[:N_MOVES]):
                sh.MOVES[bank, pattern, j, : len(y)] = y
                sh.LAPS[bank, pattern, j] = len(y)
                sh.MOVERS[bank, pattern, j] = index + 1
        sh.GOAL[:] = self.goal_table()
        sh.LINK[:] = self.link_table()
        for index, pts in self.lanes.items():
            if pts and can_move(index):
                n = min(len(pts), MAX_POINTS)
                sh.POINTS[bank, index, :n] = pts[:n]
                sh.COUNT[bank, index] = n
