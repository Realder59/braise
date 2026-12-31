"""La barre des menus : ce qu'elle propose, et ce qui change de nom ou de coche selon la vue."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenu, QMessageBox

from .. import APP_NAME, shelf, words
from .. import params as p
from ..places import CMD, COMPUTER, DEMOS, EXAMPLES, FILES
from ..words import tr
from . import guide
from .panels import LIVE, MIX, MOTIF
from .publish_view import show_file, show_folder

if TYPE_CHECKING:
    from .main import Window

STD = QKeySequence.StandardKey


def _plain(name: str) -> str:
    """Un nom de fichier tel quel : dans un menu, une esperluette seule soulignerait la lettre suivante."""
    return name.replace("&", "&&")


class Menus(QObject):
    """Les menus de la fenêtre. Les actions gardées en attribut sont celles qu'on retouche ensuite."""

    def __init__(self, window: Window) -> None:
        super().__init__(window)
        self.window, self.model, self.engine = window, window.model, window.engine
        self._file()
        self._edit()
        self._play()
        self._song()
        self.audio = self._bar(tr("Audio"))
        self.audio.aboutToShow.connect(self._fill_audio)
        self._fill_audio()
        self._midi()
        self.languages = self._bar(tr("Langue"))
        self.languages.aboutToShow.connect(self._fill_languages)
        self._fill_languages()
        self._help()

    def _bar(self, title: str) -> QMenu:
        return self.window.menuBar().addMenu(title)

    def _add(
        self,
        menu: QMenu,
        text: str,
        slot: Callable[[], object],
        keys: str | QKeySequence.StandardKey | None = None,
    ) -> QAction:
        """Une ligne de menu, avec son raccourci."""
        a = QAction(text, self.window)
        if keys:
            a.setShortcut(QKeySequence(keys))
            a.setAutoRepeat(False)
        a.triggered.connect(lambda _=False: slot())
        menu.addAction(a)
        return a

    # --- chaque menu ---
    def _file(self) -> None:
        w, menu, add = self.window, self._bar(tr("Fichier")), self._add
        add(menu, tr("Nouveau"), w.new, STD.New)
        add(menu, tr("Ouvrir..."), w.open, STD.Open)
        self.mine = menu.addMenu(tr("Mes morceaux"))
        menu.aboutToShow.connect(self._fill_mine)
        self._fill_mine()
        menu.addSeparator()
        add(menu, tr("Enregistrer"), w.save, STD.Save)
        add(menu, tr("Enregistrer sous..."), w.save_as, "Ctrl+Shift+S")
        menu.addSeparator()
        self.export = add(menu, tr("Exporter le motif en WAV..."), w.export, "Ctrl+E")
        w.add_finish_menu(menu)
        self.stems = add(menu, tr("Exporter le motif en pistes séparées..."), w.export_stems)
        add(menu, tr("Comparer à un titre de référence..."), w.compare)
        add(menu, tr("Publier sur SoundCloud..."), w.publish, "Ctrl+Shift+E")
        menu.addSeparator()
        add(menu, tr("Recharger la démo"), w.load_demo)
        for name in EXAMPLES:
            add(menu, tr("Charger « {name} »", name=name), partial(w.load_example, DEMOS / f"{name}.braise"))

    def _edit(self) -> None:
        w, menu, add = self.window, self._bar(tr("Édition")), self._add
        add(menu, tr("Annuler§défaire"), self.model.undo, STD.Undo)
        add(menu, tr("Rétablir"), self.model.redo, STD.Redo)
        menu.addSeparator()
        self.copy = add(menu, tr("Copier le motif"), w.copy, STD.Copy)
        self.paste = add(menu, tr("Coller le motif"), w.paste, STD.Paste)
        add(menu, tr("Vider le motif"), self.model.clear_pattern)

    def _play(self) -> None:
        w, m, menu, add = self.window, self.model, self._bar(tr("Jouer")), self._add
        add(menu, tr("Lecture ou arrêt"), w.toggle_play)
        self.record = add(menu, tr("Enregistrer ce que je joue"), w.toggle_recording)
        loose = QAction(tr("Garder mon rythme exact en enregistrant"), w, checkable=True)
        loose.toggled.connect(lambda on: setattr(m, "loose", on))
        menu.addAction(loose)
        menu.addSeparator()
        add(menu, tr("Garder l'impro"), w.impros.keep, "Ctrl+G")
        parts = menu.addMenu(tr("Garder une partie, ou un passage d'avant"))
        menu.aboutToShow.connect(lambda: w.impros.fill(parts))
        add(menu, tr("Ouvrir l'impro gardée"), w.impros.open_last, "Ctrl+Shift+G")
        menu.addSeparator()
        add(menu, tr("Vue Live"), lambda: w.set_view(MOTIF if w.view == LIVE else LIVE), "Ctrl+J")
        add(menu, tr("Table de mixage"), lambda: w.set_view(w.home if w.view == MIX else MIX), "Ctrl+K")
        add(menu, tr("Inviter le partenaire, ou le renvoyer"), w.call_partner, "Ctrl+T")
        menu.addSeparator()
        add(menu, tr("Clavier : la basse affichée"), lambda: m.set_keyboard_track(w.line[p.BASSES]))
        add(menu, tr("Clavier : le synthé affiché"), lambda: m.set_keyboard_track(w.line[p.SYNTHS]))
        add(menu, tr("Clavier : les pads"), lambda: m.set_keyboard_track(p.T_PADS))
        menu.addSeparator()
        add(menu, tr("Importer des sons sur les pads..."), w.import_from_menu, "Ctrl+I")
        add(menu, tr("Reprendre sur un pad ce qui vient de jouer"), lambda: m.sampling.grab(m.sampling.bars), "Ctrl+P")

    def _song(self) -> None:
        w, song, menu, add = self.window, self.window.song_panel, self._bar(tr("Morceau")), self._add
        add(menu, tr("Passer du motif au morceau"), lambda: w.set_song_mode(not self.engine.song_mode), "Ctrl+L")
        self.loop = add(menu, tr("Boucle"), song.toggle_loop, "B")
        add(menu, tr("Revenir au début"), song.rewind, "Return")
        menu.addSeparator()
        add(menu, tr("Sélectionner toutes les mesures"), song.select_all_bars, STD.SelectAll)
        add(menu, tr("Dupliquer les mesures"), song.duplicate_bars, "Ctrl+D")
        add(menu, tr("Supprimer les mesures"), song.delete_bars, "Backspace")
        add(menu, tr("Effacer le mouvement affiché"), self.model.clear_lane)
        menu.addSeparator()
        sub, choices = menu.addMenu(tr("Moteur du son")), QActionGroup(w)
        self.engines = [
            self._choice(sub, choices, name, False, partial(self._choose_engine, value))
            for value, name in enumerate(p.PARAMS[p.G_FINE].choices)
        ]
        sub.aboutToShow.connect(self.show_engine)
        self.show_engine()

    def _midi(self) -> None:
        w, menu = self.window, self._bar("MIDI")
        self._add(menu, tr("Appareils MIDI..."), w.show_midi, "Ctrl+Shift+M")
        self.learn = self._add(
            menu, tr("Associer des boutons"), lambda: w.desk.set_learning(not w.desk.learning), "Ctrl+Shift+A"
        )
        self.learn.setCheckable(True)

    def _help(self) -> None:
        w, menu, add = self.window, self._bar(tr("Aide")), self._add
        add(menu, tr("Brancher des appareils MIDI"), lambda: guide.midi(w))
        add(menu, tr("Raccourcis de la vue Live"), lambda: guide.live_shortcuts(w))
        add(menu, tr("Raccourcis des vues Motif et Morceau"), lambda: guide.shortcuts(w))
        about = add(menu, tr("À propos de {app}", app=APP_NAME), lambda: guide.about(w))
        about.setMenuRole(QAction.MenuRole.AboutRole)

    # --- ce qui dépend de la vue ---
    def name_for(self, song: bool) -> None:
        """Les mêmes commandes portent sur le motif affiché, ou sur le morceau."""
        self.export.setText(tr("Exporter le morceau en WAV...") if song else tr("Exporter le motif en WAV..."))
        self.stems.setText(
            tr("Exporter le morceau en pistes séparées...") if song else tr("Exporter le motif en pistes séparées...")
        )
        self.copy.setText(tr("Copier les mesures") if song else tr("Copier le motif"))
        self.paste.setText(tr("Insérer les mesures copiées") if song else tr("Coller le motif"))

    def set_shortcuts(self) -> None:
        """Sur les pads et en vue Live, R et B sont des touches à jouer : il reste Cmd+R."""
        live = self.window.view == LIVE
        plain = not live and self.model.keyboard_track != p.T_PADS
        self.record.setShortcuts([QKeySequence(k) for k in (("R", "Ctrl+R") if plain else ("Ctrl+R",))])
        self.loop.setShortcut(QKeySequence("" if live else "B"))

    # --- les listes où une seule ligne est cochée ---
    @staticmethod
    def _choice(menu: QMenu, choices: QActionGroup, name: str, on: bool, slot: Callable[[], object]) -> QAction:
        a = QAction(name, menu, checkable=True)
        a.setChecked(on)
        a.triggered.connect(lambda _=False: slot())
        choices.addAction(a)
        menu.addAction(a)
        return a

    def _fill_mine(self) -> None:
        """Relu à chaque ouverture : un projet posé dans le dossier apparaît aussitôt."""
        w, menu, folder = self.window, self.mine, self.window.songs_folder
        for old in menu.findChildren(QMenu):
            old.deleteLater()
        menu.clear()
        found = shelf.songs(folder)
        for group, paths in found.items():
            place = menu.addMenu(_plain(group)) if group else menu
            for path in paths:
                self._line(place, _plain(path.stem), partial(w.open_mine, path))
        if not any(found.values()):
            self._line(menu, tr("Aucun morceau dans {folder}", folder=_plain(folder.name)), lambda: None).setEnabled(
                False
            )
        menu.addSeparator()
        self._line(menu, tr("Choisir le dossier de mes morceaux..."), w.choose_songs_folder)
        self._line(menu, tr("Montrer dans {files}", files=tr(FILES)), lambda: show_folder(shelf.ready(w.songs_folder)))

    @staticmethod
    def _line(menu: QMenu, text: str, slot: Callable[[], object]) -> QAction:
        """Une ligne qui disparaît avec son menu, quand on le remplit de nouveau."""
        a = QAction(text, menu)
        a.triggered.connect(lambda _=False: slot())
        menu.addAction(a)
        return a

    def _fill_audio(self) -> None:
        w, menu = self.window, self.audio
        for old in menu.findChildren(QMenu):
            old.deleteLater()
        menu.clear()
        choices = QActionGroup(menu)
        for name in [None, *w.devices]:
            said = name or tr("Sortie par défaut du {computer}", computer=COMPUTER)
            self._choice(menu, choices, said, name == w.device, partial(w.choose_device, name))
        q, inputs = self.model.sampling, menu.addMenu(tr("Entrée des prises"))
        heard = QActionGroup(inputs)
        for name in ["", *q.inputs]:
            said = name or tr("Entrée par défaut du {computer}", computer=COMPUTER)
            self._choice(inputs, heard, said, name == q.input, partial(q.use_input, name))
        menu.addSeparator()
        for text, slot in (
            (tr("Couper tous les sons"), lambda: self.engine.panic()),
            (tr("Relancer l'audio et chercher les appareils"), lambda: w.choose_device(w.device)),
        ):
            self._line(menu, text, slot)

    def _fill_languages(self) -> None:
        """Relu à chaque ouverture : une traduction posée dans le dossier apparaît aussitôt."""
        menu = self.languages
        menu.clear()
        choices = QActionGroup(menu)
        for code, name in words.languages().items():
            self._choice(menu, choices, name, code == words.current(), partial(self.window.choose_language, code))
        menu.addSeparator()
        self._line(menu, tr("Ajouter ou corriger une traduction..."), self._show_languages)

    def _show_languages(self) -> None:
        try:
            show_file(words.prepare())
            self.model.hint.emit(tr("Le mode d'emploi est dans LISEZ-MOI.txt, à côté du modèle à traduire"))
        except OSError as e:
            said = tr("Impossible de préparer le dossier des traductions : {error}", error=e)
            QMessageBox.warning(self.window, APP_NAME, said)

    def show_engine(self) -> None:
        """Coche le moteur avec lequel ce morceau est joué. Il fait partie du projet, et s'annule comme un réglage."""
        self.engines[int(self.model.P[p.G_FINE])].setChecked(True)

    def _choose_engine(self, value: int) -> None:
        if value != self.model.P[p.G_FINE]:
            self.model.checkpoint()
            self.model.set_param(p.G_FINE, value)
        self.show_engine()
        self.model.hint.emit(
            tr(
                "Moteur affiné : aigus plus propres, réverb plus dense, crêtes entières à l'export   ({cmd}+Z pour revenir)",
                cmd=CMD,
            )
            if value
            else tr("Moteur d'origine : le son qu'ont les morceaux d'avant")
        )
