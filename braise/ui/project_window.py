"""Ce que la fenêtre fait des projets : les ouvrir, les enregistrer, les retrouver, les exporter, les publier.

Une règle passe avant les autres : rien de ce qui a été composé ne disparaît sans qu'on l'ait demandé.
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QFileDialog, QMainWindow, QMenu, QMessageBox, QWidget

from .. import APP_NAME, files, project, publish, shelf, stems
from .. import params as p
from ..engine import Engine, render_offline, write_wav
from ..finish import TARGETS, Target, master
from ..pads import Pads
from ..places import DATA, log, music
from ..song import Song
from ..words import tr
from .compare_view import ComparePanel
from .dialogs import Button, ask, may_replace, sure
from .model import Model
from .publish_view import PublishPanel
from .state import Owner, State

SESSION = DATA / "session.braise"
TROUBLE = (OSError, ValueError)  # le disque refuse, ou le fichier ne se relit pas


class ProjectWindow(QMainWindow):
    """La moitié de la fenêtre qui s'occupe des fichiers. L'autre, `Window`, dessine et joue."""

    exported = Signal(str, str, str)  # chemin, erreur, bulletin de la finition
    going = Signal(str)  # où en est un long export

    def __init__(self, engine: Engine, session: Path | None) -> None:
        super().__init__()
        self.engine, self.session = engine, session
        self.model = Model(engine)
        self.dirty = False  # la session n'a pas encore le dernier geste
        self.exports = 0  # ceux qui sont en cours
        self.moving = False  # la fenêtre va se rouvrir dans une autre langue
        self.welcome = ""  # ce qu'il faut dire à l'ouverture
        self.refused = ""  # pourquoi la dernière sauvegarde automatique a échoué
        self.publish_panel: PublishPanel | None = None
        self.compare_panel: ComparePanel | None = None
        self.records = session.parent / "publication.json" if session else None
        self.shelf = session.parent / "projets.txt" if session else None  # se souvient du dossier de mes morceaux
        self.finish = publish.finish_of(publish.recall(self.records), "export", "club")
        self.finish_actions: dict[str, QAction] = {}
        self._restore()
        self._shown = self.model.owner
        self.exported.connect(self._export_done)
        self.going.connect(self._hint)
        self._title()

    # --- ce que l'autre moitié sait faire ---
    def _hint(self, text: str) -> None:
        raise NotImplementedError

    def set_song_mode(self, on: bool) -> None:
        """Passe du motif au morceau entier, ou l'inverse ; la fenêtre sait quoi montrer."""
        raise NotImplementedError

    def _arrived(self) -> None:
        """Un autre projet vient de prendre la place : l'écran repart de son début."""
        raise NotImplementedError

    # --- à qui appartient ce qui est à l'écran ---
    @property
    def path(self) -> Path | None:
        """Le fichier du projet, s'il en a un."""
        return self.model.owner.path

    @path.setter
    def path(self, path: Path | None) -> None:
        self.model.owner.path = path

    @property
    def known(self) -> str:
        """Le nom d'un morceau chargé sans fichier à lui : ceux du menu."""
        return self.model.owner.known

    @known.setter
    def known(self, name: str) -> None:
        self.model.owner.known = name

    def _name(self) -> str:
        return self.path.stem if self.path else self.known

    def _edited(self) -> None:
        self.dirty = self.model.owner.modified = True
        if self.model.owner is not self._shown:  # Cmd+Z vient de ramener le projet d'avant
            self._changed_hands()
        elif self.path is not None:
            self.setWindowModified(True)

    def _title(self) -> None:
        self.setWindowTitle(f"{self.path.stem}[*] - {APP_NAME}" if self.path else f"{APP_NAME}[*]")
        self.setWindowModified(self.path is not None and self.model.owner.modified)

    def _changed_hands(self) -> None:
        """Les fenêtres ouvertes parlaient d'un autre morceau."""
        self._shown = self.model.owner
        self._title()
        if self.publish_panel and not self.publish_panel.busy:
            self.publish_panel.close()
        if self.compare_panel:
            self.compare_panel.forget()

    # --- la session ---
    def _restore(self) -> None:
        if not (self.session and self.session.exists()):
            return
        try:
            data = project.read(self.session)
            state = project.from_dict(data)
        except TROUBLE:
            log.exception("session illisible")
            if aside := files.set_aside(self.session):  # on la garde à côté plutôt que de l'écraser
                self.welcome = tr("La dernière session est illisible : elle est gardée dans {path}", path=aside)
            return
        self.model.load(*state, forget=True, owner=Owner.recalled(project.aside_of(data)))
        self.welcome = self._lost_sounds()

    def _keep(self, path: Path) -> None:
        """L'état de la session : le projet, ses sons par leur numéro, et le fichier auquel il appartient."""
        project.save(path, *self.model.snapshot(), embed=False, aside=self.model.owner.to_recall())

    def _autosave(self) -> bool:
        if self.dirty and self.session:
            try:
                self._keep(self.session)
                self.dirty = False
            except TROUBLE as e:
                self.refused = str(e)
                self._hint(tr("Sauvegarde automatique impossible : {error}", error=e))
                return False
        return True

    def _keep_aside(self) -> None:
        """Un travail jamais enregistré va laisser sa place : Cmd+Z le ramène, et ce fichier après avoir quitté."""
        if self.session and self.model.owner.modified:
            try:
                self._keep(self.session.with_name("session.precedente.braise"))
            except TROUBLE:
                log.exception("copie du projet précédent")

    def _lost_sounds(self) -> str:
        if not (lost := self.model.pads.lost):
            return ""
        names = ", ".join(str(e.get("nom", "?"))[:40] for e in lost.values())
        return tr("Sons illisibles : {names}. Leurs pads restent muets, mais le projet les garde", names=names)

    # --- ouvrir et enregistrer ---
    def _keep_changes(self, action: str) -> bool:
        """Avant de remplacer un projet nommé et modifié : enregistrer, abandonner ou annuler."""
        if not (self.path and self.isWindowModified()):
            return True
        b = Button
        answer = ask(
            self,
            tr("Enregistrer « {name} » avant de {action} ?", name=self.path.stem, action=action),
            {b.Save: tr("Enregistrer"), b.Discard: tr("Ne pas enregistrer"), b.Cancel: tr("Annuler")},
        )
        return answer == b.Discard or (answer == b.Save and self.save())

    def _replace(
        self, params: np.ndarray, patterns: np.ndarray, song: Song, pads: Pads, path: Path | None, known: str = ""
    ) -> None:
        self._keep_aside()
        self.model.load(params, patterns, song, pads, owner=Owner(path, known))
        self._arrived()
        self._changed_hands()
        self.dirty = True
        if lost := self._lost_sounds():
            self._hint(lost)

    def new(self) -> None:
        """Commence un projet vide, après avoir proposé d'enregistrer."""
        if self._keep_changes(tr("commencer un nouveau projet")):
            params = project.default_params()
            params[p.G_FINE] = 1  # un morceau d'avant garde le moteur d'origine, un nouveau part avec l'affiné
            self._replace(params, project.empty_patterns(), Song(), Pads(), None)

    def load_demo(self) -> None:
        """Rouvre le projet du premier lancement."""
        if self._keep_changes(tr("charger la démo")):
            self._replace(*project.demo(), None)

    def load_example(self, path: Path) -> None:
        """Ouvre un morceau fourni ; l'enregistrer demandera un nom, pour ne jamais l'abîmer."""
        if self._keep_changes(tr("charger ce morceau")):
            try:
                state = project.load(path)
            except TROUBLE as e:
                QMessageBox.warning(self, APP_NAME, tr("Impossible d'ouvrir ce morceau : {error}", error=e))
                return
            self._replace(*state, None, path.stem)
            self.set_song_mode(True)

    def open(self) -> None:
        """Demande quel projet ouvrir."""
        if not self._keep_changes(tr("ouvrir un autre projet")):
            return
        name, _ = QFileDialog.getOpenFileName(
            self,
            tr("Ouvrir un projet"),
            str(self._folder(shelf.ready(self.songs_folder))),
            tr("Projet Braise") + " (*.braise)",
        )
        if name:
            self.open_path(Path(name))

    def open_path(self, path: Path) -> bool:
        """Ouvre ce projet, ou dit pourquoi c'est impossible."""
        try:
            state = project.load(path)
        except TROUBLE as e:
            QMessageBox.warning(self, APP_NAME, tr("Impossible d'ouvrir ce fichier : {error}", error=e))
            return False
        self._replace(*state, path)
        return True

    # --- mes morceaux ---
    @property
    def songs_folder(self) -> Path:
        """Le dossier où se rangent mes projets."""
        return shelf.chosen(self.shelf)

    def open_mine(self, path: Path) -> None:
        """Ouvre un de mes morceaux, prêt à jouer en entier. C'est le vrai fichier : l'enregistrer le met à jour."""
        if self._keep_changes(tr("ouvrir un autre projet")) and self.open_path(path) and self.model.song.size:
            self.set_song_mode(True)

    def choose_songs_folder(self) -> None:
        """Demande où ranger mes projets."""
        name = QFileDialog.getExistingDirectory(
            self, tr("Où ranger mes morceaux ?"), str(shelf.ready(self.songs_folder))
        )
        if not name:
            return
        try:
            shelf.choose(self.shelf, Path(name))
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("Impossible de retenir ce dossier : {error}", error=e))
            return
        self._hint(
            tr("Mes morceaux sont maintenant dans {folder}. Ceux de l'ancien dossier n'ont pas bougé", folder=name)
        )

    def save(self) -> bool:
        """Enregistre le projet ; faux si on y a renoncé ou si c'est impossible."""
        return self._save_to(self.path) if self.path else self.save_as()

    def save_as(self) -> bool:
        """L'enregistre sous un nom à choisir."""
        path = self._ask_where(
            tr("Enregistrer le projet"),
            self._name() or tr("Sans titre"),
            ".braise",
            tr("Projet Braise"),
            shelf.ready(self.songs_folder),
        )
        return path is not None and self._save_to(path)

    def _save_to(self, path: Path) -> bool:
        """Le projet ne change de fichier qu'une fois vraiment écrit."""
        try:
            project.save(path, *self.model.snapshot())
        except TROUBLE as e:
            QMessageBox.warning(self, APP_NAME, tr("Impossible d'enregistrer : {error}", error=e))
            return False
        owner = self.model.owner
        owner.path, owner.known, owner.modified = path, "", False
        self.dirty = True  # la session doit savoir où il est rangé
        self._title()
        self._hint(tr("Enregistré : {path}", path=path))
        return True

    def _ask_where(self, title: str, name: str, suffix: str, kind: str, start: Path | None = None) -> Path | None:
        """Où écrire un fichier, à partir de `start` si le projet n'a pas encore de place à lui.
        « Morceau v1.2 » garde son point : l'extension s'ajoute, elle ne remplace rien."""
        chosen, _ = QFileDialog.getSaveFileName(
            self, title, str(self._folder(start) / (name + suffix)), f"{kind} (*{suffix})"
        )
        if not chosen:
            return None
        path = Path(chosen)
        if path.suffix.lower() == suffix:
            return path
        path = path.with_name(path.name + suffix)
        # la boîte n'a rien demandé pour ce nom-là : elle ne le connaissait pas
        return path if not path.exists() or may_replace(self, path.name) else None

    def _folder(self, start: Path | None = None) -> Path:
        return self.path.parent if self.path else start or music()

    # --- exporter ---
    def _nothing_to_play(self) -> bool:
        if self.engine.song_mode and not self.model.song.size:
            self._hint(tr("Le morceau est vide : rien à exporter"))
            return True
        return False

    def _export_name(self) -> str:
        name = self._name() or APP_NAME
        return name if self.engine.song_mode else tr("{name} - motif {n}", name=name, n=self.model.pattern + 1)

    def export(self) -> None:
        """Demande où poser le WAV du morceau ou du motif."""
        if self._nothing_to_play():
            return
        title = (
            tr("Exporter le morceau en WAV, finition {name}", name=TARGETS[self.finish].name)
            if self.engine.song_mode
            else tr("Exporter {n} mesures en WAV", n=self._loop_bars())
        )
        if path := self._ask_where(title, self._export_name(), ".wav", "Audio WAV"):
            self.export_to(path)

    def _loop_bars(self) -> int:
        """Les mesures d'un export de motif : quatre, ou deux tours d'un motif plus long."""
        return max(4, 2 * self.model.pages)

    def _to_play(self) -> State:
        """Ce qu'un export doit jouer : le morceau, ou le motif affiché en boucle."""
        params, patterns, song, pads = self.model.snapshot()
        if not self.engine.song_mode:
            full, song = song, Song([self.model.pattern] * self._loop_bars())
            song.moves, song.goals, song.macros = full.moves, full.goals, full.macros
        return params, patterns, song, pads

    def export_stems(self) -> None:
        """Un dossier pour un autre logiciel : une piste par fichier, et les notes."""
        if self._nothing_to_play():
            return
        folder = QFileDialog.getExistingDirectory(self, tr("Où ranger le dossier des pistes ?"), str(self._folder()))
        if folder:
            self.export_stems_to(Path(folder))

    def export_stems_to(self, folder: Path) -> None:
        """Exporte les pistes séparées dans ce dossier, sans figer l'écran."""
        self._hint(tr("Export en pistes séparées..."))
        name, state, tail = self._export_name(), self._to_play(), 6.0 if self.engine.song_mode else 2.5

        def tell(percent: int) -> None:
            self.going.emit(tr("Export en pistes séparées : {percent} %", percent=percent))

        def job() -> tuple[str, str]:
            report = stems.export(folder, name, *state, tail, tell)
            return str(report.folder), report.text()

        self._in_background(folder, job)

    def export_to(self, path: Path) -> None:
        """Exporte le WAV à cet endroit, sans figer l'écran."""
        self._hint(tr("Export en cours..."))
        state = self._to_play()
        target = self.finish if self.engine.song_mode else None  # un motif sort tel quel : il doit boucler sans accroc

        def job() -> tuple[str, str]:
            if target:
                sound, report = master(*state, target)
                said = report.text()
            else:
                sound, said = render_offline(*state, tail=2.5), ""
            write_wav(path, sound)
            return str(path), said

        self._in_background(path, job)

    def _in_background(self, where: Path, job: Callable[[], tuple[str, str]]) -> None:
        """Calcule pendant qu'on continue à jouer. `job` rend ce qu'il a écrit et ce qu'on en dira."""

        def work() -> None:
            try:
                done, said = job()
                result = (done, "", said)
            except Exception as e:  # noqa: BLE001 (dans un fil à part, l'erreur doit revenir à la fenêtre)
                log.exception("export vers %s", where)
                result = (str(where), str(e) or type(e).__name__, "")
            with contextlib.suppress(RuntimeError):  # la fenêtre n'existe plus
                self.exported.emit(*result)

        self.exports += 1
        threading.Thread(target=work, daemon=True).start()

    def _export_done(self, path: str, error: str, said: str) -> None:
        self.exports -= 1
        if error:
            QMessageBox.warning(self, APP_NAME, tr("Export impossible : {error}", error=error))
        else:
            self._hint(
                tr("Exporté, {said}   ({path})", said=said, path=path) if said else tr("Exporté : {path}", path=path)
            )

    def busy_exporting(self) -> bool:
        """Un export ou une publication est-il en cours ?"""
        return bool(self.exports or (self.publish_panel and self.publish_panel.busy))

    # --- la finition, la publication, la comparaison ---
    def add_finish_menu(self, menu: QMenu) -> None:
        """Ce que devient le son d'un morceau quand il sort de Braise. Le choix reste d'une fois sur l'autre."""
        sub, group = menu.addMenu(tr("Finition du morceau")), QActionGroup(self)
        for t in TARGETS.values():
            aim = f"{t.level:.0f} LUFS".replace("-", "−") if t.level is not None else tr("le son exact de Braise")
            a = QAction(f"{t.name}  ({aim})", self, checkable=True, checked=t.key == self.finish)
            a.triggered.connect(lambda _=False, t=t: self._choose_finish(t))
            group.addAction(a)
            sub.addAction(a)
            self.finish_actions[t.key] = a

    def _choose_finish(self, target: Target) -> None:
        self.finish = target.key
        kept = publish.recall(self.records)
        publish.choose_finish(kept, "export", target.key)
        with contextlib.suppress(OSError):  # le choix vaut quand même jusqu'à la fermeture
            publish.save(self.records, kept)
        self._hint(tr("Finition {name} : {help}", name=target.name, help=target.help))

    def publish(self) -> None:
        """Toujours le morceau entier, même quand c'est un motif qui tourne."""
        if not self.model.song.size:
            self._hint(tr("Le morceau est vide : pose des motifs dans la vue Morceau, puis publie-le"))
            return
        panel = self.publish_panel
        if panel is None or not panel.isVisible():
            if panel is not None:
                panel.deleteLater()
            panel = self.publish_panel = PublishPanel(self, self._name(), self.records)
        _bring(panel)

    def compare(self) -> None:
        """Le morceau face à un titre du commerce."""
        if not self.model.song.size:
            self._hint(tr("Le morceau est vide : pose des motifs dans la vue Morceau, puis compare-le"))
            return
        if self.compare_panel is None:
            self.compare_panel = ComparePanel(self)
        _bring(self.compare_panel)

    # --- quitter ---
    def _may_leave(self) -> bool:
        """Ce que quitter ferait perdre, on le demande d'abord."""
        anyway = tr("Quitter quand même")
        if not self.moving:
            if not self._keep_changes(tr("quitter")):
                return False
            warning = tr("Un export est en cours : quitter maintenant l'abandonne.")
            if self.busy_exporting() and not sure(self, warning, anyway, tr("Attendre")):
                return False
        self.dirty = True
        return self._autosave() or sure(
            self,
            tr(
                "Ton travail n'a pas pu être gardé pour la prochaine fois ({error}). "
                "Annule, puis enregistre-le ailleurs avec « Enregistrer sous ».",
                error=self.refused,
            ),
            anyway,
        )


def _bring(panel: QWidget) -> None:
    panel.show()
    panel.raise_()
    panel.activateWindow()
