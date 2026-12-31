"""Ce qui règle une valeur : boutons rotatifs, curseurs, choix, nombres, et les crêtes qui les accompagnent."""

from __future__ import annotations

import math
from typing import override

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import params as p
from ..crests import OUT, height
from ..params import PARAMS, can_link
from ..places import CMD
from ..song import can_move
from ..words import comma, tr
from . import theme as th
from . import trackpad
from .canvas import Canvas, Wheel
from .model import Model

_LEVELS = {
    p.F_MASTER,
    *(p.level_of(t) for t in range(p.N_TRACKS)),
    *(p.PAD0 + k * p.PAD_STRIDE + p.A_LEVEL for k in range(p.N_PADS)),
}


def can_push(index: int) -> bool:
    """Ce que la pression du doigt fait monter : ce qui se tourne, sauf les niveaux, pour ne pas surprendre les
    oreilles."""
    return can_move(index) and PARAMS[index].curve != "int" and index not in _LEVELS


class Knob(Canvas):
    """Un réglage. Glisser vers le haut l'augmente ; Maj affine ; appuyer fort le pousse ; double-clic revient au
    départ."""

    TRAVEL = 150.0  # les points à parcourir pour aller d'un bout à l'autre

    def __init__(
        self, model: Model, index: int, color: QColor, label: bool = True, name: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(model, parent)
        self.q = PARAMS[index]
        self.name = name  # à la place du nom du réglage, quand plusieurs se ressemblent
        self.after = index
        self.color = color
        self.label = label
        self.hover = False
        self.drag: tuple[float, float] | None = None  # où était la main, et le réglage
        self.force = 0.0  # celle du doigt, au-delà du second cran du trackpad
        self.painted = -1.0
        # à la molette, la main « lâche » le bouton quand le défilement s'arrête
        self.wheel_end = Wheel(self)
        self.wheel_end.timeout.connect(self._wheel_over)
        self.setFixedSize(QSize(46, 56) if label else QSize(38, 31))
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setAccessibleName(f"{self.q.key} {self.q.label}")

    @property
    def travel(self) -> float:
        """La course de la main, en points."""
        return self.TRAVEL

    def bind(self, index: int) -> None:
        """Règle autre chose désormais. Un bouton tenu attend d'être lâché pour changer."""
        self.after = index
        if self.drag:
            return
        if self.wheel_end.isActive():
            self.wheel_end.stop()
            self.model.let_go(self.q.index)
        if index != self.q.index:
            self.q = PARAMS[index]
            self.setAccessibleName(f"{self.q.key} {self.q.label}")
            self.update()

    @property
    def value(self) -> float:
        """La valeur à montrer : celle du pas choisi, sinon celle du réglage."""
        return self.model.shown(self.q.index)

    def tick(self) -> None:
        """Suit le mouvement du morceau, ou d'un geste bouclé."""
        if abs(self.q.to_norm(self.model.sounding(self.q.index)) - self.painted) > 0.004:
            self.update()

    def describe(self) -> str:
        """La ligne d'aide : le nom, la valeur, et ce qui le pousse."""
        name = f"{self.name}, {self.q.label}" if self.name else self.q.label
        text = tr("{name} : {value}", name=name, value=self.q.text(self.value))
        if self.force:
            return text + tr("   (ton doigt le pousse ; relâche et il revient)")
        if self.model.aims(self.q.index):
            return text + (
                tr("   (pour ce pas seulement ; double-clic : comme l'instrument)")
                if self.model.locked(self.q.index) is not None
                else tr("   (tourne-le : il ne vaudra que pour ce pas)")
            )
        if self.model.linking is not None and can_link(self.q.index):
            own = self.model.linking in self.model.pushed_by(self.q.index)
            return text + (
                tr("   (là où la macro le mènera ; double-clic : le délier)")
                if own
                else tr("   (tourne-le jusqu'où la macro doit le mener)")
            )
        if self.q.index in self.model.gestures():
            text += tr("   (son geste tourne autour du trait blanc ; clic droit : l'effacer)")
        elif by := self.model.pushed_by(self.q.index):
            text += tr("   (poussé par la macro {names})", names=tr(" et ").join(self.model.macro_name(k) for k in by))
        elif self.q.index in self.model.song.lanes:
            text += tr("   (bouge pendant le morceau)")
        return f"{text}   ({self.q.help})" if self.q.help else text

    def _draw_link(self, g: QPainter, c: QPointF, r: float) -> None:
        """Le chemin que les macros lui feront faire : un trait fin autour, de sa position à celle où elles le mènent."""
        way = self.model.reach(self.q.index)
        if way is None:
            return
        at = self.model.rest(self.q.index)
        to = min(1.0, max(0.0, at + way))
        mine = self.model.linking is not None and self.model.linking in self.model.pushed_by(self.q.index)
        g.setPen(QPen(th.ALERT if mine else th.EMBER, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawArc(
            QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), round((225 - 270 * at) * 16), round(-270 * (to - at) * 16)
        )

    def _set(self, norm: float) -> None:
        self.model.set_param(self.q.index, self.q.from_norm(norm))
        self.model.hint.emit(self.describe())
        self.update()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.model.touch(self.q.index)
            self.drag = (self._along(e), self.q.to_norm(self.value))
            trackpad.held = self
            self.update()
        elif e.button() == Qt.MouseButton.RightButton and self.q.index in self.model.gestures():
            self.model.checkpoint()
            self.model.drop_gestures([self.q.index])
            self.model.hint.emit(tr("{name} : geste effacé   ({cmd}+Z pour revenir)", name=self.q.label, cmd=CMD))

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.drag:
            at, norm = self.drag
            span = self.travel * (4.7 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0)
            norm = min(1.0, max(0.0, norm + (self._along(e) - at) / span))
            self.drag = (self._along(e), norm)
            self._set(min(1.0, norm + self.model.pressing * self.force))

    def push(self, force: float) -> None:
        """Le doigt appuie plus ou moins fort, de 0 à 1 : le bouton monte et redescend avec lui, à partir de là où la
        main l'a mené."""
        m = self.model
        may = m.pressing > 0 and can_push(self.q.index) and not m.aims(self.q.index) and m.linking is None
        # ce qui est monté doit toujours pouvoir redescendre
        if self.drag and force != self.force and (may or not force):
            self.force = force
            self._set(min(1.0, self.drag[1] + m.pressing * force))

    def _wheel_over(self) -> None:
        if not self.drag:
            self.model.let_go(self.q.index)

    def _along(self, e: QMouseEvent) -> float:
        """Où en est la main le long de la course."""
        return -e.globalPosition().y()

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self.force:
            self.push(0.0)
        self.drag = trackpad.held = None
        self.model.let_go(self.q.index)
        self.bind(self.after)
        self.update()

    @override
    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            self.mousePressEvent(e)
            return
        self.model.touch(self.q.index)
        self.model.reset_param(self.q.index)
        self.model.hint.emit(self.describe())
        self.update()
        self.model.let_go(self.q.index)

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        d = e.angleDelta().y() or e.pixelDelta().y()
        if not d:
            return
        self.model.touch(self.q.index, undo=self.wheel_end.begins())
        norm = self.q.to_norm(self.value)
        if self.q.curve == "int":
            self._set(norm + math.copysign(1.0 / (self.q.hi - self.q.lo), d))
        else:
            self._set(norm + d / 2400.0)
        e.accept()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.hover = True
        self.model.hint.emit(self.describe())
        self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.hover = False
        self.model.hint.emit("")
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        if not self.isEnabled():
            g.setOpacity(0.35)
        r = 13.5 if self.label else 11.5
        c = QPointF(self.width() / 2, 17.5 if self.label else self.height() / 2)
        norm, heard = self.q.to_norm(self.value), self.q.to_norm(self.model.sounding(self.q.index))
        self.painted = heard
        ring = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        g.setPen(QPen(th.LINE, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        g.drawArc(ring, 225 * 16, -270 * 16)
        zero = self.q.to_norm(0.0) if self.q.lo < 0 < self.q.hi else 0.0
        a0, a1 = 225 - 270 * zero, 225 - 270 * heard  # l'arc suit ce qu'on entend, le trait reste à la main
        own = self.model.locked(self.q.index) is not None  # réglé pour le pas choisi seulement
        if own:
            g.setPen(QPen(th.TEXT, 1.4))
            g.drawEllipse(c, r + 2.6, r + 2.6)
        if abs(a1 - a0) > 0.5:
            g.setPen(QPen(self.color, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            g.drawArc(ring, round(a0 * 16), round((a1 - a0) * 16))
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.mix(th.RAISED, th.TEXT, 0.14 if self.hover or self.drag else 0.04))
        g.drawEllipse(c, r - 4.2, r - 4.2)
        a = math.radians(225 - 270 * norm)
        g.setPen(QPen(th.TEXT, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        g.drawLine(
            QPointF(c.x() + 3 * math.cos(a), c.y() - 3 * math.sin(a)),
            QPointF(c.x() + (r - 5.6) * math.cos(a), c.y() - (r - 5.6) * math.sin(a)),
        )
        if self.q.index in self.model.song.lanes or self.model.take(self.q.index):
            # le morceau fait bouger ce bouton ; rouge pendant l'enregistrement, blanc tenu à la main
            held = bool(self.model.engine.HOLD[self.q.index])
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.ALERT if self.model.take(self.q.index) else th.TEXT if held else self.color)
            g.drawEllipse(QPointF(c.x(), c.y() + r - 0.5), 2.2, 2.2)
        self._draw_link(g, c, r + 2.8)
        if self.label:
            active = self.hover or self.drag
            text = self.q.text(self.value, "") if active else self.name or self.q.label
            g.setPen(th.TEXT if active else th.DIM)
            g.setFont(th.font(10))
            th.write(g, QRectF(-4, 36, self.width() + 8, 16), Qt.AlignmentFlag.AlignCenter, text, self.width())


def crested(w: Canvas, which: tuple, old: tuple) -> tuple:
    """La crête du moment et son trait, pour ce vu-mètre ; le redessine s'ils ont bougé."""
    c = w.model.crests
    new = tuple(v if (v := max(float(x[i]) for i in which)) > 0.002 else 0.0 for x in (c.now, c.mark))
    if all(abs(a - b) <= 0.002 for a, b in zip(new, old, strict=True)):
        return old
    w.update()
    return new


def draw_level(g: QPainter, r: QRectF, now: float, mark: float, color: QColor) -> None:
    """Un vu-mètre, debout ou couché : la crête du moment, le trait de la plus récente, et un repère à 0 dB."""
    upright = r.height() > r.width()

    def part(a: float, b: float) -> QRectF:
        return (
            QRectF(r.left(), r.bottom() - r.height() * b, r.width(), r.height() * (b - a))
            if upright
            else QRectF(r.left() + r.width() * a, r.top(), r.width() * (b - a), r.height())
        )

    g.setPen(Qt.PenStyle.NoPen)
    g.setBrush(th.WELL)
    g.drawRoundedRect(r, 2.5, 2.5)
    if t := height(now):
        g.setBrush(th.ALERT if now > 1.0 else color)
        g.drawRoundedRect(part(0, t), 2.5, 2.5)
    thin, zero = 1 / max(r.width(), r.height()), height(1.0)
    g.fillRect(part(zero, zero + thin), th.mix(th.WELL, th.DIM, 0.7))
    if t := height(mark):
        g.fillRect(part(max(0.0, t - 2 * thin), t), th.ALERT if mark > 1.0 else th.TEXT)


def crest_text(top: float | None) -> str:
    """Une crête en dB, avec son signe."""
    return "" if top is None else comma(f"{top:+.1f}" if top else "0.0").replace("-", "−")


class Crest(Canvas):
    """La plus forte crête depuis le départ, en chiffres : elle vire au rouge au-dessus de 0 dB, et un clic l'efface."""

    def __init__(self, model: Model, which: tuple, name: str, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.which, self.name = which, name
        self.said: float | None = None  # la crête affichée ; None : rien n'a encore sonné
        self.setFixedSize(40, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si le maximum a changé."""
        top = self.model.crests.highest(self.which)
        if top != self.said:
            self.said = top
            self.update()

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.model.crests.clear()
        self.tick()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        peak = crest_text(self.said)
        if self.said is None:
            said = tr("{name} : sa plus forte crête s'affichera ici pendant la lecture", name=self.name)
        elif self.which == OUT:
            said = tr(
                "{name} : {peak} dB au plus fort depuis le départ. Au-dessus de 0, Braise arrondit les crêtes   (clic : remettre à zéro)",
                name=self.name,
                peak=peak,
            )
        else:
            said = tr(
                "{name} : {peak} dB au plus fort depuis le départ   (clic : remettre à zéro)", name=self.name, peak=peak
            )
        self.model.hint.emit(said)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, over, r = self.painter(), self.said is not None and self.said > 0, QRectF(self.rect()).adjusted(0, 1, 0, -1)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.ALERT if over else th.WELL)
        g.drawRoundedRect(r, 3, 3)
        g.setPen(th.BG if over else th.DIM)
        g.setFont(th.font(10, over))
        th.write(g, r, Qt.AlignmentFlag.AlignCenter, crest_text(self.said) or "dB")


class Fader(Knob):
    """Un réglage en longueur : le fondu d'un son à l'autre, ou le niveau d'une piste avec sa crête à côté."""

    def __init__(
        self,
        model: Model,
        index: int,
        color: QColor,
        upright: bool = False,
        crests: tuple = (),
        name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, index, color, name=name, parent=parent)
        self.upright, self.crests = upright, crests  # crests : les crêtes à montrer, voir crests.py
        self.peak = (0.0, 0.0)  # celle du moment, et le trait qui reste en haut
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        if upright:
            self.setMinimumSize(40, 96)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setMinimumWidth(120)
            self.setFixedHeight(24)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.setCursor(Qt.CursorShape.SizeHorCursor)

    @property
    def travel(self) -> float:
        """La longueur de sa course, en points."""
        return max(60.0, (self.height() if self.upright else self.width()) - 24.0)

    def _wheel_over(self) -> None:
        if not self.drag:
            self.model.let_go(self.q.index)

    def _along(self, e: QMouseEvent) -> float:
        return -e.globalPosition().y() if self.upright else e.globalPosition().x()

    @override
    def tick(self) -> None:
        super().tick()
        if self.crests:
            self.peak = crested(self, self.crests, self.peak)

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        self._draw(self.painter())

    def _draw(self, g: QPainter) -> None:
        norm, heard = self.q.to_norm(self.value), self.q.to_norm(self.model.sounding(self.q.index))
        self.painted = heard
        making = self.model.is_making(self.q.index)
        w, h, none = self.width(), self.height(), Qt.PenStyle.NoPen
        grip = th.ALERT if making else th.mix(self.color, th.TEXT, 0.75 if self.hover or self.drag else 0.45)
        g.setPen(none)
        if self.upright:
            x, top, run = w / 2 - (7 if self.crests else 0), 10.0, h - 38.0

            def height(v: float) -> float:
                return top + run * (1 - v)

            g.setBrush(th.WELL)
            g.drawRoundedRect(QRectF(x - 3, top, 6, run), 3, 3)
            g.setBrush(self.color)
            g.drawRoundedRect(QRectF(x - 3, height(heard), 6, top + run - height(heard)), 3, 3)
            g.setPen(QPen(th.LINE, 1))
            for v in (0.0, 0.25, 0.5, 0.75, 1.0):
                g.drawLine(QPointF(x - 13, height(v)), QPointF(x - 7, height(v)))
            g.setPen(QPen(th.BG, 1))
            g.setBrush(grip)
            g.drawRoundedRect(QRectF(x - 11, height(norm) - 6, 22, 12), 3, 3)
            g.drawLine(QPointF(x - 8, height(norm)), QPointF(x + 8, height(norm)))
            if self.crests:
                draw_level(g, QRectF(x + 17, top, 5, run), *self.peak, th.mix(self.color, th.TEXT, 0.2))
            active = self.hover or self.drag
            g.setPen(th.TEXT if active else th.DIM)
            g.setFont(th.font(10))
            th.write(
                g,
                QRectF(-4, h - 18, w + 8, 16),
                Qt.AlignmentFlag.AlignCenter,
                self.q.text(self.value) if active else self.name or self.q.label,
                w,
            )
            return
        y, left, run = h / 2, 11.0, w - 22.0

        def at(v: float) -> float:
            return left + run * v

        g.setBrush(th.WELL)
        g.drawRoundedRect(QRectF(left - 5, y - 4, run + 10, 8), 4, 4)
        if heard > 0.002:
            g.setBrush(self.color)
            g.drawRoundedRect(QRectF(left - 5, y - 4, run * heard + 5, 8), 4, 4)
        g.setPen(QPen(th.BG, 1))
        trace = self.model.trace(self.q.index)
        if trace is not None and not making:  # d'où à où va le geste
            g.setPen(QPen(th.mix(self.color, th.TEXT, 0.45), 1.6))
            g.drawLine(QPointF(at(float(trace.min())), h - 2), QPointF(at(float(trace.max())), h - 2))
            g.setPen(QPen(th.BG, 1))
        g.setBrush(grip)
        g.drawRoundedRect(QRectF(at(norm) - 8, 2, 16, h - 5), 4, 4)
        g.drawLine(QPointF(at(norm), 6), QPointF(at(norm), h - 7))


class Fade(Fader):
    """Le fondu d'une ligne vers son second son."""

    def __init__(self, model: Model, track: int, color: QColor, parent: QWidget | None = None) -> None:
        super().__init__(model, p.morph_of(track), color, parent=parent)
        self.track = track
        model.reloaded.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self.setCursor(
            Qt.CursorShape.SizeHorCursor if self.track in self.model.song.goals else Qt.CursorShape.ArrowCursor
        )
        self.update()

    @override
    def describe(self) -> str:
        if self.track not in self.model.song.goals:
            return tr(
                "Fondu : choisis d'abord un second son, à droite. Il fait glisser tous les boutons à la fois, d'un son à l'autre"
            )
        return super().describe()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        if self.track not in self.model.song.goals:
            g.setOpacity(0.35)
        self._draw(g)


class Choice(Canvas):
    """Un choix entre quelques valeurs, empilées."""

    def __init__(
        self,
        model: Model,
        index: int,
        color: QColor,
        title: str = "",
        width: int = 62,
        short: tuple[str, ...] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.q = PARAMS[index]
        self.color = color
        self.title = title
        self.names = tuple(short or self.q.choices)
        self.painted = -1
        self.setFixedSize(width, 56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{self.q.key} {self.q.label}")

    def bind(self, index: int) -> None:
        """Règle autre chose désormais, avec les mêmes choix."""
        self.q = PARAMS[index]
        self.setAccessibleName(f"{self.q.key} {self.q.label}")
        self.update()

    def _cells(self) -> list[QRectF]:
        n = len(self.names)
        cols = 3 if n > 6 else 2 if n > 3 else 1
        rows = (n + cols - 1) // cols
        top = 13 if self.title else 1
        w, h = (self.width() - 2) / cols, (54 - top) / rows
        return [QRectF(1 + (i // rows) * w, top + (i % rows) * h, w - 2, h - 2) for i in range(n)]

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        for i, r in enumerate(self._cells()):
            if r.contains(e.position()):
                self.model.touch(self.q.index)
                self.model.set_param(self.q.index, i)
                self.model.let_go(self.q.index)
                self.update()

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si un autre choix est en place."""
        if int(self.model.shown(self.q.index)) != self.painted:
            self.update()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(
            tr("{name} : {value}", name=self.q.label, value=self.q.text(self.model.shown(self.q.index)))
            + (f"   ({self.q.help})" if self.q.help else "")
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.setFont(th.font(10))
        if self.title:
            g.setPen(th.DIM)
            th.write(g, QRectF(0, -1, self.width(), 13), Qt.AlignmentFlag.AlignCenter, self.title)
        now = self.painted = int(self.model.shown(self.q.index))
        for i, r in enumerate(self._cells()):
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(self.color if i == now else th.RAISED)
            g.drawRoundedRect(r, 3, 3)
            g.setPen(th.BG if i == now else th.DIM)
            th.write(g, r, Qt.AlignmentFlag.AlignCenter, self.names[i])


class Number(Canvas):
    """Le tempo, en grand : glisser ou molette ; double-clic revient à la valeur de départ."""

    def __init__(self, model: Model, index: int, caption: str, width: int = 74, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.q, self.caption = PARAMS[index], caption
        self.drag: tuple[float, float] | None = None  # où était la main, et la valeur d'alors
        self.wheel = Wheel(self)
        self.setFixedSize(width, 40)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setAccessibleName(caption)

    def _value(self) -> str:
        v = float(self.model.P[self.q.index])
        return f"{v:.0f}" if self.q.unit == "bpm" else f"{v * 100:.0f} %"

    def _nudge(self, d: float) -> None:
        self.model.set_param(self.q.index, float(self.model.P[self.q.index]) + d)
        self.update()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.model.checkpoint()
            self.drag = (e.globalPosition().y(), float(self.model.P[self.q.index]))

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.drag:
            step = 0.5 if self.q.unit == "bpm" else 0.004
            self.model.set_param(self.q.index, self.drag[1] + (self.drag[0] - e.globalPosition().y()) * step)
            self.update()

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.drag = None

    @override
    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.model.set_param(self.q.index, self.q.default)
            self.update()

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        d = e.angleDelta().y()
        if d:
            if self.wheel.begins():
                self.model.checkpoint()
            self._nudge(math.copysign(1.0 if self.q.unit == "bpm" else 0.01, d))
        e.accept()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(tr("{name}   (glisser vers le haut ou le bas)", name=self.caption))

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.WELL)
        g.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 7, 7)
        g.setPen(th.DIM)
        g.setFont(th.font(10))
        g.drawText(QRectF(0, 3, self.width(), 13), Qt.AlignmentFlag.AlignCenter, self.caption)
        g.setPen(th.TEXT)
        g.setFont(th.font(18, True))
        g.drawText(QRectF(0, 14, self.width(), 24), Qt.AlignmentFlag.AlignCenter, self._value())
