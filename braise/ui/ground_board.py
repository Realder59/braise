"""Les huit touches du sol, et les lignes qui le suivent."""

from __future__ import annotations

from collections.abc import Callable
from typing import override

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import params as p
from ..words import Words, tr
from . import keys
from . import theme as th
from .canvas import Canvas, row_color
from .ground import COUNT, LINES, LOWEST
from .model import Model

# Ce que devient la tonique, tenue au-dessus de chaque degré
ROLES = Words("la fondamentale", "la septième", "la sixte", "la quinte", "la quarte", "la tierce", "la neuvième")
FOLLOWERS = Words("Basse 1", "Basse 2", "Synthé 1", "Synthé 2")


class GroundBoard(Canvas):
    """Les huit sols du plus grave au plus aigu, puis les quatre lignes : lesquelles le suivent."""

    HEAD = 62  # la place du titre de la seconde rangée

    def __init__(
        self,
        model: Model,
        later: Callable[[], bool],
        lettered: Callable[[], bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.later = later
        self.lettered = lettered  # les touches du clavier jouent-elles le sol en ce moment ?
        self.setMinimumSize(COUNT * 40, 84)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Le sol"))
        self.state: tuple = ()

    def rect_of(self, k: int) -> QRectF:
        """La place du sol `k`, de 0 à 7 ; puis celle de chaque ligne, de 8 à 11."""
        low = 24.0
        if k < COUNT:
            w = self.width() / COUNT
            return QRectF(k * w + 2, 2, w - 4, self.height() - low - 6)
        w = (self.width() - self.HEAD) / len(LINES)
        return QRectF(self.HEAD + (k - COUNT) * w + 2, self.height() - low, w - 4, low - 2)

    def _at(self, pos: QPointF) -> int | None:
        return next((k for k in range(COUNT + len(LINES)) if self.rect_of(k).contains(pos)), None)

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si le sol a bougé."""
        m, q = self.model, self.model.ground
        waits = self._waits()
        state = (
            q.heard,
            q.held,
            waits and int(m.X[p.X_STEP]) % 4 < 2,
            m.key,
            tuple(q.follows(t) for t in LINES),
            tuple(sorted(set(q.path()))),
            self.lettered(),
        )
        if state != self.state:
            self.state = state
            self.update()

    def _waits(self) -> bool:
        """Le sol choisi attend-il la barre ?"""
        return self.model.engine.ground_waits

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        k, q = self._at(e.position()), self.model.ground
        if e.button() == Qt.MouseButton.RightButton:
            q.forget()
        elif k is not None and k < COUNT:
            q.go(LOWEST + k, self.later())
        elif k is not None:
            q.toggle(LINES[k - COUNT])
        self.update()

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        k, q = self._at(e.position()), self.model.ground
        if k is None:
            text = ""
        elif k >= COUNT:
            text = tr("{name} suit le sol, ou tient sa note   (clic : changer)", name=FOLLOWERS[k - COUNT])
        else:
            text = tr(
                "Sol sur {note}, {degree} : la tonique que tu tiens en devient {role}   (encore une fois : revenir ; "
                "clic droit : effacer la boucle)",
                note=q.name(LOWEST + k),
                degree=p.PARAMS[p.ST_GROUND].text(LOWEST + k),
                role=ROLES[(LOWEST + k) % 7],
            )
        self.model.hint.emit(text)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, q = self.painter(), self.model.ground
        heard, held, path = q.heard, q.held, set(q.path())
        for k in range(COUNT):
            self._pad(g, k, LOWEST + k == heard, LOWEST + k == held, LOWEST + k in path)
        g.setFont(th.font(10))
        g.setPen(th.DIM)
        first = self.rect_of(COUNT)
        th.write(
            g, QRectF(2, first.top(), self.HEAD - 6, first.height()), Qt.AlignmentFlag.AlignVCenter, tr("Le suivent")
        )
        for k, t in enumerate(LINES):
            r, on, color = self.rect_of(COUNT + k), q.follows(t), row_color(t)
            g.setPen(QPen(th.LINE, 1))
            g.setBrush(color if on else th.WELL)
            g.drawRoundedRect(r, 4, 4)
            g.setPen(th.BG if on else th.DIM)
            th.write(g, r, Qt.AlignmentFlag.AlignCenter, FOLLOWERS[k])

    def _pad(self, g: QPainter, k: int, heard: bool, held: bool, looped: bool) -> None:
        """Un sol : sa note, son degré, et ce qui l'éclaire."""
        r, by, align = self.rect_of(k), LOWEST + k, Qt.AlignmentFlag
        color = th.IRIS if by else th.SAND
        waits = held and not heard and self._waits()
        blink = waits and int(self.model.X[p.X_STEP]) % 4 < 2
        g.setPen(QPen(th.TEXT if held and not blink else th.LINE, 2 if held else 1))
        g.setBrush(color if heard else th.mix(th.RAISED, color, 0.3 if looped else 0.12))
        g.drawRoundedRect(r.adjusted(1, 1, -1, -1), 7, 7)
        g.setPen(th.BG if heard else th.TEXT)
        g.setFont(th.font(14, True))
        th.write(g, r.adjusted(2, 0, -2, -14), align.AlignCenter, self.model.ground.name(by))
        g.setFont(th.font(9))
        g.setPen(th.BG if heard else th.DIM)
        g.drawText(r.adjusted(0, 0, 0, -8), align.AlignHCenter | align.AlignBottom, p.PARAMS[p.ST_GROUND].text(by))
        if self.lettered():
            g.drawText(r.adjusted(0, 4, -5, 0), align.AlignRight | align.AlignTop, keys.letter(keys.SIXTEEN[k + 8]))
        if looped:  # la boucle passe par ici
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.BG if heard else th.ALERT)
            g.drawEllipse(QPointF(r.left() + 9, r.top() + 9), 2.2, 2.2)
