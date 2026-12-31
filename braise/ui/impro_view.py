"""Garder l'impro : le bouton de la vue Live, ses menus, et l'écriture du morceau dans mes morceaux.

Rien ne s'arrête pendant qu'on garde : le projet à l'écran continue de jouer, et l'impro devient un fichier à côté.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QContextMenuEvent, QEnterEvent, QMouseEvent, QPaintEvent
from PySide6.QtWidgets import QMenu, QMessageBox, QWidget

from .. import APP_NAME, project, shelf
from ..diary import Memory, Passage
from ..impro import compose
from ..places import CMD, log
from ..words import tr
from . import theme as th
from .canvas import Canvas

if TYPE_CHECKING:
    from .main import Window

FOLDER = "Impros"  # dans le dossier de mes morceaux
MINUTES = (5, 2, 1)
PHRASE = 4  # mesures : ce qu'on garde commence au début d'une phrase
SHOWN = 80  # tours de l'écran : le bouton dit deux secondes que c'est gardé


def lasting(seconds: float) -> str:
    """Une durée, en minutes et secondes."""
    return f"{round(seconds) // 60}:{round(seconds) % 60:02d}"


def last_minutes(passage: Passage, minutes: int) -> int:
    """Les mesures des dernières minutes, à partir d'un début de phrase."""
    wanted = min(passage.bars, round(minutes * passage.tempo / PHRASE))
    return passage.bars - (passage.bars - wanted) // PHRASE * PHRASE


def fresh_path(folder: Path, began: float) -> Path:
    """Un nom qui dit quand on a joué, et qui n'écrase rien."""
    name = "Impro " + time.strftime("%Y-%m-%d %Hh%M", time.localtime(began))
    path, n = folder / f"{name}.braise", 1
    while path.exists():
        n += 1
        path = folder / f"{name} ({n}).braise"
    return path


class Impros(QObject):
    """La mémoire du jeu, côté fenêtre : ce qu'on peut garder, et comment."""

    written = Signal(str, str, str)  # fichier, erreur, ce qu'il contient
    kept = Signal()

    def __init__(self, window: Window) -> None:
        super().__init__(window)
        self.window, self.model = window, window.model
        self.memory = Memory(window.engine)
        self.last: Path | None = None  # la dernière gardée
        self.busy = False
        self.written.connect(self._written)

    def tick(self) -> None:
        """À chaque tour de l'écran : retient ce qui vient de se jouer."""
        self.memory.tick(self.model.song, self.model.pads, self.model.owner)

    def keep(self, passage: Passage | None = None, bars: int | None = None) -> None:
        """Fait un morceau de ce passage, ou du dernier joué : en entier, ou ses `bars` dernières mesures."""
        passage = passage or self.memory.latest()
        if passage is None:
            self.model.hint.emit(tr("Rien à garder pour l'instant : joue au moins une mesure"))
            return
        if self.busy:
            return
        if passage is self.memory.now:
            self.memory.dress(passage)
        passage, count = passage.frozen(), bars or passage.bars
        folder, late, loose = shelf.ready(self.window.songs_folder) / FOLDER, self.model.latency, self.model.loose
        said = tr("{bars} mesures, {time}", bars=count, time=lasting(passage.seconds(count)))

        def work() -> None:
            path, error = folder, ""
            try:
                song = compose(passage, count, late, loose)
                path = fresh_path(folder, passage.began)
                project.save(path, *song)
            except Exception as e:  # noqa: BLE001 (dans un fil à part, l'erreur doit revenir à la fenêtre)
                log.exception("impro vers %s", path)
                error = str(e) or type(e).__name__
            with contextlib.suppress(RuntimeError):  # la fenêtre n'existe plus
                self.written.emit(str(path), error, said)

        self.busy = True
        self.window.exports += 1  # quitter attendra que ce soit écrit
        threading.Thread(target=work, daemon=True).start()

    def _written(self, path: str, error: str, said: str) -> None:
        self.busy = False
        self.window.exports -= 1
        if error:
            QMessageBox.warning(self.window, APP_NAME, tr("Impossible de garder l'impro : {error}", error=error))
            return
        self.last = Path(path)
        self.kept.emit()
        self.model.hint.emit(
            tr(
                "Gardée : « {name} », {said}   (Fichier > Mes morceaux > {folder}, ou {cmd}+Maj+G pour l'ouvrir)",
                name=self.last.stem,
                said=said,
                folder=FOLDER,
                cmd=CMD,
            )
        )

    def open_last(self) -> None:
        """Ouvre la dernière impro gardée, prête à jouer."""
        if self.last and self.last.is_file():
            self.window.open_mine(self.last)
        else:
            self.model.hint.emit(tr("Aucune impro gardée depuis l'ouverture de Braise"))

    # --- les choix ---
    def choices(self) -> list[tuple[str, Callable[[], None]] | None]:
        """Ce qu'on peut garder, du plus récent au plus ancien ; None : un trait."""
        out: list[tuple[str, Callable[[], None]] | None] = []
        latest = self.memory.latest()
        if latest:
            out.append((self._name(tr("Tout le passage"), latest, latest.bars), partial(self.keep, latest)))
            for n in MINUTES:
                bars = last_minutes(latest, n)
                if bars < latest.bars:
                    title = tr("Les {n} dernières minutes", n=n) if n > 1 else tr("La dernière minute")
                    out.append((self._name(title, latest, bars), partial(self.keep, latest, bars)))
        before = [q for q in reversed(self.memory.past) if q is not latest]
        if before:
            out.append(None)
        for q in before:
            title = tr("Passage de {time}", time=time.strftime("%H:%M", time.localtime(q.began)))
            out.append((self._name(title, q, q.bars), partial(self.keep, q)))
        return out

    @staticmethod
    def _name(title: str, passage: Passage, bars: int) -> str:
        return f"{title}   ({tr('{bars} mesures, {time}', bars=bars, time=lasting(passage.seconds(bars)))})"

    def fill(self, menu: QMenu) -> None:
        """Remplit un menu de tout ce qu'on peut garder."""
        menu.clear()
        choices = self.choices()
        for choice in choices or [(tr("Rien à garder pour l'instant : joue au moins une mesure"), lambda: None)]:
            if choice is None:
                menu.addSeparator()
                continue
            a = QAction(choice[0], menu)
            a.setEnabled(bool(choices))
            a.triggered.connect(lambda _=False, act=choice[1]: act())
            menu.addAction(a)


class KeepButton(Canvas):
    """« Garder l'impro », et ce que Braise a retenu jusqu'ici. Clic droit : choisir combien."""

    def __init__(self, impros: Impros, parent: QWidget | None = None) -> None:
        super().__init__(impros.model, parent)
        self.impros = impros
        self.setFixedSize(128, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Garder l'impro"))
        self.said, self.glow = "", 0
        impros.kept.connect(self._light)

    def _light(self) -> None:
        self.glow = SHOWN
        self.update()

    def tick(self) -> None:
        """À chaque tour de l'écran : redessine si le passage s'allonge."""
        q = self.impros.memory.latest()
        said = tr("{bars} mes., {time}", bars=q.bars, time=lasting(q.seconds(q.bars))) if q else ""
        faded = self.glow == 1
        self.glow = max(0, self.glow - 1)
        if said != self.said or faded:
            self.said = said
            self.update()

    @override
    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.impros.keep()

    @override
    def contextMenuEvent(self, _e: QContextMenuEvent) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.impros.fill(menu)
        menu.popup(self.mapToGlobal(self.rect().bottomLeft()))

    @override
    def enterEvent(self, _e: QEnterEvent) -> None:
        self.model.hint.emit(
            tr(
                "Fait un morceau modifiable de ce que tu viens de jouer, sans rien arrêter   ({cmd}+G ; clic droit : "
                "choisir combien, ou un passage d'avant)",
                cmd=CMD,
            )
        )

    @override
    def leaveEvent(self, _e: QEvent) -> None:
        self.model.hint.emit("")

    @override
    def paintEvent(self, _e: QPaintEvent) -> None:
        g, align = self.painter(), Qt.AlignmentFlag
        on = self.glow > 0
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(th.EMBER if on else th.RAISED2 if self.said else th.RAISED)
        g.drawRoundedRect(QRectF(self.rect()), 7, 7)
        g.setPen(th.BG if on else th.TEXT if self.said else th.DIM)
        g.setFont(th.font(12, True))
        place = QRectF(4, 5, self.width() - 8, 16)
        th.write(g, place, align.AlignCenter, tr("Gardée") if on else tr("Garder l'impro"))
        g.setFont(th.font(10))
        g.setPen(th.BG if on else th.DIM)
        th.write(g, place.translated(0, 16), align.AlignCenter, self.said or tr("rien pour l'instant"))
