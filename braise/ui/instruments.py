"""Les cadres des instruments en vues Motif et Morceau : la batterie, les basses, les synthés, et les effets communs."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from .. import params as p
from ..words import tr
from . import theme as th
from .buttons import Tag
from .grids import DrumGrid, NoteGrid
from .kick_view import KickPanel
from .knobs import Choice, Knob
from .machine_view import MachineBox, MachineSwitch, WiresPanel, wires_tag
from .model import Model
from .panels import Panel, add_tools, bare, caption, group, row_of
from .sounds_view import GoalButton, SoundButton

MIDDLE = Qt.AlignmentFlag.AlignHCenter


class DrumPanel(Panel):
    """La batterie : sa grille, et les boutons de chaque instrument au bout de sa rangée."""

    def __init__(self, model: Model, tabs: QWidget, window: QWidget) -> None:
        super().__init__(tabs, th.EMBER)
        self.kick = KickPanel(model, window)
        more = Tag(
            model,
            tr("Kick +"),
            tr("La suite des boutons du kick : plongeon, clic, tenue, grain"),
            th.EMBER,
            self.kick.used,
        )
        more.clicked.connect(lambda: self.kick.open_under(more))
        add_tools(self, model, range(p.N_DRUMS), None, SoundButton(model, 0, th.EMBER), more)
        body = QHBoxLayout()
        body.setSpacing(4)
        self.grid = DrumGrid(model)
        body.addWidget(self.grid, 1)
        for k, name in enumerate((tr("Accord"), tr("Durée"), tr("Timbre"), tr("Niveau"), tr("Écho"), tr("Réverb"))):
            label = caption(name, 10)
            label.setFixedWidth(38)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.head.addWidget(label)
            column = QVBoxLayout()
            column.setSpacing(0)
            for d in range(p.N_DRUMS):
                column.addWidget(Knob(model, p.DRUM0 + d * p.D_STRIDE + k, th.EMBER, label=False))
            body.addLayout(column)
        self.head.setSpacing(4)
        self.box.addLayout(body)


class EffectsPanel(Panel):
    """L'écho, la réverbération et la sortie, que toutes les pistes partagent."""

    def __init__(self, model: Model) -> None:
        super().__init__(tr("Effets"), th.SAND)
        self.head.addStretch(1)
        rows: tuple[tuple[str, list[QWidget], tuple[int, ...]], ...] = (
            (tr("Écho"), [Choice(model, p.F_DDIV, th.SAND, width=70)], (p.F_DFB, p.F_DTONE)),
            (tr("Réverbération"), [], (p.F_RTIME, p.F_RTONE)),
            (tr("Général"), [], (p.F_DUCK, p.F_DRIVE, p.F_MASTER)),
        )
        for title, first, ids in rows:
            self.box.addWidget(group(title, [*first, *(Knob(model, i, th.SAND) for i in ids)], left=True))
        self.box.addStretch(1)
        self.setFixedWidth(196)


class BassPanel(Panel):
    """Une basse : ses boutons, ses deux sons, ses notes."""

    def __init__(self, model: Model, track: int, tabs: QWidget) -> None:
        super().__init__(tabs, th.MOSS)
        off = p.offset(track)
        add_tools(self, model, (track,), th.MOSS)
        row = row_of(
            [
                Choice(model, off + p.B_WAVE, th.MOSS, tr("Onde"), 50),
                *(Knob(model, off + i, th.MOSS) for i in (p.B_TUNE, p.B_CUT, p.B_RES, p.B_ENV, p.B_DEC)),
            ]
        )
        row.addWidget(Knob(model, p.morph_of(track), th.MOSS), 0, MIDDLE)
        row.addSpacing(8)
        self.box.addLayout(row)
        row = row_of(
            [
                SoundButton(model, track, th.MOSS, (50, 56)),
                *(Knob(model, off + i, th.MOSS) for i in (p.B_ACC, p.B_DRIVE, p.B_LEVEL, p.B_DELAY, p.B_REVERB)),
            ]
        )
        row.addWidget(GoalButton(model, track, th.MOSS, (62, 56)))
        self.box.addLayout(row)
        self.notes = NoteGrid(model, track, th.MOSS)
        self.box.addWidget(self.notes, 1)
        self.box.addStretch(0)  # ne sert que lorsque les notes sont cachées


class SynthPanel(Panel):
    """Un synthé : deux pages de boutons, l'épaisseur et la sortie à droite, puis ses notes."""

    def __init__(self, model: Model, track: int, tabs: QWidget, wires_of: Callable[[int], WiresPanel]) -> None:
        super().__init__(tabs, th.IRIS)
        self.model, self.track, self.off = model, track, p.offset(track)
        add_tools(self, model, (track,), th.IRIS, SoundButton(model, track, th.IRIS))
        pages, first, second = QStackedWidget(), QWidget(), QWidget()
        for w in (first, second):
            pages.addWidget(w)
        self.more = Tag(
            model,
            tr("Mouvement"),
            tr("Les autres réglages : l'ondulation, l'arpège et le fondu vers un second son"),
            th.IRIS,
            lit=lambda: pages.currentIndex() == 1,
        )
        self.more.clicked.connect(lambda: pages.setCurrentIndex(1 - pages.currentIndex()))
        self.head.addWidget(self.more)
        self.head.addWidget(wires_tag(model, track, wires_of))
        self.source = self._first_page(first)
        self._second_page(second)
        knobs = QHBoxLayout()
        knobs.addWidget(pages, 1)
        self._sides(knobs)
        self.box.addLayout(knobs)
        self.notes = NoteGrid(model, track, th.IRIS)
        self.box.addWidget(self.notes, 1)
        self.box.addStretch(0)

    def _knobs(self, *ids: int) -> list[Knob]:
        return [Knob(self.model, self.off + i, th.IRIS) for i in ids]

    def _choice(self, i: int, title: str, width: int) -> Choice:
        return Choice(self.model, self.off + i, th.IRIS, title, width)

    def _first_page(self, page: QWidget) -> MachineBox:
        """Le son : les oscillateurs ou la machine choisie, le filtre, les enveloppes, la modulation et le jeu."""
        k, c = self._knobs, self._choice
        rows = QVBoxLayout(page)
        bare(rows, 6)
        own, other = QWidget(), QWidget()
        five = [Knob(self.model, i, th.IRIS) for i in p.knobs_of(self.track, 1)]
        waves = [c(p.S_WAVE1, tr("Osc 1"), 54), c(p.S_WAVE2, tr("Osc 2"), 54), *k(p.S_SEMI, p.S_FINE, p.S_PW)]
        for w, things in ((own, waves), (other, five)):
            line = QHBoxLayout(w)
            bare(line, 2)
            for x in things:
                line.addWidget(x)
            line.addStretch(1)
        mixed, waved = k(p.S_LEV1, p.S_LEV2, p.S_SUB, p.S_NOISE), k(p.S_LRATE, p.S_LCUT, p.S_LPIT, p.S_LPW)
        source = MachineBox(self.model, self.track, own, other, five, waved[3], mixed[:2])
        sound = (
            group(MachineSwitch(self.model, self.track, 14), [source]),
            group(tr("Mélange"), mixed),
            group(tr("Filtre"), [c(p.S_FTYPE, "", 138), *k(p.S_CUT, p.S_RES, p.S_ENV)]),
        )
        shape = (
            group(tr("Env. filtre"), k(p.S_FA, p.S_FD, p.S_FS, p.S_FR)),
            group(tr("Env. volume"), k(p.S_AA, p.S_AD, p.S_AS, p.S_AR)),
            group(tr("Modulation (LFO)"), waved),
            group(tr("Jeu"), k(p.S_KEY, p.S_BRUTE, p.S_GLIDE, p.S_GATE)),
        )
        for groups in (sound, shape):
            rows.addLayout(row_of(groups, 10))
        rows.addStretch(1)
        return source

    def _second_page(self, page: QWidget) -> None:
        """Le mouvement : la forme de l'ondulation, l'arpège, le fondu vers un second son."""
        k, c = self._knobs, self._choice
        rows = QVBoxLayout(page)
        bare(rows, 6)
        wave = group(
            tr("Ondulation (LFO) : forme, calage au tempo"),
            [c(p.S_LSHAPE, "", 110), c(p.S_LSYNC, "", 160), *k(p.S_LVOL)],
        )
        arp = group(
            tr("Arpège : sens, vitesse, octaves"), [c(p.S_ARP, "", 118), c(p.S_ARATE, "", 90), c(p.S_AOCT, "", 30)]
        )
        goal = group(
            tr("Fondu vers un second son"),
            [*k(p.morph_of(self.track) - self.off), GoalButton(self.model, self.track, th.IRIS, (110, 20))],
        )
        rows.addLayout(row_of([wave], 10))
        rows.addLayout(row_of([arp, goal], 10))
        rows.addStretch(1)

    def _sides(self, knobs: QHBoxLayout) -> None:
        """À droite, sur les deux pages : l'épaisseur, puis le niveau et les effets."""
        thick, out = QVBoxLayout(), QVBoxLayout()
        for column in (thick, out):
            column.setSpacing(0)
        for x in (self._choice(p.S_VOICES, tr("Voix"), 48), *self._knobs(p.S_WIDTH, p.S_CHORUS)):
            thick.addWidget(x, 0, MIDDLE)
        for x in self._knobs(p.S_LEVEL, p.S_DELAY, p.S_REVERB):
            out.addWidget(x)
        for column in (thick, out):
            column.addStretch(1)
            knobs.addLayout(column)
