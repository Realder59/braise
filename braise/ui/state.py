"""L'état du projet à l'écran, et l'annulation."""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Signal

from .. import project
from ..engine import Engine
from ..pads import Pads
from ..params import C_PATTERN, N_GROUP, N_PATTERNS
from ..project import FEW
from ..song import Song

UNDO_DEPTH = 200

State = tuple[np.ndarray, np.ndarray, Song, Pads]  # tout un projet : réglages, motifs, morceau et pads
Packed = tuple[np.ndarray, bytes, Song, Pads, "Owner"]  # le même, motifs comprimés, et à qui il est


@dataclass(eq=False)
class Owner:
    """Le projet auquel appartient ce qui est à l'écran : un par projet ouvert. Chaque étape d'annulation se souvient du
    sien, pour que défaire un chargement ramène aussi le bon fichier, et n'en écrase pas un autre."""

    path: Path | None = None
    known: str = ""  # son nom, pour un morceau chargé sans fichier à lui
    modified: bool = False

    def to_recall(self) -> dict:
        """De quoi le retrouver au prochain lancement."""
        return {"projet": str(self.path) if self.path else "", "titre": self.known, "modifie": self.modified}

    @classmethod
    def recalled(cls, kept: dict) -> Owner:
        """Le retrouve d'après ce qui a été noté ; si son fichier a disparu, il n'a plus que son nom."""
        path, title = kept.get("projet"), kept.get("titre")
        if isinstance(path, str) and path and Path(path).is_file():
            return cls(Path(path), "", bool(kept.get("modifie")))
        return cls(None, title if isinstance(title, str) else "", bool(kept.get("modifie")))


class ProjectState(QObject):
    """Le projet à l'écran, ce qu'il annonce quand il change, et de quoi revenir en arrière."""

    reloaded = Signal()  # tout a changé : tout redessiner
    edited = Signal()  # un geste vient de modifier le projet
    hint = Signal(str)  # texte d'aide de la ligne du bas
    keyboard_moved = Signal()  # le clavier joue une autre piste
    steps_edited = Signal()  # un pas a changé dans un motif
    song_edited = Signal()  # le morceau a changé
    lane_picked = Signal()  # un autre bouton montre son mouvement
    pads_changed = Signal()  # un pad a changé, ou un autre est choisi
    page_changed = Signal()  # la mesure affichée, ou la longueur du motif, a changé
    pick_changed = Signal()  # d'autres pas sont choisis pour recevoir leurs propres réglages
    group_changed = Signal()  # huit autres motifs sont à l'écran

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.P, self.PAT, self.X = engine.P, engine.PAT, engine.X
        self.owner = Owner()
        self.song = Song()
        self.pads = Pads()
        self.group = 0  # les huit motifs affichés
        self._undo: list[Packed] = []
        self._redo: list[Packed] = []
        self._unpublished = True  # le moteur n'a pas encore reçu le morceau tel qu'il est

    def _restore(self, params: np.ndarray, patterns: np.ndarray, song: Song, pads: Pads) -> None:
        """Remet à l'écran et dans le moteur un projet entier."""
        raise NotImplementedError

    def _undone(self) -> None:
        """Un état d'avant vient de revenir."""

    @property
    def pattern(self) -> int:
        """Le motif choisi, celui que l'interface montre et modifie."""
        return int(self.engine.CTL[C_PATTERN])

    def groups(self) -> int:
        """Combien de groupes de huit motifs parcourir. Les trente-deux derniers ne servent qu'aux longues impros :
        ailleurs, ils n'encombrent personne."""
        used = project.used(self.PAT[FEW:])
        for pattern, row in self._lent():
            if pattern >= FEW:
                used[pattern - FEW, row] = False
        far = self.pattern >= FEW or used.any()
        return (N_PATTERNS if far else FEW) // N_GROUP

    def _lent(self) -> list[tuple[int, int]]:
        """Les rangées (motif, rangée) qui servent de brouillon, et ne sont pas au projet."""
        return []

    def show_group(self, group: int) -> None:
        """Montre huit autres motifs, sans rien changer à ce qui joue."""
        self.group = group % self.groups()
        self.group_changed.emit()

    def snapshot(self) -> State:
        """Le projet tel qu'il est à cet instant, à l'abri de ce qui suit."""
        patterns = self.PAT.copy()
        for pattern, row in self._lent():
            project.blank(patterns[pattern, row], row)
        return self.P.copy(), patterns, self.song.copy(), self.pads.copy()

    def checkpoint(self) -> None:
        """À appeler avant chaque geste : c'est là que Cmd+Z ramènera."""
        self._undo.append(self._packed())
        del self._undo[:-UNDO_DEPTH]
        self._redo.clear()

    def _packed(self) -> Packed:
        """L'état du projet pour l'annulation. Les motifs, presque vides, se compriment très bien."""
        params, patterns, song, pads = self.snapshot()
        return params, zlib.compress(patterns.tobytes(), 1), song, pads, self.owner

    def _swap(self, src: list[Packed], dst: list[Packed]) -> None:
        if src:
            dst.append(self._packed())
            params, patterns, song, pads, self.owner = src.pop()
            self._restore(
                params, np.frombuffer(zlib.decompress(patterns), self.PAT.dtype).reshape(self.PAT.shape), song, pads
            )
            self._undone()
            self.edited.emit()

    def remember(self, other: ProjectState) -> None:
        """Reprend de quoi annuler et rétablir : la fenêtre se rouvre, le travail continue."""
        self._undo, self._redo, self.owner = list(other._undo), list(other._redo), other.owner

    def undo(self) -> None:
        """Revient un geste en arrière."""
        self._swap(self._undo, self._redo)

    def redo(self) -> None:
        """Refait le geste annulé."""
        self._swap(self._redo, self._undo)

    def song_changed(self) -> None:
        """Le morceau vient de changer : le moteur devra le relire."""
        self._unpublished = True
        if self.engine.cue and self.engine.cue >= self.song.size:
            self.engine.seek(0)
        self.song_edited.emit()
        self.edited.emit()
