"""« Mes morceaux » : le dossier où tu ranges tes projets, et ce qui s'y trouve.

Le menu le relit à chaque ouverture : un fichier `.braise` posé là apparaît aussitôt.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

from . import APP_NAME, files
from .places import log, music


def home() -> Path:
    """Le dossier de départ, tant qu'on n'en a pas choisi un autre."""
    return music() / APP_NAME / "Projets"


def chosen(record: Path | None) -> Path:
    """Le dossier choisi. `record` : le fichier qui s'en souvient."""
    try:
        said = files.read_text(record).strip() if record else ""
    except (OSError, ValueError):
        said = ""
    return Path(said) if said and Path(said).is_absolute() else home()


def choose(record: Path | None, folder: Path) -> None:
    """Retient ce dossier. Rien n'y est déplacé : les projets restent où ils sont."""
    if record:
        files.write_whole(record, str(folder))


def ready(folder: Path) -> Path:
    """Ce dossier, créé s'il manque. S'il est hors d'atteinte (un disque débranché), celui de départ."""
    for place in (folder, home()):
        try:
            place.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.warning("dossier des morceaux hors d'atteinte : %s", place)
        else:
            return place
    return music()


def songs(folder: Path) -> dict[str, list[Path]]:
    """Les projets de ce dossier, sous « », puis ceux de chacun de ses sous-dossiers. Rien de plus profond."""
    out = {"": _projects(folder)}
    for sub in _sorted(folder):
        if sub.is_dir() and (inside := _projects(sub)):
            out[sub.name] = inside
    return out


def _projects(folder: Path) -> list[Path]:
    return [f for f in _sorted(folder) if f.suffix.lower() == ".braise" and f.is_file()]


def _letters(path: Path) -> str:
    """Le nom sans ses accents ni ses majuscules : « Mécanique » se range avant « Mistral »."""
    return "".join(c for c in unicodedata.normalize("NFKD", path.stem) if not unicodedata.combining(c)).casefold()


def _sorted(folder: Path) -> list[Path]:
    """Ce que contient un dossier, par ordre alphabétique, sans les fichiers cachés ; rien s'il ne se lit pas."""
    try:
        return sorted((f for f in folder.iterdir() if not f.name.startswith(".")), key=_letters)
    except OSError:
        return []
