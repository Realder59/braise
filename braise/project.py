"""Un projet : les réglages, les motifs et le morceau, enregistrés en JSON lisible (.braise)."""

from __future__ import annotations

import json
import random
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np

from . import pads as pads_module
from .files import HEAVY, DamagedError, read_json, reading, write_whole
from .pads import Pads
from .params import (
    BASSES,
    BY_KEY,
    LINES,
    LOCK_ONE,
    MAX_BARS,
    MAX_LOCKS,
    MAX_NOTES,
    MAX_SHIFT,
    MAX_STEPS,
    MOVE_CELLS,
    N_DRUMS,
    N_FIELDS,
    N_GROUP,
    N_MACROS,
    N_MOVES,
    N_PATTERNS,
    N_ROWS,
    N_STEPS,
    P_LEN,
    P_LOCK,
    P_MORE,
    P_NOTE,
    P_ODDS,
    P_ROLL,
    P_SHIFT,
    P_TIE,
    P_VEL,
    PARAMS,
    ROLLS,
    ROWS,
    SYNTHS,
    T_BASS,
    T_PADS,
    T_SYNTH,
    TRACKS,
    can_link,
    lockable,
    settings_of,
)
from .song import Song, can_loop, can_move, is_steps, tidy
from .words import tr

ASIDE = "a_cote"  # dans une session : le projet auquel elle appartient
FORMAT = 4  # 2 : motifs de plus d'une mesure, et pas qui ont leurs propres réglages ; 3 : trente-deux motifs, fondus ;
FEW = 32  # 4 : soixante-quatre motifs. Un projet qui n'en a pas besoin reste lisible par les versions d'avant
NOTE_RANGE = {**dict.fromkeys(BASSES, (24, 60)), **dict.fromkeys(SYNTHS, (36, 84))}
NOTE_BASE = {**dict.fromkeys(BASSES, 36), **dict.fromkeys(SYNTHS, 60)}


def empty_patterns() -> np.ndarray:
    """Des motifs vides, chaque ligne sur sa note de départ."""
    pat = np.zeros((N_PATTERNS, N_ROWS, MAX_STEPS, N_FIELDS), np.int16)
    for track, note in NOTE_BASE.items():
        pat[:, track, :, P_NOTE] = note
    return pat


def notes_of(cell: np.ndarray) -> list[int]:
    """Les notes d'un pas, de la plus grave à la plus aiguë ; aucune si le pas est vide."""
    if not cell[P_VEL]:
        return []
    return [int(cell[P_NOTE]), *(int(n) for n in cell[P_MORE:P_ODDS] if n)]


def fraction(cell: np.ndarray) -> float:
    """La part des tours où un pas joue."""
    odds = int(cell[P_ODDS])
    return 1.0 if odds == 0 else 1.0 / (odds - 100) if odds > 100 else odds / 100


def set_notes(cell: np.ndarray, notes: Iterable[int | str]) -> None:
    """Écrit les notes d'un pas. La plus grave vient en premier : c'est elle que Mono joue."""
    notes = sorted({int(n) for n in notes})[:MAX_NOTES]
    cell[P_MORE:P_ODDS] = 0
    if notes:
        cell[P_NOTE] = notes[0]
        cell[P_MORE : P_MORE + len(notes) - 1] = notes[1:]


def length(steps: np.ndarray) -> int:
    """Les pas que joue une rangée avant de recommencer."""
    return int(steps[0, P_LEN]) or N_STEPS


def set_length(steps: np.ndarray, n: int) -> None:
    """Fixe la longueur de boucle d'une rangée, en pas."""
    n = min(MAX_STEPS, max(1, n))
    steps[0, P_LEN] = 0 if n == N_STEPS else n


def pages(pattern: np.ndarray) -> int:
    """La durée d'un motif, en mesures : celle de sa rangée la plus longue."""
    longest = max(N_STEPS if n == 0 else int(n) for n in pattern[:, 0, P_LEN])
    return -(-longest // N_STEPS)


def used(patterns: np.ndarray) -> np.ndarray:
    """Les rangées qui jouent quelque chose, motif par motif ; les pas après la fin d'une rangée ne comptent pas."""
    ends = np.where(patterns[..., 0, P_LEN] == 0, N_STEPS, patterns[..., 0, P_LEN])
    return ((patterns[..., P_VEL] > 0) & (np.arange(patterns.shape[-2]) < ends[..., None])).any(axis=-1)


def wipe(cells: np.ndarray) -> None:
    """Vide des pas. Restent leur note, pour la prochaine fois, et la longueur de la rangée."""
    cells[..., P_VEL] = 0
    cells[..., P_TIE:P_LEN] = 0
    cells[..., P_LOCK:] = 0


def blank(cells: np.ndarray, row: int) -> None:
    """Rend toute une rangée à son état de départ, longueur comprise."""
    cells[...] = 0
    cells[:, P_NOTE] = NOTE_BASE.get(row, 0)


def locks_of(cell: np.ndarray) -> dict[int, float]:
    """Les réglages propres à un pas : index du réglage, position de 0 à 1."""
    return {int(i) - 1: int(x) / LOCK_ONE for i, x in cell[P_LOCK:].reshape(-1, 2) if i}


def set_locks(cell: np.ndarray, locks: dict[int, float]) -> None:
    """Écrit les réglages propres à un pas ; au-delà de `MAX_LOCKS`, les suivants sont ignorés."""
    cell[P_LOCK:] = 0
    for k, (i, x) in enumerate(list(locks.items())[:MAX_LOCKS]):
        cell[P_LOCK + 2 * k : P_LOCK + 2 * k + 2] = i + 1, round(min(1.0, max(0.0, x)) * LOCK_ONE)


def default_params() -> np.ndarray:
    """Tous les réglages à leur valeur d'origine."""
    return np.array([q.default for q in PARAMS], np.float64)


# --- Fichiers -----------------------------------------------------------------------------------


def _song_to_dict(song: Song) -> dict:
    n = song.size
    return {
        "mesures": [int(v) + 1 for v in song.chain[:n]],
        "coupures": {
            name: "".join(".M"[int(v)] for v in song.mute[:n, t])
            for t, name in enumerate(TRACKS)
            if song.mute[:n, t].any()
        },
        "mouvements": {
            PARAMS[i].key: [[round(x, 4), round(y, 5)] for x, y in pts] for i, pts in sorted(song.lanes.items())
        },
    }


def _song_from_dict(data: dict) -> Song:
    song = Song([min(N_PATTERNS, max(1, int(v))) - 1 for v in data.get("mesures", [])])
    for name, bars in dict(data.get("coupures", {})).items():
        if name in TRACKS:
            for b, ch in enumerate(bars[: song.size]):
                song.mute[b, TRACKS.index(name)] = ch == "M"
    for key, pts in dict(data.get("mouvements", {})).items():
        q = BY_KEY.get(key)
        if q is not None and can_move(q.index):
            read = [(float(x), float(y)) for x, y in pts]
            if read and np.isfinite(read).all():
                kept = [(min(float(MAX_BARS), max(0.0, x)), min(1.0, max(0.0, y))) for x, y in read]
                song.lanes[q.index] = tidy(sorted(kept, key=lambda v: v[0]), is_steps(q.index))
    return song


def _hits(steps: np.ndarray) -> str:
    """Une rangée sans notes, en texte : « x » un coup, « X » accentué, « o » et « O » liés au suivant."""
    return "".join(
        ".xXoO"[int(v) + (2 if v and tie else 0)] for v, tie in zip(steps[:, P_VEL], steps[:, P_TIE], strict=True)
    )


def _extras_to_dict(cell: np.ndarray) -> dict:
    """Ce qu'un pas a de spécial, en clair ; vide pour un pas ordinaire."""
    out: dict[str, Any] = {
        name: int(cell[field])
        for name, field in (("chance", P_ODDS), ("coups", P_ROLL), ("decalage", P_SHIFT))
        if cell[field]
    }
    if locks := locks_of(cell):
        out["reglages"] = {PARAMS[i].key: round(x, 4) for i, x in locks.items()}
    return out


def _extras_from_dict(cell: np.ndarray, row: int, data: dict) -> None:
    odds, roll = int(data.get("chance", 0)), int(data.get("coups", 0))
    cell[P_ODDS] = odds if 0 < odds < 100 or 101 < odds <= 108 else 0
    cell[P_ROLL] = roll if roll in ROLLS[1:] else 0
    cell[P_SHIFT] = min(MAX_SHIFT, max(-MAX_SHIFT, int(data.get("decalage", 0))))
    set_locks(
        cell,
        {
            q.index: float(x)
            for key, x in dict(data.get("reglages", {})).items()
            if (q := BY_KEY.get(key)) and q.index in lockable(row) and np.isfinite(x)
        },
    )


def to_dict(
    params: np.ndarray, patterns: np.ndarray, song: Song | None = None, pads: Pads | None = None, embed: bool = False
) -> dict:
    """Le projet tel qu'il s'écrit dans un fichier ; `embed` y joint les sons importés."""
    motifs = []
    for i in range(N_PATTERNS):
        tracks: dict[str, Any] = {}
        lengths, extras = {}, {}
        for t, name in enumerate(ROWS):
            steps, n = patterns[i, t], length(patterns[i, t])
            if n != N_STEPS:
                lengths[name] = n
            used = np.flatnonzero(steps[:, P_VEL])
            if len(used):
                steps = steps[: max(N_STEPS, n, int(used[-1]) + 1)]
                if special := {int(s) + 1: e for s in used if (e := _extras_to_dict(steps[s]))}:
                    extras[name] = special
            if t < N_DRUMS or t >= T_PADS:
                if steps[:, P_VEL].any():
                    tracks[name] = _hits(steps)
            elif steps[:, P_VEL].any():
                tracks[name] = [
                    [int(v[P_VEL]), int(v[P_NOTE]), int(v[P_TIE]), *notes_of(v)[1:]] if v[P_VEL] else None
                    for v in steps
                ]
        if lengths:
            tracks["longueurs"] = lengths
        if extras:
            tracks["pas"] = extras
        if moves := (song.moves.get(i) if song else None):
            tracks["gestes"] = {PARAMS[k].key: [round(float(v), 4) for v in y] for k, y in moves.items()}
        motifs.append(tracks)
    while len(motifs) > N_GROUP and not motifs[-1]:
        motifs.pop()
    return {
        "braise": FORMAT if len(motifs) > FEW else FORMAT - 1,
        "reglages": {q.key: round(float(params[q.index]), 6) for q in PARAMS},
        "motifs": motifs,
        "morceau": _song_to_dict(song or Song()),
        "fondus": {
            TRACKS[t]: {"nom": name, "reglages": {PARAMS[i].key: round(x, 5) for i, x in goal.items()}}
            for t, (name, goal) in sorted(song.goals.items())
        }
        if song
        else {},
        "macros": {
            str(k + 1): {"nom": name, "boutons": {PARAMS[i].key: round(x, 5) for i, x in links.items()}}
            for k, (name, links) in sorted(song.macros.items())
        }
        if song
        else {},
        "pads": pads_module.to_dict(pads or Pads(), embed),
    }


def from_dict(data: dict) -> tuple[np.ndarray, np.ndarray, Song, Pads]:
    """Relit un projet. Un réglage inconnu est ignoré, un réglage absent garde sa valeur de départ."""
    if not isinstance(data, dict) or not isinstance(data.get("braise"), int):
        raise DamagedError(tr("ce fichier n'est pas un projet Braise"))
    if data["braise"] > FORMAT:
        raise DamagedError(tr("ce projet vient d'une version plus récente de Braise"))
    with reading(_unreadable):
        return _from_dict(data)


def _unreadable(error: Exception) -> str:
    return tr("projet illisible ({error})", error=error)


def _from_dict(data: dict) -> tuple[np.ndarray, np.ndarray, Song, Pads]:
    patterns = empty_patterns()
    song = _song_from_dict(dict(data.get("morceau", {})))
    for i, tracks in enumerate(list(data.get("motifs", []))[:N_PATTERNS]):
        _pattern_from_dict(patterns[i], dict(tracks))
        if moves := _moves_from_dict(dict(tracks.get("gestes", {}))):
            song.moves[i] = moves
    song.goals.update(_goals_from_dict(dict(data.get("fondus", {}))))
    song.macros.update(_macros_from_dict(dict(data.get("macros", {}))))
    pads = pads_module.from_dict(dict(data.get("pads", {})), NOTE_RANGE)
    return _params_from_dict(dict(data.get("reglages", {}))), patterns, song, pads


def _params_from_dict(knobs: dict) -> np.ndarray:
    params = default_params()
    for key, value in knobs.items():
        q = BY_KEY.get(key)
        if q is not None and isinstance(value, (int, float)) and np.isfinite(value):
            kept = min(q.hi, max(q.lo, float(value)))
            params[q.index] = round(kept) if q.curve == "int" else kept
    return params


def _pattern_from_dict(cells: np.ndarray, tracks: dict) -> None:
    """Remplit un motif vide : les pas de chaque rangée, sa longueur, puis ce que certains pas ont de spécial."""
    for name, steps in tracks.items():
        if name in ROWS:
            _row_from_list(cells[ROWS.index(name)], ROWS.index(name), list(steps)[:MAX_STEPS])
    for name, n in dict(tracks.get("longueurs", {})).items():
        if name in ROWS:
            set_length(cells[ROWS.index(name)], int(n))
    for name, special in dict(tracks.get("pas", {})).items():
        if name not in ROWS:
            continue
        row = ROWS.index(name)
        for s, extras in dict(special).items():
            if 1 <= int(s) <= MAX_STEPS and cells[row, int(s) - 1, P_VEL]:
                _extras_from_dict(cells[row, int(s) - 1], row, dict(extras))


def _row_from_list(cells: np.ndarray, row: int, steps: list) -> None:
    """Une rangée frappée s'écrit en lettres, une ligne mélodique en listes : force, note, liaison, autres notes."""
    if row < N_DRUMS or row >= T_PADS:
        for cell, letter in zip(cells, steps, strict=False):
            k = max(0, ".xXoO".find(letter))
            cell[P_VEL], cell[P_TIE] = (k - 2, 1) if k > 2 else (k, 0)
        return
    lo, hi = NOTE_RANGE[row]
    for cell, step in zip(cells, steps, strict=False):
        if step:
            cell[P_VEL], cell[P_TIE] = min(2, max(0, int(step[0]))), 1 if step[2] else 0
            set_notes(cell, [min(hi, max(lo, int(n))) for n in (step[1], *(step[3:] if row in SYNTHS else ()))])


def _moves_from_dict(moves: dict) -> dict[int, np.ndarray]:
    """Les gestes d'un motif : pour chaque réglage, son écart à chaque instant."""
    out = {}
    for key, values in list(moves.items())[:N_MOVES]:
        q, y = BY_KEY.get(key), np.array(values, np.float64)
        if q is None or not can_loop(q.index) or y.ndim != 1:
            continue
        if 0 < len(y) <= MOVE_CELLS and np.isfinite(y).all():
            out[q.index] = np.clip(y, -1.0, 1.0)
    return out


def _goals_from_dict(goals: dict) -> dict[int, tuple[str, dict[int, float]]]:
    """Les fondus : pour chaque ligne, le second son vers lequel elle glisse."""
    out = {}
    for name, goal in goals.items():
        if name not in TRACKS or (t := TRACKS.index(name)) not in LINES:
            continue
        knobs = {
            q.index: min(1.0, max(0.0, float(x)))
            for key, x in dict(goal.get("reglages", {})).items()
            if (q := BY_KEY.get(key)) and q.index in settings_of(t) and np.isfinite(x)
        }
        if knobs:
            out[t] = str(goal.get("nom", "")), knobs
    return out


def _macros_from_dict(macros: dict) -> dict[int, tuple[str, dict[int, float]]]:
    """Les gros boutons : leur nom, et de combien chacun pousse les autres."""
    out = {}
    for k in range(N_MACROS):
        macro = macros.get(str(k + 1))
        if not isinstance(macro, dict):
            continue
        links = {
            q.index: min(1.0, max(-1.0, float(x)))
            for key, x in dict(macro.get("boutons", {})).items()
            if (q := BY_KEY.get(key)) and can_link(q.index) and isinstance(x, (int, float)) and np.isfinite(x)
        }
        name = str(macro.get("nom", ""))
        if name or links:
            out[k] = name, links
    return out


def save(
    path: str | Path,
    params: np.ndarray,
    patterns: np.ndarray,
    song: Song | None = None,
    pads: Pads | None = None,
    embed: bool = True,
    aside: dict | None = None,
) -> None:
    """`aside` : ce que l'appli veut retrouver avec sa session (voir `aside_of`) ; un projet n'en dit rien."""
    data = to_dict(params, patterns, song, pads, embed)
    if aside:
        data[ASIDE] = aside
    write_whole(Path(path), json.dumps(data, ensure_ascii=False, indent=1))


def read(path: str | Path) -> dict:
    """Le contenu d'un fichier de projet, à donner à `from_dict`."""
    with reading(_unreadable):
        return read_json(Path(path), HEAVY)


def aside_of(data: dict) -> dict:
    """Ce que l'appli avait noté à côté du projet, dans un fichier de session."""
    aside = data.get(ASIDE)
    return aside if isinstance(aside, dict) else {}


def load(path: str | Path) -> tuple[np.ndarray, np.ndarray, Song, Pads]:
    """Relit un projet entier."""
    return from_dict(read(path))


# --- Motifs de départ ---------------------------------------------------------------------------


def _drums(pat: np.ndarray, i: int, **rows: str) -> None:
    for name, row in rows.items():
        for s, ch in enumerate(row.replace(" ", "")):
            pat[i, TRACKS.index(name), s, P_VEL] = ".xX".index(ch)


def _line(pat: np.ndarray, i: int, track: int, text: str) -> None:
    """« 36 » une note, « 36! » accentuée, « 36~ » liée à la suivante, « 57+60+64 » un accord, « . » un silence."""
    for s, tok in enumerate(text.split()):
        if tok == ".":
            continue
        cell = pat[i, track, s]
        cell[P_VEL], cell[P_TIE] = 2 if "!" in tok else 1, 1 if "~" in tok else 0
        set_notes(cell, tok.strip("!~").split("+"))


def demo() -> tuple[np.ndarray, np.ndarray, Song, Pads]:
    """Le projet du premier lancement : quatre motifs en la mineur, et un court morceau qui les enchaîne."""
    params, pat = default_params(), empty_patterns()

    def put(**values: float) -> None:
        for key, value in values.items():
            params[BY_KEY[key.replace("__", ".")].index] = value

    put(tempo=126, swing=0.10, moteur=1)
    bass = "33 33~ 45! 33 . 33 36~ 38! 33 . 45~ 33 40! . 33 43"
    _drums(pat, 0, kick="X...x...X...x...", hat="..x...x...x...x.", openhat="................")
    _line(pat, 0, T_BASS, bass)

    _drums(
        pat,
        1,
        kick="X...x...X...x...",
        clap="....X.......X...",
        hat="x.xxx.xxx.xxx.xx",
        openhat="..X...X...X...X.",
        rim=".......x..x.....",
    )
    _line(pat, 1, T_BASS, bass)
    _line(pat, 1, T_SYNTH, "69 . . 72 . . 76! . . 72 . . 74~ 72 . .")

    _drums(
        pat,
        2,
        kick="X...x...X...x.x.",
        snare="....x..x.x..X...",
        hat="xxxxxxxxxxxxxxxx",
        openhat="..X...X...X...X.",
        bell="...x..x....x..x.",
        tom="..............xx",
    )
    _line(pat, 2, T_BASS, "33! 33 45~ 48 33! . 36~ 45 33 33! 31~ 43 33 40! 45~ 33")
    _line(pat, 2, T_SYNTH, "57! . 64 . 69 . . 72~ 71! . 67 . 64 . 62~ 64")

    _drums(pat, 3, clap="............x.xX", hat="x...x...x...x...", tom="........x..x..x.")
    _line(pat, 3, T_BASS, "33~ 33~ 33~ 33 . . . . 29~ 29~ 29~ 29 . . 31! 32!")
    _line(pat, 3, T_SYNTH, "69~ 69~ 69~ 72~ 72~ 72~ 76~ 76 . . 74~ 74~ 72~ 71 . .")

    song = Song([0] * 4 + [1] * 8 + [2] * 8 + [3] * 4 + [2] * 8 + [1] * 4)
    song.mute[4:8, TRACKS.index("clap")] = True
    q = BY_KEY["synth.cutoff"]
    song.lanes[q.index] = [
        (float(b), q.to_norm(hz))
        for b, hz in ((4, 300), (12, 900), (20, 2600), (20, 500), (24, 1800), (32, 3200), (36, 300))
    ]
    return params, pat, song, Pads()


# des accords voisins en la mineur : de l'un à l'autre, chaque note bouge peu
_CHORDS = ((57, 60, 64), (57, 60, 65), (55, 60, 64), (55, 59, 62), (57, 62, 65), (57, 60, 64, 67), (53, 57, 60, 64))


def _random_chords(steps: np.ndarray, rng: random.Random) -> None:
    """Une nappe qui change une ou deux fois par mesure, ou des accords courts à contretemps."""
    long = rng.random() < 0.6
    starts = (
        rng.choice(((0,), (0, 8), (0, 10), (0, 6)))
        if long
        else rng.choice(((2, 6, 10, 14), (3, 6, 11, 14), (0, 3, 6, 10)))
    )
    chord = rng.choice(_CHORDS)
    for s in range(N_STEPS):
        if s in starts:
            chord = rng.choice([c for c in _CHORDS if c != chord])
        if long or s in starts:
            set_notes(steps[s], chord)
            steps[s, P_VEL] = 1
            steps[s, P_TIE] = 1 if long and s < N_STEPS - 1 else 0


def randomize(patterns: np.ndarray, i: int, track: int, rng: random.Random | None = None, chords: bool = False) -> None:
    """Remplit une piste au hasard, avec des probabilités qui sonnent plutôt que du bruit."""
    rng = rng or random.Random()  # nosec B311 # noqa: S311 (on tire des notes, pas des secrets)
    wipe(patterns[i, track])
    for at in range(0, length(patterns[i, track]), N_STEPS):
        _random_bar(patterns[i, track, at : at + N_STEPS], track, rng, chords)


def _random_bar(steps: np.ndarray, track: int, rng: random.Random, chords: bool) -> None:
    if chords and track in SYNTHS:
        return _random_chords(steps, rng)
    if track < N_DRUMS:
        name = TRACKS[track]
        on = {
            "kick": (0.95, 0.06, 0.12),
            "snare": (0.05, 0.10, 0.12),
            "clap": (0.0, 0.03, 0.05),
            "hat": (0.7, 0.8, 0.6),
            "openhat": (0.05, 0.6, 0.05),
            "tom": (0.1, 0.15, 0.2),
            "rim": (0.1, 0.25, 0.3),
            "bell": (0.2, 0.3, 0.25),
        }[name]
        for s in range(N_STEPS):
            chance = on[0] if s % 4 == 0 else (on[1] if s % 2 == 0 else on[2])
            if name in ("snare", "clap") and s in (4, 12):
                chance = 0.95
            if rng.random() < chance:
                steps[s, P_VEL] = 2 if rng.random() < 0.25 else 1
        return None
    root = NOTE_BASE[track] - 3  # la
    scale = (0, 0, 0, 3, 5, 7, 7, 10, 12, 12, 15) if track in BASSES else (0, 3, 5, 7, 10, 12, 15, 17)
    density = 0.78 if track in BASSES else 0.45
    for s in range(N_STEPS):
        steps[s, P_NOTE] = root + rng.choice(scale)
        if rng.random() < density or s == 0:
            steps[s, P_VEL] = 2 if rng.random() < 0.28 else 1
            steps[s, P_TIE] = 1 if rng.random() < 0.22 else 0
    return None
