"""Les machines imaginaires, les modulations libres et les macros, à l'écran.

Le choix d'une machine remplace les boutons des oscillateurs par les cinq siens. Les modulations tiennent dans une
petite fenêtre, la même en vue Motif et en vue Live.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import partial
from typing import override

from PySide6.QtCore import QEvent, QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QEnterEvent, QMouseEvent, QPaintEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import params as p
from ..words import tr
from . import theme as th
from .buttons import Tag
from .canvas import Canvas, entry, row_color
from .knobs import Choice, Knob
from .model import Model
from .sculpt_view import BigKnob

# le bouton que l'ondulation « Largeur » fait bouger, selon la machine (voir _LFO_KNOB dans dsp.py)
WAVED = (2, 1, 0, 4, 0, 3)
MACRO_SIZE = (25.0, 7)


def machine_of(model: Model, track: int) -> int:
    """La machine que joue ce synthé."""
    return int(model.shown(p.S_MACHINE + p.offset(track)))


def moved_names(model: Model, track: int) -> list[str]:
    """Ce qu'une modulation peut faire bouger, les cinq derniers sous le nom qu'ils ont sur la machine choisie."""
    return [*p.MOVED[: -p.N_KNOBS], *(p.PARAMS[i].label for i in p.knobs_of(track, machine_of(model, track)))]


class MachineSwitch(Canvas):
    """Les six machines côte à côte ; celle qui joue est éclairée."""

    def __init__(self, model: Model, track: int, height: int = 16, parent: QWidget | None = None) -> None:
        super().__init__(model, parent)
        self.q, self.track, self.color = p.PARAMS[p.S_MACHINE + p.offset(track)], track, row_color(track)
        self.painted = -1
        self.setFixedHeight(height)
        self.setMinimumWidth(250)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{self.q.key} {self.q.label}")

    def cells(self) -> list[QRectF]:
        """Chaque nom prend une place à sa taille."""
        sizes = [len(n) + 1.6 for n in self.q.choices]
        unit, x, out = self.width() / sum(sizes), 0.0, []
        for s in sizes:
            out.append(QRectF(x + 1, 0, s * unit - 2, self.height()))
            x += s * unit
        return out

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        for i, r in enumerate(self.cells()):
            if r.contains(e.position()) and i != machine_of(self.model, self.track):
                self.model.touch(self.q.index)
                self.model.set_param(self.q.index, i)
                self.model.let_go(self.q.index)
                self.model.reloaded.emit()

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si la machine a changé."""
        if machine_of(self.model, self.track) != self.painted:
            self.update()

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(self.q.help)

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = self.painter()
        g.setFont(th.font(10))
        now = self.painted = machine_of(self.model, self.track)
        for i, r in enumerate(self.cells()):
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(self.color if i == now else th.RAISED)
            g.drawRoundedRect(r, 3, 3)
            g.setPen(th.BG if i == now else th.DIM)
            th.write(g, r, Qt.AlignmentFlag.AlignCenter, self.q.choices[i])


class MachineBox(QStackedWidget):
    """Les boutons de la source : ceux des deux oscillateurs, ou les cinq de la machine choisie."""

    def __init__(
        self,
        model: Model,
        track: int,
        own: QWidget,
        other: QWidget,
        knobs: list,
        wave: Knob | None = None,
        idle: Sequence[QWidget] = (),
        parent: QWidget | None = None,
    ) -> None:
        """`wave` : le bouton de l'ondulation qui change de nom avec la machine. `idle` : ceux qui ne servent qu'aux
        oscillateurs."""
        super().__init__(parent)
        self.model, self.track, self.knobs, self.wave, self.idle = model, track, knobs, wave, idle
        self.now = -1
        for w in (own, other):
            self.addWidget(w)
        model.reloaded.connect(self.tick)
        model.edited.connect(self.tick)
        self.tick()

    def tick(self) -> None:
        """Montre les boutons de la machine choisie, quand elle change."""
        now = machine_of(self.model, self.track)
        if now == self.now:
            return
        self.now = now
        five = p.knobs_of(self.track, now)
        if now:
            for w, i in zip(self.knobs, five, strict=True):
                w.bind(i)
        for w in self.idle:
            w.setEnabled(now == 0)
            w.update()
        if self.wave:
            self.wave.name = "" if now == 0 else p.PARAMS[five[WAVED[now]]].label
            self.wave.update()
        self.setCurrentIndex(1 if now else 0)


class Picker(Canvas):
    """Un choix parmi beaucoup : une liste qui s'ouvre."""

    def __init__(
        self,
        model: Model,
        index: int,
        color: QColor,
        names: Callable[[], Sequence[str]] | None = None,
        width: int = 118,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(model, parent)
        self.q, self.color, self.names = p.PARAMS[index], color, names or (lambda: self.q.choices)
        self.hover = False
        self.setFixedSize(width, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(f"{self.q.key} {self.q.label}")

    def menu(self) -> QMenu:
        """La liste des choix, le présent coché."""
        menu, now = QMenu(self), int(self.model.shown(self.q.index))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for i, name in enumerate(self.names()):
            entry(menu, name, partial(self.choose, i), i == now)
            if i == 0:
                menu.addSeparator()
        return menu

    def choose(self, i: int) -> None:
        """Applique ce choix, en un geste qui s'annule d'un coup."""
        self.model.touch(self.q.index)
        self.model.set_param(self.q.index, i)
        self.model.let_go(self.q.index)
        if isinstance(panel := self.window(), WiresPanel):
            panel.update_all()

    @override
    def mousePressEvent(self, _e: QMouseEvent) -> None:
        self.menu().popup(self.mapToGlobal(self.rect().bottomLeft()))

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.hover = True
        self.model.hint.emit(self.q.help)
        self.update()

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.hover = False
        self.model.hint.emit("")
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align = self.painter(), Qt.AlignmentFlag
        now = int(self.model.shown(self.q.index))
        r = QRectF(self.rect())
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.RAISED2 if self.hover else th.RAISED)
        g.drawRoundedRect(r, 4, 4)
        g.setPen(self.color if now else th.DIM)
        g.setFont(th.font(11))
        g.drawText(r.adjusted(8, 0, -16, 0), align.AlignVCenter | align.AlignLeft, self.names()[now])
        g.setPen(th.DIM)
        g.drawText(r.adjusted(0, 0, -7, 0), align.AlignVCenter | align.AlignRight, "▾")


class WiresPanel(QFrame):
    """Les modulations libres d'un synthé : quatre lignes « ceci fait bouger cela », et de quoi bouger en plus."""

    def __init__(self, model: Model, track: int, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.model, self.track, color, off = model, track, row_color(track), p.offset(track)
        self.setObjectName("wires")
        self.setStyleSheet(f"#wires {{ background: {th.PANEL.name()}; border: 1px solid {th.RAISED2.name()}; }}")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 12)
        box.setSpacing(8)
        box.addWidget(self._label(tr("{name} : ceci fait bouger cela", name=p.TRACK_LABELS[track]), th.TEXT, 12))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.pickers, self.knobs, self.says = [], [], []
        for i in range(p.N_WIRES):
            source = Picker(model, p.S_FROM + i + off, color)
            to = Picker(model, p.S_TO + i + off, color, lambda: moved_names(model, track))
            amount = Knob(model, p.S_AMOUNT + i + off, color, label=False)
            say = self._label("", th.DIM, 11)
            say.setFixedWidth(46)
            for c, w in enumerate((source, self._label(tr("bouge"), th.DIM, 11), to, amount, say)):
                grid.addWidget(w, i, c)
            self.pickers += [source, to]
            self.knobs.append(amount)
            self.says.append(say)
        box.addLayout(grid)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.choices = [
            Choice(model, p.S_LSHAPE2 + off, color, tr("Ondulation 2"), 104),
            Choice(model, p.S_LSYNC2 + off, color, "", 150),
        ]
        for w in self.choices:
            row.addWidget(w)
        rate, rise, fall = (Knob(model, i + off, color) for i in (p.S_LRATE2, p.S_A3, p.S_D3))
        row.addWidget(rate)
        row.addStretch(1)
        box.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._label(tr("Contour 3"), th.DIM, 10))
        row.addWidget(rise)
        row.addWidget(fall)
        row.addWidget(
            self._label(
                tr("Il monte puis redescend à chaque note.\nUne force négative tire dans l'autre sens."), th.DIM, 10
            )
        )
        row.addStretch(1)
        box.addLayout(row)
        self.knobs += [rate, rise, fall]
        model.edited.connect(self._say)
        model.reloaded.connect(self._say)
        self._say()

    @staticmethod
    def _label(text: str, color: QColor, size: int) -> QLabel:
        w = QLabel(text)
        w.setFont(th.font(size))
        w.setStyleSheet(f"color: {color.name()}")
        return w

    def used(self) -> bool:
        """Une modulation est-elle branchée ?"""
        off = p.offset(self.track)
        return any(
            self.model.shown(p.S_FROM + i + off) and self.model.shown(p.S_TO + i + off) for i in range(p.N_WIRES)
        )

    def _say(self) -> None:
        for i, w in enumerate(self.says):
            w.setText(p.PARAMS[p.S_AMOUNT].text(self.model.shown(p.S_AMOUNT + i + p.offset(self.track))))

    def update_all(self) -> None:
        """Tout redessiner : un réglage a bougé."""
        self._say()
        for w in (*self.pickers, *self.knobs, *self.choices):
            w.update()

    def open_under(self, button: QWidget) -> None:
        """S'ouvre sous ce bouton, sans sortir de l'écran."""
        self.update_all()
        self.adjustSize()
        at, area = button.mapToGlobal(QPoint(0, button.height() + 4)), button.screen().availableGeometry()
        self.move(min(at.x(), area.right() - self.width() - 8), min(at.y(), area.bottom() - self.height() - 8))
        self.show()


def wires_tag(model: Model, track: int, panel: Callable[[int], WiresPanel], height: int = 20) -> Tag:
    """Le bouton qui ouvre les modulations d'un synthé. `panel()` : leur fenêtre, faite la première fois qu'on la
    demande."""
    off = p.offset(track)

    def used() -> bool:
        return any(model.shown(p.S_FROM + i + off) and model.shown(p.S_TO + i + off) for i in range(p.N_WIRES))

    tag = Tag(
        model,
        tr("Modulations"),
        tr("Ceci fait bouger cela : une ondulation, un contour, le hasard ou la note poussent le bouton de ton choix"),
        row_color(track),
        lit=used,
    )
    tag.setFixedHeight(height)
    tag.clicked.connect(lambda: panel(track).open_under(tag))
    model.edited.connect(tag.update)
    return tag


class MacroKnob(BigKnob):
    """Un gros bouton qui en pousse d'autres. Son nom dit lesquels."""

    def __init__(self, model: Model, k: int, parent: QWidget | None = None) -> None:
        super().__init__(model, p.MACRO0 + k, th.EMBER, MACRO_SIZE, parent=parent)
        self.k = k
        self.setFixedWidth(74)
        model.edited.connect(self._rename)
        model.reloaded.connect(self._rename)
        self._rename()

    def _rename(self) -> None:
        name = self.model.macro_name(self.k)
        if name != self.name:
            self.name = name
            self.update()

    @override
    def describe(self) -> str:
        _, links = self.model.macro(self.k)
        if not links:
            return tr(
                "Une macro pousse plusieurs boutons à la fois : appuie sur « Lier », puis tourne ceux que tu veux"
            )
        said = ", ".join(p.full_name(i) for i in list(links)[:4]) + (
            tr(" et {n} autres", n=len(links) - 4) if len(links) > 4 else ""
        )
        return tr(
            "{name} : {value}   (pousse {what} ; clic droit : la nommer, tout délier)",
            name=self.model.macro_name(self.k),
            value=self.q.text(self.value),
            what=said,
        )

    def menu(self) -> QMenu:
        """Nommer la macro, ou délier l'un de ses boutons."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("Lui donner un nom..."), self.ask_name)
        _name, links = self.model.macro(self.k)
        if links:
            menu.addSection(tr("Elle pousse"))
            for i, x in links.items():
                menu.addAction(f"{p.full_name(i)}   {100 * x:+.0f} %").setEnabled(False)
            menu.addSeparator()
            menu.addAction(tr("Tout délier"), lambda: self.model.clear_macro(self.k))
        if self.q.index in self.model.gestures():
            menu.addAction(tr("Effacer son geste"), self._still)
        return menu

    def _still(self) -> None:
        self.model.checkpoint()
        self.model.drop_gestures([self.q.index])

    def ask_name(self) -> None:
        """Demande un nom, et le raccourcit s'il est trop long."""
        name, ok = QInputDialog.getText(
            self.window(), "Braise", tr("Un nom pour cette macro :"), text=self.model.macro(self.k)[0]
        )
        if ok:
            self.model.name_macro(self.k, " ".join(name.split())[:16])

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.RightButton:
            self.menu().popup(e.globalPosition().toPoint())
        else:
            super().mousePressEvent(e)


class MacroBoard(QWidget):
    """Les quatre macros, et sous chacune de quoi lui lier des boutons."""

    def __init__(self, model: Model, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.model = model
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.knobs, self.tags = [], []
        for k in range(p.N_MACROS):
            column = QVBoxLayout()
            column.setSpacing(2)
            knob = MacroKnob(model, k)
            tag = Tag(
                model,
                tr("Lier"),
                tr(
                    "Appuie, tourne les boutons que cette macro doit pousser, puis appuie encore. Double-clic sur un bouton : le délier"
                ),
                th.ALERT,
                lit=partial(self._linking, k),
            )
            tag.setFixedWidth(52)
            tag.clicked.connect(lambda k=k: self.link(k))
            column.addWidget(knob, 1, Qt.AlignmentFlag.AlignHCenter)
            column.addWidget(tag, 0, Qt.AlignmentFlag.AlignHCenter)
            row.addLayout(column)
            self.knobs.append(knob)
            self.tags.append(tag)

    def _linking(self, k: int) -> bool:
        return self.model.linking == k

    def link(self, k: int) -> None:
        """Commence ou finit de lier des boutons à cette macro."""
        self.model.link(k)
        on = self.model.linking is not None
        self.model.hint.emit(
            tr(
                "La macro est à fond : tourne les boutons qu'elle doit pousser, jusqu'où elle doit les mener. Puis « Lier » pour finir"
            )
            if on
            else tr("{name} : tourne-la pour l'entendre", name=self.model.macro_name(k))
            if self.model.macro(k)[1]
            else ""
        )
