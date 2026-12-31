"""Les deux jeux de seize pads, et la bibliothèque des sons importés.

Jeu A : chaque pad joue un son de Braise (une batterie, une note ou un accord). Jeu B : chaque pad
joue un son venu d'un fichier.

Un son importé est converti une fois pour toutes (48 kHz, stéréo, FLAC) et copié dans la
bibliothèque de Braise, sous un nom tiré de son contenu : déplacer ou effacer l'original ne casse rien.
Un projet enregistré emporte aussi ses sons avec lui.
"""

from __future__ import annotations

import base64
import hashlib
import re
import subprocess
import tempfile
import wave
import weakref
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .files import move
from .params import N_DRUMS, N_PADS, ROWS, T_BASS, T_PADS, T_SYNTH2
from .places import DATA, WINDOWS, log
from .words import tr

RATE = 48000
MAX_SECONDS = 30
MAX_FRAMES = RATE * MAX_SECONDS
STORED = RATE * 300  # un son joint ou rangé : les scripts de `demos/` en gardent de plus longs que trente secondes
SHORTEST = 4608  # le convertisseur du Mac rend un FLAC vide en dessous ; un son plus court finit donc par du silence
LONGEST = RATE * 2 * 3600  # un fichier qu'on importe : deux heures, même si seul le début est gardé
LIBRARY = DATA / "Sons"
FORMATS = ("wav", "aif", "aiff", "caf", "mp3", "m4a", "aac", "flac")
_ID = re.compile(r"[0-9a-f]{40}")
_TOOL = "/usr/bin/afconvert"  # le convertisseur audio de macOS ; ailleurs, voir media.py


@dataclass(frozen=True, eq=False)
class Sound:
    """Un son importé, prêt à jouer."""

    name: str
    id: str
    data: np.ndarray  # n x 2, float32
    beats: float = 0.0  # combien de temps il dure, quand on le sait : c'est une boucle prise à Braise, ou étirée
    source: str = ""  # le son dont il est l'étirement : l'étirer encore repart de là, sans rien perdre de plus

    @property
    def seconds(self) -> float:
        """Sa durée."""
        return len(self.data) / RATE


@dataclass
class Pads:
    """Les deux jeux de pads : les sons de Braise à gauche, les sons importés à droite."""

    live: list[tuple[int, tuple[int, ...]]] = field(default_factory=lambda: list(START))
    sounds: list[Sound | None] = field(default_factory=lambda: [None] * N_PADS)
    # Les sons du projet qu'on n'a pas su relire : pad -> ce qu'en disait le fichier. Réécrit tel quel à
    # l'enregistrement, pour qu'un ennui passager (disque plein, convertisseur bloqué) ne les efface pas du projet
    lost: dict[int, dict] = field(default_factory=dict)

    def copy(self) -> Pads:
        """Les mêmes pads, à l'abri de ce qui suit. Les sons, qui ne changent jamais, ne sont pas recopiés."""
        return Pads(list(self.live), list(self.sounds), dict(self.lost))

    def put(self, pad: int, sound: Sound | None) -> None:
        """Pose un son sur un pad ; None le vide."""
        self.sounds[pad] = sound
        self.lost.pop(pad, None)


# Jeu A au départ, du pad 1 (en bas à gauche) au 16 : la batterie, la basse, puis des accords du synthé 2
START: tuple[tuple[int, tuple[int, ...]], ...] = (
    *((d, (0,)) for d in (0, 1, 3, 4, 2, 5, 6, 7)),
    *((T_BASS, (n,)) for n in (33, 36, 38, 40)),
    *((T_SYNTH2, c) for c in ((57, 60, 64), (57, 60, 65), (55, 60, 64), (55, 59, 62))),
)


# --- Bibliothèque -------------------------------------------------------------------------------

# les sons en mémoire, tant qu'un pad ou une étape d'annulation s'en sert
_loaded: weakref.WeakValueDictionary[str, Sound] = weakref.WeakValueDictionary()


def _convert(*args: str, most: int = 0) -> None:
    """Lance le convertisseur du Mac ; le dernier argument est ce qu'il écrit. `most` : les octets qu'il peut écrire."""
    command = [_TOOL, *args]
    if most:  # le système l'arrête là ; selon le shell, un bloc fait 512 ou 1024 octets, donc parfois au double
        command = ["/bin/sh", "-c", 'ulimit -f "$0" && exec "$@"', str(most // 512 + 1), *command]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    except subprocess.SubprocessError as e:  # il s'y est perdu
        raise ValueError(tr("format audio non reconnu")) from e
    made = Path(args[-1])
    if (
        most and made.exists() and made.stat().st_size > most
    ):  # arrêté en route, il peut quand même dire que tout va bien
        raise ValueError(tr("fichier audio trop long"))
    if done.returncode:
        raise ValueError(tr("format audio non reconnu"))


def decode(path: Path, most: int = MAX_FRAMES, longest: int = LONGEST) -> np.ndarray:
    """Décode un fichier audio quelconque, en 48 kHz stéréo : ses `most` premiers échantillons. Le convertisseur du Mac
    le déplie en entier sur le disque, et une heure de silence tient dans un fichier minuscule : au-delà de `longest`
    échantillons, il est refusé."""
    if WINDOWS:
        from . import media

        return media.read(path, RATE, most)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "son.wav"
        form = ("-f", "WAVE", "-d", f"LEI24@{RATE}", "-c", "2", "--src-quality", "127")
        _convert(*form, str(path.resolve()), str(wav), most=longest * 6 + 65536)  # six octets chacun, et l'en-tête
        with wave.open(str(wav), "rb") as f:
            raw = np.frombuffer(f.readframes(most), np.uint8)
    ints = np.zeros((len(raw) // 3, 4), np.uint8)
    ints[:, 1:] = raw[: len(ints) * 3].reshape(-1, 3)
    return (ints.view("<i4")[:, 0].reshape(-1, 2) / 2147483648.0).astype(np.float32)


def _identify(data: np.ndarray) -> str:
    """Un nom tiré du son lui-même : le même fichier importé deux fois n'est gardé qu'une."""
    whole = np.round(data * 8388608.0).astype("<i4").tobytes()
    return hashlib.sha1(whole, usedforsecurity=False).hexdigest()


def _keep(name: str, data: np.ndarray) -> Sound:
    """Range un son décodé dans la bibliothèque."""
    if not len(data):
        raise ValueError(tr("le fichier ne contient aucun son"))
    if len(data) < SHORTEST:
        data = np.pad(data, ((0, SHORTEST - len(data)), (0, 0)))
    data.flags.writeable = False
    sound = Sound(name, _identify(data), data)
    _store(sound)
    _loaded[sound.id] = sound
    return sound


def write_flac(path: Path, data: np.ndarray) -> Path:
    """Écrit un son en FLAC, 24 bits et 48 kHz : rien n'est perdu, et il pèse un tiers de moins qu'en WAV."""
    if WINDOWS:
        from . import media

        media.write_flac(path, data, RATE)
        return path
    from .engine import write_wav

    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        write_wav(Path(tmp) / "x.wav", data * (8388608.0 / 8388607.0))  # sans aucune perte, au bit près
        _convert("-f", "flac", "-d", "flac", str(Path(tmp) / "x.wav"), str(path))
    return path


def _store(sound: Sound, again: bool = False) -> Path:
    """Le fichier d'un son dans la bibliothèque, écrit s'il n'y est pas. `again` : même s'il y est, car il est abîmé."""
    data, path = sound.data, LIBRARY / f"{sound.id}.flac"
    if again or not path.exists():
        LIBRARY.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=LIBRARY) as tmp:
            move(write_flac(Path(tmp) / "x.flac", data), path)
    return path


def make(name: str, data: np.ndarray, beats: float = 0.0, source: str = "") -> Sound:
    """Un son fabriqué dans Braise. Il n'est pas encore dans la bibliothèque : voir `store`."""
    data = np.round(np.clip(data, -1.0, 1.0 - 2.0**-23) * 8388608.0).astype(np.float32) / np.float32(8388608.0)
    if len(data) < SHORTEST:
        data = np.pad(data, ((0, SHORTEST - len(data)), (0, 0)))
    data.flags.writeable = False
    sound = Sound(name[:80], _identify(data), data, beats, source)
    _loaded[sound.id] = sound
    return sound


def store(sounds: Iterable[Sound]) -> None:
    """Range des sons fabriqués. Un disque plein n'arrête rien : ils jouent, et la session réessaiera."""
    for sound in sounds:
        _put_back(sound, again=False)


def source_of(sound: Sound) -> Sound:
    """Le son d'avant l'étirement, s'il est encore dans la bibliothèque ; sinon celui-ci."""
    return (_find({"nom": sound.name, "id": sound.source}) if sound.source else None) or sound


def import_file(path: str | Path) -> Sound:
    """Importe un fichier audio. Au-delà de 30 secondes, seul le début est gardé."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(tr("fichier introuvable"))
    return _keep(path.stem, decode(path))


def import_files(paths: Iterable[Path]) -> tuple[list[Sound], list[str]]:
    """Importe plusieurs fichiers à la fois. Rend les sons, et ce qui n'a pas pu être lu."""

    def one(path: Path) -> tuple[Sound | None, str]:
        try:
            return import_file(path), ""
        except (ValueError, OSError, wave.Error) as e:
            return None, f"{Path(path).name} : {e}"

    with ThreadPoolExecutor(4) as pool:
        done = list(pool.map(one, paths))
    return [s for s, _ in done if s], [e for _, e in done if e]


# --- Fichiers de projet -------------------------------------------------------------------------


def to_dict(pads: Pads, embed: bool) -> dict:
    """`embed` : joindre les sons eux-mêmes, pour que le projet se suffise."""

    def sound(i: int, s: Sound | None) -> dict | None:
        if s is None:
            return pads.lost.get(i)
        out: dict[str, str | float] = {"nom": s.name, "id": s.id}
        if s.beats:
            out["temps"] = round(s.beats, 6)
        if s.source:
            out["source"] = s.source
        path = _store(s)  # si la bibliothèque a été vidée, le son est encore en mémoire : on l'y remet
        if embed:
            out["flac"] = base64.b64encode(path.read_bytes()).decode("ascii")
        return out

    return {
        "jeu_a": [[ROWS[row], *notes] for row, notes in pads.live],
        "jeu_b": [sound(i, s) for i, s in enumerate(pads.sounds)],
    }


def _find(entry: dict) -> Sound | None:
    """Retrouve un son : déjà chargé, dans la bibliothèque, ou joint au projet."""
    name, key, more = str(entry.get("nom", tr("Son")))[:80], str(entry.get("id", "")), _lasting(entry)
    if not _ID.fullmatch(key):  # l'identifiant devient un nom de fichier : rien d'autre n'est accepté
        return None
    if (known := _loaded.get(key)) is not None:
        return Sound(name, key, known.data, *more)
    for look in (_in_library, _in_project):
        try:
            data = look(key, entry)
        except (ValueError, OSError, wave.Error):
            log.exception("son « %s » illisible (%s)", name, look.__name__)
            continue
        if len(data):
            data.flags.writeable = False
            sound = _loaded[key] = Sound(name, _identify(data) if look is _in_project else key, data, *more)
            if look is _in_project:
                _put_back(sound, again=sound.id == key)
            return sound
    return None


def _lasting(entry: dict) -> tuple[float, str]:
    """Ce que le projet sait d'une boucle : combien de temps elle dure, et de quel son elle est l'étirement."""
    beats, source = entry.get("temps", 0), str(entry.get("source", ""))
    known = isinstance(beats, int | float) and 0 < beats <= 4 * MAX_SECONDS
    return float(beats) if known else 0.0, source if _ID.fullmatch(source) else ""


def _in_library(key: str, _entry: dict) -> np.ndarray:
    path = LIBRARY / f"{key}.flac"
    return decode(path, longest=STORED) if path.exists() else np.empty((0, 2))


def _in_project(_key: str, entry: dict) -> np.ndarray:
    if not entry.get("flac"):
        return np.empty((0, 2))
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "x.flac"
        copy.write_bytes(base64.b64decode(entry["flac"], validate=True))
        return decode(copy, longest=STORED)


def _put_back(sound: Sound, again: bool) -> None:
    """Range dans la bibliothèque un son venu d'un projet : la session, elle, n'en garde que le numéro.
    `again` : la bibliothèque ne l'avait pas, ou abîmé. Sinon le projet lui donnait un autre numéro, et il y est peut-être."""
    try:
        _store(sound, again=again)
    except (ValueError, OSError):  # disque plein : il joue quand même, et le projet l'a toujours
        log.exception("son « %s » impossible à ranger", sound.name)


def from_dict(data: dict, note_range: dict[int, tuple[int, int]]) -> Pads:
    """Relit les pads d'un projet ; un son introuvable laisse son pad vide mais n'est pas oublié."""
    pads = Pads()
    for i, entry in enumerate(list(data.get("jeu_a", []))[:N_PADS]):
        if entry and entry[0] in ROWS[:T_PADS]:
            row = ROWS.index(entry[0])
            if row < N_DRUMS:
                pads.live[i] = (row, (0,))
            else:
                lo, hi = note_range[row]
                notes = sorted({min(hi, max(lo, int(n))) for n in entry[1:5]})
                if notes:
                    pads.live[i] = (row, tuple(notes))
    entries = [e if isinstance(e, dict) else None for e in list(data.get("jeu_b", []))[:N_PADS]]
    with ThreadPoolExecutor(4) as pool:
        for i, sound in enumerate(pool.map(lambda e: _find(e) if e else None, entries)):
            pads.sounds[i] = sound
            if sound is None and (entry := entries[i]):
                pads.lost[i] = entry
    return pads
