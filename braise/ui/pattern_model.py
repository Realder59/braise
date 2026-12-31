"""Le motif affiché : mesures, pas, pas choisis."""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
from PySide6.QtWidgets import QApplication, QMenu

from .. import project
from ..engine import Engine
from ..params import (
    MAX_LOCKS,
    N_PAGES,
    N_ROWS,
    N_STEPS,
    P_LEN,
    P_TIE,
    P_VEL,
    PARAMS,
    X_AT,
    X_ORIGIN,
    X_PATTERN,
    lockable,
    owner_of,
    track_of,
)
from ..words import tr
from .state import ProjectState


class PatternModel(ProjectState):
    """Le motif affiché : ses mesures, ses pas, ceux qu'on a choisis pour les régler à part.

    Une piste lancée séparément montre le sien : on voit et on modifie toujours ce qu'on entend.
    """

    def __init__(self, engine: Engine) -> None:
        super().__init__(engine)
        self.page = 0  # la mesure du motif que montrent les grilles
        self.follow = True  # la page suit la lecture
        self.on_steps = False  # sauf pendant que la souris dessine : le trait changerait de mesure en route
        self.picking = False  # un clic choisit un pas au lieu de le poser ou de l'enlever
        self.picked: tuple[int, tuple[int, ...]] | None = None  # la rangée et les pas choisis
        self.watched: int | None = None  # la seule rangée que montre la grille, ou None si elle les montre toutes
        self._clip: tuple[np.ndarray, dict] | None = None  # le motif copié et ses gestes

    # --- qui montre quoi ---
    def of(self, row: int) -> int:
        """Le motif que montre cette rangée : celui lancé sur sa seule piste, sinon celui des autres."""
        own = self.engine.alone(track_of(row))
        return self.pattern if own is None else own

    def _aimed(self, index: int) -> int:
        """Le motif où vivent les gestes de ce bouton."""
        track = owner_of(index)
        return self.pattern if track < 0 else self.of(track)

    def _mover(self, index: int) -> tuple[int, int]:
        """Le motif qui fait bouger ce bouton en ce moment, et le pas depuis le départ où il a commencé."""
        track = owner_of(index)
        return (int(self.X[X_PATTERN]), int(self.X[X_ORIGIN])) if track < 0 else self.engine.plays(track)

    def _paged(self) -> list[np.ndarray]:
        """Les rangées dont parlent les mesures affichées : la piste à part qu'on regarde, sinon toutes celles qu'on voit."""
        own = self.engine.apart
        rows: Iterable[int] = range(N_ROWS)
        if own and self.watched is not None:
            track = track_of(self.watched)
            rows = [r for r in rows if (track_of(r) == track if track in own else track_of(r) not in own)]
        return [self.PAT[self.of(r), r] for r in rows]

    def show_again(self) -> None:
        """Les pistes ne jouent plus les mêmes motifs : tout se réaffiche."""
        self.unpick()
        self.set_page(self.page)
        self.reloaded.emit()

    # --- pages : une mesure du motif à la fois ---
    @property
    def pages(self) -> int:
        """La durée du motif affiché, en mesures."""
        return -(-max(map(project.length, self._paged())) // N_STEPS)

    def at(self, step: int) -> int:
        """Le pas du motif que montre cette colonne."""
        return self.page * N_STEPS + step

    def length(self, row: int) -> int:
        """La longueur de cette rangée, en pas."""
        return project.length(self.PAT[self.of(row), row])

    def length_of(self, pattern: int, row: int) -> int:
        """La même chose, dans un autre motif."""
        return project.length(self.PAT[pattern, row])

    def pages_of(self, pattern: int) -> int:
        """Combien de mesures dure ce motif."""
        return project.pages(self.PAT[pattern])

    def beyond(self, row: int, step: int) -> bool:
        """Cette colonne est-elle après la fin de la boucle de la rangée ?"""
        return self.at(step) >= self.length(row)

    def set_page(self, page: int) -> None:
        """Montre une autre mesure du motif."""
        page = min(self.pages - 1, max(0, page))
        moved = page != self.page
        self.page = page
        self.page_changed.emit()
        if moved:
            self.steps_edited.emit()

    def set_pages(self, count: int) -> None:
        """Allonge ou raccourcit le motif. Une mesure ajoutée reprend ce qui se jouait déjà."""
        old, new = self.pages * N_STEPS, min(N_PAGES, max(1, count)) * N_STEPS
        if new == old:
            return
        self.checkpoint()
        for steps in self._paged():
            size = project.length(steps)
            if new > old and size == old:
                if not steps[old:new, P_VEL].any():
                    for at in range(old, new, old):
                        steps[at : min(new, at + old)] = steps[: min(new, at + old) - at]
                        steps[at, P_LEN] = 0
                project.set_length(steps, new)
            elif size > new:
                project.set_length(steps, new)
        self.set_page(self.page if new < old else old // N_STEPS)
        self.reloaded.emit()
        self.edited.emit()

    def set_length(self, row: int, n: int) -> None:
        """La boucle de cette rangée seule : elle se décale alors des autres à chaque tour."""
        project.set_length(self.PAT[self.of(row), row], n)
        self.set_page(self.page)
        self.steps_edited.emit()
        self.edited.emit()

    def cursor(self, row: int) -> int:
        """La colonne affichée que joue cette rangée, ou -1."""
        at = self._at_in(track_of(row))
        if at < 0:
            return -1
        if self.engine.turn >= 0 and self.engine.turns(row):
            at = self.engine.turn  # la boucle de pas a pris la main
        s = at % self.length(row) - self.page * N_STEPS
        return s if 0 <= s < N_STEPS else -1

    def _at_in(self, track: int | None) -> int:
        """Le pas où en est cette piste dans le motif qu'elle montre, ou -1 si elle en joue un autre. None : la plupart."""
        if track is None:
            return int(self.X[X_AT]) if int(self.X[X_PATTERN]) == self.pattern else -1
        return self.engine.at_in(track) if self.engine.plays(track)[0] == self.of(track) else -1

    @property
    def page_heard(self) -> int:
        """La mesure du motif affiché qui joue en ce moment, ou -1."""
        at = self._at_in(None if self.watched is None else track_of(self.watched))
        return at // N_STEPS % self.pages if at >= 0 else -1

    def _follow(self) -> None:
        if (
            self.follow
            and not self.picked
            and not self.on_steps
            and not isinstance(QApplication.activePopupWidget(), QMenu)  # un menu ouvert parle de la page affichée
            and (page := self.page_heard) >= 0
            and page != self.page
        ):
            self.set_page(page)

    # --- les pas choisis, qui reçoivent leurs propres réglages ---
    def pick(self, row: int, steps: Iterable[int]) -> None:
        """Choisit des pas du motif. Les pas vides n'ont rien à régler."""
        full = tuple(s for s in sorted(steps) if self.PAT[self.of(row), row, s, P_VEL])
        self.picked = (row, full) if full else None
        self.pick_changed.emit()

    def unpick(self) -> None:
        """Plus aucun pas n'est choisi : les boutons règlent de nouveau tout l'instrument."""
        self.picking = False
        self.picked = None
        self.pick_changed.emit()

    def is_picked(self, row: int, step: int) -> bool:
        """Ce pas affiché est-il choisi ?"""
        return self.picked is not None and self.picked[0] == row and self.at(step) in self.picked[1]

    def _cells(self) -> list:
        row, steps = self.picked or (0, ())
        return [self.PAT[self.of(row), row, s] for s in steps]

    def extra(self, field: int) -> int:
        """Un champ du premier pas choisi."""
        return int(self._cells()[0][field]) if self.picked else 0

    def set_extra(self, field: int, value: int) -> None:
        """Change la chance, les coups ou le décalage des pas choisis."""
        for cell in self._cells():
            cell[field] = value
        self.steps_edited.emit()
        self.edited.emit()

    def aims(self, index: int) -> bool:
        """Ce bouton règle-t-il en ce moment des pas choisis, et non l'instrument ?"""
        return self.picked is not None and index in lockable(self.picked[0])

    def locked(self, index: int) -> float | None:
        """La position imposée par le premier pas choisi, de 0 à 1."""
        return project.locks_of(self._cells()[0]).get(index) if self.aims(index) else None

    def locks(self) -> dict[int, float]:
        """Les réglages propres au pas choisi : chaque bouton et sa valeur."""
        return project.locks_of(self._cells()[0]) if self.picked else {}

    def _lock(self, index: int, value: float) -> None:
        full = 0
        for cell in self._cells():
            locks = project.locks_of(cell)
            if index in locks or len(locks) < MAX_LOCKS:
                project.set_locks(cell, locks | {index: PARAMS[index].to_norm(value)})
            else:
                full += 1
        if full:
            self.hint.emit(tr("Un pas garde {n} réglages au plus : enlèves-en un d'abord", n=MAX_LOCKS))
        self.steps_edited.emit()
        self.pick_changed.emit()
        self.edited.emit()

    def unlock(self, index: int) -> None:
        """Ce bouton redevient commun à tous les pas."""
        for cell in self._cells():
            project.set_locks(cell, {i: x for i, x in project.locks_of(cell).items() if i != index})
        self.steps_edited.emit()
        self.pick_changed.emit()
        self.edited.emit()

    def plain(self) -> None:
        """Les pas choisis redeviennent ordinaires."""
        self.checkpoint()
        for cell in self._cells():
            vel, tie = int(cell[P_VEL]), int(cell[P_TIE])
            notes = project.notes_of(cell)
            project.wipe(cell)
            project.set_notes(cell, notes)
            cell[P_VEL], cell[P_TIE] = vel, tie
        self.steps_edited.emit()
        self.pick_changed.emit()
        self.edited.emit()

    # --- les pas du motif ---
    def steps(self, track: int) -> np.ndarray:
        """Les seize pas affichés de cette rangée."""
        return self.PAT[self.of(track), track, self.page * N_STEPS : (self.page + 1) * N_STEPS]

    def set_step(self, track: int, step: int, vel: int, note: int | None = None, tie: int | None = None) -> None:
        """Écrit un pas d'une seule note ; `note` à None garde celle qui y est, `vel` à 0 l'efface."""
        self.set_chord(track, step, None if note is None else [note], vel, tie)

    def set_chord(self, track: int, step: int, notes: Iterable[int] | None, vel: int, tie: int | None = None) -> None:
        """Écrit un pas ; `notes` à None garde celles qui y sont."""
        cell = self.steps(track)[step]
        if notes is not None:
            project.set_notes(cell, notes)
        if tie is not None:
            cell[P_TIE] = tie
        cell[P_VEL] = vel
        if not vel:
            project.wipe(cell)
        self.steps_edited.emit()
        self.edited.emit()

    def clear_tracks(self, tracks: Iterable[int]) -> None:
        """Vide ces pistes dans le motif affiché."""
        self.checkpoint()
        for t in tracks:
            project.wipe(self.PAT[self.of(t), t])
        self.reloaded.emit()
        self.edited.emit()

    # --- le motif entier ---
    def gestures(self) -> dict[int, np.ndarray]:
        """Les gestes affichés, chacun dans le motif que montre sa piste : bouton -> écarts autour de sa position."""
        moves, own = self.song.moves, self.engine.apart
        if not own:
            return moves.get(self.pattern, {})
        near = {self.pattern, *own.values()}
        return {i: y for n in near for i, y in moves.get(n, {}).items() if self._aimed(i) == n}

    def copy_pattern(self) -> None:
        """Garde le motif et ses gestes pour les coller : ce qu'on entend, avec les pistes lancées à part."""
        self._clip = np.stack([self.PAT[self.of(r), r] for r in range(N_ROWS)]), dict(self.gestures())
        self.hint.emit(
            tr("Motif {n} copié, avec les pistes lancées à part", n=self.pattern + 1)
            if self.engine.apart
            else tr("Motif {n} copié", n=self.pattern + 1)
        )

    def paste_pattern(self) -> None:
        """Remplace le motif affiché par celui qu'on a copié."""
        if self._clip is not None:
            self.checkpoint()
            self.PAT[self.pattern], moves = self._clip
            self.song.moves[self.pattern] = dict(moves)
            self._unpublished = True
            self.set_page(self.page)
            self.reloaded.emit()
            self.edited.emit()

    def clear_pattern(self) -> None:
        """Vide tout le motif, gestes compris."""
        self.checkpoint()
        self.PAT[self.pattern] = project.empty_patterns()[0]
        self.song.moves.pop(self.pattern, None)
        self._unpublished = True
        self.set_page(0)
        self.reloaded.emit()
        self.edited.emit()
