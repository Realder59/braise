"""Le tableau des pistes lancées séparément : une rangée par piste, une colonne par motif du groupe affiché."""

from __future__ import annotations

from collections.abc import Collection
from typing import override

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import params as p
from .. import project
from ..words import tr
from . import theme as th
from .canvas import Canvas, row_color
from .launch import DRUMS
from .live_view import MUTES, SHORT
from .model import Model

# Une première rangée pour toute la batterie d'un coup, puis chaque piste dans l'ordre des coupures
ROWS: tuple[tuple[int, ...], ...] = (DRUMS, *((t,) for t in MUTES))
CELLS = len(ROWS) * p.N_GROUP


def rows_of(track: int) -> range:
    """Les rangées de motif que joue une piste."""
    return range(p.T_PADS, p.N_ROWS) if track == p.T_PADS else range(track, track + 1)


class LaunchBoard(Canvas):
    """Qui joue quoi. Un clic lance un motif sur une seule piste, un second la rend aux autres."""

    HEAD, TOP = 78, 20  # la place des noms de piste, et des numéros de motif

    changed = Signal()  # des pistes choisies, ou d'autres motifs
    chosen = Signal(int)  # un motif entier, lancé pour toutes celles qui suivent

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(self.HEAD + 16 * 26, 16 * 16)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Un motif par piste"))
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.state: tuple = ()
        self.at = -1
        model.group_changed.connect(self.update)
        model.steps_edited.connect(self.update)

    # --- géométrie ---
    def rect_of(self, k: int) -> QRectF:
        """La place de la case `k`, comptée rangée par rangée."""
        row, column = divmod(k, p.N_GROUP)
        w, h = (self.width() - self.HEAD) / p.N_GROUP, (self.height() - self.TOP) / len(ROWS)
        return QRectF(self.HEAD + column * w + 1.5, self.TOP + row * h + 1, w - 3, h - 2)

    def head_of(self, row: int) -> QRectF:
        """La place du nom d'une rangée."""
        r = self.rect_of(row * p.N_GROUP)
        return QRectF(1, r.top(), self.HEAD - 6, r.height())

    def _pattern(self, column: int) -> int:
        return self.model.group * p.N_GROUP + column

    def _hit(self, pos: QPointF) -> tuple[int, int] | None:
        """La rangée et la colonne sous la souris ; -1 pour les noms et pour les numéros."""
        row = int((pos.y() - self.TOP) // ((self.height() - self.TOP) / len(ROWS)))
        column = int((pos.x() - self.HEAD) // ((self.width() - self.HEAD) / p.N_GROUP))
        return (max(-1, row), max(-1, column)) if row < len(ROWS) and column < p.N_GROUP else None

    # --- jouer ---
    def press(self, k: int) -> None:
        """Lance le motif de cette case sur sa piste, ou rend la piste aux autres."""
        row, column = divmod(k, p.N_GROUP)
        self.model.launch.go(ROWS[row], self._pattern(column))
        self.changed.emit()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        hit = self._hit(e.position())
        if hit is None:
            return
        row, column = hit
        if row < 0:
            if column >= 0:
                self.chosen.emit(self._pattern(column))
        elif e.button() == Qt.MouseButton.RightButton:
            self.model.launch.gather(ROWS[row])
        elif column < 0:
            self.model.launch.arm(ROWS[row])
        else:
            self.press(row * p.N_GROUP + column)
        self.changed.emit()
        self.update()

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        row, column = self._hit(e.position()) or (-1, -1)
        name = self.name(row) if row >= 0 else ""
        if row >= 0 and column >= 0:
            text = tr(
                "{name} seule sur le motif {n}   (encore une fois, ou clic droit : elle suit de nouveau les autres)",
                name=name,
                n=self._pattern(column) + 1,
            )
        elif row >= 0:
            text = tr("{name} : la choisir, puis lancer un motif pour elle seule   (touches 1 à 8)", name=name)
        else:
            text = tr("Lancer un motif pour toutes les pistes qui suivent") if column >= 0 else ""
        self.model.hint.emit(text)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    # --- temps ---
    def tick(self) -> None:
        """À chaque tour de l'écran : redessine les cases qui jouent, et celles qui attendent la barre."""
        m, at = self.model, int(self.model.X[p.X_AT])
        waits = any(m.launch.waits(t) for t in range(p.N_TRACKS))
        state = (
            m.engine.playing,
            tuple(m.engine.plays(t)[0] for t in range(p.N_TRACKS)),
            tuple(m.of(t) for t in range(p.N_TRACKS)),
            tuple(m.launch.armed),
            tuple(m.P[p.MUTE0 : p.MUTE0 + p.N_TRACKS]),
            waits and int(m.X[p.X_STEP]) % 4 < 2,
        )
        if state != self.state:
            self.state = state
            self.update()
        elif at != self.at:
            for row, tracks in enumerate(ROWS):
                pattern = m.engine.plays(tracks[0])[0] - self._pattern(0)
                if 0 <= pattern < p.N_GROUP:
                    self.update(self.rect_of(row * p.N_GROUP + pattern).toAlignedRect())
        self.at = at

    # --- dessin ---
    @staticmethod
    def name(row: int) -> str:
        """Ce qui s'écrit devant une rangée."""
        if len(ROWS[row]) > 1:
            return tr("Batterie")
        return SHORT.get(ROWS[row][0], p.TRACK_LABELS[ROWS[row][0]])

    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, m, area = self.painter(), self.model, e.region()
        g.fillRect(self.rect(), th.PANEL)
        g.setFont(th.font(10, True))
        for column in range(p.N_GROUP):
            r = self.rect_of(column)
            g.setPen(th.EMBER if self._pattern(column) == m.pattern else th.DIM)
            g.drawText(
                QRectF(r.left(), 0, r.width(), self.TOP), Qt.AlignmentFlag.AlignCenter, str(self._pattern(column) + 1)
            )
        for row, tracks in enumerate(ROWS):
            if area.intersects(self.head_of(row).toAlignedRect()):
                self._draw_head(g, row, tracks)
            for column in range(p.N_GROUP):
                r = self.rect_of(row * p.N_GROUP + column)
                if area.intersects(r.toAlignedRect()):
                    self._draw_cell(g, r, tracks, self._pattern(column))

    def _draw_head(self, g: QPainter, row: int, tracks: Collection[int]) -> None:
        """Le nom d'une piste : plein quand elle est choisie, avec le numéro de son motif quand elle est à part."""
        r, m, color = self.head_of(row), self.model, row_color(ROWS[row][0])
        armed, own = m.launch.armed.issuperset(tracks), {m.engine.alone(t) for t in tracks}
        g.setPen(QPen(th.TEXT, 1.4) if armed else Qt.PenStyle.NoPen)
        g.setBrush(color if armed else th.mix(th.WELL, color, 0.12))
        g.drawRoundedRect(r.adjusted(0.7, 0.7, -0.7, -0.7), 4, 4)
        quiet = all(m.P[p.MUTE0 + t] for t in tracks)
        g.setPen(th.BG if armed else th.DIM if quiet else th.TEXT)
        inside, align = r.adjusted(7, 0, -5, 0), Qt.AlignmentFlag
        alone = len(own) == 1 and own != {None}
        room = int(inside.width()) - (13 if alone else 0)
        g.setFont(th.font(11, len(tracks) > 1))
        if g.fontMetrics().horizontalAdvance(self.name(row)) > room:
            g.setFont(th.font(9, len(tracks) > 1))
        text = g.fontMetrics().elidedText(self.name(row), Qt.TextElideMode.ElideRight, room)
        g.drawText(inside, align.AlignVCenter, text)
        if alone:
            g.setFont(th.font(10, True))
            g.setPen(th.BG if armed else color)
            g.drawText(inside, align.AlignVCenter | align.AlignRight, str((own.pop() or 0) + 1))

    def _draw_cell(self, g: QPainter, r: QRectF, tracks: tuple[int, ...], pattern: int) -> None:
        """Une piste dans un motif : ce qui y est écrit, et si c'est lui qu'elle joue. Pleine : elle est à part."""
        m, color = self.model, row_color(tracks[0])
        wanted = {m.of(t) for t in tracks} == {pattern}
        heard = {m.engine.plays(t)[0] for t in tracks} == {pattern}
        alone = wanted and all(m.engine.alone(t) is not None for t in tracks)
        waits = m.engine.playing and wanted and not heard
        blink = waits and int(m.X[p.X_STEP]) % 4 < 2
        rows = [r for t in tracks for r in rows_of(t)]
        some = bool(m.PAT[pattern, rows, :, p.P_VEL].any())
        base = th.mix(th.RAISED, color, 0.10) if some else th.WELL
        if heard or blink:
            base = th.mix(base, color, 0.85 if alone or (heard and not wanted) else 0.34)
        g.setPen(QPen(color, 1.6) if waits or (wanted and not alone) else Qt.PenStyle.NoPen)
        g.setBrush(base)
        g.drawRoundedRect(r.adjusted(0.8, 0.8, -0.8, -0.8), 4, 4)
        if some:
            strong = alone and (heard or blink)
            self._draw_notes(g, r.adjusted(5, 4, -5, -5), pattern, rows, th.BG if strong else color)
        if heard and m.engine.playing:
            self._draw_time(g, r, pattern, rows, tracks[0])

    def _draw_notes(self, g: QPainter, r: QRectF, pattern: int, rows: list[int], ink: QColor) -> None:
        """Un aperçu du motif : ses coups, ou ses notes du grave à l'aigu."""
        size = max(project.length(self.model.PAT[pattern, row]) for row in rows)
        w = r.width() / size
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(ink)
        if len(rows) == 1 and p.N_DRUMS <= rows[0] < p.T_PADS:
            cells = self.model.PAT[pattern, rows[0], :size]
            notes = [(int(s), n) for s in np.flatnonzero(cells[:, p.P_VEL]) for n in project.notes_of(cells[s])]
            low, high = min(n for _, n in notes), max(n for _, n in notes)
            tall = 2.0
            for s, n in notes:
                y = 0.5 if high == low else (high - n) / (high - low)
                g.drawRect(QRectF(r.left() + s * w, r.top() + y * (r.height() - tall), max(1.0, w * 0.85), tall))
            return
        tall = r.height() / len(rows)
        for k, row in enumerate(rows):
            for s in np.flatnonzero(self.model.PAT[pattern, row, :size, p.P_VEL]):
                top = r.top() + (k * tall if len(rows) > 1 else 0.2 * r.height())
                g.drawRect(
                    QRectF(
                        r.left() + float(s) * w,
                        top,
                        max(1.0, w * 0.6),
                        max(1.0, tall * 0.8) if len(rows) > 1 else 0.6 * r.height(),
                    )
                )

    def _draw_time(self, g: QPainter, r: QRectF, pattern: int, rows: list[int], track: int) -> None:
        """Où en est sa boucle : un trait au bas de la case."""
        size = max(project.length(self.model.PAT[pattern, row]) for row in rows)
        at = self.model.engine.at_in(track)
        if at >= 0:
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.TEXT)
            g.drawRect(QRectF(r.left() + 5, r.bottom() - 3, (r.width() - 10) * (at % size + 1) / size, 1.6))
