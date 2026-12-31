"""Le cadre des pads : les seize pads, le son importé que porte chacun, et la grille de leurs coups."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path

from PySide6.QtCore import QEventLoop, QPoint, Qt, Signal
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QMenu, QMessageBox, QVBoxLayout, QWidget

from .. import APP_NAME
from .. import params as p
from ..pads import FORMATS, MAX_SECONDS
from ..places import CMD
from ..words import tr
from . import theme as th
from .buttons import Switch, Tag, TrackMute
from .canvas import entry
from .keymap import pad_rows
from .knobs import Choice, Knob
from .model import Model
from .pads_view import PadBoard, PadGrid, PadSetup, Waveform
from .panels import Panel, bare, caption, keys_tag, row_of
from .sampling import times
from .sounds_view import SoundButton
from .take_board import TakePanel

KNOBS = (  # les réglages d'un son importé, en deux rangées
    (p.A_TUNE, p.A_START, p.A_END, p.A_DECAY, p.A_CUT, p.A_LEVEL),
    (p.A_PAN, p.A_DELAY, p.A_REVERB, p.A_MODE, p.A_GROUP),
)
CHOICES = {p.A_MODE: 66, p.A_GROUP: 82}  # ceux qui se choisissent dans une liste, et leur largeur


class PadPanel(Panel):
    """Les pads. `repeat` dit la répétition choisie, `folder` le dossier où chercher des sons."""

    repeat_chosen = Signal(int)

    def __init__(self, model: Model, tabs: QWidget, repeat: Callable[[], int], folder: Callable[[], Path]) -> None:
        super().__init__(tabs, th.SAND)
        self.model, self.folder = model, folder
        self._fill_head(repeat)
        self.board, self.setup, self.grid = PadBoard(model), PadSetup(model), PadGrid(model)
        self.wave = Waveform(model)
        for source in (self.board, self.wave):
            source.wants_sound.connect(self.ask_sounds)
            source.dropped.connect(lambda i, paths: self.import_sounds(paths, i))
        self.knobs: list[tuple[Knob | Choice, int]] = []
        self.takes: TakePanel | None = None  # fait la première fois qu'on l'ouvre
        self.taking = False
        self.sampler = self._sampler()
        body = QHBoxLayout()
        body.setSpacing(12)
        for w in (self.board, self.setup, self.sampler):
            body.addWidget(w)
        body.addWidget(self.grid, 1)
        self.box.addLayout(body, 1)

    def _fill_head(self, repeat: Callable[[], int]) -> None:
        m = self.model
        banks = Switch(
            m,
            (tr("Sons de Braise"), tr("Mes sons")),
            tr("Deux jeux de seize pads : les sons de Braise, ou les tiens"),
            lambda: m.bank,
            size=(96, 22),
        )
        banks.chosen.connect(m.show_bank)
        m.pads_changed.connect(banks.update)
        self.mute = TrackMute(m, p.T_PADS)
        hint = tr("Seize touches jouent les pads : {rows}   (Tab pour changer)", rows=pad_rows())
        again = Switch(
            m,
            (tr("Non"), "1/4", "1/8", "1/16"),
            tr("Pendant la lecture, un pad tenu rejoue tout seul, calé sur le tempo"),
            repeat,
            size=(36, 22),
        )
        again.chosen.connect(self.repeat_chosen)
        wipe = Tag(
            m,
            tr("Vider le pad"),
            tr("Enlever tous les coups du pad choisi dans ce motif   ({cmd}+Z pour revenir)", cmd=CMD),
        )
        wipe.clicked.connect(lambda: m.clear_pad(m.pad))
        for w in (banks, keys_tag(m, p.T_PADS, th.SAND, hint), self.mute):
            self.head.addWidget(w)
        self.head.addSpacing(8)
        for w in (caption(tr("Répéter"), 11), again):
            self.head.addWidget(w)
        self.head.addStretch(1)
        for w in (*self._gatherers(), SoundButton(m, p.T_PADS, th.SAND), wipe):
            self.head.addWidget(w)

    def _gatherers(self) -> tuple[Tag, Tag]:
        """D'où vient un son : d'un fichier, ou de ce que Braise vient de jouer."""
        m = self.model
        self.ask = Tag(
            m, tr("Importer..."), tr("Choisir un ou plusieurs fichiers audio ; les suivants vont sur les pads vides")
        )
        self.ask.clicked.connect(lambda: self.ask_sounds(m.pad))
        self.again = Tag(
            m,
            tr("Reprendre..."),
            tr("Mettre sur un pad ce qui vient de jouer, ou ce qui entre par le micro   ({cmd}+P)", cmd=CMD),
            th.ALERT,
            lit=lambda: m.sampling.take is not None,
        )
        self.again.clicked.connect(self.show_takes)
        return self.ask, self.again

    def show_takes(self) -> None:
        """Ouvre le tableau des prises sous son bouton."""
        if self.takes is None:
            self.takes = TakePanel(self.model, self)
        self.takes.open_under(self.again)

    def tick(self) -> None:
        """À chaque tour de l'écran : le tableau des prises, s'il est ouvert, et l'enregistrement en cours."""
        if self.takes is not None and self.takes.isVisible():
            self.takes.board.tick()
        if (on := self.model.sampling.take is not None) != self.taking:
            self.taking = on
            self.again.update()

    def _sampler(self) -> QWidget:
        """Le son importé du pad choisi : sa forme, ses réglages, et de quoi en changer."""
        m = self.model
        sampler = QWidget()
        sampler.setFixedWidth(306)
        box = QVBoxLayout(sampler)
        bare(box, 4)
        box.addWidget(self.wave, 1)
        for ids in KNOBS:
            row: list[Knob | Choice] = [
                Choice(m, p.PAD0 + k, th.SAND, p.PARAMS[p.PAD0 + k].label, CHOICES[k])
                if k in CHOICES
                else Knob(m, p.PAD0 + k, th.SAND)
                for k in ids
            ]
            self.knobs += zip(row, ids, strict=True)
            box.addLayout(row_of(row, 4 if p.A_MODE in ids else 0))
        cut = Tag(m, tr("Découper"), tr("Un morceau par pad libre : en parts égales, ou à chaque attaque"))
        cut.clicked.connect(lambda: self._open(cut, self.cut_menu()))
        turn = Tag(m, tr("Retourner"), tr("Jouer ce son à l'envers ; une seconde fois : à l'endroit"))
        turn.clicked.connect(lambda: m.sampling.turn_round(m.pad))
        fit = Tag(
            m,
            tr("Caler au tempo"),
            tr("Faire durer une boucle un nombre rond de temps : en l'étirant, ou comme un disque"),
        )
        fit.clicked.connect(lambda: self._open(fit, self.tempo_menu()))
        drop = Tag(m, tr("Enlever"), tr("Enlever le son de ce pad   ({cmd}+Z pour revenir)", cmd=CMD))
        drop.clicked.connect(lambda: m.remove_sound(m.pad))
        box.addLayout(row_of((cut, turn, fit, drop), 4))
        return sampler

    # --- travailler le son du pad choisi ---
    def _open(self, tag: Tag, menu: QMenu) -> None:
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(tag.mapToGlobal(QPoint(0, tag.height() + 4)))

    def cut_menu(self) -> QMenu:
        """En combien de morceaux, et s'ils vont dans le motif."""
        m, q, menu = self.model, self.model.sampling, QMenu(self)
        for n in (4, 8, 16):
            entry(menu, tr("En {n}", n=n), partial(q.cut, m.pad, n))
        entry(menu, tr("À chaque attaque"), partial(q.cut, m.pad))
        menu.addSeparator()
        entry(menu, tr("Poser les morceaux dans le motif"), lambda: setattr(q, "placing", not q.placing), q.placing)
        return menu

    def tempo_menu(self) -> QMenu:
        """Étirer sur quelle durée, ou changer la vitesse."""
        m, q, menu = self.model, self.model.sampling, QMenu(self)
        for goal in q.goals(m.pad):
            entry(menu, tr("Étirer sur {times}, à la même hauteur", times=times(goal)), partial(q.stretch, m.pad, goal))
        menu.addSeparator()
        entry(menu, tr("Comme un disque : la hauteur change aussi"), lambda: m.hint.emit(m.fit_to_tempo(m.pad)))
        return menu

    def follow_pad(self) -> None:
        """Un autre pad ou un autre jeu est choisi : les réglages montrés sont les siens."""
        m = self.model
        self.setup.setVisible(m.bank == 0)
        self.sampler.setVisible(m.bank == 1)
        for w in (self.mute, self.ask, self.again):
            w.setVisible(m.bank == 1)
        for x, k in self.knobs:
            x.bind(p.PAD0 + m.pad * p.PAD_STRIDE + k)

    # --- importer des sons ---
    def ask_sounds(self, i: int) -> None:
        """Demande des fichiers audio, le premier pour ce pad."""
        names, _ = QFileDialog.getOpenFileNames(
            self.window(),
            tr("Importer des sons"),
            str(self.folder()),
            f"{tr('Sons')} ({' '.join(f'*.{x}' for x in FORMATS)})",
        )
        if names:
            self.import_sounds([Path(n) for n in names], i)

    def ask_for_a_free_pad(self) -> None:
        """La même demande, venue du menu : pour le pad choisi s'il est vide, sinon le premier qui l'est."""
        m = self.model
        m.show_bank(1)
        empty = [i for i in range(p.N_PADS) if m.pads.sounds[i] is None]
        self.ask_sounds(m.pad if m.pad in empty or not empty else empty[0])

    def import_sounds(self, paths: list[Path], i: int) -> None:
        """Pose ces fichiers sur les pads, et dit ce qui a coincé."""
        m = self.model
        m.hint.emit(tr("Import en cours..."))
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        problems = m.import_sounds(paths, i)
        sound = m.pads.sounds[i]
        if problems:
            said = tr("Certains sons n'ont pas été importés :\n\n") + "\n".join(problems[:12])
            QMessageBox.warning(self.window(), APP_NAME, said)
        elif sound:
            said = tr("Importé : {name}", name=sound.name)
            if sound.seconds >= MAX_SECONDS:
                said += tr(". Seules les {n} premières secondes sont gardées", n=MAX_SECONDS)
            m.hint.emit(tr("{n} sons importés", n=len(paths)) if len(paths) > 1 else said)
