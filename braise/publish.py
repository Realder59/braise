"""Publier un morceau : sa fiche, et le dossier prêt à déposer sur SoundCloud.

Braise n'envoie rien : SoundCloud ne laisse un programme le faire que pour ses abonnés Artist Pro. Elle prépare donc
tout (le son, la pochette, les textes), et c'est toi qui déposes le fichier sur leur page.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from . import files, pads
from .finish import TARGETS
from .words import tr

UPLOAD = "https://soundcloud.com/upload"
COVER = Path(__file__).resolve().parents[1] / "images" / "pochette.png"  # la pochette de départ
# Leurs genres qui ont une chance de servir ici ; le champ accepte aussi un autre mot
GENRES = (
    "Techno",
    "Trance",
    "Electronic",
    "House",
    "Deep House",
    "Ambient",
    "Dance & EDM",
    "Drum & Bass",
    "Dubstep",
    "Soundtrack",
)
COVER_SIDE = 800  # leur minimum, en pixels
COVER_BYTES = 2_000_000  # leur maximum


@dataclass
class Sheet:
    """La fiche d'un morceau à publier."""

    title: str = ""
    artist: str = ""
    genre: str = "Techno"
    tags: str = ""
    description: str = ""
    cover: str = ""  # le chemin de l'image, ou rien

    def lines(self) -> list[tuple[str, str]]:
        """Ce qu'il y a à recopier, dans l'ordre."""
        said = (
            (tr("Titre"), self.title),
            (tr("Artiste"), self.artist),
            (tr("Genre"), self.genre),
            (tr("Tags"), tidy_tags(self.tags)),
            (tr("Description"), self.description.strip()),
        )
        return [(name, text) for name, text in said if text]


def tidy_tags(text: str) -> str:
    """« #techno, Acid ,,acid » devient « techno, Acid » : une virgule entre deux, sans dièse ni doublon."""
    seen, out = set(), []
    for part in re.split(r"[,;\n]", text):
        tag = " ".join(part.replace("#", " ").replace('"', " ").split())
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return ", ".join(out)


def file_name(title: str) -> str:
    """Un titre dont on peut faire un nom de fichier, sur Mac comme sous Windows."""
    name = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', "-", title).strip(" .-")[:100].rstrip(" .")
    return f"{name or tr('Morceau')}{'_' if name.lower() in files.RESERVED else ''}"


# --- ce dont Braise se souvient d'une fois sur l'autre ----------------------------------------------


def recall(path: Path | None) -> dict:
    """Les dernières fiches. Un fichier absent ou abîmé ne gêne personne : on repart de rien."""
    return files.kept(path, _tidy)


def _tidy(data: Any) -> dict:
    kept = data if isinstance(data, dict) else {}
    if not isinstance(kept.get("songs"), dict):
        kept["songs"] = {}
    return kept


def remember(path: Path | None, kept: dict, name: str, sheet: Sheet, folder: Path) -> None:
    """Garde la fiche de ce morceau, et de quoi commencer celle du suivant."""
    kept.update(artist=sheet.artist, genre=sheet.genre, cover=sheet.cover, folder=str(folder))
    kept["songs"][name or sheet.title] = asdict(sheet)
    save(path, kept)


def save(path: Path | None, kept: dict) -> None:
    """Écrit les fiches et les choix de finition ; sans chemin, ne fait rien."""
    if path:
        files.write_whole(path, json.dumps(kept, ensure_ascii=False, indent=1))


def finish_of(kept: dict, use: str, default: str) -> str:
    """La finition choisie la dernière fois, pour l'export (« export ») ou pour l'envoi (« envoi »)."""
    chosen = kept.get("finitions")
    key = chosen.get(use) if isinstance(chosen, dict) else None
    return key if key in TARGETS else default


def choose_finish(kept: dict, use: str, key: str) -> None:
    """Retient la finition choisie pour cet usage."""
    chosen = kept.get("finitions")
    kept["finitions"] = {**(chosen if isinstance(chosen, dict) else {}), use: key}


def first_sheet(kept: dict, name: str, tempo: float) -> Sheet:
    """La fiche telle qu'on l'avait laissée, sinon une proposition."""

    def word(source: dict, key: str) -> str:
        return source[key] if isinstance(source.get(key), str) else ""

    old = kept["songs"].get(name) if name else None
    if isinstance(old, dict):
        return Sheet(**{key: word(old, key) for key in Sheet.__dataclass_fields__})
    genre = word(kept, "genre") or "Techno"
    cover = word(kept, "cover") if "cover" in kept else str(COVER)
    return Sheet(
        name,
        word(kept, "artist"),
        genre,
        f"{genre.lower()}, {tempo:.0f} bpm",
        tr("{tempo:.0f} BPM. Composé avec Braise.", tempo=tempo),
        cover,
    )


def find_cover(path: str) -> str:
    """L'image d'une fiche, si elle existe encore. La pochette fournie se retrouve même si l'application a changé de place."""
    if path and Path(path).is_file():
        return path
    return str(COVER) if path and Path(path).name == COVER.name and COVER.is_file() else ""


# --- le dossier -------------------------------------------------------------------------------------


def sound_path(folder: Path, sheet: Sheet) -> Path:
    """Le fichier porte le titre : la page de SoundCloud le reprend souvent comme titre du morceau."""
    name = file_name(sheet.title)
    return folder / name / f"{name}.flac"


def packed(audio: np.ndarray) -> bytes:
    """Le son en FLAC. SoundCloud le prend comme le WAV, et il est identique au bit près, pour un tiers de moins."""
    with tempfile.TemporaryDirectory() as tmp:
        return pads.write_flac(Path(tmp) / "x.flac", audio).read_bytes()


def write(folder: Path, sheet: Sheet, sound: bytes) -> Path:
    """Écrit le son et la fiche. Le son n'apparaît sous son nom qu'une fois complet."""
    path = sound_path(folder, sheet)
    with files.replacing(path) as fresh:
        fresh.write_bytes(sound)
    (path.parent / f"{tr('fiche')}.txt").write_text(
        "\n\n".join(f"{name}\n{text}" for name, text in sheet.lines()) + "\n", "utf-8"
    )
    return path
