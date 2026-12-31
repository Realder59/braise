"""La vue Live : tout ce qui se joue sur scène, en grand. Sans enregistrement armé, rien n'y change les motifs."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import override

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainterPath, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import params as p
from .. import project
from ..words import WordMap, Words, tr
from . import keys
from . import theme as th
from .canvas import Canvas, row_color
from .model import Model

# L'ordre des coupures à l'écran et au clavier
MUTES = (0, 1, 2, 3, 4, 5, 6, 7, p.T_BASS, p.T_BASS2, p.T_SYNTH, p.T_SYNTH2, p.T_PADS)
SHORT = WordMap({1: "Caisse", 3: "Charley", 4: "Ouvert"})  # le nom d'une voix de batterie là où il y a peu de place


class LiveClock(Canvas):
    """Les seize pas de la mesure en grand, et où en est le motif."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setFixedSize(252, 40)
        self.setAccessibleName(tr("Temps et mesure"))
        self.step, self.at = -1, -1

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si la lecture a avancé."""
        step, at = int(self.model.X[p.X_STEP]), int(self.model.X[p.X_AT])
        if (step, at) != (self.step, self.at):
            self.step, self.at = step, at
            self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align = self.painter(), Qt.AlignmentFlag
        g.setPen(Qt.PenStyle.NoPen)
        for s in range(p.N_STEPS):
            r = QRectF(s * 14.2 + (s // 4) * 6, 4, 11.5, 14)
            g.setBrush((th.TEXT if s == 0 else th.EMBER) if s == self.step else th.RAISED2 if s % 4 == 0 else th.RAISED)
            g.drawRoundedRect(r, 3, 3)
        g.setPen(th.TEXT if self.at >= 0 else th.DIM)
        g.setFont(th.font(13, True))
        playing = int(self.model.X[p.X_PATTERN])
        size = max(1, self.model.pages_of(playing))
        text = (
            tr(
                "Motif {n}   mesure {bar} sur {size}   temps {beat}",
                n=playing + 1,
                bar=self.at // p.N_STEPS % size + 1,
                size=size,
                beat=self.step // 4 + 1,
            )
            if self.at >= 0
            else tr("Motif {n}, à l'arrêt", n=playing + 1)
        )
        g.drawText(QRectF(0, 21, self.width(), 18), align.AlignVCenter, text)


class Pair(Canvas):
    """Deux choix l'un sur l'autre : quand un changement s'entend."""

    chosen = Signal(int)

    def __init__(
        self,
        model: Model,
        names: Sequence[str],
        hint: str,
        current: Callable[[], int],
        color: QColor,
        width: int = 84,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.names, self.hint_text, self.current, self.color = names, hint, current, color
        self.setFixedSize(width, 46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr(" ou ").join(names))

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.chosen.emit(0 if e.position().y() < self.height() / 2 else 1)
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
        g.drawRoundedRect(QRectF(self.rect()), 5, 5)
        g.setFont(th.font(10))
        for i, name in enumerate(self.names):
            r = QRectF(2, 2 + i * 21.5, self.width() - 4, 20.5)
            on = i == self.current()
            if on:
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(self.color)
                g.drawRoundedRect(r, 4, 4)
            g.setPen(th.BG if on else th.DIM)
            th.write(g, r, Qt.AlignmentFlag.AlignCenter, name)


class PatternTiles(Canvas):
    """Huit motifs, ceux du groupe affiché. Celui qui joue montre où il en est ; celui qui attend clignote."""

    chosen = Signal(int)

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(p.N_GROUP * 42, 46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Motifs"))
        self.state: tuple[int, int, int, bool] | None = None
        self.apart: dict[int, int] = {}  # les pistes lancées à part, et leur motif
        model.group_changed.connect(self.update)
        model.steps_edited.connect(self.update)

    def rect_of(self, i: int) -> QRectF:
        """La place du motif `i`."""
        w = self.width() / p.N_GROUP
        return QRectF(i % p.N_GROUP * w + 1.5, 1, w - 3, self.height() - 2)

    def tick(self) -> None:
        """À chaque tour de l'écran : suit la lecture, et fait clignoter le motif qui attend."""
        m, now = self.model, int(self.model.X[p.X_PATTERN])
        at = int(m.X[p.X_AT])
        waiting = m.engine.playing and now != m.pattern
        state = (now, m.pattern, at, waiting and int(m.X[p.X_STEP]) % 4 < 2)
        if m.engine.apart != self.apart:
            self.apart = m.engine.apart
            self.update()
        if state != self.state:
            was, self.state = self.state, state
            if was is None or was[:2] != state[:2] or waiting:
                self.update()
            elif now // p.N_GROUP == self.model.group:
                self.update(self.rect_of(now).toAlignedRect())

    def _shown(self) -> range:
        first = self.model.group * p.N_GROUP
        return range(first, first + p.N_GROUP)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        for i in self._shown():
            if self.rect_of(i).contains(e.position()):
                self.chosen.emit(i)

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(tr("Lancer un motif   (touches 1 à 8 ; 9 et 0 : les huit d'avant, les huit d'après)"))

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, m, align = self.painter(), self.model, Qt.AlignmentFlag
        playing, on, at = int(m.X[p.X_PATTERN]), m.engine.playing, int(m.X[p.X_AT])
        for i in self._shown():
            r = self.rect_of(i)
            if not e.region().intersects(r.toAlignedRect()):
                continue
            chosen, sounding = i == m.pattern, on and i == playing
            waits = on and chosen and not sounding
            blink = waits and self.state is not None and self.state[3]
            some = bool(project.used(m.PAT[i]).any())
            lit = (chosen and not on) or sounding or blink
            fill = th.mix(th.RAISED, th.EMBER, 0.9) if lit else th.RAISED2 if some else th.WELL
            g.setPen(QPen(th.EMBER, 2) if waits else Qt.PenStyle.NoPen)
            g.setBrush(fill)
            g.drawRoundedRect(r, 6, 6)
            ink = th.BG if lit else th.TEXT if some else th.DIM
            g.setPen(ink)
            g.setFont(th.font(18, True))
            g.drawText(r.adjusted(0, 2, 0, -13), align.AlignCenter, str(i + 1))
            size = m.pages_of(i)
            g.setFont(th.font(9))
            g.setPen(ink if lit else th.DIM)
            g.drawText(
                r.adjusted(0, 0, 0, -6),
                align.AlignHCenter | align.AlignBottom,
                tr("attend")
                if waits
                else tr("vide")
                if not some
                else tr("1 mes.")
                if size == 1
                else tr("{size} mes.", size=size),
            )
            here = [t for t in MUTES if self.apart.get(t) == i]
            g.setPen(Qt.PenStyle.NoPen)
            for k, t in enumerate(here):  # les pistes à part qui le jouent
                g.setBrush(th.BG if lit else row_color(t))
                g.drawEllipse(QPointF(r.left() + 7 + k % 7 * 5.5, r.top() + 6 + k // 7 * 5.5), 1.9, 1.9)
            if sounding and at >= 0:
                part = (at % (size * p.N_STEPS) + 1) / (size * p.N_STEPS)
                g.setPen(Qt.PenStyle.NoPen)
                g.setBrush(th.BG)
                g.drawRoundedRect(QRectF(r.left() + 6, r.bottom() - 5, (r.width() - 12) * part, 2.5), 1.2, 1.2)


class MuteBoard(Canvas):
    """Couper et rétablir les pistes. Clic droit : n'entendre que celle-ci."""

    def __init__(self, model: Model, later: Callable[[], bool], parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.later = later
        self.setMinimumSize(len(MUTES) * 48, 46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Couper des pistes"))
        self.seen = [0.0] * p.N_ROWS
        self.flash = [0.0] * len(MUTES)
        self.state: tuple | None = None

    def rect_of(self, k: int) -> QRectF:
        """La place de la piste `k`."""
        w = self.width() / len(MUTES)
        return QRectF(k * w + 1, 0.5, w - 2, self.height() - 1)

    def tick(self) -> None:
        """À chaque tour de l'écran : fait luire les pistes qui jouent, et clignoter celles qui vont changer."""
        m = self.model
        counts = [float(v) for v in m.X[p.X_TRIG0 : p.X_TRIG0 + p.N_ROWS]]
        for k, t in enumerate(MUTES):
            rows = range(p.T_PADS, p.N_ROWS) if t == p.T_PADS else (t,)
            old = self.flash[k]
            hit = any(counts[r] != self.seen[r] for r in rows)
            self.flash[k] = 1.0 if hit else max(0.0, old - 0.18)
            if self.flash[k] != old:
                self.update(self.rect_of(k).toAlignedRect())
        self.seen = counts
        state = tuple((bool(m.P[p.MUTE0 + t]), m.pending(t), m.engine.alone(t)) for t in MUTES)
        if state != self.state or any(w is not None for _, w, _ in state):
            self.state = state
            self.update()

    def toggle(self, k: int) -> None:
        """Coupe ou rétablit cette piste, tout de suite ou à la barre."""
        t = MUTES[k]
        self.model.cut({t: not self.model.will_be_cut(t)}, self.later())
        self.update()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        for k in range(len(MUTES)):
            if self.rect_of(k).contains(e.position()):
                if e.button() == Qt.MouseButton.RightButton:
                    self.model.solo(MUTES[k], self.later())
                    self.update()
                else:
                    self.toggle(k)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        k = next((k for k in range(len(MUTES)) if self.rect_of(k).contains(e.position())), None)
        self.model.hint.emit(
            ""
            if k is None
            else tr(
                "{name} : clic pour couper ou rétablir, clic droit pour l'entendre seule", name=p.TRACK_LABELS[MUTES[k]]
            )
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, e: QPaintEvent) -> None:
        g, m, align = self.painter(), self.model, Qt.AlignmentFlag
        blink = int(m.X[p.X_STEP]) % 4 < 2
        for k, t in enumerate(MUTES):
            r = self.rect_of(k)
            if not e.region().intersects(r.toAlignedRect()):
                continue
            off, waiting = bool(m.P[p.MUTE0 + t]), m.pending(t)
            color = row_color(t)
            fill = th.WELL if off else th.mix(th.mix(th.RAISED, color, 0.42), color, 0.58 * self.flash[k])
            g.setPen(
                QPen(color if blink else th.TEXT, 2)
                if waiting is not None
                else QPen(th.LINE, 1)
                if off
                else Qt.PenStyle.NoPen
            )
            g.setBrush(fill)
            g.drawRoundedRect(r.adjusted(1, 1, -1, -1), 6, 6)
            g.setPen(th.DIM if off else th.BG if self.flash[k] > 0.6 else th.TEXT)
            name = SHORT.get(t, p.TRACK_LABELS[t])
            g.setFont(th.font(11, True))
            if g.fontMetrics().horizontalAdvance(name) > r.width() - 6:
                g.setFont(th.font(10))
            th.write(g, r.adjusted(0, 2, 0, -14), align.AlignCenter, name)
            g.setFont(th.font(9))
            if off or waiting is not None:
                g.setPen(th.ALERT if off and waiting is None else th.TEXT)
                g.drawText(
                    r.adjusted(0, 0, 0, -5),
                    align.AlignHCenter | align.AlignBottom,
                    tr("coupé") if waiting is None else tr("revient") if not waiting else tr("se tait"),
                )
            elif (own := m.engine.alone(t)) is not None:  # lancée à part
                g.setPen(th.BG if self.flash[k] > 0.6 else th.TEXT)
                said = tr("partenaire") if own == m.partner.home else tr("motif {n}", n=own + 1)
                th.write(g, r.adjusted(2, 0, -2, -5), align.AlignHCenter | align.AlignBottom, said)


class StageBoard(Canvas):
    """Huit effets qui durent tant qu'on les tient, à la souris ou au clavier. Clic droit : le laisser tenu."""

    HINTS = Words(
        "Répète le dernier temps",
        "Répète le dernier demi-temps",
        "Répète le dernier quart de temps",
        "Répète le dernier huitième de temps",
        "Ralentit tout jusqu'à l'arrêt, comme une bande qu'on freine",
        "Envoie tout dans l'écho, qui dure plus longtemps",
        "Retire le kick et la basse",
        "Tout se tait, sauf l'écho et la réverbération",
    )

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(4 * 92, 2 * 42)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Effets de scène"))
        self.down: dict[object, int] = {}  # ce qui tient chaque effet : la souris, une touche
        self.kept: set[int] = set()

    def rect_of(self, i: int) -> QRectF:
        """La place de l'effet `i`."""
        w, h = self.width() / 4, self.height() / 2
        return QRectF((i % 4) * w + 2, (i // 4) * h + 2, w - 4, h - 4)

    def _send(self) -> None:
        self.model.engine.stage = sum(1 << i for i in {*self.down.values(), *self.kept})
        self.update()

    def press(self, i: int, by: object = "mouse") -> None:
        """Lance un effet tant qu'on le tient. `by` : la touche ou la souris qui le tient."""
        self.kept.discard(i)
        self.down[by] = i
        self._send()

    def release(self, by: object = "mouse") -> None:
        """Relâche l'effet que tenait cette touche."""
        if by in self.down:
            del self.down[by]
            self._send()

    def let_go(self) -> None:
        """Relâche tous les effets, même gardés."""
        self.down.clear()
        self.kept.clear()
        self._send()

    def _at(self, pos: QPointF) -> int | None:
        return next((i for i in range(8) if self.rect_of(i).contains(pos)), None)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        i = self._at(e.position())
        if i is None:
            return
        if e.button() == Qt.MouseButton.RightButton:
            self.kept ^= {i}
            self._send()
        elif i in self.kept:
            self.kept.discard(i)
            self._send()
        else:
            self.press(i)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        i = self._at(e.position())
        if "mouse" in self.down:  # glisser passe d'un effet à l'autre
            if i is not None and i != self.down["mouse"]:
                self.press(i)
            return
        self.model.hint.emit(
            "" if i is None else tr("{what}   (tant que tu tiens ; clic droit : garder)", what=self.HINTS[i])
        )

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.release()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align = self.painter(), Qt.AlignmentFlag
        held = {*self.down.values(), *self.kept}
        for i, name in enumerate(p.STAGE):
            r, on = self.rect_of(i), i in held
            color = th.IRIS if i < 4 else th.EMBER if i < 6 else th.ALERT
            g.setPen(QPen(th.TEXT, 2) if i in self.kept else QPen(th.LINE, 1))
            g.setBrush(color if on else th.mix(th.RAISED, color, 0.16))
            g.drawRoundedRect(r.adjusted(1, 1, -1, -1), 8, 8)
            g.setPen(th.BG if on else th.TEXT)
            g.setFont(th.font(13, True))
            th.write(g, r.adjusted(4, 6, -4, 0), align.AlignCenter, name)
            g.setFont(th.font(10))
            g.setPen(th.BG if on else th.DIM)
            g.drawText(r.adjusted(0, 6, -9, 0), align.AlignRight | align.AlignTop, keys.letter(keys.STAGE[i]))


class FilterPad(Canvas):
    """Le filtre général : à gauche les aigus partent, à droite les graves ; en haut, il résonne."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.setMinimumSize(180, 84)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAccessibleName(tr("Filtre général"))
        self.side, self.ring = 0.0, 0.0  # de quel côté et jusqu'où, de -1 à 1 ; s'il résonne, de 0 à 1
        self.keep = False  # reste en place quand on lâche
        self.drag = False

    def set(self, x: float, y: float) -> None:
        """Pose le filtre : `x`, de grave à aigu (-1 à 1) ; `y`, son mordant (0 à 1). Le milieu accroche."""
        x, y = min(1.0, max(-1.0, x)), min(1.0, max(0.0, y))
        self.side, self.ring = (0.0 if abs(x) < 0.05 else x), y
        self.model.engine.sweep = (self.side, self.ring)
        self.update()

    def let_go(self) -> None:
        """La main se retire : le filtre revient au milieu, où il ne fait rien."""
        self.drag = False
        self.set(0.0, 0.0)

    def toggle_keep(self) -> None:
        """Le filtre reste-t-il où on le lâche ?"""
        self.keep = not self.keep
        if not self.keep:
            self.let_go()

    def _go(self, pos: QPointF) -> None:
        self.set(2 * pos.x() / self.width() - 1, 1 - pos.y() / self.height())
        force = abs(self.side) * 100
        self.model.hint.emit(
            tr("Filtre général : rien")
            if not self.side
            else tr("Filtre général : les aigus partent, {force:.0f} %", force=force)
            if self.side < 0
            else tr("Filtre général : les graves partent, {force:.0f} %", force=force)
        )

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.drag = True
        self._go(e.position())

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self.drag:
            self._go(e.position())
        else:
            self.model.hint.emit(tr("Glisse : à gauche les aigus partent, à droite les graves, en haut il résonne"))

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self.drag = False
        if not self.keep:
            self.let_go()

    @override
    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.let_go()

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        d = e.angleDelta().y() or e.pixelDelta().y()
        if self.keep and d:
            self.set(self.side + d / 1500, self.ring)
        e.accept()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align = self.painter(), Qt.AlignmentFlag
        w, h = self.width(), self.height()
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()), 8, 8)
        g.setClipPath(frame)
        g.fillRect(self.rect(), th.WELL)
        # la courbe du filtre : ce qui reste du grave (à gauche) à l'aigu (à droite)
        curve = QPainterPath(QPointF(0, h))
        n = 80
        for k in range(n + 1):
            f = k / n
            gain = 1.0
            if self.side < 0:
                gain = self._pass(f, 1.05 + self.side * 0.95)
            elif self.side > 0:
                gain = self._pass(1 - f, 1.05 - self.side * 0.95)
            curve.lineTo(f * w, h - h * 0.62 * min(1.5, gain))
        curve.lineTo(w, h)
        on = self.side != 0.0
        g.setPen(QPen(th.SAND, 1.6) if on else QPen(th.RAISED2, 1.2))
        g.setBrush(th.mix(th.WELL, th.SAND, 0.22 if on else 0.05))
        g.drawPath(curve)
        g.setPen(QPen(th.RAISED2, 1))
        g.drawLine(QPointF(w / 2, 0), QPointF(w / 2, h))
        g.setPen(th.DIM)
        g.setFont(th.font(10))
        g.drawText(QRectF(8, 4, w - 16, 14), align.AlignLeft, tr("moins d'aigus"))
        g.drawText(QRectF(8, 4, w - 16, 14), align.AlignRight, tr("moins de graves"))
        c = QPointF((self.side + 1) / 2 * w, (1 - self.ring) * h)
        c = QPointF(min(w - 9.0, max(9.0, c.x())), min(h - 9.0, max(9.0, c.y())))
        g.setPen(QPen(th.TEXT, 2))
        g.setBrush(th.SAND if on else Qt.BrushStyle.NoBrush)
        g.drawEllipse(c, 7, 7)

    def _pass(self, f: float, edge: float) -> float:
        over = (f - edge) * 9
        bump = 0.55 * self.ring * math.exp(-(((f - edge) * 16) ** 2))
        return (1.0 if over <= 0 else math.exp(-over * over)) + bump
