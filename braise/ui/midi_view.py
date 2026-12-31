"""Le panneau des appareils MIDI, et le calque qui associe leurs boutons à ceux de l'écran."""

from __future__ import annotations

import time
from typing import override

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QHideEvent, QMouseEvent, QPainter, QPaintEvent, QPen, QRegion, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..midi import OUTS
from ..words import comma, tr
from . import theme as th
from .midi_desk import OUT_NAMES, PLAYS, Desk, label, note_name

STYLE = f"""
QDialog {{ background: {th.BG.name()}; }}
QFrame#card {{ background: {th.PANEL.name()}; border-radius: 9px; }}
QLabel {{ color: {th.TEXT.name()}; }}
QLabel#dim {{ color: {th.DIM.name()}; }}
QCheckBox {{ color: {th.TEXT.name()}; spacing: 6px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
"""


class LinkLayer(QWidget):
    """Par-dessus la fenêtre pendant qu'on associe : chaque bouton associable, et celui qui le commande.

    Il ne couvre que ces boutons : les onglets et les menus restent utilisables pour aller en chercher d'autres.
    """

    def __init__(self, desk: Desk, parent: QWidget) -> None:
        super().__init__(parent)
        self.desk = desk
        self.root = parent
        self.spots: list[tuple[str, bool, QRect]] = []
        self.over: tuple[str, bool] | None = None  # la cible sous la souris
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Associer des boutons"))
        self.timer = QTimer(self, interval=200)
        self.timer.timeout.connect(self.refresh)
        desk.learned.connect(self._learned)
        self.hide()

    def _learned(self) -> None:
        if self.desk.learning:
            self.spots = []
            self.refresh()
            self.show()
            self.raise_()
            self.timer.start()
        else:
            self.timer.stop()
            self.hide()
        self.update()

    def refresh(self) -> None:
        """Suit la fenêtre : une autre vue, un autre onglet, une autre taille."""
        root = self.root
        spots = [
            (to, line, QRect(w.mapTo(root, QPoint(0, 0)) + r.topLeft(), r.size()))
            for to, line, w, r in self.desk.spots()
        ]
        if spots != self.spots or self.size() != root.size():
            self.spots = spots
            self.setGeometry(root.rect())
            area = QRegion()
            for _, _, r in spots:
                area = area.united(r)
            self.setMask(area)
            self.update()

    def spot_at(self, pos: QPoint) -> tuple[str, bool] | None:
        """Ce qu'on peut associer à cet endroit."""
        return next(((to, line) for to, line, r in self.spots if r.contains(pos)), None)

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if spot := self.spot_at(e.position().toPoint()):
            self.desk.arm(*spot)

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        spot = self.spot_at(e.position().toPoint())
        if spot != self.over:
            self.over = spot
            self.update()
            if spot and self.desk.armed is None:
                bound = self.desk.bound(*spot)
                name = label(*spot)
                self.desk.model.hint.emit(
                    tr("{name} : associé à {bound}", name=name, bound=bound)
                    if bound
                    else tr("{name} : clique, puis bouge un bouton de ton contrôleur", name=name)
                )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.over = None
        self.update()

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        blink = time.monotonic() % 0.8 < 0.5
        for to, line, r in self.spots:
            bound, armed = self.desk.bound(to, line), self.desk.armed == (to, line)
            box = QRectF(r).adjusted(1.5, 1.5, -1.5, -1.5)
            fill = th.mix(
                th.BG,
                th.SAND,
                0.75 if armed and blink else 0.3 if armed or bound else 0.12 if (to, line) == self.over else 0.0,
            )
            fill.setAlpha(238 if bound else 205 if armed else 95)
            g.setPen(QPen(th.TEXT if armed else th.SAND, 2.0 if armed else 1.2))
            g.setBrush(fill)
            g.drawRoundedRect(box, 5, 5)
            if bound:
                g.setPen(th.TEXT)
                g.setFont(th.font(10, True))
                g.drawText(box, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, bound)
        if self.desk.armed:
            QTimer.singleShot(150, self.update)


def _label(text: str, dim: bool = False, size: float = 12, bold: bool = False) -> QLabel:
    w = QLabel(text)
    w.setFont(th.font(size, bold))
    if dim:
        w.setObjectName("dim")
    return w


def _calm[W: QWidget](w: W) -> W:
    """Une liste ou un nombre qu'on survole en faisant défiler ne change pas sans qu'on l'ait choisi."""
    w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    w.wheelEvent = lambda e: e.ignore()  # type: ignore[method-assign]  # une sous-classe par sorte serait plus lourde
    return w


class Card(QFrame):
    """Un cadre titré du panneau MIDI."""

    def __init__(self, title: str, hint: str = "") -> None:
        super().__init__()
        self.setObjectName("card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(14, 10, 14, 12)
        self.box.setSpacing(7)
        head = QHBoxLayout()
        name = _label(title, size=13, bold=True)
        name.setStyleSheet(f"color: {th.SAND.name()}")
        head.addWidget(name)
        head.addStretch(1)
        self.head = head
        self.box.addLayout(head)
        if hint:
            text = _label(hint, dim=True, size=11)
            text.setWordWrap(True)
            self.box.addWidget(text)


class MidiPanel(QDialog):
    """Les appareils branchés, ce qu'ils jouent, ce qu'ils reçoivent, et les associations."""

    def __init__(self, desk: Desk, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.desk = desk
        self.setWindowTitle(tr("Appareils MIDI"))
        self.setStyleSheet(STYLE)
        self.setModal(False)
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.addWidget(scroll)
        self.body = QWidget()
        scroll.setWidget(self.body)
        rows = QVBoxLayout(self.body)
        rows.setContentsMargins(12, 12, 12, 12)
        rows.setSpacing(8)

        self.away = False  # caché le temps d'associer, pour laisser voir les boutons
        for card in (self._entries_card(), self._links_card(), self._outs_card(), self._clock_card()):
            rows.addWidget(card)
        rows.addStretch(1)

        self.lights: dict[str, QLabel] = {}
        self.filling = False
        self.shown_state: str | None = None
        desk.changed.connect(self.fill)
        desk.learned.connect(self.fill)
        desk.learned.connect(self._come_back)
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._live)
        self.fill()
        self.resize(720, 760)

    def _entries_card(self) -> Card:
        """Les claviers et contrôleurs branchés, et la force d'un accent."""
        card = Card(
            tr("Claviers et contrôleurs"),
            tr(
                "Branche un appareil : il apparaît ici tout seul. Les touches jouent l'instrument affiché, "
                "les pads (canal 10) jouent les seize pads. Au clavier, une basse sonne une octave plus bas."
            ),
        )
        self.entry_grid = QGridLayout()
        self.entry_grid.setHorizontalSpacing(10)
        self.entry_grid.setColumnStretch(3, 1)
        card.box.addLayout(self.entry_grid)
        row = QHBoxLayout()
        self.accent = _calm(QSpinBox())
        self.accent.setRange(1, 127)
        self.accent.setAccessibleName(tr("Force d'un accent"))
        self.accent.valueChanged.connect(lambda v: self._set("accent", v))
        for w in (_label(tr("Une touche frappée à")), self.accent, _label(tr("ou plus (sur 127) joue un accent"))):
            row.addWidget(w)
        row.addStretch(1)
        card.box.addLayout(row)
        return card

    def _links_card(self) -> Card:
        """Les boutons physiques associés à ceux de l'écran."""
        links = Card(
            tr("Boutons associés"),
            tr(
                "Sans rien associer : la molette de modulation mène au second son de l'instrument (ou ouvre son filtre), et les "
                "boutons 74 et 71 règlent son filtre et sa résonance."
            ),
        )
        self.learn = QPushButton(tr("Associer des boutons"))
        self.learn.setCheckable(True)
        self.learn.setAutoDefault(False)
        self.learn.clicked.connect(self._learn)
        links.head.addWidget(self.learn)
        self.link_box = QGridLayout()
        self.link_box.setHorizontalSpacing(14)
        self.link_box.setVerticalSpacing(3)
        self.link_box.setColumnStretch(1, 1)
        links.box.addLayout(self.link_box)
        return links

    def _outs_card(self) -> Card:
        """Les machines que joue chaque piste."""
        outs = Card(
            tr("Synthés et boîtes à rythmes"),
            tr(
                "Chaque piste peut aussi jouer une machine branchée. Pour n'entendre qu'elle, baisse le niveau de la "
                "piste dans la table de mixage ; couper la piste fait taire les deux."
            ),
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.outs: dict[int, tuple[QComboBox, QSpinBox]] = {}
        for i, t in enumerate(OUTS):
            port, channel = _calm(QComboBox()), _calm(QSpinBox())
            port.setMinimumWidth(170)
            port.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            port.setAccessibleName(tr("Machine jouée par {name}", name=OUT_NAMES[t]))
            channel.setRange(1, 16)
            channel.setPrefix(tr("canal "))
            channel.setAccessibleName(tr("Canal de {name}", name=OUT_NAMES[t]))
            port.currentIndexChanged.connect(lambda _i, t=t: self._out(t))
            channel.valueChanged.connect(lambda _v, t=t: self._out(t))
            self.outs[t] = port, channel
            at = 4 * (i % 2)
            grid.addWidget(_label(OUT_NAMES[t]), i // 2, at)
            grid.addWidget(port, i // 2, at + 1)
            grid.addWidget(channel, i // 2, at + 2)
            if at == 0:
                grid.setColumnMinimumWidth(3, 14)
        outs.box.addLayout(grid)
        row = QHBoxLayout()
        self.lead = _calm(QSpinBox())
        self.lead.setRange(-50, 50)
        self.lead.setSuffix(" ms")
        self.lead.setAccessibleName(tr("Avance des machines"))
        self.lead.valueChanged.connect(lambda v: self._set("lead", v))
        for w in (_label(tr("Leur parler")), self.lead, _label(tr("en avance, si elles répondent en retard"))):
            row.addWidget(w)
        row.addStretch(1)
        outs.box.addLayout(row)
        return outs

    def _clock_card(self) -> Card:
        """L'horloge suivie, et celles qu'on donne."""
        clock = Card(tr("Horloge"))
        row = QHBoxLayout()
        self.follow = _calm(QComboBox())
        self.follow.setMinimumWidth(220)
        self.follow.setAccessibleName(tr("Horloge suivie"))
        self.follow.currentIndexChanged.connect(self._follow)
        self.beat = _label("", dim=True)
        for w in (_label(tr("Braise suit")), self.follow, self.beat):
            row.addWidget(w)
        row.addStretch(1)
        clock.box.addLayout(row)
        self.clock_box = QVBoxLayout()
        self.clock_box.setSpacing(3)
        clock.box.addLayout(self.clock_box)
        return clock

    @override
    def showEvent(self, e: QShowEvent) -> None:
        self.fill()
        self.timer.start()
        super().showEvent(e)

    @override
    def hideEvent(self, e: QHideEvent) -> None:
        self.timer.stop()
        super().hideEvent(e)

    def _learn(self, on: bool) -> None:
        self.away = on
        self.desk.set_learning(on)
        if on:
            self.hide()

    def _come_back(self) -> None:
        if self.away and not self.desk.learning:
            self.away = False
            self.show()
            self.raise_()

    # --- ce que la main change ---
    def _set(self, key: str, value: object) -> None:
        if not self.filling and self.desk.settings[key] != value:
            self.desk.settings[key] = value
            self.desk.save()

    def _device(self, name: str, key: str, value: object) -> None:
        if not self.filling:
            self.desk.settings["devices"].setdefault(name, {"on": True, "plays": "shown"})[key] = value
            self.desk.save()

    def _endless(self, link: dict, on: bool) -> None:
        link["endless"] = on
        self.desk.save()

    def _out(self, track: int) -> None:
        if not self.filling:
            port, channel = self.outs[track]
            self.desk.settings["outs"][str(track)] = {"port": port.currentData(), "channel": channel.value()}
            self.desk.save()

    def _follow(self, _i: int) -> None:
        self._set("follow", self.follow.currentData())

    def _clock(self, name: str, on: bool) -> None:
        if not self.filling:
            self.desk.settings["clock_to"] = [n for n in self.desk.settings["clock_to"] if n != name] + (
                [name] if on else []
            )
            self.desk.save()

    # --- ce que montre le panneau ---
    @staticmethod
    def _choices(box: QComboBox, none: str, names: list[str], now: str | None) -> None:
        """Un appareil choisi puis débranché reste écrit : il reprendra son rôle en revenant."""
        box.clear()
        box.addItem(none, None)
        for n in names:
            box.addItem(n, n)
        if now and now not in names:
            box.addItem(tr("{now} (débranché)", now=now), now)
        box.setCurrentIndex(max(0, box.findData(now)))

    @staticmethod
    def _empty(layout: QLayout) -> None:
        while (item := layout.takeAt(0)) is not None:
            if w := item.widget():
                w.hide()
                w.deleteLater()
            elif inner := item.layout():
                MidiPanel._empty(inner)

    def fill(self) -> None:
        """Remet tout à jour, seulement si quelque chose a changé : une liste ouverte ne se referme pas toute seule."""
        d = self.desk
        state = repr((d.settings, d.inputs, d.outputs, d.refused, d.error, d.stuck, d.learning))
        self._beat()
        if state == self.shown_state:
            return
        self.shown_state, self.filling = state, True
        s = d.settings
        self._fill_entries()
        self.accent.setValue(s["accent"])
        self.lead.setValue(s["lead"])
        for t, (port, channel) in self.outs.items():
            now = s["outs"][str(t)]
            self._choices(port, tr("aucune machine"), d.outputs, now["port"])
            channel.setValue(now["channel"])
        self._choices(self.follow, tr("sa propre horloge"), list(d.inputs), s["follow"])
        self._fill_clocks()
        self._empty(self.link_box)
        for i, link in enumerate(s["links"]):
            self._link(i, link)
        if not s["links"]:
            self.link_box.addWidget(_label(tr("Aucune association pour l'instant."), dim=True), 0, 0, 1, 4)
        self.learn.setChecked(d.learning)
        self.learn.setText(tr("Terminer") if d.learning else tr("Associer des boutons"))
        self.filling = False
        self._live()

    def _fill_entries(self) -> None:
        """Une ligne par appareil : s'il est écouté, ce qu'il joue, ce qu'il vient de faire."""
        d = self.desk
        self._empty(self.entry_grid)
        self.lights.clear()
        if d.error:
            row = QHBoxLayout()
            row.addWidget(_label(d.error), 1)
            if d.stuck:
                again = QPushButton(tr("Réessayer"))
                again.setAutoDefault(False)
                again.clicked.connect(d.revive)
                row.addWidget(again)
            self.entry_grid.addLayout(row, len(d.inputs), 0, 1, 4)
        elif not d.inputs:
            self.entry_grid.addWidget(_label(tr("Aucun clavier ni contrôleur branché."), dim=True), 0, 0, 1, 4)
        for i, name in enumerate(d.inputs):
            saved = d.settings["devices"].get(name, {"on": True, "plays": "shown"})
            on = QCheckBox(name)
            on.setChecked(saved["on"])
            on.toggled.connect(lambda v, n=name: self._device(n, "on", v))
            plays = _calm(QComboBox())
            plays.setAccessibleName(tr("Ce que joue {name}", name=name))
            for key, text in PLAYS.items():
                plays.addItem(text, key)
            plays.setCurrentIndex(max(0, plays.findData(saved["plays"])))
            plays.setEnabled(saved["on"])
            plays.currentIndexChanged.connect(lambda _i, n=name, w=plays: self._device(n, "plays", w.currentData()))
            light = _label("", dim=True, size=11)
            light.setMinimumWidth(190)
            self.lights[name] = light
            for column, w in enumerate((on, _label(tr("joue"), dim=True), plays, light)):
                self.entry_grid.addWidget(w, i, column)

    def _fill_clocks(self) -> None:
        """Une case par machine à qui donner l'horloge ; celles qu'on a débranchées restent écrites."""
        d = self.desk
        wanted = d.settings["clock_to"]
        self._empty(self.clock_box)
        names = d.outputs + [n for n in wanted if n not in d.outputs]
        for name in names:
            box = QCheckBox(
                tr("Envoyer l'horloge, le départ et l'arrêt à {name}", name=name)
                if name in d.outputs
                else tr("Envoyer l'horloge, le départ et l'arrêt à {name} (débranché)", name=name)
            )
            box.setChecked(name in wanted)
            box.toggled.connect(lambda v, n=name: self._clock(n, v))
            self.clock_box.addWidget(box)
        if not names:
            self.clock_box.addWidget(_label(tr("Aucune machine à qui l'envoyer."), dim=True))

    def _link(self, i: int, link: dict) -> None:
        what = (
            tr("touche {note}", note=note_name(link["number"]))
            if link["kind"] == "note"
            else tr("bouton {number}", number=link["number"])
        )
        self.link_box.addWidget(_label(f"{link['device']}, {what}", dim=True), i, 0)
        self.link_box.addWidget(_label(label(link["to"], link["line"])), i, 1)
        if link["kind"] == "cc" and (not link["to"].startswith("do:") or self.desk.slides(link["to"])):
            endless = QCheckBox(tr("sans fin"))
            endless.setToolTip(
                tr("À cocher si ce bouton tourne sans butée et envoie des pas (1 et 127) au lieu d'une position")
            )
            endless.setChecked(link["endless"])
            endless.toggled.connect(lambda v: self._endless(link, v))
            self.link_box.addWidget(endless, i, 2)
        off = QPushButton(tr("Oublier"))
        off.setAutoDefault(False)
        off.clicked.connect(lambda: self.desk.forget(link))
        self.link_box.addWidget(off, i, 3)

    def _beat(self) -> None:
        d = self.desk
        text = (
            ""
            if d.settings["follow"] is None
            else comma(f"{d.tempo:.1f} BPM")
            if d.tempo
            else tr("en attente de son horloge")
        )
        if text != self.beat.text():
            self.beat.setText(text)

    def _live(self) -> None:
        """Montre ce que chaque appareil vient de faire : de quoi vérifier un branchement d'un coup d'œil."""
        now = time.perf_counter()
        for name, w in self.lights.items():
            if name in self.desk.refused:
                text, fresh = tr("pris par une autre application"), False
            else:
                t, text = self.desk.heard.get(name, (0.0, ""))
                fresh = now - t < 0.3
            w.setText(text)
            w.setStyleSheet(f"color: {(th.EMBER if fresh else th.DIM).name()}")
