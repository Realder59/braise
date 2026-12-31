"""Ce que Windows ne fait pas de lui-même : une seule Braise à la fois, une fenêtre à la taille de l'écran."""

from __future__ import annotations

import getpass
import os
from collections.abc import Callable
from pathlib import Path

from PySide6.QtNetwork import QLocalServer, QLocalSocket

APP_ID = "Braise.Groovebox"  # le même que celui des raccourcis : la barre des tâches les réunit
NEEDED = (1365, 910)  # la plus petite fenêtre, avec sa barre de titre


def name() -> str:
    """Le nom sous lequel cette ouverture de Braise s'annonce aux suivantes."""
    return f"Braise-{getpass.getuser()}"


def fit(width: float, height: float) -> float:
    """De combien réduire Braise pour qu'elle tienne dans cet espace ; 1 s'il suffit."""
    return max(0.5, min(1.0, width / NEEDED[0], height / NEEDED[1]))


def prepare() -> float:
    """À appeler avant de créer l'application. Rend la réduction choisie."""
    scale = 1.0
    try:
        import ctypes
        from ctypes import wintypes

        system = ctypes.windll  # type: ignore[attr-defined]  # n'existe que sous Windows
        user = system.user32
        system.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # celui que Qt choisit aussi : des pixels vrais
        area = wintypes.RECT()
        if user.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):  # l'écran, moins la barre des tâches
            zoom = (user.GetDpiForSystem() or 96) / 96
            scale = fit((area.right - area.left) / zoom, (area.bottom - area.top) / zoom)
    except (OSError, AttributeError):
        pass
    if scale < 1.0:
        os.environ.setdefault("QT_SCALE_FACTOR", f"{scale:.3f}")
    return scale


def knock(paths: list[str], door: str | None = None) -> bool:
    """Braise est déjà ouverte ? Alors c'est elle qui ouvre ce projet, et elle passe devant."""
    line = QLocalSocket()
    line.connectToServer(door or name())
    if not line.waitForConnected(300):
        return False
    try:
        import ctypes

        system = ctypes.windll  # type: ignore[attr-defined]  # n'existe que sous Windows
        system.user32.AllowSetForegroundWindow(-1)
    except (OSError, AttributeError):
        pass
    line.write((str(Path(paths[0]).resolve()) if paths else "").encode("utf-8") + b"\n")
    line.waitForBytesWritten(1000)
    line.disconnectFromServer()
    return True


class Door(QLocalServer):
    """Attend les autres lancements de Braise."""

    def __init__(self, opened: Callable[[Path | None], None], door: str | None = None) -> None:
        super().__init__()
        self.opened = opened
        self.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.newConnection.connect(self._visit)
        self.listen(door or name())

    def _visit(self) -> None:
        while (line := self.nextPendingConnection()) is not None:

            def read(line: QLocalSocket = line) -> None:
                if line.canReadLine():
                    text = bytes(line.readLine().data()).decode("utf-8", "replace").strip()
                    line.deleteLater()
                    self.opened(Path(text) if text else None)

            line.readyRead.connect(read)
            read()
