"""Les sons des instruments : ceux qui sont fournis, et ceux qu'on garde d'un projet à l'autre.

Un son est l'ensemble des réglages d'un instrument, sous des noms qui ne disent pas lequel : un son de
basse va à la première comme à la seconde. Chacun est un petit fichier JSON.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import pads as pads_module
from .factory import FACTORY, factory, slots
from .files import HEAVY, RESERVED, DamagedError, read_json, reading, write_whole
from .pads import Pads
from .params import MACHINES, PARAMS, offset
from .places import DATA
from .project import NOTE_RANGE
from .words import known, tr

FOLDER = DATA / "Instruments"
FORMAT = 1
MAX_NAME = 32
HERE = "Réglé à la main"  # le nom d'un second son pris sur le vif


def read(params: np.ndarray, track: int) -> dict[str, float]:
    """Le son que joue cette piste."""
    return {name: float(params[i]) for name, i in slots(track).items()}


def write(params: np.ndarray, track: int, values: dict[str, float]) -> None:
    """Donne ce son à la piste. Un réglage absent prend sa valeur de départ, un inconnu est ignoré."""
    for name, i in slots(track).items():
        q = PARAMS[i]
        start = PARAMS[i - offset(track)].default
        v = values.get(name, start)
        v = min(q.hi, max(q.lo, float(v))) if isinstance(v, (int, float)) and np.isfinite(v) else start
        params[i] = round(v) if q.curve == "int" else v


def plays(params: np.ndarray, track: int, values: dict[str, float]) -> bool:
    """Cette piste joue-t-elle exactement ce son ?"""
    other = params.copy()
    write(other, track, values)
    return all(abs(PARAMS[i].to_norm(params[i]) - PARAMS[i].to_norm(other[i])) < 1e-4 for i in slots(track).values())


# --- Les sons gardés ----------------------------------------------------------------------------


def clean_name(name: str) -> str:
    """Un nom qui peut aussi être celui d'un fichier."""
    name = " ".join("".join(" " if ch in '/\\:*?"<>|' or ord(ch) < 32 else ch for ch in name).split())
    name = name.strip(" .")[:MAX_NAME].strip(" .")
    return f"{name}_" if name.lower() in RESERVED else name


def path_of(kind: str, name: str) -> Path:
    """Où se range un son de cette famille."""
    return FOLDER / kind / f"{clean_name(name)}.json"


def saved(kind: str) -> list[str]:
    """Les sons enregistrés de cette famille, par ordre alphabétique."""
    folder = FOLDER / kind
    return sorted((f.stem for f in folder.glob("*.json")), key=str.lower) if folder.is_dir() else []


def twin(kind: str, name: str) -> str | None:
    """Le son déjà gardé que celui-ci remplacerait. Pour un Mac ou un PC, « Kick » et « kick » sont le même fichier."""
    return next((n for n in saved(kind) if n.casefold() == name.casefold()), None)


def is_given(kind: str, name: str) -> bool:
    """Un des sons fournis, que rien de gardé sous ce nom exact ne remplace."""
    return name in FACTORY.get(kind, {}) and name not in saved(kind)


def save(kind: str, name: str, values: dict[str, float], pads: Pads | None = None) -> Path:
    """Garde un son. Pour un jeu de pads, les fichiers audio partent avec lui."""
    path = path_of(kind, name)
    if not clean_name(name):
        raise ValueError(tr("il faut un nom"))
    data = {"son": FORMAT, "instrument": kind, "reglages": {k: round(v, 6) for k, v in values.items()}}
    if kind == "pads":
        data["pads"] = pads_module.to_dict(pads or Pads(), True)
    write_whole(path, json.dumps(data, ensure_ascii=False, indent=1))
    return path


def load(kind: str, name: str) -> tuple[dict[str, float], Pads | None]:
    """Relit un son gardé, ou l'un de ceux qui sont fournis."""
    if is_given(kind, name):
        return factory(kind, name), None
    with reading(lambda e: tr("son illisible ({error})", error=e)):
        data = read_json(path_of(kind, name), HEAVY)
        if data.get("instrument") != kind or int(data["son"]) > FORMAT:
            raise DamagedError(tr("ce fichier n'est pas un son de cet instrument"))
        values = {str(k): float(v) for k, v in dict(data["reglages"]).items()}
        return values, pads_module.from_dict(dict(data.get("pads", {})), NOTE_RANGE) if kind == "pads" else None


def groups(kind: str) -> dict[str, list[str]]:
    """Les sons fournis, rangés : ceux d'un synthé par machine, les autres ensemble."""
    out: dict[str, list[str]] = {}
    for name, values in FACTORY.get(kind, {}).items():
        title = tr("Fournis") if kind != "synthe" else MACHINES[int(values.get("machine", 0))]
        out.setdefault(title, []).append(name)
    return out


def shown(kind: str, name: str) -> str:
    """Le nom d'un son tel qu'on le montre : ceux qui sont fournis se traduisent, les tiens non."""
    return tr(name) if name == HERE or is_given(kind, name) else name


known(HERE, *(name for sounds in FACTORY.values() for name in sounds))
