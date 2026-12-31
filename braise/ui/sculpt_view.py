"""L'instrument à sculpter de la vue Live : une ligne à la fois, tous ses réglages en grand.

Un geste bouclé se dessine autour de son bouton : l'angle est le temps, le rayon la position. Le trait
blanc du bouton reste le centre, que la main déplace pendant que le geste tourne.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLayout, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from .. import params as p
from ..words import tr
from . import theme as th
from .canvas import row_color
from .knobs import Choice, Fade, Knob
from .model import Model
from .sounds_view import GoalButton, SoundButton

if TYPE_CHECKING:
    from .machine_view import WiresPanel


if TYPE_CHECKING:
    from .machine_view import MachineBox

# Rayon, et place autour pour le geste
SMALL, MEDIUM, LARGE, WIDE, HUGE, GIANT = (13.5, 6), (16.0, 7), (21.0, 9), (30.0, 11), (52.0, 16), (72.0, 21)
TEXT = 15  # la hauteur du nom sous un bouton
GROW = 1.9  # un bouton grandit avec la fenêtre, jusque-là


class BigKnob(Knob):
    """Un bouton qui s'éclaire quand on le tourne, et qui montre son geste."""

    def __init__(
        self,
        model: Model,
        index: int,
        color: QColor,
        size: tuple[float, float] = MEDIUM,
        name: str = "",
        grow: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, index, color, name=name, parent=parent)
        self.size_ = size
        self.side = 2 * sum(size)
        least = round(max(self.side, 46)), round(self.side + TEXT)
        if grow:
            self.setMinimumSize(*least)
            self.setMaximumSize(round(2.2 * least[0]), round(GROW * self.side + TEXT))
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedSize(*least)
        self.glow = 0.0
        self.shown_at: tuple[float, float | None] = (-1.0, None)

    def _set(self, norm: float) -> None:
        self.glow = 1.0
        super()._set(norm)

    @override
    def describe(self) -> str:
        text = super().describe()
        if self.model.looping and not self.drag and self.q.index not in self.model.gestures():
            text += tr("   (tourne-le pendant la lecture : son mouvement se répétera)")
        return text

    @override
    def tick(self) -> None:
        moving = self.q.index in self.model.gestures() or self.model.is_making(self.q.index)
        glow, self.glow = self.glow, 0.0 if self.glow < 0.02 else self.glow if self.drag else self.glow * 0.88
        now = (
            round(self.q.to_norm(self.model.sounding(self.q.index)), 3),
            self.model.phase(self.q.index, 1) if moving else None,
        )
        if now != self.shown_at or glow != self.glow:
            self.shown_at = now
            self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        zoom = max(1.0, min(self.width(), self.height() - TEXT) / self.side) if self.width() > self.side else 1.0
        r, room = (v * zoom for v in self.size_)
        top = (self.height() - TEXT - 2 * (r + room)) / 2
        c = QPointF(self.width() / 2, top + r + room)
        norm = self.painted = self.q.to_norm(self.value)
        heard = self.q.to_norm(self.model.sounding(self.q.index))

        if self.glow > 0:
            self._draw_light(g, c, r + room)
        wide = max(2.6, r * 0.085)
        ring = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        cap = Qt.PenCapStyle.RoundCap
        g.setPen(QPen(th.LINE, wide, Qt.PenStyle.SolidLine, cap))
        g.drawArc(ring, 225 * 16, -270 * 16)
        zero = self.q.to_norm(0.0) if self.q.lo < 0 < self.q.hi else 0.0
        if abs(heard - zero) > 0.002:
            g.setPen(QPen(self.color, wide, Qt.PenStyle.SolidLine, cap))
            g.drawArc(ring, round((225 - 270 * zero) * 16), round(-270 * (heard - zero) * 16))
        self._draw_body(g, c, r - wide * 1.7, r, norm)
        self._draw_gesture(g, c, r, room)
        self._draw_link(g, c, r + 3.0)
        if self.model.locked(self.q.index) is not None:
            g.setPen(QPen(th.TEXT, 1.4))
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.drawEllipse(c, r + 2.6, r + 2.6)
        self._draw_name(g, r, top + 2 * (r + room) - 1)

    def _draw_light(self, g: QPainter, c: QPointF, reach: float) -> None:
        """La lumière sous le bouton, comme un boîtier translucide."""
        light = QRadialGradient(c, reach)
        tint = th.mix(self.color, th.TEXT, 0.25)
        for at, alpha in ((0.55, 150), (1.0, 0)):
            tint.setAlpha(round(alpha * self.glow))
            light.setColorAt(at, tint)
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(light)
        g.drawEllipse(c, reach, reach)

    def _draw_body(self, g: QPainter, c: QPointF, body: float, r: float, norm: float) -> None:
        """Le bouton lui-même, tourné jusqu'à `norm`, et son trait blanc."""
        face = QRadialGradient(c - QPointF(body * 0.3, body * 0.45), body * 1.7)
        face.setColorAt(0, th.mix(th.RAISED2, th.TEXT, 0.16 if self.hover or self.drag else 0.05))
        face.setColorAt(1, th.mix(th.WELL, th.BG, 0.4))
        g.setPen(QPen(th.BG, 1))
        g.setBrush(face)
        g.drawEllipse(c, body, body)
        if r > 20:  # une jupe crantée et sa graduation, comme sur un gros bouton de synthé
            g.setPen(QPen(th.mix(th.LINE, th.DIM, 0.35), 1))
            for k in range(24):
                a = math.radians(225 - 270 * norm + 15 * k)
                g.drawLine(
                    QPointF(c.x() + body * 0.86 * math.cos(a), c.y() - body * 0.86 * math.sin(a)),
                    QPointF(c.x() + body * 0.97 * math.cos(a), c.y() - body * 0.97 * math.sin(a)),
                )
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.mix(th.RAISED, th.WELL, 0.35))
            g.drawEllipse(c, body * 0.72, body * 0.72)
        a = math.radians(225 - 270 * norm)
        g.setPen(QPen(th.TEXT, max(2.0, r * 0.065), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        g.drawLine(*(QPointF(c.x() + d * math.cos(a), c.y() - d * math.sin(a)) for d in (body * 0.30, body * 0.92)))

    def _draw_name(self, g: QPainter, r: float, y: float) -> None:
        """Son nom, ou sa valeur pendant qu'on le règle."""
        active = self.hover or self.drag
        value = self.q.text(self.value, "")
        big = self.size_[0] > 40
        always = self.size_ in (WIDE, HUGE, GIANT)  # assez de place pour garder la valeur sous les yeux
        text = f"{self.name or self.q.label}   {value}" if always else value if active else self.name or self.q.label
        g.setPen(th.TEXT if active or always else th.DIM)
        g.setFont(th.font(13 if big else 11 if r > 20 else 10, big))
        th.write(
            g,
            QRectF(-6, y, self.width() + 12, TEXT),
            Qt.AlignmentFlag.AlignCenter,
            text,
            self.width(),
        )

    def _draw_gesture(self, g: QPainter, c: QPointF, r: float, room: float) -> None:
        """Le tour du motif, en anneau : plus loin du bouton, plus haut. Un point suit la lecture."""
        y = self.model.trace(self.q.index)
        if y is None:
            return
        near, span = r + 2.5, room - 4.0
        n = len(y)

        def spot(t: float, v: float) -> QPointF:
            return QPointF(
                c.x() + (near + span * v) * math.sin(2 * math.pi * t),
                c.y() - (near + span * v) * math.cos(2 * math.pi * t),
            )

        making = self.model.is_making(self.q.index)
        g.setPen(QPen(th.ALERT if making else th.mix(self.color, th.TEXT, 0.45), 1.6 if r > 20 else 1.2))
        g.setBrush(Qt.BrushStyle.NoBrush)
        g.drawPolygon(QPolygonF([spot(k / n, float(v)) for k, v in enumerate(y)]))
        t = self.model.phase(self.q.index, n / p.MOVE_RES)
        if t is not None:
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(th.TEXT)
            size = 3.6 if r > 40 else 2.4
            g.drawEllipse(spot(t, float(y[min(n - 1, int(t * n))])), size, size)


class SculptPage(QWidget):
    """Tous les réglages d'une ligne, rangés comme sur un Minimoog : oscillateurs, filtre, contours."""

    def __init__(
        self, model: Model, track: int, wires: Callable[[int], WiresPanel] | None = None, parent: QWidget | None = None
    ) -> None:
        """`wires` : ce qui ouvre la fenêtre des modulations d'un synthé."""
        super().__init__(parent)
        self.model, self.color, self.shift, self.track, self.wires = (
            model,
            row_color(track),
            p.offset(track),
            track,
            wires,
        )
        self.controls: list = []
        self.source: MachineBox | None = (
            None  # chez un synthé, le cadre qui montre les oscillateurs ou les boutons de la machine
        )
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(4)
        self._fade(track)
        (self._bass if track in p.BASSES else self._synth)()

    def _fade(self, track: int) -> None:
        """En tête : un son, l'autre, et le fondu qui mène du premier au second."""
        self.sound, self.goal = (kind(self.model, track, self.color, (116, 24)) for kind in (SoundButton, GoalButton))
        self.fader = Fade(self.model, track, self.color)
        self.controls.append(self.fader)
        row = QHBoxLayout()
        row.setSpacing(8)
        for w in (self.sound, self.fader, self.goal):
            row.addWidget(w)
        self.box.addLayout(row)

    # --- briques ---
    def _knob(self, index: int, size: tuple[float, float] = MEDIUM) -> BigKnob:
        w = BigKnob(self.model, index + self.shift, self.color, size, grow=True)
        self.controls.append(w)
        return w

    def _choice(self, index: int, title: str = "", width: int = 60) -> Choice:
        w = Choice(self.model, index + self.shift, self.color, title, width)
        self.controls.append(w)
        return w

    @staticmethod
    def _row(*things: QWidget | QLayout) -> QHBoxLayout:
        """Des réglages côte à côte ; chacun prend une part de la largeur selon sa taille."""
        row = QHBoxLayout()
        row.setSpacing(4)
        for x in things:
            if isinstance(x, BigKnob):
                row.addWidget(x, round(x.side))
            elif isinstance(x, QWidget):
                row.addWidget(x, 0, Qt.AlignmentFlag.AlignVCenter)
            else:
                row.addLayout(x, 150)
        return row

    @staticmethod
    def _column(*rows: QLayout) -> QVBoxLayout:
        box = QVBoxLayout()
        box.setSpacing(2)
        for row in rows:
            box.addLayout(row, 1)
        return box

    @staticmethod
    def _section(
        title: str | QWidget, content: QLayout, share: int, more: QWidget | None = None, height: int = 14
    ) -> tuple[QWidget, int]:
        """Un titre, ou ce qui en tient lieu, au-dessus de ses boutons ; `more` se range au bout de la ligne du titre."""
        w = QWidget()
        box = QVBoxLayout(w)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(1)
        if isinstance(title, str):
            label = QLabel(title.upper())
            label.setFont(th.font(9, True))
            label.setFixedHeight(height)
            label.setStyleSheet(f"color: {th.DIM.name()}; letter-spacing: 1px")
        else:
            label = title
        if more is None:
            box.addWidget(label)
        else:
            head = QHBoxLayout()
            head.setSpacing(12)
            head.addWidget(label)
            head.addWidget(more)
            head.addStretch(1)
            box.addLayout(head)
        box.addLayout(content, 1)
        return w, share

    def _shelf(self, height: int, *sections: tuple[QWidget, int]) -> None:
        row = QHBoxLayout()
        row.setSpacing(12)
        for w, share in sections:
            row.addWidget(w, share)
        self.box.addLayout(row, height)

    # --- les deux instruments ---
    def _oscillators(self) -> tuple[QWidget, QWidget, list[BigKnob]]:
        """Ce que montre le cadre de la source : les oscillateurs, ou les cinq boutons de la machine choisie."""
        k, c, row = self._knob, self._choice, self._row
        own, other = QWidget(), QWidget()
        waves = row(c(p.S_WAVE1, tr("Osc 1"), 56), c(p.S_WAVE2, tr("Osc 2"), 56), k(p.S_SEMI), k(p.S_FINE), k(p.S_PW))
        mixed = row(*(k(i) for i in (p.S_LEV1, p.S_LEV2, p.S_SUB, p.S_NOISE, p.S_BRUTE)))
        five = [k(i) for i in p.knobs_of(p.T_SYNTH, 1)]
        for w, rows in (
            (own, self._column(waves, mixed)),
            (other, self._column(row(*five), row(*(k(i) for i in (p.S_SUB, p.S_NOISE, p.S_BRUTE))))),
        ):
            rows.setContentsMargins(0, 0, 0, 0)
            w.setLayout(rows)
        return own, other, five

    def _synth(self) -> None:
        from .machine_view import MachineBox, MachineSwitch, wires_tag  # ils sont faits avec les boutons de ce module

        k, c, row = self._knob, self._choice, self._row
        self.box.setSpacing(3)
        self.machines = MachineSwitch(self.model, self.track, 16)
        own, other, five = self._oscillators()
        wave = k(p.S_LPW)
        self.source = made = MachineBox(self.model, self.track, own, other, five, wave)
        source = QVBoxLayout()
        source.addWidget(made)
        self.controls.append(self.machines)
        self._shelf(
            170,
            self._section(
                tr("Filtre"),
                row(
                    k(p.S_CUT, HUGE),
                    self._column(row(k(p.S_RES, LARGE), k(p.S_ENV, LARGE)), row(c(p.S_FTYPE, width=130), k(p.S_KEY))),
                ),
                342,
                height=16,
            ),
            self._section(self.machines, source, 278),
        )
        self._shelf(
            90,
            self._section(tr("Contour du filtre"), row(*(k(i, LARGE) for i in (p.S_FA, p.S_FD, p.S_FS, p.S_FR))), 1),
            self._section(tr("Contour du volume"), row(*(k(i, LARGE) for i in (p.S_AA, p.S_AD, p.S_AS, p.S_AR))), 1),
        )
        self._shelf(
            74,
            self._section(
                tr("Ondulation"),
                row(
                    c(p.S_LSHAPE, width=104),
                    c(p.S_LSYNC, width=150),
                    k(p.S_LRATE),
                    k(p.S_LCUT),
                    k(p.S_LPIT),
                    wave,
                    k(p.S_LVOL),
                ),
                1,
                wires_tag(self.model, self.track, self.wires, 16) if self.wires else None,
            ),
        )
        self._shelf(
            74,
            self._section(tr("Arpège"), row(c(p.S_ARP, width=112), c(p.S_ARATE, width=84), c(p.S_AOCT, width=26)), 0),
            self._section(
                tr("Jeu et espace"),
                row(
                    c(p.S_VOICES, width=40),
                    *(k(i) for i in (p.S_GLIDE, p.S_GATE, p.S_WIDTH, p.S_CHORUS, p.S_DELAY, p.S_REVERB, p.S_LEVEL)),
                ),
                1,
            ),
        )

    def _bass(self) -> None:
        k, c, row = self._knob, self._choice, self._row
        self._shelf(
            200,
            self._section(
                tr("Filtre"), row(k(p.B_CUT, GIANT), k(p.B_RES, WIDE), k(p.B_ENV, WIDE), k(p.B_DEC, WIDE)), 1
            ),
        )
        self._shelf(
            110,
            self._section(tr("Onde"), row(c(p.B_WAVE, width=66), k(p.B_TUNE, WIDE)), 152),
            self._section(tr("Mordant"), row(k(p.B_ACC, WIDE), k(p.B_DRIVE, WIDE)), 168),
            self._section(tr("Espace et niveau"), row(*(k(i, WIDE) for i in (p.B_DELAY, p.B_REVERB, p.B_LEVEL))), 254),
        )


class Sculptor(QStackedWidget):
    """Les quatre lignes, une à la fois."""

    def __init__(
        self,
        model: Model,
        tracks: Sequence[int],
        wires: Callable[[int], WiresPanel] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.pages = {t: SculptPage(model, t, wires) for t in tracks}
        for w in self.pages.values():
            self.addWidget(w)
        self.page = self.pages[tracks[0]]  # celle qu'on voit

    def show_track(self, track: int) -> None:
        """Montre une autre ligne."""
        self.page = self.pages[track]
        self.setCurrentWidget(self.page)

    def tick(self) -> None:
        """À chaque tour de l'écran, pour la ligne qu'on voit."""
        page = self.page
        if page.source:
            page.source.tick()
        for w in page.controls:
            if not isinstance(w, Choice):
                w.tick()
            elif w.painted != int(page.model.shown(w.q.index)):
                w.update()
