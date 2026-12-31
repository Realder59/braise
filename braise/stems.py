"""L'export en pistes séparées : un dossier que reprend un autre logiciel, FL Studio par exemple.

On y trouve un WAV par instrument, l'écho et la réverb à part, les notes en MIDI et le mix complet pour comparer. Les
WAV ont tous la même longueur et partent ensemble : il suffit de les caler au début. Ils sont écrits au fil du rendu,
parce que quinze pistes de six minutes ne tiendraient pas en mémoire, et en nombres à virgule, pour qu'aucune crête ne
soit coupée.
"""

from __future__ import annotations

import shutil
import struct
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .engine import BLOCK, length_of, render_offline
from .files import move
from .midi import CHANNELS, DRUM_NOTES, FORCE, HIT, PAD_KEY, machine_of
from .pads import Pads
from .params import (
    G_TEMPO,
    N_DRUMS,
    N_STEMS,
    SAY_HUSH,
    SAY_NOTE,
    SAY_STOP,
    ST_SHIFT,
    ST_STUTTER,
    STEM_LABELS,
    T_PADS,
    TRACK_LABELS,
)
from .song import Song
from .words import comma, tr

RATE = 48000
FRAME = 8  # octets : deux canaux de 32 bits
BATCH = 64 * BLOCK  # échantillons écrits d'un coup
SILENT = 1e-6  # en dessous de cette crête (-120 dB), la piste n'est pas gardée
TICKS = 480  # par noire
NOTES = "Notes.mid"


def plain(text: str) -> str:
    """Sans accents : certains logiciels lisent mal ceux des noms de fichiers."""
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def mix_file() -> str:
    """Le nom du fichier qui contient le mix complet."""
    return f"00 {plain(tr('Mix complet'))}.wav"


def notice_file() -> str:
    """Le nom de la notice qui accompagne les pistes."""
    return (plain(tr("LISEZ-MOI")).strip() or "README") + ".txt"  # une langue sans lettres latines n'y laisserait rien


def file_of(stem: int) -> str:
    """Le numéro d'un instrument ne change jamais : le même se range au même endroit d'un morceau à l'autre."""
    return f"{stem + 1:02d} {plain(STEM_LABELS[stem])}.wav"


class Wave:
    """Un WAV stéréo en virgule flottante, écrit au fur et à mesure. Le module `wave` de Python ne connaît que les
    entiers."""

    def __init__(self, path: Path) -> None:
        self.path, self.frames, self.peak = path, 0, 0.0
        self.file = path.open("wb")  # reste ouvert tout le temps du rendu ; `close` le termine
        self._head()

    def _head(self) -> None:
        size = self.frames * FRAME
        self.file.write(
            struct.pack(
                "<4sI4s4sIHHIIHHH4sII4sI",
                b"RIFF",
                50 + size,
                b"WAVE",
                b"fmt ",
                18,
                3,
                2,
                RATE,
                RATE * FRAME,
                FRAME,
                32,
                0,
                b"fact",
                4,
                self.frames,
                b"data",
                size,
            )
        )

    def add(self, audio: np.ndarray) -> None:
        """Ajoute du son à la suite."""
        self.file.write(audio.astype("<f4").tobytes())
        self.frames += len(audio)
        self.peak = max(self.peak, float(np.abs(audio).max(initial=0.0)))

    def close(self) -> None:
        """Écrit la vraie longueur en tête du fichier, puis le ferme."""
        if not self.file.closed:
            self.file.seek(0)
            self._head()
            self.file.close()


class Notes:
    """Les notes que le moteur a jouées, accords, arpèges et décalages compris, rangées dans un fichier MIDI."""

    def __init__(self, tempo: float) -> None:
        self.tempo = tempo
        self.lines: dict[int, list[tuple[int, int, int, int]]] = {}  # par machine : début, fin, note, force
        self.held: dict[tuple[int, int], list] = {}  # (machine, note) : début, force, combien de voix la tiennent

    def _tick(self, frame: float) -> int:
        return max(0, round(frame / RATE * self.tempo / 60 * TICKS))

    def _close(self, key: tuple[int, int], tick: int) -> None:
        start, force, _ = self.held.pop(key)
        self.lines.setdefault(key[0], []).append((start, max(start + 1, tick), key[1], force))

    def take(self, event: tuple) -> None:
        """Range un événement du moteur : une note qui commence, ou qui s'arrête."""
        frame, what, row, note, vel, short = event
        tick, row = self._tick(frame), int(row)
        if what == SAY_NOTE:
            key = (
                machine_of(row),
                DRUM_NOTES[row] if row < N_DRUMS else PAD_KEY + row - T_PADS if row >= T_PADS else int(note),
            )
            held = self.held[key][2] if key in self.held else 0
            if vel:
                if held:
                    self._close(key, tick)
                self.held[key] = [tick, FORCE.get(int(vel), FORCE[1]), held + 1]
                if short:
                    self._close(key, self._tick(frame + HIT * RATE))
            elif held > 1:
                self.held[key][2] -= 1
            elif held:
                self._close(key, tick)
        elif what in (SAY_HUSH, SAY_STOP):
            for key in [k for k in self.held if row < 0 or k[0] == machine_of(row)]:
                self._close(key, tick)

    def save(self, path: Path, title: str) -> None:
        """Écrit le fichier MIDI, une piste par instrument."""

        def text(kind: int, words: str) -> bytes:
            data = plain(words).encode()
            return b"\x00\xff" + bytes([kind]) + _length(len(data)) + data

        def track(body: bytes) -> bytes:
            body += b"\x00\xff\x2f\x00"
            return b"MTrk" + struct.pack(">I", len(body)) + body

        beat = round(60e6 / self.tempo)
        parts = [
            track(text(3, title) + b"\x00\xff\x51\x03" + beat.to_bytes(3, "big") + b"\x00\xff\x58\x04\x04\x02\x18\x08")
        ]
        for machine, notes in sorted(self.lines.items()):
            channel = CHANNELS[machine] - 1
            # à la même place, une note finit avant que la suivante ne commence
            events = sorted(
                [(end, 0, note, 0) for _, end, note, _ in notes]
                + [(start, 1, note, force) for start, _, note, force in notes]
            )
            body, now = text(3, TRACK_LABELS[machine] if machine else tr("Batterie")), 0
            for tick, on, note, force in events:
                body += _length(tick - now) + bytes([(0x90 if on else 0x80) | channel, note, force])
                now = tick
            parts.append(track(body))
        path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 1, len(parts), TICKS) + b"".join(parts))


def _length(n: int) -> bytes:
    """Un nombre à la façon du MIDI : sept bits par octet, le plus lourd d'abord."""
    out = [n & 0x7F]
    while n := n >> 7:
        out.append(0x80 | n & 0x7F)
    return bytes(reversed(out))


@dataclass
class Report:
    """Ce que l'export des pistes a produit."""

    folder: Path
    stems: list[int]  # les pistes gardées
    notes: int
    gap: float  # le plus grand écart entre la somme des pistes et le mix
    louder: float  # de combien le mix est plus fort que cette somme, en dB
    staged: bool = False  # le morceau se sert des effets de scène, qui n'agissent que sur le mix

    def text(self) -> str:
        """Ce qui a été exporté, en une ligne."""
        n = len(self.stems)
        if n == 1:
            return tr("1 piste et les notes en MIDI") if self.notes else tr("1 piste")
        return tr("{n} pistes et les notes en MIDI", n=n) if self.notes else tr("{n} pistes", n=n)


def _how_to(name: str, tempo: float, frames: int, notes: bool) -> list[str]:
    """Le titre, et comment reprendre les pistes ailleurs."""
    long, bpm = round(frames / RATE), f"{tempo:.0f} BPM"
    lines = [
        tr("{name}, en pistes séparées", name=name),
        tr("{bpm}, {minutes} min {seconds:02d} s", bpm=bpm, minutes=long // 60, seconds=long % 60),
        "",
        tr("POUR LES REPRENDRE DANS FL STUDIO, OU AILLEURS"),
        tr("1. Règle d'abord le tempo du projet sur {bpm}.", bpm=bpm),
        tr(
            "2. Glisse chaque WAV dans la Playlist, sur sa propre ligne, calé tout au début. Ils ont tous la même longueur."
        ),
    ]
    if notes:
        lines.append(
            tr("3. Pour rejouer les notes avec d'autres sons, importe {file} (File > Import > MIDI file).", file=NOTES)
        )
    return lines


def _contents(report: Report) -> list[str]:
    """Ce qu'il y a dans le dossier, et dans chaque piste."""
    lines = [
        tr("CE QU'IL Y A DANS LE DOSSIER"),
        tr("{mix} : le morceau tel que Braise le joue, sans finition, pour comparer.", mix=mix_file()),
        *(file_of(t) for t in report.stems),
    ]
    if report.notes:
        lines.append(
            tr(
                "{file} : les notes. Canal 1 pour Basse, 2 pour Synthé, 3 pour Basse 2, 4 pour Synthé 2, "
                "10 pour la batterie, 11 pour les pads.",
                file=NOTES,
            )
        )
    return [
        *lines,
        tr("Une piste muette du début à la fin n'a pas de fichier."),
        "",
        tr("CE QUI EST DÉJÀ DANS LES PISTES"),
        tr("Le volume, la place, les effets de la table de mixage et les mouvements de boutons."),
        tr("L'écho et la réverb sont à part : coupe leurs fichiers pour mettre les tiens."),
    ]


def _difference(report: Report) -> list[str]:
    """Ce qui sépare les pistes jouées ensemble du mix complet."""
    if report.gap < 1e-4:
        return [tr("Toutes les pistes jouées ensemble redonnent exactement le mix complet.")]
    by = comma(f"{abs(report.louder):.1f}")
    if abs(report.louder) < 0.1:
        level = tr(
            "Les pistes jouées ensemble sont donc proches du mix complet, sans lui être identiques : le niveau, lui, est le même."
        )
    elif report.louder > 0:
        level = tr(
            "Les pistes jouées ensemble sont donc proches du mix complet, sans lui être identiques : lui est {by} dB plus fort.",
            by=by,
        )
    else:
        level = tr(
            "Les pistes jouées ensemble sont donc proches du mix complet, sans lui être identiques : lui est {by} dB plus faible.",
            by=by,
        )
    stage = tr(
        "Les effets de scène et le filtre général aussi : bégaiements, freins et silences ne sont que dans le mix."
    )
    return [
        tr("CE QUI N'Y EST PAS"),
        tr("Colle et Chaleur agissent sur le morceau entier, comme l'arrondi des crêtes les plus fortes."),
        *([stage] if report.staged else []),
        level,
        tr("Un compresseur et une légère saturation sur la sortie générale de l'autre logiciel jouent le même rôle."),
    ]


def _notice(name: str, tempo: float, frames: int, report: Report) -> str:
    """Le mode d'emploi posé à côté des pistes."""
    parts = (_how_to(name, tempo, frames, bool(report.notes)), _contents(report), _difference(report))
    return "\n\n".join("\n".join(lines) for lines in parts) + "\n"


def _free(folder: Path, name: str) -> tuple[Path, Path]:
    """Un dossier neuf, jamais celui d'un export d'avant ; et son nom tant qu'il n'est pas fini."""
    k = 1
    while True:
        done = folder / (name if k == 1 else f"{name} ({k})")
        half = done.with_name(f"{done.name} - {tr('en cours')}")
        if not done.exists() and not half.exists():
            return done, half
        k += 1


class _Writer:
    """Reçoit ce que le moteur calcule, piste par piste, l'écrit par paquets et mesure l'écart avec le mix."""

    def __init__(self, folder: Path, tempo: float, frames: int, progress: Callable[[int], None]) -> None:
        self.folder, self.frames, self.progress = folder, frames, progress
        self.waves: list[Wave] = []
        self.notes = Notes(tempo)
        self.batch = np.zeros((N_STEMS + 1, BATCH, 2), np.float32)
        self.full = self.at = 0  # ce que contient le paquet, et où l'on en est du morceau
        self.gap = self.power = self.whole = 0.0  # le plus grand écart ; l'énergie des pistes, et celle du mix

    def open(self) -> None:
        """Un fichier par piste, et le mix en dernier."""
        for name in (*(file_of(t) for t in range(N_STEMS)), mix_file()):
            self.waves.append(Wave(self.folder / name))

    def listen(self, taps: np.ndarray, mix: np.ndarray, said: Iterable[tuple]) -> None:
        """Un bloc : le son de chaque piste, le mix, et les notes jouées pendant ce temps."""
        n, full = len(mix), self.full
        self.batch[:-1, full : full + n], self.batch[-1, full : full + n] = taps, mix
        self.full, self.at = full + n, self.at + n
        for event in said:
            self.notes.take(event)
        if self.full + BLOCK > BATCH:
            self.flush()

    def flush(self) -> None:
        """Écrit le paquet."""
        together, mix = self.batch[:-1, : self.full].sum(0, dtype=np.float64), self.batch[-1, : self.full]
        self.gap = max(self.gap, float(np.abs(together - mix).max(initial=0.0)))
        self.power += float((together**2).sum())
        self.whole += float((mix.astype(np.float64) ** 2).sum())
        for w, sound in zip(self.waves, self.batch, strict=True):
            w.add(sound[: self.full])
        self.full = 0
        self.progress(min(99, 100 * self.at // self.frames))

    def finish(self, folder: Path) -> Report:
        """Ferme tout, et retire les pistes muettes. `folder` : là où le dossier finira."""
        self.flush()
        self.notes.take((self.frames, SAY_STOP, -1, 0, 0, 0))
        for w in self.waves:
            w.close()
        kept = [t for t in range(N_STEMS) if self.waves[t].peak > SILENT]
        for t in set(range(N_STEMS)) - set(kept):
            self.waves[t].path.unlink()
        louder = 10 * float(np.log10(self.whole / self.power)) if self.whole > 0 and self.power > 0 else 0.0
        return Report(folder, kept, sum(map(len, self.notes.lines.values())), self.gap, louder)

    def drop(self) -> None:
        """Rien ne sera gardé : libère les fichiers."""
        for w in self.waves:
            w.file.close()


def export(
    folder: Path,
    name: str,
    params: np.ndarray,
    patterns: np.ndarray,
    song: Song,
    pads: Pads | None = None,
    tail: float = 6.0,
    progress: Callable[[int], None] = lambda _percent: None,
) -> Report:
    """Écrit le dossier dans `folder`. En cas d'erreur, il n'en reste rien."""
    tempo, frames = float(params[G_TEMPO]), length_of(params, song.size, tail)
    need = (N_STEMS + 1) * frames * FRAME
    if shutil.disk_usage(folder).free < need + 2e8:
        raise OSError(tr("il faut {size} Go libres sur ce disque", size=comma(f"{need / 1e9:.1f}")))
    done, half = _free(folder, tr("{name} - pistes {tempo:.0f} BPM", name=name, tempo=tempo))
    half.mkdir()
    writer = _Writer(half, tempo, frames, progress)
    try:
        writer.open()
        render_offline(params, patterns, song, pads, tail=tail, listen=writer.listen)
        report = writer.finish(done)
        report.staged = any(ST_STUTTER <= i < ST_SHIFT for i in song.lanes)
        if report.notes:
            writer.notes.save(half / NOTES, name)
        (half / notice_file()).write_text(_notice(name, tempo, frames, report), "utf-8-sig")
        move(half, done)
    except BaseException:
        writer.drop()
        shutil.rmtree(half, ignore_errors=True)
        raise
    return report
