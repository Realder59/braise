"""La vue Live : une grille de seize sur seize, un instrument à sculpter, et tout ce qui se tient autour."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget

from .. import params as p
from .. import project
from ..places import CMD, WINDOWS
from ..words import tr
from . import keys
from . import theme as th
from .buttons import GroupPad, PressTag, Switch, Tag
from .canvas import row_color
from .ground_board import GroundBoard
from .keymap import KEY_ERASE, KEY_GESTURES
from .launch_board import LaunchBoard
from .live_grid import GROUND, LAUNCH, LINES, MODES, PADS, WRITE, KeyStrip, KeyTag, LiveGrid
from .live_view import FilterPad, MuteBoard, Pair, PatternTiles, StageBoard
from .machine_view import MacroBoard, WiresPanel
from .mixer_view import mix_of
from .model import Model
from .panels import Panel, bare, row_of
from .partner_board import PartnerBoard
from .sculpt_view import SMALL, BigKnob, Sculptor
from .steps_view import PageTabs
from .take_board import TakeBoard


class LivePage(QWidget):
    """La vue Live. `repeat` dit la répétition choisie, `wires_of` ouvre les modulations d'un synthé."""

    pattern_chosen = Signal(int)
    repeat_chosen = Signal(int)

    def __init__(self, model: Model, repeat: Callable[[], int], wires_of: Callable[[int], WiresPanel]) -> None:
        super().__init__()
        self.model, self.engine, self.repeat = model, model.engine, repeat
        self.active = False  # la vue est à l'écran
        self.patient = False  # un motif lancé attend la fin de l'autre
        self.later = False  # les coupures attendent la prochaine mesure
        self.mode = 0  # ce que faisaient les seize touches
        self.sixteen = LiveGrid(model)
        self.keys16 = KeyStrip(model, self.sixteen)
        self.clips = LaunchBoard(model)
        self.sculptor = Sculptor(model, LINES, wires_of)
        self.stage, self.filter, self.macros = StageBoard(model), FilterPad(model), MacroBoard(model)
        self.floor = GroundBoard(model, lambda: self.later, lambda: self.sixteen.mode == GROUND)
        self.takes, self.partner = TakeBoard(model), PartnerBoard(model)
        self.line_name = QLabel()
        self.line_strip: list[tuple[BigKnob, int]] = []  # la tranche de l'instrument affiché
        self.knobs: list[BigKnob] = []  # ceux qui bougent d'eux-mêmes
        rows = QVBoxLayout(self)
        bare(rows, 8)
        rows.addWidget(self._launcher())
        middle = QHBoxLayout()
        middle.setSpacing(8)
        middle.addWidget(self._board(), 52)
        middle.addWidget(self._instrument(), 48)
        rows.addLayout(middle, 1)
        rows.addLayout(self._bottom())
        self.sixteen.changed.connect(self._changed)
        self.hide()
        self._changed()

    # --- en haut : quels motifs, quelles pistes ---
    def _launcher(self) -> Panel:
        m = self.model
        self.tiles = PatternTiles(m)
        self.tiles.chosen.connect(self.pattern_chosen)
        self.mutes = MuteBoard(m, lambda: self.later)
        launch = Pair(
            m,
            (tr("À la mesure"), tr("À la fin")),
            tr("Un motif lancé prend la suite à la prochaine mesure, ou quand l'autre a fini son tour"),
            lambda: int(self.patient),
            th.EMBER,
            74,
        )
        launch.chosen.connect(self.set_patient)
        when = Pair(
            m,
            (tr("De suite"), tr("À la mesure")),
            tr("Coupures, transpositions et sol s'entendent aussitôt, ou pile sur la prochaine mesure"),
            lambda: int(self.later),
            th.TEXT,
            74,
        )
        when.chosen.connect(self.set_later)
        self.groups = GroupPad(m, (70, 46))
        strip = Panel(self.groups, th.EMBER)
        strip.box.setContentsMargins(10, 8, 10, 8)
        strip.head.addWidget(self.tiles, 8)
        strip.head.addWidget(launch)
        strip.head.addSpacing(8)
        strip.head.addWidget(self.mutes, 14)
        strip.head.addWidget(when)
        return strip

    def set_later(self, i: int) -> None:
        """Coupures, transpositions et sol : tout de suite (0), ou à la prochaine mesure (1)."""
        self.later = self.sixteen.later = bool(i)

    def set_patient(self, i: int) -> None:
        """Un motif lancé prend la suite à la mesure (0), ou quand l'autre a fini son tour (1)."""
        self.patient = self.engine.patient = bool(i)

    # --- au milieu, à gauche : la grille ---
    def _board(self) -> Panel:
        m = self.model
        self.faces = Switch(
            m,
            (tr("Notes"), tr("Pistes"), tr("Pads")),
            tr("Les seize rangées : la gamme de l'instrument, tout le motif, ou les seize pads   (Tab)"),
            lambda: None if self.sixteen.mode == LAUNCH else self.sixteen.face,
            size=(50, 22),
            color=th.TEXT,
        )
        self.faces.chosen.connect(self.show_face)
        self.key_tag = KeyTag(m, self.sixteen)
        self.bank = Switch(
            m,
            ("Braise", tr("Mes sons§court")),
            tr("Deux jeux de seize pads : les sons de Braise, ou les tiens"),
            lambda: m.bank,
            size=(59, 22),
        )
        self.bank.chosen.connect(m.show_bank)
        self.tabs = PageTabs(m)
        self._board_tags()
        again = Switch(
            m,
            (tr("Non"), "1/4", "1/8", "1/16"),
            tr("En mode Jouer, une touche tenue rejoue toute seule, calée sur le tempo"),
            self.repeat,
            size=(32, 22),
        )
        again.chosen.connect(self.repeat_chosen)
        self.modes = Switch(
            m,
            [f"{name}   {keys.letter(key)}" for name, key in zip(MODES, keys.MODES, strict=True)],
            tr(
                "Ce que font les seize touches {high} et {low}",
                high=keys.row(keys.SIXTEEN[:8]),
                low=keys.row(keys.SIXTEEN[8:]),
            ),
            lambda: self.sixteen.mode,
            size=(88, 22),
            color=th.TEXT,
        )
        self.modes.chosen.connect(self.sixteen.set_mode)
        board = Panel(self.faces, th.TEXT)
        for w in (self.key_tag, self.bank, self.tabs, self.follow, self.gather):
            board.head.addWidget(w)
        board.head.addStretch(1)
        board.head.addWidget(again)
        board.box.addWidget(self.modes)
        board.box.addWidget(self.keys16)
        self.grids = QStackedWidget()
        for page in (self.sixteen, self.clips):
            self.grids.addWidget(page)
        self.clips.chosen.connect(self.pattern_chosen)
        self.clips.changed.connect(self.keys16.update)
        board.box.addWidget(self.grids, 1)
        return board

    def _board_tags(self) -> None:
        """« Suivre », pour la grille ; « Tous ensemble », pour le tableau des pistes."""
        m = self.model
        self.follow = Tag(
            m, tr("Suivre"), tr("Pendant la lecture, montrer la mesure qui joue"), th.EMBER, lit=lambda: m.follow
        )
        self.follow.clicked.connect(self._toggle_follow)
        m.page_changed.connect(self.follow.update)
        self.gather = Tag(
            m,
            tr("Tous ensemble"),
            tr("Les pistes lancées à part suivent de nouveau les autres, à la prochaine mesure   (Échap)"),
            th.EMBER,
            lit=lambda: bool(self.engine.apart),
        )
        self.gather.clicked.connect(lambda: m.launch.gather())

    def show_face(self, face: int) -> None:
        """Montre la grille sous cet angle, à la place du tableau des pistes s'il y était."""
        if self.sixteen.mode == LAUNCH:
            self.sixteen.set_mode(WRITE)
        self.sixteen.set_face(face)

    def _toggle_follow(self) -> None:
        self.model.follow = not self.model.follow
        self.model.page_changed.emit()

    # --- au milieu, à droite : l'instrument ---
    def _instrument(self) -> Panel:
        m = self.model
        self.lines = Switch(
            m,
            (tr("Basse 1"), tr("Basse 2"), tr("Synthé 1"), tr("Synthé 2")),
            tr("L'instrument à sculpter, celui de la grille   (flèches gauche et droite)"),
            lambda: LINES.index(self.sixteen.track),
            size=(55, 22),
            color=th.TEXT,
        )
        self.lines.chosen.connect(lambda i: self.sixteen.set_track(LINES[i]))
        said = tr(
            "Tourne un bouton pendant la lecture : son mouvement se répète à chaque tour du motif   (touche {key})",
            key=keys.letter(KEY_GESTURES),
        )
        self.loop_tag = Tag(m, tr("Boucler mes gestes"), said, th.ALERT, lit=lambda: m.looping)
        self.loop_tag.clicked.connect(self.toggle_gestures)
        said = tr(
            "Arrêter tous les gestes de ce motif   (touche {key} ; clic droit sur un bouton : le sien seulement)",
            key=keys.letter(KEY_ERASE),
        )
        self.wipe_tag = Tag(m, tr("Effacer"), said)
        self.wipe_tag.clicked.connect(self.clear_gestures)
        said = tr("Retrouver le son de départ de cet instrument, gestes effacés   ({cmd}+Z pour annuler)", cmd=CMD)
        back = Tag(m, tr("Revenir"), said)
        back.clicked.connect(lambda: m.go_back(self.sixteen.track))
        self.press_tag = PressTag(m)
        self.press_tag.changed.connect(self._set_pressing)
        self.press_tag.setVisible(not WINDOWS)
        body = Panel(self.lines, th.TEXT)
        body.head.addStretch(1)
        for w in (self.press_tag, self.loop_tag, self.wipe_tag, back):
            body.head.addWidget(w)
        body.box.addWidget(self.sculptor, 1)
        return body

    # --- en bas : ce qu'on tient, ce qu'on dose ---
    def _bottom(self) -> QHBoxLayout:
        m = self.model
        self.stage_pages = QStackedWidget()
        self.stage_faces = Switch(
            m,
            (tr("Effets de scène"), tr("Le sol"), tr("Reprendre"), tr("Partenaire")),
            tr(
                "Les effets qu'on tient, l'accord qui change sous la note   (touche {key}), ce qui vient de jouer "
                "à remettre sur un pad   ({cmd}+P), ou une 303 qui répond à la tienne   ({cmd}+T)",
                key=keys.letter(keys.MODES[GROUND]),
                cmd=CMD,
            ),
            lambda: self.stage_pages.currentIndex(),
            size=(80, 22),
            color=th.IRIS,
        )
        self.stage_faces.chosen.connect(self.stage_pages.setCurrentIndex)
        stage = Panel(self.stage_faces, th.IRIS)
        for board in (self.stage, self.floor, self.takes, self.partner):
            self.stage_pages.addWidget(board)
        stage.box.addWidget(self.stage_pages, 1)
        sweep = Panel(tr("Filtre général"), th.SAND)
        keep = Tag(
            m,
            tr("Garder"),
            tr("Le filtre reste où tu le laisses ; sinon il s'efface quand tu lâches"),
            th.SAND,
            lit=lambda: self.filter.keep,
        )
        keep.clicked.connect(self.filter.toggle_keep)
        sweep.head.addStretch(1)
        sweep.head.addWidget(keep)
        sweep.box.addWidget(self.filter, 1)
        self.mix_pages = QStackedWidget()
        faces = Switch(
            m,
            (tr("Niveaux et espace"), tr("Mixage")),
            tr("Les niveaux et les effets, ou l'égaliseur de l'instrument affiché et du kick"),
            lambda: self.mix_pages.currentIndex(),
            size=(116, 22),
            color=th.SAND,
        )
        faces.chosen.connect(self.mix_pages.setCurrentIndex)
        mix = Panel(faces, th.SAND)
        for page in (self._levels(), self._strips()):
            self.mix_pages.addWidget(page)
        mix.box.addWidget(self.mix_pages)
        pushes = Panel(tr("Macros"), th.EMBER)
        self.knobs += self.macros.knobs
        pushes.box.addWidget(self.macros, 1)
        low = QHBoxLayout()
        low.setSpacing(8)
        for panel, share in ((pushes, 0), (stage, 55), (sweep, 45), (mix, 0)):
            low.addWidget(panel, share)
        return low

    def _knob(self, index: int, color: QColor, name: str = "") -> BigKnob:
        w = BigKnob(self.model, index, color, SMALL, name)
        self.knobs.append(w)
        return w

    def _levels(self) -> QWidget:
        """Le niveau de chaque instrument, puis les effets communs."""
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        for line in (
            (
                (tr("Kick"), th.EMBER, p.DRUM0 + p.D_LEVEL),
                (tr("Basse 1"), th.MOSS, p.B_LEVEL),
                (tr("Basse 2"), th.MOSS, p.B_LEVEL + p.OFF2),
                (tr("Synthé 1"), th.IRIS, p.S_LEVEL),
                (tr("Synthé 2"), th.IRIS, p.S_LEVEL + p.OFF2),
                (tr("Volume"), th.SAND, p.F_MASTER),
            ),
            (
                (tr("Écho"), th.SAND, p.F_DFB),
                (tr("Couleur"), th.SAND, p.F_DTONE),
                (tr("Réverb"), th.SAND, p.F_RTIME),
                (tr("Couleur"), th.SAND, p.F_RTONE),
                (tr("Pompe"), th.SAND, p.F_DUCK),
                (tr("Chaleur"), th.SAND, p.F_DRIVE),
            ),
        ):
            box.addLayout(row_of([self._knob(i, color, name) for name, color, i in line], 6, stretch=False))
        return page

    def _strips(self) -> QWidget:
        """La tranche de l'instrument affiché, et celle du kick."""
        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(0, 0, 0, 0)
        for name, track, last in ((self.line_name, p.T_SYNTH, p.F_PHRATE), (QLabel(tr("Kick")), 0, p.F_COMP)):
            name.setFont(th.font(10, True))
            name.setFixedWidth(50)
            name.setStyleSheet(f"color: {row_color(track).name()}")
            strip = [
                (self._knob(mix_of(track, k), row_color(track)), k)
                for k in (p.M_LOW, p.M_MID, p.M_HIGH, p.M_PAN, p.M_PHASER)
            ]
            if name is self.line_name:
                self.line_strip = strip
            end = self._knob(last, th.SAND, tr("Vitesse") if last == p.F_PHRATE else "")
            box.addLayout(row_of([name, *(w for w, _ in strip), end], 2, stretch=False))
        return page

    # --- entrer, sortir, lâcher ---
    def enter(self, fresh: bool) -> None:
        """La vue s'ouvre. `fresh` : on n'y revient pas d'un simple détour par la table de mixage."""
        self.engine.patient = self.patient
        if fresh:
            self.model.mark(LINES)
            self._show_a_line_that_plays()

    def leave(self) -> None:
        """Rien de ce qui se tient en vue Live ne reste actif une fois ses boutons cachés."""
        self.calm()
        if self.model.linking is not None:
            self.model.link(None)
        self.model.looping = self.engine.patient = False

    def step_aside(self) -> None:
        """Un aller-retour à la table de mixage : transposition et gestes bouclés restent."""
        self.stage.let_go()
        if self.model.linking is not None:  # sinon chaque curseur de la table se lierait à la macro
            self.model.link(None)

    def calm(self) -> None:
        """Lâche tout : effets, filtre, boucle de pas, transposition, sol, et pistes lancées à part."""
        self.stage.let_go()
        self.filter.let_go()
        self.sixteen.let_go()
        self.model.transpose(LINES, 0, False)
        self.model.ground.let_go()
        self.model.partner.stop()
        self.model.launch.disarm()
        self.model.launch.gather()

    def call_partner(self) -> None:
        """Invite le partenaire ou le renvoie, et montre son tableau."""
        self.stage_pages.setCurrentWidget(self.partner)
        self.stage_faces.update()
        self.model.partner.toggle()

    def set_active(self, on: bool) -> None:
        """La vue vient d'arriver à l'écran, ou d'en partir."""
        self.active = on
        self._set_pressing()

    def _set_pressing(self) -> None:
        """La pression du doigt n'agit qu'en vue Live."""
        self.model.pressing = self.press_tag.reach if self.press_tag.on and self.active else 0.0

    def _show_a_line_that_plays(self) -> None:
        """La vue Live s'ouvre sur une ligne qu'on entend, plutôt que sur une grille vide."""
        plays = project.used(self.model.PAT[self.model.pattern])
        if not plays[self.sixteen.track]:
            for t in (p.T_SYNTH, p.T_BASS, p.T_SYNTH2, p.T_BASS2):
                if plays[t]:
                    self.sixteen.set_track(t)
                    return

    def _changed(self) -> None:
        """La grille montre autre chose : le reste de la vue la suit."""
        q = self.sixteen
        if q.mode == GROUND != self.mode:  # les touches jouent le sol : autant le voir
            self.stage_pages.setCurrentIndex(1)
            self.stage_faces.update()
        self.mode = q.mode
        launching = q.mode == LAUNCH
        self.grids.setCurrentIndex(int(launching))
        self.key_tag.setVisible(not launching and q.face != PADS)
        self.bank.setVisible(not launching and q.face == PADS)
        for w in (self.tabs, self.follow):
            w.setVisible(not launching)
        self.gather.setVisible(launching)
        self.faces.update()
        self.sculptor.show_track(q.track)
        self.line_name.setText(p.TRACK_LABELS[q.track])
        self.line_name.setStyleSheet(f"color: {row_color(q.track).name()}")
        for w, k in self.line_strip:
            w.color = row_color(q.track)
            w.bind(mix_of(q.track, k))
        for x in (self.modes, self.lines, self.keys16):
            x.update()

    # --- les gestes bouclés ---
    def toggle_gestures(self) -> None:
        """Tourner un bouton enregistre un geste qui se répète, ou non."""
        m = self.model
        m.looping = not m.looping
        self.loop_tag.update()
        m.hint.emit(
            ""
            if not m.looping
            else tr("Tourne un bouton : son mouvement se répétera à chaque tour du motif")
            if self.engine.playing
            else tr("Gestes prêts : lance la lecture, puis tourne un bouton")
        )

    def clear_gestures(self) -> None:
        """Arrête tous les gestes du motif affiché."""
        if self.model.gestures():
            self.model.checkpoint()
            self.model.drop_gestures()
            self.model.hint.emit(tr("Gestes de ce motif effacés   ({cmd}+Z pour revenir)", cmd=CMD))

    def moving(self) -> tuple[QWidget, ...]:
        """Ce qui montre le temps qui passe."""
        return (
            self.groups,
            self.tiles,
            self.mutes,
            self.sixteen,
            self.clips,
            self.keys16,
            self.tabs,
            self.sculptor,
            self.floor,
            self.takes,
            self.partner,
            *self.knobs,
        )
