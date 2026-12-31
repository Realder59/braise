"""Le moteur compilé : où il est rangé, et quand il faut le refaire.

Numba compile le moteur la première fois qu'on s'en sert, ce qui prend une minute, puis relit le résultat. Il est rangé
ici sous l'empreinte du code dont il vient : une nouvelle version de l'interface le garde, une nouvelle version du
moteur en prend un autre. L'appli empaquetée arrive avec le sien, fait par `scripts/compile_engine.py`. Sur un
processeur d'un autre modèle, Numba n'y trouve pas son compte et recompile de lui-même, une fois.
"""

from __future__ import annotations

import functools
import hashlib
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from .places import CACHE

# le code compilé, et les nombres qu'il a figés
SOURCES = ("dsp.py", "bricks.py", "machines.py", "loud.py", "params.py")
STAMP = "empreinte.txt"
KEPT = 3  # les moteurs gardés, le dernier compris
place: Path | None = None  # un autre endroit, le temps de fabriquer l'appli


def shipped() -> Path | None:
    """Le moteur livré avec l'appli ; rien quand Braise tourne depuis son code."""
    inside = getattr(sys, "_MEIPASS", None)  # le dossier que PyInstaller ouvre
    return Path(inside) / "moteur" if inside and getattr(sys, "frozen", False) else None


def print_of(folder: Path) -> str:
    """L'empreinte du code d'un dossier."""
    seen = hashlib.sha256()
    for name in SOURCES:
        seen.update((folder / name).read_bytes())
    return seen.hexdigest()[:16]


@functools.cache
def stamp() -> str:
    """L'empreinte du moteur : elle change dès qu'un de ses fichiers change."""
    ready = shipped()
    return (ready / STAMP).read_text("utf-8").strip() if ready else print_of(Path(__file__).parent)


def folder() -> Path:
    """Où ranger le moteur compilé qui correspond à cette empreinte."""
    return place or CACHE / "moteur" / stamp()


def settle() -> None:
    """Met en place le moteur livré, s'il n'y est pas déjà, et enlève les plus anciens."""
    here = folder()
    if here.is_dir():
        os.utime(here)  # le dernier servi : on le garde
        return
    here.parent.mkdir(parents=True, exist_ok=True)
    ready = shipped()
    if ready:
        half = here.with_name(f"{here.name}.{os.getpid()}")
        try:
            shutil.copytree(ready, half)
            half.replace(here)  # d'un coup : jamais un moteur à moitié copié
        except OSError:  # déjà là entre-temps, ou plus de place : Numba fera sans
            shutil.rmtree(half, ignore_errors=True)
    here.mkdir(exist_ok=True)
    if place is None:
        others = sorted(
            (f for f in here.parent.iterdir() if f.is_dir() and f != here),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        )
        for old in others[KEPT - 1 :]:
            shutil.rmtree(old, ignore_errors=True)


def use() -> None:
    """À appeler avant d'importer numba."""
    settle()
    os.environ["NUMBA_CACHE_LOCATOR_CLASSES"] = f"{__name__}.Locator"


class Locator:
    """Ce que Numba demande pour ranger une fonction compilée : où, à quel code elle correspond, et comment la nommer."""

    def __init__(self, func: Callable, file: str) -> None:
        self._py_file, self._line = file, func.__code__.co_firstlineno

    @classmethod
    def from_function(cls, func: Callable, file: str) -> Locator:
        """Le nom que Numba appelle pour en faire un."""
        return cls(func, file)

    def ensure_cache_path(self) -> None:
        """Crée le dossier du cache s'il manque."""
        folder().mkdir(parents=True, exist_ok=True)

    def get_cache_path(self) -> str:
        """Où ranger le code compilé."""
        return str(folder())

    def get_source_stamp(self) -> str:
        """L'empreinte du moteur : si elle change, tout est recompilé."""
        return stamp()

    def get_disambiguator(self) -> str:
        """De quoi distinguer deux fonctions du même nom : leur ligne."""
        return str(self._line)
