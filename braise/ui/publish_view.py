"""La fenêtre « Publier sur SoundCloud » : la fiche du morceau, puis tout ce qu'il faut déposer et coller."""

from __future__ import annotations

import contextlib
import dataclasses
import shutil
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QBuffer, QIODevice, QMimeData, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QDesktopServices,
    QDrag,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QImage,
    QImageReader,
    QMouseEvent,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, publish
from .. import params as p
from ..finish import TARGETS, Report, master
from ..places import FILES, WINDOWS, log, music
from ..words import known, tr
from . import theme as th
from .dialogs import may_replace
from .midi_view import STYLE, Card, _calm, _label

if TYPE_CHECKING:
    from .project_window import ProjectWindow


IMAGES = (".png", ".jpg", ".jpeg")
SIDE = 132
known("le Finder", "l'Explorateur")  # FILES : l'un ou l'autre selon l'ordinateur


def home() -> Path:
    """Le dossier proposé pour les morceaux finis."""
    return music() / APP_NAME


def show_file(path: Path) -> None:
    """Ouvre le dossier, le fichier déjà sélectionné."""
    subprocess.Popen(f'explorer /select,"{path}"' if WINDOWS else ["open", "-R", str(path)])


def show_folder(folder: Path) -> bool:
    """Ouvre ce dossier."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def open_page() -> bool:
    """Ouvre la page d'envoi dans le navigateur."""
    return QDesktopServices.openUrl(QUrl(publish.UPLOAD))


def square(image: QImage) -> QImage:
    """Le plus grand carré au centre d'une image."""
    side = min(image.width(), image.height())
    return image.copy((image.width() - side) // 2, (image.height() - side) // 2, side, side)


def write_cover(source: Path, folder: Path) -> Path | None:
    """La pochette comme SoundCloud la veut : carrée, assez grande, assez légère. L'image d'origine ne change pas."""
    image = QImageReader(str(source)).read()
    if image.isNull():
        return None
    fits = image.width() == image.height() >= publish.COVER_SIDE and source.stat().st_size <= publish.COVER_BYTES
    path = folder / f"{tr('pochette')}{source.suffix.lower() if fits else '.jpg'}"
    if path.exists() and path.samefile(source):  # l'image choisie est celle d'un envoi précédent
        if fits:
            return path
        path = folder / f"{tr('pochette')} SoundCloud.jpg"
    if fits:
        shutil.copyfile(source, path)
        return path
    image = square(image)
    side = max(publish.COVER_SIDE, min(image.width(), 2000))
    image = image.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    flat = QImage(image.size(), QImage.Format.Format_RGB32)  # le JPEG ne connaît pas la transparence
    flat.fill(th.BG)
    g = QPainter(flat)
    g.drawImage(0, 0, image)
    g.end()
    for quality in (92, 80, 65, 50):
        box = QBuffer()
        box.open(QIODevice.OpenModeFlag.WriteOnly)
        flat.save(box, "JPG", quality)  # type: ignore[call-overload]  # Qt veut du texte, quoi qu'en dise sa description
        if box.size() <= publish.COVER_BYTES:
            break
    path.write_bytes(box.data().data())
    return path


class Cover(QPushButton):
    """La pochette : un clic pour la choisir, ou on la dépose dessus."""

    picked = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(SIDE, SIDE)
        self.setAcceptDrops(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"QPushButton {{ background: {th.WELL.name()}; color: {th.DIM.name()}; "
            f"border: 1px dashed {th.LINE.name()}; border-radius: 6px; }}"
            f"QPushButton:hover, QPushButton:focus {{ border-color: {th.SAND.name()}; }}"
        )
        self.setFont(th.font(11))
        self.show_image("")

    def show_image(self, path: str) -> str:
        """Montre l'image et renvoie ce qu'il y a à en dire."""
        image = QImageReader(path).read() if path else QImage()
        self.setIcon(QPixmap())
        self.setText("" if not image.isNull() else tr("Choisir une\npochette"))
        self.setAccessibleName(tr("Pochette, choisir une image"))
        if image.isNull():
            return tr("Cette image ne s'ouvre pas") if path else ""
        ratio = self.devicePixelRatioF()
        side = round((SIDE - 6) * ratio)
        small = QPixmap.fromImage(
            square(image).scaled(
                side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        small.setDevicePixelRatio(ratio)
        self.setIcon(small)
        self.setIconSize(QSize(SIDE - 6, SIDE - 6))
        if min(image.width(), image.height()) < publish.COVER_SIDE:
            return tr(
                "Image un peu petite : SoundCloud demande {n} pixels de côté, elle sera agrandie", n=publish.COVER_SIDE
            )
        return tr("Elle sera recadrée au carré") if image.width() != image.height() else ""

    @staticmethod
    def _image(e: QDropEvent) -> str:
        return next((u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(IMAGES)), "")

    @override
    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        if self._image(e):
            e.acceptProposedAction()

    @override
    def dropEvent(self, e: QDropEvent) -> None:
        e.acceptProposedAction()
        self.picked.emit(self._image(e))


class FileChip(QFrame):
    """Un fichier qu'on attrape ici et qu'on lâche dans la page de SoundCloud."""

    def __init__(self, path: Path, picture: QPixmap | None = None) -> None:
        super().__init__()
        self.setObjectName("chip")
        self.path = path
        self.grip: QPoint | None = None  # où la souris l'a pris
        self.setStyleSheet(
            f"QFrame#chip {{ background: {th.RAISED.name()}; border: 1px solid {th.LINE.name()}; border-radius: 7px; }}"
            f"QFrame#chip:hover {{ border-color: {th.EMBER.name()}; }}"
        )
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(tr("Attrape ce fichier et lâche-le dans la page"))
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 12, 8)
        row.setSpacing(9)
        if picture:
            face = QLabel()
            face.setPixmap(picture)
            row.addWidget(face)
        name = _label(path.name, bold=True)
        name.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        row.addWidget(name)
        row.addWidget(
            _label(
                tr("{size:.0f} Mo", size=path.stat().st_size / 1e6) if path.stat().st_size > 1e6 else "image",
                dim=True,
                size=11,
            )
        )

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.grip = e.position().toPoint() if e.button() == Qt.MouseButton.LeftButton else None

    @override
    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if (
            self.grip is None
            or (e.position().toPoint() - self.grip).manhattanLength() < QApplication.startDragDistance()
        ):
            return
        drag, load = QDrag(self), QMimeData()
        load.setUrls([QUrl.fromLocalFile(str(self.path))])
        drag.setMimeData(load)
        drag.setPixmap(self.grab())
        drag.setHotSpot(QPoint(self.grip))
        self.grip = None
        drag.exec(Qt.DropAction.CopyAction)


class CopyButton(QPushButton):
    """Un bouton qui copie un texte et le dit."""

    def __init__(self, name: str, text: str) -> None:
        super().__init__(tr("Copier"))
        self.text_to_copy = text
        self.setAutoDefault(False)
        self.setAccessibleName(tr("Copier : {name}", name=name))
        self.setMinimumWidth(78)
        self.clicked.connect(self._copy)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text_to_copy)
        self.setText(tr("Copié"))
        QTimer.singleShot(1500, self, lambda: self.setText(tr("Copier")))


class PublishPanel(QDialog):
    """La préparation d'un envoi : le son, la pochette et la fiche."""

    rendered = Signal(object, object, str)  # le son et son bulletin, ou l'erreur

    def __init__(self, window: ProjectWindow, name: str, path: Path | None) -> None:
        super().__init__(window)
        self.model, self.name, self.path = window.model, name, path
        self.kept = publish.recall(path)
        self.sheet = publish.first_sheet(self.kept, name, float(self.model.P[p.G_TEMPO]))
        self.told = dataclasses.replace(self.sheet)  # la fiche telle que le disque la connaît
        folder = self.kept.get("folder")
        self.folder = Path(folder) if isinstance(folder, str) and Path(folder).is_dir() else home()
        self.sound: Path | None = None
        self.report: Report | None = None
        self.busy = False
        self.setWindowTitle(tr("Publier sur SoundCloud"))
        self.setStyleSheet(STYLE)
        self.setModal(False)
        self.pages = QStackedWidget()
        box = QVBoxLayout(self)
        box.setContentsMargins(12, 12, 12, 12)
        box.addWidget(self.pages)
        self.pages.addWidget(self._form())
        self.pages.addWidget(QWidget())
        self.rendered.connect(self._ready)
        # les textes sur deux lignes prennent leur vraie hauteur : sinon la fiche s'ouvre trop courte et les champs se
        # touchent
        self.resize(620, box.totalHeightForWidth(620))

    # --- la fiche ---
    def _form(self) -> QWidget:
        """La fiche à remplir, la finition, le dossier, et de quoi lancer la préparation."""
        page = QWidget()
        rows = QVBoxLayout(page)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        card = self.card = Card(
            tr("La fiche du morceau"),
            tr(
                "Braise calcule le morceau entier, ouvre la page d'envoi de SoundCloud et te donne tout à déposer et à coller. "
                "Rien ne part sans toi."
            ),
        )
        body = QHBoxLayout()
        body.setSpacing(14)
        body.addLayout(self._cover_column())
        grid = self._fields()
        self._add_finish(grid)
        body.addLayout(grid, 1)
        card.box.addLayout(body)
        self.remark = _label("", dim=True, size=11)
        self.remark.setWordWrap(True)
        card.box.addWidget(self.remark)
        rows.addWidget(card)

        rows.addLayout(self._place_row())

        rows.addWidget(self._progress())
        rows.addLayout(self._form_foot())
        self.title.textChanged.connect(self._titled)
        self._set_cover(publish.find_cover(self.sheet.cover))
        self._titled()
        return page

    def _cover_column(self) -> QVBoxLayout:
        """La pochette, et de quoi l'enlever."""
        left = QVBoxLayout()
        self.cover = Cover()
        self.cover.clicked.connect(self._choose_cover)
        self.cover.picked.connect(self._set_cover)
        self.no_cover = QPushButton(tr("Enlever"))
        self.no_cover.setAutoDefault(False)
        self.no_cover.clicked.connect(lambda: self._set_cover(""))
        left.addWidget(self.cover)
        left.addWidget(self.no_cover)
        left.addStretch(1)
        return left

    def _fields(self) -> QGridLayout:
        """Le titre, l'artiste, le genre, les tags et la description."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(7)
        self.title, self.artist, self.tags = (
            QLineEdit(self.sheet.title),
            QLineEdit(self.sheet.artist),
            QLineEdit(self.sheet.tags),
        )
        self.title.setPlaceholderText(tr("Le titre du morceau"))
        self.artist.setPlaceholderText(tr("Ton nom de scène"))
        self.tags.setPlaceholderText(tr("séparés par des virgules"))
        self.genre = _calm(QComboBox())
        self.genre.setEditable(True)
        self.genre.addItems(publish.GENRES)
        self.genre.setCurrentText(self.sheet.genre)
        self.description = QPlainTextEdit(self.sheet.description)
        self.description.setFixedHeight(84)
        self.description.setTabChangesFocus(True)
        for i, (name, w) in enumerate(
            (
                (tr("Titre"), self.title),
                (tr("Artiste"), self.artist),
                (tr("Genre"), self.genre),
                (tr("Tags"), self.tags),
                (tr("Description"), self.description),
            )
        ):
            label = _label(name)
            label.setBuddy(w)
            w.setAccessibleName(name)
            grid.addWidget(
                label, i, 0, Qt.AlignmentFlag.AlignTop if w is self.description else Qt.AlignmentFlag.AlignVCenter
            )
            grid.addWidget(w, i, 1)
        return grid

    def _add_finish(self, grid: QGridLayout) -> None:
        """La finition, et ce qu'elle fait au son."""
        self.finish = _calm(QComboBox())
        self.finish.setAccessibleName(tr("Finition"))
        for t in TARGETS.values():
            self.finish.addItem(t.name if t.level is None else f"{t.name}, {t.level:.0f} LUFS".replace("-", "−"), t.key)
        self.finish.setCurrentIndex(list(TARGETS).index(publish.finish_of(self.kept, "envoi", "soundcloud")))
        self.finish_help = _label("", dim=True, size=11)
        self.finish_help.setWordWrap(True)
        self.finish_help.setMinimumHeight(30)  # la place de deux lignes, quel que soit le choix
        self.finish_help.setAlignment(Qt.AlignmentFlag.AlignTop)

        def tell() -> None:
            self.finish_help.setText(TARGETS[self.finish.currentData()].help)

        self.finish.currentIndexChanged.connect(tell)
        tell()
        grid.addWidget(_label(tr("Finition")), 5, 0)
        grid.addWidget(self.finish, 5, 1)
        grid.addWidget(self.finish_help, 6, 1)

    def _place_row(self) -> QHBoxLayout:
        """Le dossier où le morceau sera posé."""
        where = QHBoxLayout()
        self.place = _label("", dim=True, size=11)
        self.change = QPushButton(tr("Changer de dossier..."))
        self.change.setAutoDefault(False)
        self.change.clicked.connect(self._choose_folder)
        where.addWidget(self.place, 1)
        where.addWidget(self.change)
        return where

    def _progress(self) -> QProgressBar:
        """La barre qui bouge pendant le calcul."""
        self.wait = QProgressBar()
        self.wait.setRange(0, 0)
        self.wait.setTextVisible(False)
        self.wait.setFixedHeight(5)
        keep = self.wait.sizePolicy()
        keep.setRetainSizeWhenHidden(True)  # rien ne bouge quand le calcul commence
        self.wait.setSizePolicy(keep)
        self.wait.hide()
        return self.wait

    def _form_foot(self) -> QHBoxLayout:
        """Ce qui se passe, « Annuler » et « Préparer l'envoi »."""
        foot = QHBoxLayout()
        self.state = _label("", dim=True, size=11)
        cancel = QPushButton(tr("Annuler"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.close)
        self.go = QPushButton(tr("Préparer l'envoi"))
        self.go.setDefault(True)
        self.go.clicked.connect(self.prepare)
        foot.addWidget(self.state, 1)
        foot.addWidget(cancel)
        foot.addWidget(self.go)
        return foot

    def _titled(self) -> None:
        name = self.title.text().strip()
        self.go.setEnabled(bool(name) and not self.busy)
        file = publish.sound_path(self.folder, publish.Sheet(name or tr("Titre")))
        text = tr("Dans {folder}", folder=file.parent)
        self.place.setText(self.place.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 430))
        self.place.setToolTip(str(file.parent))

    def _set_cover(self, path: str) -> None:
        self.sheet.cover = path
        self.remark.setText(self.cover.show_image(path))
        self.remark.setVisible(bool(self.remark.text()))
        self.no_cover.setVisible(bool(path))

    def _choose_cover(self) -> None:
        start = str(Path(self.sheet.cover).parent) if self.sheet.cover else str(Path.home() / "Pictures")
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Choisir une pochette"), start, tr("Images (*.png *.jpg *.jpeg)")
        )
        if name:
            self._set_cover(name)

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(
            self,
            tr("Où ranger les morceaux à publier ?"),
            str(self.folder if self.folder.is_dir() else self.folder.parent),
        )
        if name:
            self.folder = Path(name)
            self._titled()

    def _read(self) -> publish.Sheet:
        return publish.Sheet(
            self.title.text().strip(),
            self.artist.text().strip(),
            self.genre.currentText().strip(),
            publish.tidy_tags(self.tags.text()),
            self.description.toPlainText().strip(),
            self.sheet.cover,
        )

    @override
    def closeEvent(self, e: QCloseEvent) -> None:
        """Une fiche commencée se retrouve à la prochaine ouverture, même sans avoir rien envoyé."""
        sheet = self._read()
        if self.name and sheet != self.told:
            kept = publish.recall(self.path)
            kept["songs"][self.name] = dataclasses.asdict(sheet)
            try:
                publish.save(self.path, kept)
            except OSError:
                log.exception("fiche de « %s »", self.name)
        super().closeEvent(e)

    # --- le rendu ---
    def prepare(self) -> None:
        """Lance le calcul du morceau, puis montre ce qu'il faut déposer et coller."""
        if self.busy or not self.title.text().strip():
            return
        self.sheet = self._read()
        path = publish.sound_path(self.folder, self.sheet)
        if path.exists() and not may_replace(self, path.name):
            return
        params, patterns, song, pads = self.model.snapshot()
        target = self.finish.currentData()
        self._work(True)

        def work() -> None:
            sound, report, error = None, None, ""
            try:
                audio, report = master(params, patterns, song, pads, target)
                sound = publish.packed(audio)
            except Exception as e:  # noqa: BLE001 (dans un fil à part, l'erreur doit revenir à la fenêtre)
                log.exception("rendu pour la publication")
                error = str(e) or type(e).__name__
            with contextlib.suppress(RuntimeError):  # la fenêtre n'existe plus
                self.rendered.emit(sound, report, error)

        threading.Thread(target=work, daemon=True).start()

    def _work(self, on: bool) -> None:
        self.busy = on
        self.wait.setVisible(on)
        for w in (self.card, self.change):  # la fiche est déjà partie avec le calcul
            w.setEnabled(not on)
        self.go.setText(tr("Calcul en cours...") if on else tr("Préparer l'envoi"))
        self.state.setText(tr("Tu peux continuer à jouer pendant ce temps") if on else "")
        self._titled()

    def _ready(self, sound: bytes | None, report: Report | None, error: str) -> None:
        self._work(False)
        if not self.isVisible():
            return  # fermée entre-temps : rien n'est écrit, rien ne s'ouvre
        cover = None
        if error or sound is None:
            QMessageBox.warning(self, APP_NAME, tr("Préparation impossible : {error}", error=error))
            return
        try:
            made = publish.write(self.folder, self.sheet, sound)
            self.sound, self.report = made, report
            if self.sheet.cover:
                cover = write_cover(Path(self.sheet.cover), made.parent)
            # la fenêtre principale a pu choisir la sienne entre-temps
            chosen = publish.recall(self.path).get("finitions")
            self.kept["finitions"] = chosen if isinstance(chosen, dict) else {}
            publish.choose_finish(self.kept, "envoi", self.finish.currentData())
            publish.remember(self.path, self.kept, self.name, self.sheet, self.folder)
            self.told = dataclasses.replace(self.sheet)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP_NAME, tr("Préparation impossible : {error}", error=e))
            return
        self._show_parcel(made, cover)
        show_file(made)
        if not open_page():
            self.state_of_page.setText(tr("La page ne s'est pas ouverte : va sur {page}", page=publish.UPLOAD))

    # --- ce qu'il reste à faire ---
    def _show_parcel(self, sound: Path, cover: Path | None) -> None:
        """Ce qu'il reste à faire à la main sur la page de SoundCloud, étape par étape."""
        if old := self.pages.widget(1):
            self.pages.removeWidget(old)
            old.deleteLater()
        page = QWidget()
        rows = QVBoxLayout(page)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)

        rows.addWidget(self._drop_card(sound))

        rows.addWidget(self._paste_card(cover))

        rows.addWidget(
            Card(
                tr("3. Choisis qui l'entend"),
                tr(
                    "Prends « Privé » si tu veux le réécouter là-bas avant de le montrer : tu pourras le passer en public ensuite."
                ),
            )
        )
        rows.addLayout(self._parcel_foot())
        rows.addStretch(1)
        self.pages.addWidget(page)
        self.pages.setCurrentIndex(1)
        self._float(True)

    def _drop_card(self, sound: Path) -> Card:
        """Le fichier à glisser sur la page."""
        drop = Card(
            tr("1. Dépose le morceau"),
            tr("Connecte-toi sur la page SoundCloud qui vient de s'ouvrir, puis fais-y glisser ce fichier."),
        )
        line = QHBoxLayout()
        line.addWidget(FileChip(sound))
        line.addStretch(1)
        find = QPushButton(tr("Montrer dans {files}", files=tr(FILES)))
        find.setAutoDefault(False)
        find.clicked.connect(lambda: show_file(sound))
        line.addWidget(find)
        drop.box.addLayout(line)
        if self.report:
            told = _label(
                tr("Finition {name} : {said}.", name=self.report.target.name, said=self.report.text()),
                dim=True,
                size=11,
            )
            told.setWordWrap(True)
            drop.box.addWidget(told)
        return drop

    def _paste_card(self, cover: Path | None) -> Card:
        """Chaque ligne de la fiche avec son bouton « Copier », et la pochette."""
        paste = Card(tr("2. Colle la fiche"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        grid.setColumnStretch(1, 1)
        self.copies: dict[str, CopyButton] = {}
        for i, (name, text) in enumerate(self.sheet.lines()):
            value = _label("")
            value.setText(value.fontMetrics().elidedText(" ".join(text.split()), Qt.TextElideMode.ElideRight, 380))
            value.setTextFormat(Qt.TextFormat.PlainText)
            value.setToolTip(text)
            self.copies[name] = CopyButton(name, text)
            for column, w in enumerate((_label(name, dim=True), value, self.copies[name])):
                grid.addWidget(w, i, column)
        paste.box.addLayout(grid)
        if cover:
            line = QHBoxLayout()
            ratio = self.devicePixelRatioF()
            face = QPixmap(str(cover)).scaled(
                round(34 * ratio),
                round(34 * ratio),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            face.setDevicePixelRatio(ratio)
            line.addWidget(FileChip(cover, face))
            line.addWidget(_label(tr("La pochette se glisse aussi"), dim=True, size=11))
            line.addStretch(1)
            paste.box.addLayout(line)
        return paste

    def _parcel_foot(self) -> QHBoxLayout:
        """Revenir, rouvrir la page, terminer."""
        foot = QHBoxLayout()
        back = QPushButton(tr("Revenir à la fiche"))
        again = QPushButton(tr("Rouvrir la page"))
        done = QPushButton(tr("Terminé"))
        back.clicked.connect(self._back)
        again.clicked.connect(open_page)
        done.clicked.connect(self.close)
        self.state_of_page = _label("", dim=True, size=11)
        self.state_of_page.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        foot.addWidget(back)
        foot.addWidget(self.state_of_page, 1)
        for w in (back, again):
            w.setAutoDefault(False)
        foot.addWidget(again)
        foot.addWidget(done)
        done.setDefault(True)
        return foot

    def _back(self) -> None:
        self.pages.setCurrentIndex(0)
        self._float(False)

    def _float(self, on: bool) -> None:
        """Pendant qu'on colle, la fenêtre reste par-dessus le navigateur."""
        at = self.pos()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        self.move(at)
        self.show()
        self.adjustSize()
