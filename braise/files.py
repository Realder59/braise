"""Lire et écrire des fichiers sans jamais perdre ce qu'ils contiennent."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from itertools import count
from pathlib import Path
from typing import Any

from .places import WINDOWS, log

# Tout ce que peut provoquer un fichier abîmé, ou écrit par quelqu'un qui voudrait nuire
BROKEN = (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, RecursionError)
# Un fichier plus gros n'est pas de Braise : le lire remplirait la mémoire pour rien
LIGHT = 16 * 2**20  # des réglages, une langue
HEAVY = 384 * 2**20  # un projet : seize pads de trente secondes en prennent 180 au pire, et tout le reste 75
# Les noms que Windows garde pour lui, quelle que soit l'extension
RESERVED = {"con", "prn", "aux", "nul", *(f"{x}{n}" for x in ("com", "lpt") for n in range(1, 10))}


class DamagedError(ValueError):
    """Un fichier qu'on ne peut pas relire, avec la phrase à montrer."""


@contextmanager
def reading(say: Callable[[Exception], str]) -> Iterator[None]:
    """Tout ce qui cloche pendant la lecture d'un fichier devient un `DamagedError`. `say` : ce qu'on en dira."""
    try:
        yield
    except DamagedError:
        raise
    except BROKEN as e:
        raise DamagedError(say(e)) from e


def read_text(path: Path, most: int = LIGHT, encoding: str = "utf-8") -> str:
    """Relit un texte, s'il ne dépasse pas `most` octets. Sous Windows, un antivirus peut le tenir un instant : on
    insiste un peu."""

    def act() -> bytes:
        with path.open("rb") as f:
            if os.fstat(f.fileno()).st_size > most:
                from .words import tr  # ici seulement : les langues se lisent avec ce module

                raise DamagedError(tr("fichier trop gros pour Braise"))
            return f.read(most)

    return _patiently(act).decode(encoding)


def read_json(path: Path, most: int = LIGHT) -> Any:
    """Relit un JSON, s'il ne dépasse pas `most` octets."""
    return json.loads(read_text(path, most))


def _patiently[T](act: Callable[[], T], seconds: float = 3.0) -> T:
    until = time.monotonic() + seconds
    while True:
        try:
            return act()
        except PermissionError:
            if not WINDOWS or time.monotonic() > until:
                raise
            time.sleep(0.1)


def move(source: Path, to: Path) -> None:
    """Donne à un fichier ou à un dossier tout juste écrit son vrai nom."""
    _patiently(lambda: source.replace(to))


@contextmanager
def replacing(path: Path) -> Iterator[Path]:
    """Prête un nom provisoire où écrire. Le fichier ne prend sa place qu'une fois complet : une coupure, une erreur
    ou un disque plein laissent l'ancien intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_name(path.name + ".tmp")
    try:
        yield fresh
        with fresh.open("rb+") as f:
            os.fsync(f.fileno())  # sur le disque avant de prendre la place de l'autre
        move(fresh, path)
    except BaseException:
        fresh.unlink(missing_ok=True)
        raise


def write_whole(path: Path, text: str) -> None:
    """Écrit un texte en entier ou pas du tout : l'ancien fichier reste si l'écriture échoue."""
    with replacing(path) as fresh:
        fresh.write_text(text, "utf-8")


def set_aside(path: Path) -> Path | None:
    """Un fichier illisible ne s'écrase pas : il change de nom, et ce qu'il contenait se retrouvera peut-être.
    Un dossier, lui, reste où il est."""
    if not path.is_file():
        return None
    for n in count(1):
        to = path.with_name(f"{path.stem}{f' {n}' if n > 1 else ''}.illisible")
        if not to.exists():
            break
    try:
        move(path, to)
    except OSError:
        log.exception("impossible de mettre de côté %s", path)
        return None
    log.warning("%s était illisible : mis de côté sous le nom %s", path, to.name)
    return to


def kept[T](path: Path | None, tidy: Callable[[object], T]) -> T:
    """Des réglages gardés d'une fois sur l'autre. `tidy` en fait quelque chose de sûr ; il reçoit None s'il n'y en a pas."""
    if path is None or not path.is_file():
        return tidy(None)
    try:
        return tidy(read_json(path))
    except (OSError, *BROKEN):
        set_aside(path)
        return tidy(None)
