"""Les boutons de l'interface : lecture, motifs, onglets, étiquettes, coupures."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import override

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QHideEvent, QMouseEvent, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .. import params as p
from .. import project
from ..crests import OUT
from ..params import MUTE0, X_LOAD
from ..words import tr
from . import theme as th
from . import trackpad
from .canvas import Canvas, draw_mute
from .knobs import Knob, crest_text, crested, draw_level
from .model import Model


class TrackMute(Canvas):
    """Le bouton qui coupe une piste."""

    def __init__(self, model: Model, track: int, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        model.reloaded.connect(self.update)
        self.index = MUTE0 + track
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Couper {name}", name=p.TRACK_LABELS[track]))

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.RightButton:
            self.model.solo(self.index - MUTE0, False)
        else:
            self.model.toggle_mute(self.index - MUTE0)

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(
            tr(
                "{name} : clic pour couper ou rétablir, clic droit pour l'entendre seule",
                name=p.TRACK_LABELS[self.index - MUTE0],
            )
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        draw_mute(self.painter(), QRectF(self.rect()), bool(self.model.P[self.index]))


class PlayButton(Canvas):
    """Le bouton lecture."""

    clicked = Signal()

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedSize(58, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Lecture ou arrêt"))

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.clicked.emit()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(tr("Lecture ou arrêt   (barre d'espace)"))

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        on = self.model.engine.playing
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.EMBER if on else th.RAISED2)
        g.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 7, 7)
        g.setBrush(th.BG if on else th.EMBER)
        c = QPointF(self.width() / 2, self.height() / 2)
        if on:
            g.drawRoundedRect(QRectF(c.x() - 7, c.y() - 7, 14, 14), 2, 2)
        else:
            g.drawPolygon(QPolygonF([c + QPointF(-6, -9), c + QPointF(10, 0), c + QPointF(-6, 9)]))


class RoundButton(Canvas):
    """Enregistrer (un rond rouge), le métronome ou les appareils MIDI."""

    clicked = Signal()

    def __init__(
        self, model: Model, icon: str, name: str, hint: str, lit: Callable[[], bool], parent: QWidget | None = None
    ) -> None:
        super().__init__(model, parent)
        self.icon, self.hint_text, self.lit = icon, hint, lit
        self.setFixedSize(40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.clicked.emit()
        self.update()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(self.hint_text)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, on = self.painter(), self.lit()
        color = th.ALERT if self.icon == "rec" else th.SAND
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(color if on else th.RAISED2)
        g.drawRoundedRect(QRectF(self.rect()), 7, 7)
        ink = th.BG if on else color
        if self.icon == "rec":
            g.setBrush(ink)
            g.drawEllipse(QPointF(20, 20), 7.5, 7.5)
            return
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.setPen(QPen(ink, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        if self.icon == "midi":  # une prise MIDI, vue de face
            g.drawEllipse(QPointF(20, 20), 11, 11)
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(ink)
            for k in range(5):
                a = math.radians(180 + 45 * k)
                g.drawEllipse(QPointF(20 + 6.6 * math.cos(a), 20 - 6.6 * math.sin(a)), 1.5, 1.5)
            return
        g.drawPolygon(QPolygonF([QPointF(16.5, 10), QPointF(23.5, 10), QPointF(28, 30), QPointF(12, 30)]))
        g.drawLine(QPointF(20, 26), QPointF(27.5, 12.5))


class GroupPad(Canvas):
    """Quels huit motifs montrer. Un point : ces motifs jouent quelque chose. Quatre groupes à la fois ; un projet qui en
    a huit montre au bord de quoi passer aux quatre autres."""

    SHOWN, TURN = 4, 11  # groupes à la fois, largeur du bord

    def __init__(self, model: Model, size: tuple[int, int] = (68, 40), parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedSize(*size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self.setAccessibleName(tr("Groupes de huit motifs"))
        self.state: tuple[int, int, bool] | None = None
        for signal in (model.group_changed, model.steps_edited, model.reloaded):
            signal.connect(self.update)

    def rect_of(self, i: int) -> QRectF:
        """La place du groupe `i`."""
        i, w, h = i % self.SHOWN, (self.width() - (self.TURN if self._more() else 0)) / 2, self.height() / 2
        return QRectF(i % 2 * w + 1, i // 2 * h + 1, w - 2, h - 2)

    def shown(self) -> range:
        """Les groupes à l'écran."""
        first = self.model.group // self.SHOWN * self.SHOWN
        return range(first, first + self.SHOWN)

    def _more(self) -> bool:
        return self.model.groups() > self.SHOWN

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si un autre groupe joue ou attend."""
        m = self.model
        playing = int(m.X[p.X_PATTERN]) // p.N_GROUP if m.engine.playing else -1
        waits = m.engine.playing and m.pattern != int(m.X[p.X_PATTERN]) and int(m.X[p.X_STEP]) % 4 < 2
        state = (playing, m.pattern // p.N_GROUP, waits)
        if state != self.state:
            self.state = state
            self.update()

    def _at(self, e: QMouseEvent) -> int | None:
        return next((i for i in self.shown() if self.rect_of(i).contains(e.position())), None)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if (i := self._at(e)) is not None:
            self.model.show_group(i)
        elif self._more() and e.position().x() > self.width() - self.TURN:
            self.model.show_group(self.model.group + self.SHOWN)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        i = self._at(e)
        self.model.hint.emit(
            ""
            if i is None
            else tr(
                "Motifs {first} à {last}   (touches 9 et 0 : les huit d'avant, les huit d'après)",
                first=i * p.N_GROUP + 1,
                last=(i + 1) * p.N_GROUP,
            )
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, m = self.painter(), self.model
        used = project.used(m.PAT).any(axis=1)
        playing, chosen, waits = self.state or (-1, m.pattern // p.N_GROUP, False)
        if self._more():
            there = playing >= 0 and playing not in self.shown()  # ce qui joue est de l'autre côté
            g.setPen(th.EMBER if there else th.DIM)
            g.setFont(th.font(11, True))
            edge = QRectF(self.width() - self.TURN, 0, self.TURN, self.height())
            g.drawText(edge, Qt.AlignmentFlag.AlignCenter, "‹" if self.shown().start else "›")
        for i in self.shown():
            r, on = self.rect_of(i), i == m.group
            g.setPen(QPen(th.EMBER, 1.4) if i == playing or (i == chosen and waits) else Qt.PenStyle.NoPen)
            g.setBrush(th.mix(th.RAISED2, th.TEXT, 0.35) if on else th.WELL)
            g.drawRoundedRect(r, 4, 4)
            some = used[i * p.N_GROUP : (i + 1) * p.N_GROUP].any()
            g.setPen(th.TEXT if on or some else th.DIM)
            g.setFont(th.font(8 if self._more() else 9, on))
            g.drawText(r, Qt.AlignmentFlag.AlignCenter, f"{i * p.N_GROUP + 1}-{(i + 1) * p.N_GROUP}")
            if some:
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(th.EMBER)
                g.drawEllipse(QPointF(r.right() - 3, r.top() + 3), 1.5, 1.5)


class PatternBar(Canvas):
    """Huit motifs, ceux du groupe affiché. Pendant la lecture, le motif choisi attend la barre suivante."""

    chosen = Signal(int)

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedSize(8 * 40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Motifs"))
        self.playing = 0
        self.blink = 0
        model.group_changed.connect(self.update)

    def tick(self) -> None:
        """À chaque tour de l'écran : suit le motif qui joue, fait clignoter celui qui attend."""
        now = int(self.model.X[p.X_PATTERN])
        waiting = self.model.engine.playing and now != self.model.pattern
        self.blink = (self.blink + 1) % 16 if waiting else 0
        if now != self.playing or waiting:
            self.playing = now
            self.update()

    def rect_of(self, k: int) -> QRectF:
        """La place du motif `k`."""
        return QRectF(k * 40 + 2, 2, 36, 36)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        i = int(e.position().x() // 40)
        if 0 <= i < p.N_GROUP:
            self.chosen.emit(self.model.group * p.N_GROUP + i)

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(tr("Motifs   (touches 1 à 8 ; en lecture, le changement se fait sur la barre)"))

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        for k in range(p.N_GROUP):
            i, r = self.model.group * p.N_GROUP + k, self.rect_of(k)
            chosen = i == self.model.pattern
            used = bool(project.used(self.model.PAT[i]).any())
            g.setPen(Qt.PenStyle.NoPen)
            fill = th.EMBER if chosen and (self.blink < 8) else (th.RAISED2 if used else th.RAISED)
            g.setBrush(fill)
            g.drawRoundedRect(r, 6, 6)
            if self.model.engine.playing and i == self.playing and not chosen:
                g.setPen(QPen(th.EMBER, 2))
                g.setBrush(Qt.BrushStyle.NoBrush)
                g.drawRoundedRect(r.adjusted(1, 1, -1, -1), 5, 5)
            g.setPen(th.BG if fill == th.EMBER else (th.TEXT if used else th.DIM))
            g.setFont(th.font(14, True))
            g.drawText(r.adjusted(0, -3, 0, -3), Qt.AlignmentFlag.AlignCenter, str(i + 1))
            if used:
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(th.BG if fill == th.EMBER else th.EMBER)
                g.drawEllipse(QPointF(r.center().x(), r.bottom() - 6), 1.8, 1.8)


class Meter(Canvas):
    """Le niveau de sortie, et la part de processeur que prend le son."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedSize(150, 40)
        self.level = [(0.0, 0.0), (0.0, 0.0)]
        self.said: float | None = None  # la plus forte crête depuis le départ
        self.load = -1  # la part de processeur
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def tick(self) -> None:
        """À chaque tour de l'écran : relit le niveau, la crête et la charge du processeur."""
        self.level = [crested(self, (i,), old) for i, old in zip(OUT, self.level, strict=True)]
        new = self.model.crests.highest(OUT), round(100 * float(self.model.X[X_LOAD]))
        if new != (self.said, self.load):
            self.said, self.load = new
            self.update()

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.model.crests.clear()
        self.tick()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        n = int(self.model.X[p.X_XRUNS] + self.model.X[p.X_FAULTS])
        self.model.hint.emit(
            tr(
                "Niveau de sortie. Au-dessus de 0 dB, les crêtes sont arrondies   (clic : remettre la crête à zéro). "
                "Le son occupe {load} % d'un cœur ; coupures : {n}",
                load=self.load,
                n=n,
            )
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.setPen(Qt.PenStyle.NoPen)
        for i, (now, mark) in enumerate(self.level):
            draw_level(g, QRectF(0, 6 + i * 9, self.width(), 6), now, mark, th.EMBER)
        over = self.said is not None and self.said > 0
        g.setPen(th.ALERT if over else th.DIM)
        g.setFont(th.font(10, over))
        g.drawText(
            QRectF(0, 25, self.width(), 14),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            tr("Sortie") if self.said is None else f"{crest_text(self.said)} dB",
        )
        g.setPen(th.DIM)
        g.setFont(th.font(10))
        g.drawText(
            QRectF(0, 25, self.width(), 14),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            tr("Processeur {load} %", load=max(0, self.load)),
        )


class Switch(Canvas):
    """Un choix exclusif entre quelques vues."""

    chosen = Signal(int)

    def __init__(
        self,
        model: Model,
        names: Sequence[str],
        hint: str,
        current: Callable[[], int | None],
        size: tuple[int, int] = (68, 40),
        color: QColor = th.SAND,
        marked: Callable[[int], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.marked = marked  # marked(i) : un point signale que la vue i contient quelque chose
        if marked:
            model.steps_edited.connect(self.update)
        self.names, self.hint_text, self.current, self.color = names, hint, current, color
        self.cell = size[0]
        self.setFixedSize(size[0] * len(names), size[1])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr(" ou ").join(names))

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.chosen.emit(min(len(self.names) - 1, max(0, int(e.position().x() // self.cell))))
        self.update()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(self.hint_text)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.WELL)
        radius = 7 if self.height() > 30 else 4
        g.drawRoundedRect(QRectF(self.rect()), radius, radius)
        g.setFont(th.font(13 if self.height() > 30 else 11, self.height() > 30))
        for i, name in enumerate(self.names):
            r = QRectF(i * self.cell + 2, 2, self.cell - 4, self.height() - 4)
            on = i == self.current()
            if on:
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(self.color)
                g.drawRoundedRect(r, radius - 2, radius - 2)
            g.setPen(th.BG if on else th.DIM)
            th.write(g, r, Qt.AlignmentFlag.AlignCenter, name)
            if self.marked and not on and self.marked(i):
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(self.color)
                g.drawEllipse(QPointF(r.right() - 4, r.top() + 4), 1.8, 1.8)


class Tag(Canvas):
    """Un petit bouton de texte."""

    clicked = Signal()

    def __init__(
        self,
        model: Model,
        text: str,
        hint: str,
        color: QColor = th.DIM,
        lit: Callable[[], bool] = lambda: False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.text, self.hint_text, self.color, self.lit = text, hint, color, lit
        self.setFixedSize(16 + 6 * len(text), 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self.hover = False

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.clicked.emit()
        self.update()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.hover = True
        self.model.hint.emit(self.hint_text)
        self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.hover = False
        self.model.hint.emit("")
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        lit = self.lit()
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(self.color if lit else (th.RAISED2 if self.hover else th.RAISED))
        g.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 4, 4)
        g.setPen(th.BG if lit else th.TEXT)
        g.setFont(th.font(11))
        th.write(g, QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, self.text)


class Skip(Canvas):
    """Avance ou retour rapide dans le morceau : un clic saute, tenir le bouton fait défiler."""

    pressed, released = Signal(), Signal()

    def __init__(self, model: Model, way: int, name: str, hint: str, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.way, self.hint_text, self.down, self.hover = way, hint, False, False
        self.setFixedSize(34, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)

    def _press(self, down: bool) -> None:
        if down != self.down:
            self.down = down
            (self.pressed if down else self.released).emit()
            self.update()

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self._press(True)

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._press(False)

    @override
    def hideEvent(self, _e: QHideEvent) -> None:
        self._press(False)

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.hover = True
        self.model.hint.emit(self.hint_text)
        self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.hover = False
        self.model.hint.emit("")
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.SAND if self.down else (th.RAISED2 if self.hover else th.RAISED))
        g.drawRoundedRect(QRectF(self.rect()), 4, 4)
        g.setBrush(th.BG if self.down else th.TEXT)
        for k in (-1, 1):  # deux triangles côte à côte
            x = 17 + 4.5 * k
            g.drawPolygon(
                QPolygonF(
                    [QPointF(x - 4 * self.way, 5.5), QPointF(x + 4 * self.way, 10), QPointF(x - 4 * self.way, 14.5)]
                )
            )


class PressTag(Tag):
    """La pression du trackpad : un clic la coupe ou la remet, glisser dessus règle jusqu'où elle pousse."""

    changed = Signal()
    on: bool
    reach: float

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(
            model,
            self._says(1.0),
            tr(
                "Trackpad : appuyer plus fort, jusqu'au deuxième clic, pousse le bouton tenu   "
                "(clic : couper ou remettre ; glisser vers le haut ou le bas : régler sa force)"
            ),
            th.EMBER,
            lit=lambda: self.on,
            parent=parent,
        )
        self.on, self.reach = trackpad.settings()
        self.text = self._says(self.reach)
        self.start: tuple[float, float] | None = None  # où la main s'est posée, et la force d'alors
        self.slid = False  # a-t-elle glissé ?
        self.setAccessibleName(tr("Pression"))
        self.setCursor(Qt.CursorShape.SizeVerCursor)

    @staticmethod
    def _says(reach: float) -> str:
        return tr("Pression {n} %", n=round(100 * reach))

    def _tell(self) -> None:
        self.text = self._says(self.reach)
        self.model.hint.emit(
            tr(
                "Pression : en appuyant à fond, ton doigt pousse le bouton de {n} % de sa course",
                n=round(100 * self.reach),
            )
            if self.on
            else tr("Pression coupée : appuyer fort ne change plus rien")
        )
        self.changed.emit()
        self.update()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.start, self.slid = (e.globalPosition().y(), self.reach), False

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.start:
            way = self.start[0] - e.globalPosition().y()
            if self.slid or abs(way) > 3:
                self.slid = self.on = True  # la régler, c'est la vouloir
                self.reach = min(1.0, max(trackpad.LEAST, round(self.start[1] + way / Knob.TRAVEL, 2)))
                self._tell()

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self.start:
            self.start = None
            if not self.slid:
                self.on = not self.on
            trackpad.remember(self.on, self.reach)
            self._tell()
