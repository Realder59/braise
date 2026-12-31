"""La table de mixage : une tranche par piste, puis le général ; en bas, la suite de la tranche choisie.

La suite se lit dans l'ordre où le son la traverse : coupe-bas, saturation, égaliseur, compression, pompe.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import override

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPainterPath, QPaintEvent, QPen, QWheelEvent
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from .. import params as p
from ..crests import OUT
from ..places import CMD
from ..words import tr
from . import theme as th
from .buttons import Tag, TrackMute
from .canvas import Canvas, row_color
from .knobs import Crest, Fader, crested, draw_level
from .live_view import MUTES, SHORT
from .model import Model
from .sculpt_view import SMALL, BigKnob

STRIP = (p.M_PHASER, p.M_HIGH, p.M_MID, p.M_LOW, p.M_PAN)
RACK = ((p.MX_CUT, p.MX_LOWF, p.MX_MIDF, p.MX_MIDQ, p.MX_HIGHF), (p.MX_SAT, p.MX_COMP, p.MX_CATT, p.MX_CREL, p.MX_PUMP))
WORKS = (p.MX_CUT, p.MX_SAT, p.MX_COMP, p.MX_PUMP)  # ce qui s'entend ; le reste ne fait que placer
CUT = "Coupe-bas"
# leurs noms sont ceux des boutons, traduits avec eux
BANDS = {"Graves": (p.M_LOW, p.MX_LOWF), "Médiums": (p.M_MID, p.MX_MIDF), "Aigus": (p.M_HIGH, p.MX_HIGHF)}


def mix_of(track: int, k: int) -> int:
    """L'index d'un réglage de la tranche d'une piste."""
    return p.MIX0 + track * p.MIX_STRIDE + k


def rack_of(track: int, k: int) -> int:
    """L'index d'un réglage de la suite de la tranche."""
    return p.RACK0 + track * p.RACK_STRIDE + k


def strip_of(track: int) -> list[int]:
    """Tout ce qu'une tranche ajoute à sa piste, niveau et départs mis à part."""
    return [*(mix_of(track, k) for k in range(p.MIX_STRIDE)), *(rack_of(track, k) for k in range(p.RACK_STRIDE))]


def response(value: Callable[[int], float], track: int, hz: np.ndarray, rate: float = 48000.0) -> np.ndarray:
    """Ce que le coupe-bas et l'égaliseur font à chaque fréquence, en dB. `value(index)` : la valeur d'un réglage."""

    def at(g: float) -> np.ndarray:
        return 1j * np.tan(np.pi * np.minimum(hz, 0.499 * rate) / rate) / g

    def tan(k: int) -> float:
        return math.tan(math.pi * value(rack_of(track, k)) / rate)

    out = np.ones(len(hz), complex)
    if value(rack_of(track, p.MX_CUT)) > p.PARAMS[p.RACK0 + p.MX_CUT].lo:
        s = at(tan(p.MX_CUT))
        out *= s * s / (s * s + 1.414 * s + 1)
    low, mid, high = (10 ** (value(mix_of(track, k)) / 40) for k in (p.M_LOW, p.M_MID, p.M_HIGH))
    s = at(tan(p.MX_LOWF) / math.sqrt(low))
    out *= 1 + (1.41 * (low - 1) * s + low * low - 1) / (s * s + 1.41 * s + 1)
    s, r = at(tan(p.MX_MIDF)), 1.6 / (value(rack_of(track, p.MX_MIDQ)) * mid)
    out *= 1 + r * (mid * mid - 1) * s / (s * s + r * s + 1)
    s = at(tan(p.MX_HIGHF) * math.sqrt(high))
    out *= high * high + (1.41 * (1 - high) * high * s + 1 - high * high) / (s * s + 1.41 * s + 1)
    return 20 * np.log10(np.abs(out) + 1e-9)


def sends_of(track: int) -> tuple:
    """Les boutons Écho et Réverb d'une piste ; chaque pad a les siens."""
    level = p.level_of(track)
    return () if level is None else (level + 1, level + 2)


class Peak(Canvas):
    """La crête d'une piste qui n'a pas de niveau à elle (`index` : la piste), ou ce que retient un compresseur."""

    def __init__(
        self, model: Model, index: int, color: QColor, squeeze: bool = False, parent: QWidget | None = None
    ) -> None:
        super().__init__(model, parent)
        self.index, self.color, self.squeeze, self.now = index, color, squeeze, 0.0
        self.peak = (0.0, 0.0)
        self.hint_text = (
            tr("Ce que la colle retient en ce moment")
            if squeeze
            else tr("Le niveau des pads ; chaque pad a son propre réglage, dans la vue Motif")
        )
        self.setMinimumSize(40, 14 if squeeze else 96)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed if squeeze else QSizePolicy.Policy.Expanding
        )

    def tick(self) -> None:
        """À chaque tour de l'écran : relit la crête, ou ce que retient le compresseur."""
        if not self.squeeze:
            self.peak = crested(self, (self.index,), self.peak)
            return
        now = float(self.model.X[self.index])
        if abs(now - self.now) > 0.002:
            self.now = now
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
        if self.squeeze:
            r = QRectF(4, 4, self.width() - 8, 6)
            g.drawRoundedRect(r, 3, 3)
            w = r.width() * min(1.0, self.now / 12)
            g.setBrush(self.color)
            g.drawRoundedRect(QRectF(r.right() - w, r.top(), w, 6), 3, 3)
            return
        draw_level(g, QRectF(self.width() / 2 - 4, 10, 8, self.height() - 38), *self.peak, self.color)


class Curve(Canvas):
    """La courbe de l'égaliseur d'une piste, avec ses poignées : à tirer de côté pour la fréquence, vers le haut pour la
    force."""

    LOW, HIGH, SPAN = 20.0, 20000.0, 15.0  # les fréquences aux deux bords, et les décibels en haut

    def __init__(self, model: Model, fine: BigKnob, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.track, self.color, self.fine = 0, row_color(0), fine
        self.hz = np.geomspace(self.LOW, self.HIGH, 180)
        self.held: tuple[str, QPointF] | None = None  # la poignée tirée, et l'écart de la main avec son centre
        self.over: str | None = None  # celle que la souris survole
        self.painted: tuple = ()
        self.setMinimumSize(240, 96)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("Courbe de l'égaliseur"))

    def show_track(self, track: int) -> None:
        """Montre la courbe d'une autre piste."""
        self._drop()
        self.track, self.color = track, row_color(track)
        self.update()

    def _x(self, hz: float) -> float:
        return self.width() * math.log(hz / self.LOW) / math.log(self.HIGH / self.LOW)

    def _y(self, db: float) -> float:
        return self.height() * (0.5 - 0.5 * max(-self.SPAN, min(self.SPAN, db)) / self.SPAN)

    def places(self) -> dict[str, QPointF]:
        """Où se trouve chaque poignée. Celle du coupe-bas court le long du bas."""
        now = self.model.shown
        out = {CUT: QPointF(max(7.0, self._x(now(rack_of(self.track, p.MX_CUT)))), self.height() - 9.0)}
        for name, (gain, hz) in BANDS.items():
            out[name] = QPointF(self._x(now(rack_of(self.track, hz))), self._y(now(mix_of(self.track, gain))))
        return out

    def _indexes(self, name: str) -> list[int]:
        """Les réglages d'une poignée : la fréquence, puis la force s'il y en a une."""
        if name not in BANDS:
            return [rack_of(self.track, p.MX_CUT)]
        gain, hz = BANDS[name]
        return [rack_of(self.track, hz), mix_of(self.track, gain)]

    def _near(self, at: QPointF) -> str | None:
        far = {name: math.hypot(at.x() - c.x(), at.y() - c.y()) for name, c in self.places().items()}
        name = min(far, key=lambda n: far[n])
        return name if far[name] < 22 else None

    def _say(self, name: str | None) -> None:
        if name is None:
            return self.model.hint.emit(
                tr(
                    "Tire une poignée : de côté pour la fréquence, vers le haut ou le bas pour la force. Molette : la finesse des médiums"
                )
            )
        hz, *gain = self._indexes(name)

        def text(i: int) -> str:
            return p.PARAMS[i].text(self.model.shown(i))

        where = text(hz)
        said = tr("{gain} à {where}", gain=text(gain[0]), where=where) if gain else where
        self.model.hint.emit(tr("{name} : {value}   (double-clic : au repos)", name=tr(name), value=said))
        return None

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        name = self._near(e.position()) if e.button() == Qt.MouseButton.LeftButton else None
        if name:
            # la main garde l'écart avec le centre de la poignée : rien ne saute en la prenant
            self.held = name, self.places()[name] - e.position()
            for k, i in enumerate(self._indexes(name)):
                self.model.touch(i, undo=k == 0)
            self._say(name)
            self.update()

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if not self.held:
            if (over := self._near(e.position())) != self.over:
                self.over = over
                self.setCursor(
                    Qt.CursorShape.SizeAllCursor
                    if over in BANDS
                    else Qt.CursorShape.SizeHorCursor
                    if over
                    else Qt.CursorShape.ArrowCursor
                )
                self._say(over)
                self.update()
            return
        name, gap = self.held
        at = e.position() + gap
        hz, *gain = self._indexes(name)
        self.model.set_param(
            hz,
            self.LOW
            * (self.HIGH / self.LOW) ** min(1.0, max(0.0, (at.x() if gain or at.x() > 7 else 0.0) / self.width())),
        )
        for i in gain:
            self.model.set_param(i, self.SPAN * (1 - 2 * at.y() / self.height()))
        self._say(name)
        self.update()

    def _drop(self) -> None:
        if self.held:
            for i in self._indexes(self.held[0]):
                self.model.let_go(i)
            self.held = None

    @override
    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._drop()
        self.update()

    @override
    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        name = self._near(e.position())
        if name and e.button() == Qt.MouseButton.LeftButton:
            i = self._indexes(name)[-1]  # la force, ou la coupure ; la fréquence choisie reste
            self.model.touch(i)
            self.model.reset_param(i)
            self.model.let_go(i)
            self._say(name)
            self.update()

    @override
    def wheelEvent(self, e: QWheelEvent) -> None:
        self.fine.wheelEvent(e)

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self._say(None)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.over = None
        self.model.hint.emit("")
        self.update()

    def _state(self) -> tuple:
        return tuple(round(self.model.sounding(i), 3) for i in strip_of(self.track))

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si un réglage a bougé."""
        if self._state() != self.painted:
            self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        self.painted = self._state()
        w, h, none = self.width(), self.height(), Qt.PenStyle.NoPen
        g.setPen(none)
        g.setBrush(th.WELL)
        g.drawRoundedRect(QRectF(0, 0, w, h), 5, 5)
        g.setFont(th.font(9))
        for hz, name in (
            (50, "50"),
            (100, "100"),
            (200, "200"),
            (500, "500"),
            (1000, "1 k"),
            (2000, "2 k"),
            (5000, "5 k"),
            (10000, "10 k"),
        ):
            x = self._x(hz)
            g.setPen(QPen(th.RAISED, 1))
            g.drawLine(QPointF(x, 0), QPointF(x, h))
            g.setPen(th.mix(th.WELL, th.DIM, 0.6))
            g.drawText(QRectF(x + 3, 1, 30, 12), Qt.AlignmentFlag.AlignLeft, name)
        for db in (-12, -6, 0, 6, 12):
            g.setPen(QPen(th.RAISED2 if db == 0 else th.RAISED, 1))
            g.drawLine(QPointF(0, self._y(db)), QPointF(w, self._y(db)))
        path = QPainterPath()
        for k, (hz, db) in enumerate(zip(self.hz, response(self.model.sounding, self.track, self.hz), strict=True)):
            at = QPointF(self._x(hz), self._y(db))
            path.lineTo(at) if k else path.moveTo(at)
        body = QPainterPath(path)
        body.lineTo(w, h / 2)
        body.lineTo(0, h / 2)
        tint = th.mix(self.color, self.color, 0)
        tint.setAlpha(46)
        g.setPen(none)
        g.setBrush(tint)
        g.drawPath(body)
        g.setPen(QPen(self.color, 2))
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawPath(path)
        for name, c in self.places().items():
            live = name == (self.held[0] if self.held else self.over)
            g.setPen(QPen(th.BG, 1.5))
            g.setBrush(th.TEXT if live else th.mix(self.color, th.TEXT, 0.35))
            if name in BANDS:
                g.drawEllipse(c, 6.5 if live else 5.5, 6.5 if live else 5.5)
            else:
                g.drawRoundedRect(QRectF(c.x() - 4, c.y() - 7, 8, 14), 3, 3)


class Head(Canvas):
    """Le nom d'une piste, en haut de sa tranche. Souligné : sa suite est montrée en bas ; un point : elle travaille."""

    def __init__(self, mixer: Mixer, track: int) -> None:
        super().__init__(mixer.model, mixer)
        self.mixer, self.track, self.painted = mixer, track, ()
        self.setMinimumSize(40, 20)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Tranche {name}", name=p.TRACK_LABELS[track]))

    def _state(self) -> tuple:
        def rest(k: int) -> float:
            return p.PARAMS[rack_of(self.track, k)].default

        return self.mixer.track == self.track, any(self.model.P[rack_of(self.track, k)] != rest(k) for k in WORKS)

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si la piste choisie ou ses traitements ont changé."""
        if self._state() != self.painted:
            self.update()

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.mixer.show_track(self.track)

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(
            tr(
                "{name} : clic pour régler en bas son coupe-bas, son égaliseur, sa saturation, sa compression et sa pompe",
                name=p.TRACK_LABELS[self.track],
            )
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        chosen, works = self.painted = self._state()
        color = row_color(self.track)
        g.setFont(th.font(11, True))
        g.setPen(th.TEXT if chosen else color)
        text = QRectF(-4, 0, self.width() + 8, 15)
        name = SHORT.get(self.track, p.TRACK_LABELS[self.track])
        g.drawText(text, Qt.AlignmentFlag.AlignCenter, name)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(color)
        if chosen:
            g.drawRoundedRect(QRectF(self.width() / 2 - 14, 16.5, 28, 2.5), 1.2, 1.2)
        if works:
            wide = g.fontMetrics().horizontalAdvance(name)
            g.drawEllipse(QPointF(min(self.width() - 3.0, self.width() / 2 + wide / 2 + 5), 5.0), 2.2, 2.2)


class Mixer(QWidget):
    """La vue Mix : une colonne par piste, et les réglages de la piste choisie."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        self.controls: list = []
        self.mutes: list = []
        self.track = p.T_BASS  # la tranche dont la suite est montrée
        self.owner: dict = {}  # chaque bouton d'une tranche : sa piste
        rows = QVBoxLayout(self)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(4)
        for t in MUTES:
            if t in (p.T_BASS, p.T_PADS):
                row.addSpacing(8)
            row.addWidget(self._strip(t), 1)
        row.addSpacing(12)
        row.addWidget(self._master(), 1)
        rows.addLayout(row, 1)
        rows.addWidget(self._rack())
        self.show_track(self.track)

    def _column(self, name: QWidget) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        w.setObjectName("strip")
        w.setStyleSheet(f"#strip {{ background: {th.mix(th.PANEL, th.RAISED, 0.35).name()}; border-radius: 6px; }}")
        box = QVBoxLayout(w)
        box.setContentsMargins(2, 6, 2, 6)
        box.setSpacing(2)
        box.addWidget(name)
        return w, box

    def _rack(self) -> QWidget:
        """La suite de la tranche choisie : sa courbe, puis ses boutons, dans l'ordre où le son les traverse."""
        m, w = self.model, QWidget()
        w.setObjectName("strip")
        w.setStyleSheet(f"#strip {{ background: {th.mix(th.PANEL, th.RAISED, 0.35).name()}; border-radius: 6px; }}")
        line = QHBoxLayout(w)
        line.setContentsMargins(10, 6, 8, 6)
        line.setSpacing(12)
        side = QVBoxLayout()
        side.setSpacing(4)
        self.name = QLabel()
        self.name.setFont(th.font(13, True))
        self.name.setFixedWidth(112)
        clear = Tag(
            m,
            tr("Tranche à plat"),
            tr(
                "Remettre toute la tranche de cette piste au repos ; son niveau ne bouge pas   ({cmd}+Z pour revenir)",
                cmd=CMD,
            ),
        )
        clear.clicked.connect(lambda: self.flatten(self.track))
        self.held_name = QLabel(tr("Retenu"))
        self.held_name.setFont(th.font(10))
        self.held_name.setStyleSheet(f"color: {th.DIM.name()}")
        self.held = Peak(m, p.X_HELD0, th.ALERT, squeeze=True)
        self.held.hint_text = tr("Ce que la compression de cette piste retient en ce moment")
        side.addWidget(self.name)
        side.addWidget(clear)
        side.addStretch(1)
        side.addWidget(self.held_name)
        self._add(side, self.held, 0)
        line.addLayout(side)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.knobs = {}
        for r, keys in enumerate(RACK):
            for c, k in enumerate(keys):
                knob = self.knobs[k] = BigKnob(m, rack_of(self.track, k), th.SAND, SMALL)
                knob.setFixedWidth(68)
                self.controls.append(knob)
                grid.addWidget(knob, r, c)
        keep = self.knobs[p.MX_PUMP].sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.knobs[p.MX_PUMP].setSizePolicy(keep)
        self.curve = Curve(m, self.knobs[p.MX_MIDQ])
        self._add(line, self.curve, 1)
        line.addLayout(grid)
        return w

    def show_track(self, track: int) -> None:
        """Montre en bas la suite de cette tranche."""
        self.track, color = track, row_color(track)
        self.name.setText(p.TRACK_LABELS[track])
        self.name.setStyleSheet(f"color: {color.name()}")
        for k, knob in self.knobs.items():
            knob.color = color
            knob.bind(rack_of(track, k))
        self.knobs[p.MX_PUMP].setVisible(track != 0)  # le kick est ce qui pompe
        self.held.index = p.X_HELD0 + track
        self.curve.show_track(track)
        self.update()

    @override
    def eventFilter(self, thing: QObject, e: QEvent) -> bool:
        """Toucher à une tranche suffit à montrer sa suite."""
        if e.type() == QEvent.Type.MouseButtonPress and self.owner.get(thing, self.track) != self.track:
            self.show_track(self.owner[thing])
        return False

    def _add(self, box: QBoxLayout, w: QWidget, share: int) -> None:
        self.controls.append(w)
        box.addWidget(w, share)

    def _strip(self, t: int) -> QWidget:
        m, color = self.model, row_color(t)
        head = Head(self, t)
        self.controls.append(head)
        w, box = self._column(head)
        for k in STRIP:
            self._add(box, BigKnob(m, mix_of(t, k), color, SMALL, grow=True), 5)
        for i in sends_of(t):
            self._add(box, BigKnob(m, i, color, SMALL, grow=True), 5)
        level = p.level_of(t)
        if level is None:
            self._add(box, Peak(m, t, color), 24)
        else:
            self._add(box, Fader(m, level, color, upright=True, crests=(t,)), 14)
        mute = TrackMute(m, t)
        self.mutes.append(mute)
        foot = QHBoxLayout()
        foot.setSpacing(4)
        crest = Crest(m, (t,), p.TRACK_LABELS[t])
        self.controls.append(crest)
        foot.addStretch(1)
        foot.addWidget(mute)
        foot.addWidget(crest)
        foot.addStretch(1)
        box.addLayout(foot)
        for thing in (
            w,
            *w.findChildren(BigKnob),
            *w.findChildren(Fader),
            *w.findChildren(Peak),
            *w.findChildren(Crest),
        ):
            self.owner[thing] = t
            thing.installEventFilter(self)
        return w

    def _master(self) -> QWidget:
        m, color = self.model, th.SAND
        label = QLabel(tr("Général"))
        label.setFont(th.font(11, True))
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet(f"color: {color.name()}")
        label.setMinimumSize(40, 20)
        w, box = self._column(label)
        for i, name in (
            (p.F_PHRATE, tr("Vit. phaser")),
            (p.F_DFB, tr("Écho")),
            (p.F_RTIME, tr("Réverb")),
            (p.F_DUCK, tr("Pompe")),
            (p.F_DRIVE, tr("Chaleur")),
            (p.F_COMP, tr("Colle")),
        ):
            self._add(box, BigKnob(m, i, color, SMALL, name, grow=True), 5)
        self._add(box, Peak(m, p.X_SQUEEZE, th.ALERT, squeeze=True), 0)
        self._add(box, Fader(m, p.F_MASTER, color, upright=True, crests=OUT), 19)
        crest = Crest(m, OUT, tr("Général"))
        self.controls.append(crest)
        box.addWidget(crest, 0, Qt.AlignmentFlag.AlignHCenter)
        return w

    def flatten(self, track: int | None = None) -> None:
        """Remet une tranche à plat, ou toutes : le son redevient celui des instruments seuls."""
        m = self.model
        m.checkpoint()
        every = [*range(p.MIX0, p.MUTE0), p.F_COMP] if track is None else strip_of(track)
        for i in every:
            m.P[i] = p.PARAMS[i].default
        m.drop_gestures(every)
        m.reloaded.emit()
        what = (
            tr("Tranches remises à plat, niveaux inchangés")
            if track is None
            else tr("{name} : tranche remise à plat, niveau inchangé", name=p.TRACK_LABELS[track])
        )
        m.hint.emit(tr("{what}   ({cmd}+Z pour revenir)", what=what, cmd=CMD))

    def tick(self) -> None:
        """À chaque tour de l'écran, pour toutes ses commandes."""
        for w in self.controls:
            w.tick()
