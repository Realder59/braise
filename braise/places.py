"""Ce qui change d'un système à l'autre : les dossiers, et quelques mots."""

from __future__ import annotations

import contextlib
import logging
import os
import sys
import threading
import time
from pathlib import Path
from types import TracebackType

WINDOWS = sys.platform == "win32"

if WINDOWS:
    _home = Path.home() / "AppData"
    DATA = Path(os.environ.get("APPDATA") or _home / "Roaming") / "Braise"
    CACHE = Path(os.environ.get("LOCALAPPDATA") or _home / "Local") / "Braise"
else:
    DATA = Path.home() / "Library" / "Application Support" / "Braise"
    CACHE = Path.home() / "Library" / "Caches" / "Braise"

CMD = "Ctrl" if WINDOWS else "Cmd"
COMPUTER = "PC" if WINDOWS else "Mac"
FILES = "l'Explorateur" if WINDOWS else "le Finder"
DEMOS = Path(__file__).resolve().parents[1] / "demos"  # les morceaux écrits avec Braise
EXAMPLES = ("Premières braises",)  # ceux que l'appli emporte
JOURNAL = CACHE / "journal.txt"
JOURNAL_MAX = 200_000  # octets ; au-delà on repart d'un fichier vide
log = logging.getLogger("braise")


def music() -> Path:
    """Le dossier de musique de l'ordinateur, sinon le dossier personnel."""
    folder = Path.home() / "Music"
    return folder if folder.is_dir() else Path.home()


def journal(who: str) -> None:
    """Lancée d'un double-clic, l'appli n'a pas de console où dire ses erreurs : elles vont dans un fichier. Il n'est créé
    que s'il y a quelque chose à y écrire. Chacun des trois processus appelle ceci à son départ."""
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        if JOURNAL.exists() and JOURNAL.stat().st_size > JOURNAL_MAX:
            JOURNAL.unlink()
        file = logging.FileHandler(JOURNAL, encoding="utf-8", errors="replace", delay=True)
    except OSError:  # disque plein ou dossier interdit : Braise joue quand même
        return
    file.setFormatter(logging.Formatter(f"%(asctime)s [{who}] %(name)s : %(message)s"))
    root = logging.getLogger()
    root.addHandler(file)
    if sys.stderr is not None:
        root.addHandler(logging.StreamHandler())
    sys.excepthook = _fell
    threading.excepthook = lambda a: _fell(a.exc_type, a.exc_value or a.exc_type(), a.exc_traceback)
    if sys.stderr is None:  # sous Windows, sans console : ce que disent les bibliothèques va au même endroit
        with contextlib.suppress(OSError):
            sys.stderr = sys.stdout = JOURNAL.open("a", encoding="utf-8", errors="replace", buffering=1)
            print(f"--- {who}, {time.strftime('%Y-%m-%d %H:%M:%S')}")


def _fell(kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
    """Une erreur que personne n'attendait."""
    if issubclass(kind, KeyboardInterrupt):
        return
    log.error("erreur imprévue", exc_info=(kind, error, trace))
