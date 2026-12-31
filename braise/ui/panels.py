"""De quoi composer une vue : les cadres titrés, les rangées de boutons, et les outils communs aux instruments."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import override

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..places import CMD
from ..words import tr
from . import theme as th
from .buttons import Tag, TrackMute
from .model import Model
from .sounds_view import SoundButton

LIVE, MOTIF, SONG, MIX = range(4)  # les quatre vues de la fenêtre


class Panel(QWidget):
    """Un cadre titré."""

    def __init__(self, title: str | QWidget, color: QColor, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(12, 8, 12, 10)
        self.box.setSpacing(6)
        self.head = QHBoxLayout()
        self.head.setSpacing(6)
        if isinstance(title, str):
            label = QLabel(title)
            label.setFont(th.font(13, True))
            label.setStyleSheet(f"color: {color.name()}")
            self.head.addWidget(label)
        else:  # des onglets à la place du titre
            self.head.addWidget(title)
        self.box.addLayout(self.head)

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.PANEL)
        g.drawRoundedRect(QRectF(self.rect()), 9, 9)


def row_of(widgets: Iterable[QWidget], spacing: int = 0, stretch: bool = True) -> QHBoxLayout:
    """Des éléments côte à côte ; `stretch` les pousse à gauche."""
    row = QHBoxLayout()
    row.setSpacing(spacing)
    for w in widgets:
        row.addWidget(w)
    if stretch:
        row.addStretch(1)
    return row


def bare(box: QVBoxLayout | QHBoxLayout, spacing: int) -> None:
    """Une mise en page qui se glisse dans une autre : sans marge à elle."""
    box.setContentsMargins(0, 0, 0, 0)
    box.setSpacing(spacing)


def caption(text: str, size: int, bold: bool = False) -> QLabel:
    """Un texte discret, à côté de ce qu'il nomme."""
    label = QLabel(text)
    label.setFont(th.font(size, bold))
    label.setStyleSheet(f"color: {th.DIM.name()}")
    return label


def group(title: str | QWidget, widgets: Iterable[QWidget], left: bool = False) -> QWidget:
    """Des boutons sous un titre commun, ou sous ce qui en tient lieu ; `left` les pousse à gauche."""
    w = QWidget()
    box = QVBoxLayout(w)
    bare(box, 2)
    if isinstance(title, str):
        label: QWidget = (said := caption(title, 10, True))
        said.setAlignment(Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignHCenter)
    else:
        label = title
    box.addWidget(label)
    box.addLayout(row_of(widgets, stretch=left))
    return w


def keys_tag(m: Model, track: int, color: QColor, hint: str) -> Tag:
    """« Clavier » : c'est cette piste que jouent les touches de l'ordinateur."""
    tag = Tag(m, tr("Clavier"), hint, color, lit=lambda: m.keyboard_track == track)
    tag.clicked.connect(lambda: m.set_keyboard_track(track))
    m.keyboard_moved.connect(tag.update)
    return tag


def add_tools(
    panel: Panel, m: Model, tracks: Sequence[int], color: QColor | None = None, *after: SoundButton | Tag
) -> None:
    """La barre d'un instrument : ses coupures, « Hasard », « Vider », puis ce qui lui est propre. Sans couleur, ce sont
    plusieurs pistes à la fois : ni coupure ni clavier."""
    if color is not None:
        panel.head.addWidget(TrackMute(m, tracks[0]))
        hint = tr("Le clavier de l'ordinateur joue cette piste   (Tab pour changer)")
        panel.head.addWidget(keys_tag(m, tracks[0], color, hint))
    dice = Tag(m, tr("Hasard"), tr("Remplir au hasard   ({cmd}+Z pour revenir)", cmd=CMD))
    dice.clicked.connect(lambda: m.random_tracks(tracks))
    wipe = Tag(m, tr("Vider"), tr("Enlever toutes les notes   ({cmd}+Z pour revenir)", cmd=CMD))
    wipe.clicked.connect(lambda: m.clear_tracks(tracks))
    for w in (dice, wipe, *after):
        panel.head.addWidget(w)
    panel.head.addStretch(1)
