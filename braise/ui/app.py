"""Le départ de Braise : l'application, ses couleurs, la fenêtre qui s'ouvre et se rouvre dans une autre langue."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, override

from PySide6.QtCore import QEvent, QLibraryInfo, QLocale, Qt, QTimer, QTranslator
from PySide6.QtGui import QFileOpenEvent, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from .. import APP_NAME, words
from ..engine import Engine
from ..places import DEMOS, WINDOWS
from ..words import tr
from . import theme as th
from . import trackpad
from .main import Window
from .panels import LIVE

if TYPE_CHECKING:
    from .windows import Door


class App(QApplication):
    """Reçoit aussi les projets ouverts par un double-clic dans le Finder."""

    window: Window | None = None
    waiting: Path | None = None
    door: Door | None = None  # Windows : ce par quoi une seconde ouverture de Braise s'annonce

    def begin(self) -> Window:
        """Ouvre la fenêtre et met le son en route."""
        engine = Engine()
        self.window = w = Window(engine)
        w.set_view(LIVE)
        engine.start()
        w.desk.start()
        # le menu d'où vient l'ordre se referme d'abord
        w.language_changed.connect(lambda: QTimer.singleShot(0, self.move))
        QTimer.singleShot(0, lambda: trackpad.listen(w))  # une fois la fenêtre à l'écran
        return w

    def move(self) -> None:
        """La même fenêtre, au même endroit, dans la langue qu'on vient de choisir. Le projet passe par la session,
        comme en quittant."""
        old = self.window
        if old is None:
            return
        old.moving, place, plain = True, old.saveGeometry(), old.windowState() == Qt.WindowState.WindowNoState
        self.setQuitOnLastWindowClosed(False)
        if not old.close():  # la session n'a pas pu être écrite : on ne risque pas de la perdre
            old.moving = False
            self.setQuitOnLastWindowClosed(True)
            return
        translate_buttons(self)
        new = self.begin()
        new.resume(old)
        new.restoreGeometry(place)
        if plain:
            new.setGeometry(old.geometry())
        new.show()
        old.deleteLater()
        self.setQuitOnLastWindowClosed(True)

    @override
    def event(self, e: QEvent) -> bool:
        if isinstance(e, QFileOpenEvent) and e.file():
            if self.window is None:
                self.waiting = Path(e.file())
            elif self.window._keep_changes(tr("ouvrir un autre projet")):
                self.window.open_path(Path(e.file()))
            return True
        return super().event(e)

    def visit(self, path: Path | None) -> None:
        """Windows : Braise vient d'être lancée une seconde fois, peut-être avec un projet."""
        w = self.window
        if w is None:
            self.waiting = path
            return
        w.setWindowState(w.windowState() & ~Qt.WindowState.WindowMinimized)
        w.raise_()
        w.activateWindow()
        if path and w._keep_changes(tr("ouvrir un autre projet")):
            w.open_path(path)


_buttons: list[QTranslator] = []  # la traduction en place


def translate_buttons(app: QApplication) -> None:
    """Les boutons courants des boîtes de dialogue. Sur Mac, c'est le système qui s'en charge."""
    if not WINDOWS:
        return
    while _buttons:
        app.removeTranslator(_buttons.pop())
    fresh = QTranslator(app)
    if fresh.load(f"qtbase_{words.current()}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(fresh)
        _buttons.append(fresh)


def dress(app: QApplication) -> None:
    """Le nom, le style et les couleurs."""
    translate_buttons(app)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)  # la barre de titre suit la fenêtre
    pal = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, th.PANEL),
        (QPalette.ColorRole.WindowText, th.TEXT),
        (QPalette.ColorRole.Base, th.WELL),
        (QPalette.ColorRole.Text, th.TEXT),
        (QPalette.ColorRole.Button, th.RAISED2),
        (QPalette.ColorRole.ButtonText, th.TEXT),
        (QPalette.ColorRole.Highlight, th.EMBER),
        (QPalette.ColorRole.HighlightedText, th.BG),
    ):
        pal.setColor(role, color)
    app.setPalette(pal)


def run() -> int:
    """Ouvre Braise et rend le code de sortie."""
    asked = [a for a in sys.argv[1:] if a.lower().endswith(".braise")] if WINDOWS else []
    scale = 1.0
    if WINDOWS:
        from . import windows

        scale = windows.prepare()
    app = App(sys.argv)
    if WINDOWS and windows.knock(asked):
        return 0
    words.start(QLocale.system().uiLanguages()[0] if QLocale.system().uiLanguages() else "")
    dress(app)
    window = app.begin()
    if WINDOWS:
        app.setWindowIcon(QIcon(str(DEMOS.parent / "braise.ico")))
        app.door = windows.Door(app.visit)
        app.waiting = Path(asked[0]) if asked else None
    window.showMaximized() if scale < 1.0 else window.show()
    window.raise_()
    window.activateWindow()
    if app.waiting:
        window.open_path(app.waiting)
    return app.exec()
