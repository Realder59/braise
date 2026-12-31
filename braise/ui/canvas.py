"""Ce que partagent toutes les commandes dessinées à la main : la base, les couleurs, les marques d'un pas."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QPainter, QPolygonF
from PySide6.QtWidgets import QMenu, QWidget

from .. import params as p
from ..params import N_DRUMS
from ..scales import NOTE_NAMES
from . import theme as th
from .model import Model

BLACK_KEYS = {1, 3, 6, 8, 10}

Hit = tuple[Any, ...]  # ce qu'il y a sous la souris : sa sorte, puis de quoi le retrouver


def note_name(note: int) -> str:
    """Le nom d'une note MIDI."""
    return f"{NOTE_NAMES[note % 12]}{note // 12 - 2}"  # octaves à la française : La 440 = La3


def row_color(row: int) -> QColor:
    """La couleur d'une rangée de motif, ou d'une piste."""
    if row < N_DRUMS:
        return th.EMBER
    return th.SAND if row >= p.T_PADS else th.MOSS if row in p.BASSES else th.IRIS


def draw_marks(g: QPainter, r: QRectF, cell: np.ndarray, ink: QColor) -> None:
    """Ce qu'un pas a de spécial, dessiné sur lui : coupé en coups, une flèche pour le décalage, un point pour ses
    réglages."""
    g.setPen(Qt.PenStyle.NoPen)
    n = int(cell[p.P_ROLL])
    for k in range(1, n):
        g.fillRect(QRectF(r.left() + k * r.width() / n - 0.75, r.top(), 1.5, r.height()), ink)
    g.setBrush(ink)
    if shift := int(cell[p.P_SHIFT]):
        side, x = (1, r.right() - 2) if shift > 0 else (-1, r.left() + 2)
        y, h = r.bottom() - min(5.0, r.height() / 2), min(3.0, r.height() / 3)
        g.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x - 5 * side, y - h), QPointF(x - 5 * side, y + h)]))
    if cell[p.P_LOCK]:
        g.setBrush(th.TEXT)
        g.drawEllipse(QPointF(r.right() - 4, r.top() + min(6.0, r.height() / 2)), 1.9, 1.9)


class Canvas(QWidget):
    """La base de tout ce qui se dessine à la main : le modèle, et jamais le clavier."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        model.reloaded.connect(self.update)

    def painter(self) -> QPainter:
        """De quoi dessiner ici, bords adoucis."""
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        return g


def entry(menu: QMenu, text: str, do: Callable[[], object], on: bool | None = None) -> QAction:
    """Ajoute un choix à un menu ; `on` dit s'il est coché."""
    a = menu.addAction(text, lambda: do())
    if on is not None:
        a.setCheckable(True)
        a.setChecked(on)
    return a


class Wheel(QTimer):
    """Un défilement, du premier cran au dernier : Cmd+Z l'annule d'un coup, quoi qu'en dise la souris."""

    def __init__(self, parent: QWidget | None) -> None:
        super().__init__(parent, singleShot=True, interval=250)

    def begins(self) -> bool:
        """À appeler à chaque cran. Vrai pour le premier."""
        first = not self.isActive()
        self.start()
        return first


def draw_mute(g: QPainter, r: QRectF, muted: bool) -> None:
    """Dessine le voyant de coupure d'une piste."""
    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(th.ALERT if muted else th.WELL)
    g.drawRoundedRect(r, 3, 3)
    g.setPen(th.BG if muted else th.DIM)
    g.setFont(th.font(10, True))
    g.drawText(r, Qt.AlignmentFlag.AlignCenter, "M")
