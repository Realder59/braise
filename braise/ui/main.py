"""La fenêtre de Braise : la barre du haut, les quatre vues, et ce que dit le moteur."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, override

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QColor, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QSizePolicy, QVBoxLayout, QWidget

from .. import APP_NAME, project, words
from .. import params as p
from ..engine import Engine
from ..places import CMD, COMPUTER
from ..words import comma, known, tr
from . import theme as th
from .buttons import GroupPad, Meter, PatternBar, PlayButton, RoundButton, Switch, Tag, TrackMute
from .impro_view import Impros, KeepButton
from .instruments import BassPanel, DrumPanel, EffectsPanel, SynthPanel
from .keyboard import Keyboard
from .knobs import Choice, Knob, Number
from .live_page import LivePage
from .live_view import LiveClock
from .machine_view import WiresPanel
from .menus import Menus
from .midi_desk import Desk
from .midi_view import LinkLayer, MidiPanel
from .mixer_view import Mixer
from .pads_panel import PadPanel
from .panels import LIVE, MIX, MOTIF, SONG, Panel, bare
from .project_window import SESSION, ProjectWindow
from .song_panel import SongPanel
from .sound_model import LINE_OF
from .steps_view import StepBar

REPEATS = (0, 4, 2, 1)  # en pas
WAITING = "Préparation du son..."
known(WAITING)
STUCK = 120  # passages de la boucle sans un bloc de son, avant de croire la sortie perdue
LATE = 0.08  # retard de la sortie, en secondes, au-delà duquel la main n'est plus avec le son
SLOW = 4  # secondes d'attente du moteur, avant de dire qu'il se compile
LEAST = (1180, 770)  # la plus petite fenêtre, quand les vues demandent moins
AT_FIRST = (1320, 900)


class Window(ProjectWindow):
    """La fenêtre de Braise : ses vues, et ce qui passe de l'une à l'autre."""

    language_changed = Signal()

    def __init__(self, engine: Engine, session: Path | None = SESSION) -> None:
        self.message = tr(WAITING)
        super().__init__(engine, session)
        self.wires: dict[int, WiresPanel] = {}  # les modulations de chaque synthé, faites quand on les ouvre
        self.born = time.monotonic()
        self.kept_message: str | None = None  # celui d'avant, pendant qu'on associe des boutons
        self.beat = (0.0, 0)
        self.was_playing = False
        self.top = 0  # en haut : 0 la batterie, 1 les pads
        # la basse et le synthé affichés
        self.line: dict[tuple[int, ...], int] = {p.BASSES: p.T_BASS, p.SYNTHS: p.T_SYNTH}
        self.repeat = 0
        self.view = MOTIF
        self.home = MOTIF  # la vue d'où l'on est venu à la table de mixage
        self.fades: tuple[float, ...] = ()  # où en sont les fondus
        self.pushes: tuple[float, ...] = ()  # et les macros
        self.deck = 0  # en vue Morceau, les boutons affichés : 0 basse et synthé, 1 batterie et effets
        self.device: str | None = None
        self.devices: list[str] = []
        self.midi_panel: MidiPanel | None = None
        self.midi_was_lit = False
        self._build()
        self.keyboard = Keyboard(self)
        self.desk = Desk(self, session.parent / "midi.json" if session else None)
        self.layer = LinkLayer(self.desk, self.root)
        self.menus = Menus(self)
        self._keyboard_moved()
        self._connect()
        self._hint(self.welcome)
        self.timer = QTimer(self, interval=25)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.saver = QTimer(self, interval=5000)
        self.saver.timeout.connect(self._autosave)
        self.saver.start()

    def _connect(self) -> None:
        """Ce qui change dans le projet ou chez les appareils se voit ici."""
        self.desk.changed.connect(self._devices_changed)
        self.desk.learned.connect(self._learning)
        self.model.hint.connect(self._hint)
        self.model.edited.connect(self._edited)
        self.model.keyboard_moved.connect(self._keyboard_moved)
        self.model.pads_changed.connect(self.pads_panel.follow_pad)
        self.model.pick_changed.connect(lambda: [k.update() for k in self.knobs])

    # --- construction ---
    def _build(self) -> None:
        self.root = root = QWidget()
        root.setObjectName("root")
        root.setStyleSheet(f"#root {{ background: {th.BG.name()}; }}")
        self.setCentralWidget(root)
        self.page = page = QVBoxLayout(root)
        page.setContentsMargins(12, 10, 12, 6)
        page.setSpacing(8)
        page.addLayout(self._bar())
        self._add_views(page)
        self.top_deck, self.low_deck = QWidget(), QWidget()
        page.addWidget(self.top_deck)
        page.addWidget(self.low_deck, 1)
        self._fill_top_deck()
        self._fill_low_deck()
        self.knobs: list[Knob | Choice] = [*self.findChildren(Knob), *self.findChildren(Choice)]
        self.mute_buttons = self.findChildren(TrackMute)
        self._show_lines()
        self.show_top(0)
        self.pads_panel.follow_pad()
        self.show_deck(0)
        self.status = QLabel()
        self.status.setFont(th.font(12))
        self.status.setFixedHeight(20)
        self.status.setStyleSheet(f"color: {th.DIM.name()}")
        page.addWidget(self.status)
        self._set_sizes()
        self.midi_button.hide()  # il a sa place, mais ne se montre qu'avec un appareil branché

    def _bar(self) -> QHBoxLayout:
        """La barre du haut, la même dans toutes les vues."""
        m = self.model
        name = QLabel(APP_NAME)
        name.setFont(th.font(25, True))
        name.setStyleSheet(f"color: {th.EMBER.name()}")
        self.play_button = PlayButton(m)
        self.play_button.clicked.connect(self.toggle_play)
        self.patterns = PatternBar(m)
        self.patterns.chosen.connect(self.choose_pattern)
        self.meter = Meter(m)
        self.groups = GroupPad(m)
        self.mode = Switch(
            m,
            (tr("Live"), tr("Motif"), tr("Morceau"), tr("Mixage")),
            tr(
                "Jouer et sculpter en direct   ({cmd}+J), composer un motif, arranger "
                "le morceau   ({cmd}+L), ou mixer les pistes   ({cmd}+K)",
                cmd=CMD,
            ),
            lambda: self.view,
            size=(66, 40),
        )
        self.mode.chosen.connect(self.set_view)
        self.live_clock = LiveClock(m)
        self.impros = Impros(self)
        self.keep_button = KeepButton(self.impros)
        self._add_round_buttons()
        self.tempo = Number(m, p.G_TEMPO, tr("Tempo"))
        bar = QHBoxLayout()
        bar.setSpacing(12)
        for w in (name, self.play_button, self.rec_button, self.click_button, self.tempo):
            bar.addWidget(w)
        swing = Number(m, p.G_SWING, tr("Swing"))
        for w in (swing, self.mode, self.groups, self.patterns, self.live_clock, self.keep_button, self.midi_button):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.meter)
        return bar

    def _add_round_buttons(self) -> None:
        """Enregistrer, le métronome, les appareils MIDI."""
        m = self.model
        said = tr(
            "Enregistrer ce que tu joues : notes et pads dans un motif, boutons dans le morceau   (R ou {cmd}+R)",
            cmd=CMD,
        )
        self.rec_button = RoundButton(m, "rec", tr("Enregistrer§jouer"), said, lambda: m.recording)
        self.rec_button.clicked.connect(self.toggle_recording)
        said = tr("Métronome pendant la lecture   (il n'est jamais exporté)")
        self.click_button = RoundButton(m, "click", tr("Métronome"), said, lambda: self.engine.click)
        self.click_button.clicked.connect(self.toggle_click)
        said = tr("Appareils MIDI branchés : ce qu'ils jouent, ce qu'ils règlent   ({cmd}+Maj+M)", cmd=CMD)
        self.midi_button = RoundButton(m, "midi", tr("Appareils MIDI"), said, self._midi_lit)
        self.midi_button.clicked.connect(self.show_midi)

    def _add_views(self, page: QVBoxLayout) -> None:
        """Le morceau, la vue Live et la table de mixage, cachés pour l'instant, puis la barre du pas choisi."""
        m = self.model
        self.song_panel = SongPanel(m, lambda: self.deck)
        self.song_panel.pattern_chosen.connect(self.choose_pattern)
        self.song_panel.record_wanted.connect(self.toggle_recording)
        self.song_panel.deck_chosen.connect(self.show_deck)
        self.live = LivePage(m, lambda: self.repeat, self.wires_of)
        self.live.pattern_chosen.connect(self.choose_pattern)
        self.live.repeat_chosen.connect(self.set_repeat)
        self.mix_panel = Panel(tr("Table de mixage"), th.SAND)
        self.mixer = Mixer(m)
        said = tr(
            "Toutes les tranches et la colle au repos ; les niveaux ne bougent pas   ({cmd}+Z pour revenir)", cmd=CMD
        )
        flat = Tag(m, tr("Remettre à plat"), said)
        flat.clicked.connect(lambda: self.mixer.flatten())
        self.mix_panel.head.addStretch(1)
        self.mix_panel.head.addWidget(flat)
        self.mix_panel.box.addWidget(self.mixer, 1)
        for w in (self.song_panel, self.live, self.mix_panel):
            w.hide()
            page.addWidget(w, 1)
        self.step_bar = StepBar(m)
        page.addWidget(self.step_bar)

    def _fill_top_deck(self) -> None:
        """La batterie ou les pads, et les effets."""
        row = QHBoxLayout(self.top_deck)
        bare(row, 8)
        self.drums_panel = DrumPanel(self.model, self._top_tabs(), self)
        self.pads_panel = PadPanel(self.model, self._top_tabs(), lambda: self.repeat, self._folder)
        self.pads_panel.repeat_chosen.connect(self.set_repeat)
        self.pads_panel.setFixedHeight(self.drums_panel.sizeHint().height())  # rien ne saute en changeant de vue
        row.addWidget(self.drums_panel, 1)
        row.addWidget(self.pads_panel, 1)
        row.addWidget(EffectsPanel(self.model))

    def _fill_low_deck(self) -> None:
        """Les basses et les synthés, deux par deux à la même place."""
        row = QHBoxLayout(self.low_deck)
        bare(row, 8)
        basses, synths = (tr("Basse 1"), tr("Basse 2")), (tr("Synthé 1"), tr("Synthé 2"))
        self.lines: dict[int, BassPanel | SynthPanel] = {}
        for t in p.BASSES:
            self.lines[t] = BassPanel(self.model, t, self._line_tabs(p.BASSES, basses, th.MOSS))
        for t in p.SYNTHS:
            self.lines[t] = SynthPanel(self.model, t, self._line_tabs(p.SYNTHS, synths, th.IRIS), self.wires_of)
        for t, panel in self.lines.items():
            row.addWidget(panel, 38 if t in p.BASSES else 62)

    def _set_sizes(self) -> None:
        """La plus petite fenêtre où tout tient. La vue Live et la table de mixage sont encore cachées : elles comptent
        aussi. Hors du Mac, la barre de menus prend vingt points dans la fenêtre."""
        least, margins = self.root.minimumSizeHint(), self.page.contentsMargins()
        hidden = [w.minimumSizeHint() for w in (self.live, self.mix_panel)]
        sides, ends = margins.left() + margins.right(), margins.top() + margins.bottom()
        around = ends + self.play_button.height() + self.status.height() + 2 * self.page.spacing() + 20
        self.setMinimumSize(
            max(LEAST[0], least.width(), *(w.width() + sides for w in hidden)),
            max(LEAST[1], least.height(), *(w.height() + around for w in hidden)),
        )
        area = self.screen().availableGeometry()
        self.resize(min(AT_FIRST[0], area.width()), min(AT_FIRST[1], area.height() - 30))

    def wires_of(self, track: int) -> WiresPanel:
        """La fenêtre des modulations de ce synthé."""
        if track not in self.wires:
            self.wires[track] = WiresPanel(self.model, track, self)
        return self.wires[track]

    # --- onglets ---
    def _used(self, first: int, end: int) -> bool:
        return bool(project.used(self.model.PAT[self.model.pattern, first:end]).any())

    def _top_tabs(self) -> Switch:
        tabs = Switch(
            self.model,
            (tr("Batterie"), tr("Pads")),
            tr("La grille de la batterie, ou les pads"),
            lambda: self.top,
            size=(66, 22),
            marked=lambda i: self._used(p.T_PADS, p.N_ROWS) if i else self._used(0, p.N_DRUMS),
        )
        tabs.chosen.connect(self.choose_top)
        return tabs

    def _line_tabs(self, tracks: tuple[int, ...], names: tuple[str, ...], color: QColor) -> Switch:
        tabs = Switch(
            self.model,
            names,
            tr(
                "Deux instruments indépendants, avec leurs notes et leurs réglages   "
                "(un point : celui-ci joue dans le motif)"
            ),
            lambda: tracks.index(self.line[tracks]),
            size=(55, 22),
            color=color,
            marked=lambda i: self._used(tracks[i], tracks[i] + 1),
        )
        tabs.chosen.connect(lambda i: self.model.set_keyboard_track(tracks[i]))
        return tabs

    def choose_top(self, i: int) -> None:
        """La batterie (0) ou les pads (1) ; le clavier suit."""
        if i:
            self.model.set_keyboard_track(p.T_PADS)
        elif self.model.keyboard_track == p.T_PADS:
            self.model.set_keyboard_track(self.line[p.SYNTHS])
        self.show_top(i)

    def show_top(self, i: int) -> None:
        """Montre la batterie (0) ou les pads (1)."""
        self.top = i
        self.setUpdatesEnabled(False)
        self.drums_panel.setVisible(i == 0)
        self.pads_panel.setVisible(i == 1)
        self.setUpdatesEnabled(True)
        self._apply_repeat()

    def _show_lines(self) -> None:
        self.setUpdatesEnabled(False)
        for t, panel in self.lines.items():
            if t not in self.line.values():
                panel.hide()
        for t in self.line.values():
            self.lines[t].show()
        self.setUpdatesEnabled(True)

    def import_from_menu(self) -> None:
        """Montre les pads et demande des sons."""
        self.choose_top(1)
        self.pads_panel.ask_for_a_free_pad()

    def set_repeat(self, i: int) -> None:
        """Un pad tenu rejoue tout seul : à la noire, à la croche, à la double croche, ou pas."""
        self.repeat = i
        self._apply_repeat()

    def _apply_repeat(self) -> None:
        """La répétition ne vaut que lorsque ses boutons sont à l'écran."""
        shown = self.view == LIVE or self.pads_panel.isVisibleTo(self)
        self.engine.repeat = REPEATS[self.repeat] if shown else 0

    # --- les quatre vues ---
    @override
    def set_song_mode(self, on: bool) -> None:
        self.set_view(SONG if on else MOTIF)

    def set_view(self, view: int) -> None:
        """Passe à une autre vue, sans interrompre ce qui joue."""
        on = view == SONG or (view == MIX and self.engine.song_mode)  # la table de mixage laisse jouer ce qui joue
        if self.model.recording and on != self.engine.song_mode:
            self.toggle_recording()  # on n'enregistre pas la même chose des deux côtés
        self.release_all()
        self.model.unpick()
        if view == LIVE:
            if self.engine.song_mode and self.engine.playing:  # on enchaîne sur ce qui s'entend
                self.engine.select(int(self.engine.X[p.X_PATTERN]))
            self.live.enter(fresh=self.home != LIVE)
        elif view != MIX:
            self.live.leave()
        elif self.view == LIVE:
            self.live.step_aside()
        self.view = view
        self.live.set_active(view == LIVE)
        if view != MIX:
            self.home = view
        self.engine.song_mode = on
        self.model.set_page(self.model.page)
        self.show_deck(1 if on and self.model.keyboard_track == p.T_PADS else self.deck)
        self.menus.set_shortcuts()
        for w in (self.mode, self.patterns, *self.knobs):
            w.update()
        self.song_panel.view.refresh()
        self.menus.name_for(on)

    def show_deck(self, i: int) -> None:
        """Vue Motif : tout est visible, notes comprises. Vue Morceau : le morceau et une moitié des boutons."""
        self.deck, on, live, mixing = i, self.view == SONG, self.view == LIVE, self.view == MIX
        self.setUpdatesEnabled(False)
        self.song_panel.setVisible(on)
        self.live.setVisible(live)
        self.live_clock.setVisible(live)
        self.keep_button.setVisible(live)
        self.mix_panel.setVisible(mixing)
        for w in (self.patterns, self.groups):
            w.setVisible(not live)
        self.step_bar.setVisible(self.view == MOTIF)
        for panel in self.lines.values():
            panel.notes.setVisible(not on)
        self.top_deck.setVisible(not live and not mixing and (not on or i == 1))
        self.low_deck.setVisible(not live and not mixing and (not on or i == 0))
        self.page.setStretchFactor(self.low_deck, 0 if on else 1)
        # sous le morceau, les boutons ne prennent que leur hauteur : le reste revient au morceau
        tall = QSizePolicy.Policy.Maximum if on else QSizePolicy.Policy.Preferred
        for deck in (self.low_deck, self.top_deck):
            deck.setSizePolicy(QSizePolicy.Policy.Preferred, tall)
        for w in (*self.lines.values(), self.low_deck, self.top_deck):
            if layout := w.layout():
                layout.activate()  # sinon la vue se place une première fois avec les hauteurs d'avant
        self.setUpdatesEnabled(True)
        self._apply_repeat()
        if on and i == 0 and self.model.keyboard_track == p.T_PADS:
            self.model.set_keyboard_track(self.line[p.SYNTHS])

    # --- jouer et enregistrer ---
    def toggle_play(self) -> None:
        """Lecture ou arrêt."""
        if self.engine.song_mode and not self.engine.playing and not self.model.song.size:
            self._hint(tr("Le morceau est vide : pose d'abord des motifs dans la rangée Motifs"))
            return
        self.engine.play(not self.engine.playing)
        if self.engine.playing and (beat := self.desk.midi.beat()) and beat[1]:
            self.desk.say(tr("Départ à la prochaine mesure de l'autre machine"))
        self.play_button.update()
        self.patterns.update()

    def toggle_click(self) -> None:
        """Le métronome."""
        self.engine.click = not self.engine.click
        self.click_button.update()

    def toggle_recording(self) -> None:
        """Retient ce que la main joue : dans le motif, ou dans le morceau."""
        m, playing = self.model, self.engine.playing
        m.recording = not m.recording
        self.song_panel.refresh_tags()
        self.rec_button.update()
        if not m.recording:
            self._hint("")
        elif self.engine.song_mode:
            self._hint(
                tr("Enregistrement : tourne les boutons")
                if playing
                else tr("Enregistrement armé : lance la lecture et tourne les boutons")
            )
        else:
            self._hint(
                tr("Enregistrement : joue sur les pads ou au clavier")
                if playing
                else tr("Enregistrement armé : lance la lecture et joue sur les pads ou au clavier")
            )

    def choose_pattern(self, i: int) -> None:
        """Lance ce motif, et le montre. En vue Live, il peut n'être que pour les pistes choisies."""
        if not self.model.launch.go_armed(i):
            self.engine.select(i)
        self.model.show_group(i // p.N_GROUP)
        self.model.show_again()

    def copy(self) -> None:
        """Le motif affiché, ou les mesures choisies du morceau."""
        self.song_panel.copy_bars() if self.engine.song_mode else self.model.copy_pattern()

    def paste(self) -> None:
        """Ce que « Copier » a retenu."""
        self.song_panel.paste_bars() if self.engine.song_mode else self.model.paste_pattern()

    # --- vie de la fenêtre ---
    def tick(self) -> None:
        """Trente fois par seconde environ : ce que dit le moteur, puis ce qui a bougé à l'écran."""
        while (msg := self.engine.poll()) is not None:
            self._hear_engine(*msg)
        self._watch_output()
        self.keyboard.watch()
        self.desk.tick()
        if self.midi_button.isVisible() and self._midi_lit() != self.midi_was_lit:
            self.midi_was_lit = not self.midi_was_lit
            self.midi_button.update()
        self.model.tick()
        self.impros.tick()
        self._turn_knobs()
        if self.engine.song_mode:
            self.song_panel.tick()
        for w in self._moving():
            if w.isVisible():
                w.tick()
        self.meter.tick()

    def _moving(self) -> tuple[Any, ...]:
        """Ce qui montre le temps qui passe."""
        return (
            self.drums_panel.grid,
            self.pads_panel.grid,
            *(panel.notes for panel in self.lines.values()),
            self.pads_panel.board,
            self.pads_panel,
            self.step_bar,
            self.patterns,
            self.groups,
            self.live_clock,
            self.keep_button,
            self.mixer,
            *self.live.moving(),
        )

    def _hear_engine(self, kind: str, arg: Any) -> None:
        """Un message du processus audio."""
        if kind == "ok":
            self.model.latency = float(arg["latency"])
            self.message = tr(
                "{device}, {rate} kHz, latence {late:.0f} ms",
                device=arg["device"],
                rate=comma(f"{arg['rate'] / 1000:g}"),
                late=arg["latency"] * 1000,
            )
            if arg["latency"] > LATE:
                self.message += tr(
                    " : trop pour jouer sur les pads. Menu Audio : choisis les haut-parleurs du {computer} ou un casque filaire",
                    computer=COMPUTER,
                )
            self.engine.order("devices")
            self.model.sampling.reopen()
        elif kind == "devices":
            self.devices = arg
        elif kind in ("inputs", "listening", "deaf"):
            self.model.sampling.heard(kind, arg)
            return
        elif kind == "error":
            self.message = tr("Pas de son : {error}. Menu Audio pour choisir une autre sortie.", error=arg)
        self._hint("")

    def _watch_output(self) -> None:
        """Le moteur qui tarde à venir, et la sortie qui se fige."""
        if self.message == tr(WAITING) and time.monotonic() - self.born > SLOW:
            self.message = tr(
                "{waiting} Le moteur se compile pour ce {computer} : environ une minute, cette fois seulement",
                waiting=tr(WAITING),
                computer=COMPUTER,
            )
            self._hint("")
        # un appareil débranché fige la sortie sans prévenir : on repart sur la sortie du Mac
        beat, still = float(self.engine.X[p.X_BEAT]), self.beat[1]
        still = 0 if beat != self.beat[0] or not self.engine.X[p.X_READY] else still + 1
        self.beat = (beat, still)
        if still == STUCK:
            self.message = tr("Sortie audio perdue, reprise sur la sortie du {computer}...", computer=COMPUTER)
            self._hint("")
            self.choose_device(None)

    def choose_device(self, name: str | None) -> None:
        """Une autre sortie audio ; None : celle de l'ordinateur."""
        self.device = name
        self.engine.order("device", name)

    def _turn_knobs(self) -> None:
        """Les boutons que le morceau, un geste, une macro ou un fondu font tourner."""
        playing = self.engine.playing
        if playing != self.was_playing:  # le morceau s'arrête aussi de lui-même
            self.was_playing = playing
            for w in (self.play_button, self.patterns, *self.knobs):
                w.update()
        elif playing:
            moving = self.model.song.lanes if self.engine.song_mode else self.model.gestures()
            if moving:
                self._tick_knobs(lambda index: index in moving)
        pushes = tuple(self.model.sounding(p.MACRO0 + k) for k in self.model.song.macros)
        if pushes != self.pushes:  # une macro tourne : ce qu'elle pousse tourne avec elle
            self.pushes = pushes
            self._tick_knobs(self.model.pushed_by)
        fades = tuple(self.model.sounding(p.morph_of(t)) for t in self.model.song.goals)
        if fades != self.fades:  # un fondu avance : tous les boutons de sa ligne tournent avec lui
            self.fades = fades
            self._tick_knobs(LINE_OF.__contains__)

    def _tick_knobs(self, concerned: Callable[[int], object]) -> None:
        for k in self.knobs:
            if k.isVisible() and concerned(k.q.index):
                k.tick()

    @override
    def _hint(self, text: str) -> None:
        self.status.setText(text or self.message)

    @override
    def _edited(self) -> None:
        super()._edited()
        self.patterns.update()

    @override
    def _arrived(self) -> None:
        self.song_panel.start_over()

    def _keyboard_moved(self) -> None:
        """Le clavier joue toujours un instrument affiché."""
        self.release_all()
        track = self.model.keyboard_track
        if track == p.T_PADS:
            self.show_top(1)
            if self.view == SONG and self.deck == 0:
                self.show_deck(1)
        else:
            self.line[p.BASSES if track in p.BASSES else p.SYNTHS] = track
            self._show_lines()
        self.menus.set_shortcuts()

    # --- appareils MIDI ---
    def _midi_lit(self) -> bool:
        return any(time.perf_counter() - t < 0.12 for t, _ in self.desk.heard.values())

    def _devices_changed(self) -> None:
        self.midi_button.setVisible(bool(self.desk.inputs or self.desk.outputs))
        self.tempo.caption = tr("Tempo suivi") if self.desk.tempo else tr("Tempo")
        self.tempo.update()

    def show_midi(self) -> None:
        """La fenêtre des appareils MIDI."""
        if self.midi_panel is None:
            self.midi_panel = MidiPanel(self.desk, self)
        self.midi_panel.show()
        self.midi_panel.raise_()
        self.midi_panel.activateWindow()

    def _learning(self) -> None:
        on = self.desk.learning
        self.menus.learn.setChecked(on)
        if on == (self.kept_message is not None):
            return
        if on:
            self.kept_message = self.message
            self.message = tr(
                "Associer : clique sur un bouton de l'écran, puis bouge celui de ton contrôleur. Échap pour finir"
            )
            self.activateWindow()
        else:
            self.message, self.kept_message = self.kept_message or "", None
        self._hint("")

    # --- clavier de l'ordinateur ---
    def release_all(self) -> None:
        """Lâche toutes les touches tenues."""
        self.keyboard.release_all()

    @override
    def keyPressEvent(self, e: QKeyEvent) -> None:
        if not self.keyboard.press(e):
            super().keyPressEvent(e)

    @override
    def keyReleaseEvent(self, e: QKeyEvent) -> None:
        if not self.keyboard.release(e):
            super().keyReleaseEvent(e)

    @override
    def focusNextPrevChild(self, _forward: bool) -> bool:
        self.keyboard.next_instrument()
        return True

    @override
    def changeEvent(self, e: QEvent) -> None:
        if e.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            self.release_all()
        super().changeEvent(e)

    def call_partner(self) -> None:
        """Le partenaire ne joue qu'en vue Live : on y va s'il le faut."""
        if self.view != LIVE:
            self.set_view(LIVE)
        self.live.call_partner()

    # --- changer de langue, fermer ---
    def choose_language(self, code: str) -> None:
        """Toute la fenêtre se refait dans cette langue. Choisir celle du moment relit son fichier."""
        if self.busy_exporting():
            self._hint(tr("Un export est en cours : attends qu'il finisse pour changer de langue"))
            return
        try:
            words.choose(code)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("Impossible de retenir la langue : {error}", error=e))
        self.language_changed.emit()

    def resume(self, old: Window) -> None:
        """Reprend ce que la session ne garde pas : le fichier du projet, la vue, la sortie audio, de quoi annuler."""
        self.model.remember(old.model)
        self._shown = self.model.owner
        self._title()
        self.set_view(old.view)
        self.model.sampling.input = old.model.sampling.input
        if old.device:
            self.choose_device(old.device)

    @override
    def closeEvent(self, e: QCloseEvent) -> None:
        self.release_all()
        self.model.partner.stop()
        if not self._may_leave():
            e.ignore()
            return
        self.timer.stop()
        self.saver.stop()
        for panel in (self.midi_panel, self.publish_panel, self.compare_panel):
            if panel:
                panel.close()
        self.desk.stop()
        self.model.sampling.stop()
        self.engine.stop()
        e.accept()
