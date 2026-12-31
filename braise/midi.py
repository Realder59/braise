"""Le MIDI : les claviers, les contrôleurs et les machines branchés.

Il vit dans son propre processus. Une note jouée sur un clavier part donc droit au moteur, sans attendre que
l'écran ait fini de se dessiner, et l'horloge envoyée aux machines ne tremble pas avec lui. L'interface dit
seulement ce que joue chaque touche (la table `KEYS`), et relit après coup ce qui a été joué (`HEAR`).
"""

from __future__ import annotations

import contextlib
import heapq
import json
import multiprocessing as mp
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .files import kept, write_whole
from .params import (
    C_BEND,
    C_MIDI,
    C_PLAY,
    G_TEMPO,
    HEAR_BEND,
    HEAR_CC,
    HEAR_OFF,
    HEAR_ON,
    K_FOLLOW,
    K_HEARD,
    K_SAID,
    MAX_NOTES,
    N_DEVICES,
    N_DRUMS,
    N_EVENTS,
    N_HEAR,
    N_SAY,
    SAY_CLOCK,
    SAY_HUSH,
    SAY_NOTE,
    SAY_START,
    SAY_STOP,
    T_BASS,
    T_BASS2,
    T_PADS,
    T_SYNTH,
    T_SYNTH2,
    Y_AT,
    Y_OPEN,
    Y_RUN,
    Y_SHUT,
    Y_STARTS,
    Y_STEP,
    Y_WHEN,
)
from .places import WINDOWS, journal, log
from .words import tr

if TYPE_CHECKING:
    from .engine import Shared


NOTE_OFF, NOTE_ON, CONTROL, BEND = 0x80, 0x90, 0xB0, 0xE0
CLOCK, START, CONTINUE, STOP, SONG_AT = 0xF8, 0xFA, 0xFB, 0xFC, 0xF2
CC_PEDAL, CC_SILENCE = 64, (120, 123)
TICKS = 6  # tops d'horloge par pas
BEND_RANGE = 200  # la molette de hauteur va jusqu'à un ton, comme sur presque tous les synthés
# Les machines à sorties : la batterie, les quatre lignes, les pads. Et leur canal habituel (1 à 16)
OUTS = (0, T_BASS, T_SYNTH, T_BASS2, T_SYNTH2, T_PADS)
CHANNELS = {0: 10, T_BASS: 1, T_SYNTH: 2, T_BASS2: 3, T_SYNTH2: 4, T_PADS: 11}
# Les notes de batterie que comprennent presque toutes les machines, des TR de Roland aux batteries General MIDI
DRUM_NOTES = (36, 38, 39, 42, 46, 45, 37, 56)
DRUM_KEYS = {
    35: 0,
    36: 0,
    37: 6,
    38: 1,
    39: 2,
    40: 1,
    41: 5,
    42: 3,
    43: 5,
    44: 3,
    45: 5,
    46: 4,
    47: 5,
    48: 5,
    50: 5,
    49: 4,
    51: 7,
    53: 7,
    56: 7,
}
PAD_KEY = 36  # la note du premier pad, sur une MPC comme sur la plupart des contrôleurs
FORCE = {1: 88, 2: 120}
HIT = 0.05  # secondes qu'un coup de batterie reste enfoncé
# Quand le système refuse le MIDI, la bibliothèque emporte tout le processus : on en lance un autre, après ces attentes
WAITS = (0.5, 1.0, 2.0, 4.0, 8.0)
CALM = 60.0  # un processus qui a tenu ce temps-là rend tous ses essais au suivant


def machine_of(row: int) -> int:
    """La sortie d'une rangée : toute la batterie partage la même, tous les pads aussi."""
    return 0 if row < N_DRUMS else min(row, T_PADS)


# --- Les réglages, communs à tous les projets -----------------------------------------------------


def default_settings() -> dict:
    """Les réglages MIDI d'origine."""
    return {
        "devices": {},  # par appareil : {"on": bool, "plays": quel instrument}
        "accent": 100,  # la vélocité à partir de laquelle une note est accentuée
        "outs": {str(t): {"port": None, "channel": CHANNELS[t]} for t in OUTS},
        "clock_to": [],  # les machines qui reçoivent l'horloge
        "lead": 0,  # en millisecondes, l'avance donnée aux machines lentes à répondre
        "follow": None,  # l'appareil dont on suit l'horloge
        "links": [],  # les associations : {"device", "channel", "kind", "number", "to", "line", "endless"}
    }


def _number(value: object, lo: int, hi: int, default: int) -> int:
    return min(hi, max(lo, int(value))) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def tidy(data: Any) -> dict:
    """Des réglages sûrs, quoi que contienne le fichier."""
    out = default_settings()
    if not isinstance(data, dict):
        return out
    out["accent"], out["lead"] = _number(data.get("accent"), 1, 127, 100), _number(data.get("lead"), -50, 50, 0)
    if isinstance(data.get("follow"), str):
        out["follow"] = data["follow"]
    for name, d in data.get("devices", {}).items() if isinstance(data.get("devices"), dict) else ():
        if isinstance(d, dict):
            out["devices"][str(name)] = {"on": bool(d.get("on", True)), "plays": str(d.get("plays", "shown"))}
    outs = data.get("outs")
    for key, d in out["outs"].items():
        saved = outs.get(key) if isinstance(outs, dict) else None
        if isinstance(saved, dict):
            d["port"] = saved["port"] if isinstance(saved.get("port"), str) else None
            d["channel"] = _number(saved.get("channel"), 1, 16, d["channel"])
    if isinstance(data.get("clock_to"), list):
        out["clock_to"] = [n for n in data["clock_to"] if isinstance(n, str)]
    for d in data.get("links", ()) if isinstance(data.get("links"), list) else ():
        if (
            isinstance(d, dict)
            and isinstance(d.get("device"), str)
            and isinstance(d.get("to"), str)
            and d.get("kind") in ("cc", "note")
            and isinstance(d.get("number"), int)
        ):
            out["links"].append(
                {
                    "device": d["device"],
                    "channel": _number(d.get("channel"), 0, 15, 0),
                    "kind": d["kind"],
                    "number": _number(d["number"], 0, 127, 0),
                    "to": d["to"],
                    "line": bool(d.get("line")),
                    "endless": bool(d.get("endless")),
                }
            )
    return out


def load_settings(path: Path | None) -> dict:
    """Relit les réglages MIDI ; un fichier illisible est mis de côté."""
    return kept(path, tidy)


def save_settings(path: Path | None, settings: dict) -> None:
    """Écrit les réglages MIDI ; sans chemin, ne fait rien."""
    if path:
        write_whole(path, json.dumps(settings, ensure_ascii=False, indent=1))


# --- L'horloge d'une autre machine ----------------------------------------------------------------


class Follower:
    """Écoute les tops d'horloge (24 par temps) et en tire un tempo régulier, malgré leur gigue."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.starts = int(shared.BEAT[Y_STARTS])
        self.reset()

    def reset(self) -> None:
        """Oublie tout de l'horloge suivie : on en écoute une autre."""
        self.seen = 0  # tops reçus depuis qu'on l'écoute
        self.first = self.when = self.last = 0.0
        self.gap = 0.0  # secondes entre deux tops
        self.count = -1  # le top en cours depuis le départ
        self.running = False
        self.armed = False  # partie, mais pas encore de top
        self._publish()

    @property
    def steady(self) -> bool:
        """A-t-on reçu assez de tops pour connaître le tempo ?"""
        return self.seen > TICKS

    def _publish(self) -> None:
        y = self.shared.BEAT
        n = float(y[Y_SHUT]) + 1
        y[Y_OPEN] = n
        y[Y_WHEN], y[Y_AT] = self.when, self.count / TICKS
        y[Y_STEP] = self.gap * TICKS if self.steady else 0.0
        y[Y_RUN], y[Y_STARTS] = float(self.running), self.starts
        y[Y_SHUT] = n

    def _play(self, on: bool) -> None:
        self.shared.CTL[C_PLAY] = 1 if on else 0

    def tick(self, t: float) -> None:
        """Un top d'horloge vient d'arriver, à l'heure `t`."""
        if self.seen and t - self.last > 0.5:  # elle s'était tue
            self.seen = 0
        self.last = t
        self.count += 1
        if self.seen == 0:
            self.first = self.when = t
            self.seen = 1
        elif not self.steady:
            self.gap, self.when = (t - self.first) / self.seen, t
            self.seen += 1
        else:
            due = self.when + self.gap
            off = t - due
            if abs(off) > 0.5 * self.gap:  # le tempo a sauté : on réapprend
                self.first = self.when = t
                self.seen = 1
            else:
                self.when = due + 0.2 * off
                self.gap += 0.02 * off
                self.seen += 1
        if self.armed:
            self.armed = False
            self._go()
        self._publish()

    def _go(self) -> None:
        self.running = True
        self.starts += 1
        self._publish()
        self._play(True)

    def start(self, t: float) -> None:
        """Départ : le prochain top sera le premier du morceau."""
        self.count = -1
        if self.steady and t - self.last < 3 * self.gap:  # on connaît son tempo : on vise ce top d'avance
            self._go()
        else:
            self.armed = True

    def resume(self) -> None:
        """La machine reprend où elle s'était arrêtée."""
        if self.steady:
            self._go()
        else:
            self.armed = True

    def move(self, steps: int) -> None:
        """La machine s'est placée à ce pas ; elle repartira de là."""
        self.count = TICKS * steps - 1
        self._publish()

    def stop(self) -> None:
        """La machine s'arrête, Braise aussi."""
        self.running = self.armed = False
        self._publish()
        self._play(False)


# --- Ce qui arrive --------------------------------------------------------------------------------


class Ears:
    """Reçoit les messages des appareils : les notes vont au moteur, et l'interface apprend tout."""

    def __init__(self, shared: Shared, forward: Callable[[int, int], None] = lambda _row, _cents: None) -> None:
        self.shared, self.forward = shared, forward
        self.lock = threading.Lock()  # chaque appareil a son propre fil
        self.follower = Follower(shared)
        self.accent = 100
        self.leader: int | None = None  # l'appareil dont on suit l'horloge
        self.down: dict = {}  # (appareil, canal, touche) -> la rangée et les notes qui sonnent
        self.pedal: set = set()  # (appareil, canal) dont la pédale est enfoncée
        self.kept: dict = {}  # touches relâchées, que la pédale tient encore
        self.bent: dict = {}  # (appareil, canal) -> la ligne que sa molette dévie

    def _note(self, row: int, note: int, vel: int) -> None:
        ctl = self.shared.CTL
        n = int(ctl[C_MIDI])
        self.shared.EV[N_EVENTS + n % N_EVENTS] = (row, note, vel)
        ctl[C_MIDI] = n + 1

    def _tell(
        self,
        t: float,
        slot: int,
        what: int,
        channel: int,
        number: int,
        value: int,
        row: int = -1,
        notes: Sequence[int] = (),
    ) -> None:
        n = int(self.shared.MARK[K_HEARD])
        line = self.shared.HEAR[n % N_HEAR]
        line[:7] = t, slot, what, channel, number, value, row
        line[7:] = -1
        line[7 : 7 + len(notes)] = notes
        self.shared.MARK[K_HEARD] = n + 1

    def hear(self, slot: int, msg: Sequence[int], t: float) -> None:
        """Un message MIDI arrive de cet appareil, à l'heure `t`."""
        if not msg:
            return None
        with self.lock:
            if msg[0] >= 0xF0:
                return self._time(slot, msg, t)
            kind, channel = msg[0] & 0xF0, msg[0] & 0x0F
            if len(msg) < 3:
                return None
            if kind == NOTE_ON and msg[2] > 0:
                self._press(t, slot, channel, msg[1], msg[2])
            elif kind in (NOTE_OFF, NOTE_ON):
                self._release(t, slot, channel, msg[1])
            elif kind == CONTROL:
                self._control(t, slot, channel, msg[1], msg[2])
            elif kind == BEND:
                self._bend(t, slot, channel, (msg[1] | msg[2] << 7) - 8192)
        return None

    def _time(self, slot: int, msg: Sequence[int], t: float) -> None:
        if slot != self.leader:
            return
        f = self.follower
        if msg[0] == CLOCK:
            f.tick(t)
        elif msg[0] == START:
            f.start(t)
        elif msg[0] == CONTINUE:
            f.resume()
        elif msg[0] == STOP:
            f.stop()
        elif msg[0] == SONG_AT and len(msg) >= 3:
            f.move(msg[1] | msg[2] << 7)

    def _press(self, t: float, slot: int, channel: int, key: int, force: int) -> None:
        at = (slot, channel, key)
        self._stop(t, at)
        row, *notes = (int(v) for v in self.shared.KEYS[slot, channel, key])
        notes = [n for n in notes if n >= 0]
        vel = 2 if force >= self.accent else 1
        if row >= 0:
            self.down[at] = (row, notes)
            for n in notes:
                self._note(row, n, vel)
        self._tell(t, slot, HEAR_ON, channel, key, force, row, notes)

    def _release(self, t: float, slot: int, channel: int, key: int) -> None:
        at = (slot, channel, key)
        if at in self.down and (slot, channel) in self.pedal:
            self.kept[at] = True
        elif at in self.down:
            self._stop(t, at)
        else:
            self._tell(t, slot, HEAR_OFF, channel, key, 0)

    def _stop(self, t: float, at: tuple) -> None:
        self.kept.pop(at, None)
        row, notes = self.down.pop(at, (-1, ()))
        if row >= 0:
            for n in notes:
                self._note(row, n, 0)
            self._tell(t, at[0], HEAR_OFF, at[1], at[2], 0, row, notes)

    def _control(self, t: float, slot: int, channel: int, number: int, value: int) -> None:
        if number == CC_PEDAL:
            if value >= 64:
                self.pedal.add((slot, channel))
            else:
                self.pedal.discard((slot, channel))
                for at in [a for a in self.kept if a[:2] == (slot, channel)]:
                    self._stop(t, at)
        elif number in CC_SILENCE:
            return self._drop(t, slot)
        self._tell(t, slot, HEAR_CC, channel, number, value)
        return None

    def _bend(self, t: float, slot: int, channel: int, value: int) -> None:
        row = int(self.shared.KEYS[slot, channel, 60, 0])
        line = row if N_DRUMS <= row < T_PADS else None
        was, cents = self.bent.get((slot, channel)), round(value / 8192 * BEND_RANGE)
        for old, x in ((was, 0), (line, cents)):
            if old is not None and (old != line or x or not value):
                self.shared.CTL[C_BEND + old - N_DRUMS] = x
                self.forward(old, x)
        self.bent[slot, channel] = line
        self._tell(t, slot, HEAR_BEND, channel, 0, value)

    def _drop(self, t: float, slot: int) -> None:
        self.pedal = {a for a in self.pedal if a[0] != slot}
        for at in [a for a in self.down if a[0] == slot]:
            self._stop(t, at)

    def gone(self, slot: int, t: float) -> None:
        """L'appareil est débranché : rien de ce qu'il tenait ne reste."""
        with self.lock:
            self._drop(t, slot)
            for key in [k for k in self.bent if k[0] == slot]:
                if (line := self.bent.pop(key)) is not None:
                    self.shared.CTL[C_BEND + line - N_DRUMS] = 0
                    self.forward(line, 0)
            if slot == self.leader:
                self.follow(None)

    def follow(self, slot: int | None) -> None:
        """Suit l'horloge de cet appareil ; None : Braise garde la sienne."""
        if slot != self.leader:
            self.leader = slot
            self.follower.reset()
        self.shared.MARK[K_FOLLOW] = 0 if slot is None else 1


# --- Ce qui part ----------------------------------------------------------------------------------


class Mouth:
    """Envoie aux machines, à l'heure dite, les notes que joue Braise, et l'horloge."""

    def __init__(self, shared: Shared, send: Callable[..., None]) -> None:
        self.shared, self.send = shared, send  # send(machine, *octets)
        self.outs: dict[int, tuple[str, int]] = {}  # par sortie : la machine et son canal (0 à 15)
        self.clocks: list[str] = []
        self.lead = 0.0
        self.queue: list = []
        self.order = 0
        self.seen = int(shared.MARK[K_SAID])
        self.sounding: dict = {}  # (sortie, machine, canal, note) -> combien de voix la tiennent
        self.running = bool(shared.CTL[C_PLAY])  # vrai si l'on remplace un processus tombé pendant la lecture
        self.idle = 0.0  # à l'arrêt, l'heure du prochain top

    @property
    def busy(self) -> bool:
        """Y a-t-il une machine à faire jouer ou à qui donner l'horloge ?"""
        return bool(self.outs or self.clocks)

    def setup(self, outs: dict, clocks: list[str], lead: float) -> None:
        """Change de machines : `outs`, celle de chaque sortie ; `clocks`, celles qui suivent l'horloge."""
        if outs != self.outs:
            self.hush()
            self.queue = [e for e in self.queue if e[2] not in ("on", "off")]  # elles visaient les machines d'avant
            heapq.heapify(self.queue)
        self.outs, self.clocks, self.lead = outs, clocks, lead

    def _later(self, when: float, what: str, *data: Any) -> None:
        self.order += 1
        heapq.heappush(self.queue, (when - self.lead, self.order, what, data))

    def take(self, when: float, what: int, row: int, note: float, vel: int, short: int) -> None:
        """Le moteur annonce une note, un top ou un départ pour l'heure `when` : le met dans la file."""
        if what == SAY_NOTE:
            out = machine_of(row)
            if out not in self.outs:
                return
            number = DRUM_NOTES[row] if row < N_DRUMS else PAD_KEY + row - T_PADS if row >= T_PADS else int(note)
            if not 0 <= number <= 127:
                return
            self._later(when, "on" if vel else "off", (out, *self.outs[out], number), FORCE.get(vel, FORCE[1]))
            if vel and short:
                self._later(when + HIT, "off", (out, *self.outs[out], number), 0)
        elif what == SAY_HUSH:
            self._later(when, "hush", None if row < 0 else machine_of(row))
        elif what == SAY_CLOCK:
            for k in range(2 * TICKS if self.clocks else 0):
                self._later(when + k * note / TICKS, "clock")
        elif what == SAY_START:
            self.running = True
            self._forget_clock(when)
            self._later(when - 0.001, "start")  # juste avant le premier top, qui est le premier temps
        elif what == SAY_STOP:
            self.running = False
            self._forget_clock(when)
            self._later(when, "stop")
            self.idle = when

    def _forget_clock(self, when: float) -> None:
        self.queue = [e for e in self.queue if e[2] != "clock" or e[0] < when - self.lead]
        heapq.heapify(self.queue)

    def _do(self, what: str, data: tuple) -> None:
        if what == "on":
            key, force = data
            _, port, channel, note = key
            if self.sounding.get(key):
                self.send(port, NOTE_OFF | channel, note, 0)
            self.sounding[key] = self.sounding.get(key, 0) + 1
            self.send(port, NOTE_ON | channel, note, force)
        elif what == "off":
            key = data[0]
            count = self.sounding.get(key, 0)
            if count == 1:
                self.send(key[1], NOTE_OFF | key[2], key[3], 0)
            if count:
                self.sounding[key] = count - 1
        elif what == "hush":
            self.hush(data[0])
        else:
            for port in self.clocks:
                self.send(port, {"clock": CLOCK, "start": START, "stop": STOP}[what])

    def hush(self, out: int | None = None) -> None:
        """Relâche tout ce que tiennent les machines, ou une seule."""
        for key, count in self.sounding.items():
            if count and (out is None or key[0] == out):
                self.send(key[1], NOTE_OFF | key[2], key[3], 0)
                self.sounding[key] = 0

    def leave(self) -> None:
        """Braise s'en va : les machines se taisent, et celles qui suivaient son horloge s'arrêtent."""
        self.hush()
        if self.running:
            self._do("stop", ())
            self.running = False

    def bend(self, row: int, cents: int) -> None:
        """Dévie la hauteur de cette machine, comme la molette d'un clavier."""
        if row in self.outs:
            port, channel = self.outs[row]
            value = min(16383, max(0, 8192 + round(cents / BEND_RANGE * 8192)))
            self.send(port, BEND | channel, value & 127, value >> 7)

    def pump(self, now: float) -> float:
        """Envoie ce qui est dû. Rend le temps que l'on peut dormir."""
        said = int(self.shared.MARK[K_SAID])
        if said - self.seen > N_SAY:  # on a dormi trop longtemps : des relâchements ont pu se perdre
            self.seen = said
            self.hush()
        while self.seen < said:
            e = self.shared.SAY[self.seen % N_SAY]
            self.take(float(e[0]), int(e[1]), int(e[2]), float(e[3]), int(e[4]), int(e[5]))
            self.seen += 1
        while self.queue and self.queue[0][0] <= now:
            _, _, what, data = heapq.heappop(self.queue)
            self._do(what, data)
        if self.clocks and not self.running:  # à l'arrêt, les machines gardent le tempo sous les yeux
            gap = 60.0 / 24 / max(20.0, float(self.shared.P[G_TEMPO]))
            if now - self.idle > 0.1:
                self.idle = now
            while self.idle <= now:
                self._do("clock", ())
                self.idle += gap
        if not self.busy:
            return 0.02
        due = [0.001]
        if self.queue:
            due.append(self.queue[0][0] - now)
        if self.clocks and not self.running:
            due.append(self.idle - now)
        return max(0.0, min(due))


# --- Le processus ---------------------------------------------------------------------------------

BUILT_IN = "Microsoft GS Wavetable Synth"  # le synthé de Windows, toujours là et toujours en retard


def _labels(names: Iterable[object], windows: bool = WINDOWS) -> list[str]:
    """Deux appareils du même nom se distinguent par un numéro."""
    out: list[str] = []
    for i, given in enumerate(map(str, names)):
        # sous Windows, la bibliothèque y colle le rang de l'appareil, qui change au gré des branchements
        name = (given.removesuffix(f" {i}") if windows else given).strip() or tr("Appareil sans nom")
        n = 2
        label = name
        while label in out:
            label, n = f"{name} ({n})", n + 1
        out.append(label)
    return out


class Hub:
    """Ouvre les appareils dès qu'ils sont branchés, les referme quand ils partent."""

    def __init__(self, shared: Shared, lib: Any, again: bool = False) -> None:
        self.shared, self.lib = shared, lib
        self.stale = again  # le processus d'avant est tombé : les machines tiennent peut-être encore ses notes
        self.mouth = Mouth(shared, self._send)
        self.ears = Ears(shared, self.mouth.bend)
        self.probe_in, self.probe_out = lib.MidiIn(), lib.MidiOut()
        self.inputs: dict[str, tuple[int, Any]] = {}  # nom -> son numéro et sa connexion
        self.outputs: dict[str, Any] = {}
        self.names: tuple[list[str], list[str]] = ([], [])
        self.settings = default_settings()
        self.refused: set[str] = set()  # les appareils qu'une autre application garde pour elle

    def _send(self, port: str, *data: int) -> None:
        out = self.outputs.get(port)
        if out is not None:
            try:
                out.send_raw(*data)
            except Exception:  # noqa: BLE001 (débranché à l'instant, ou grippé : la prochaine ronde le rouvrira)
                self.names = ([], [])
                with contextlib.suppress(Exception):
                    self.outputs.pop(port).close_port()

    def configure(self, settings: dict) -> None:
        """Applique de nouveaux réglages, et retente les appareils refusés."""
        self.settings = settings
        self.refused.clear()
        self._open()

    def look(self) -> bool:
        """Fait le tour des branchements. Vrai si quelque chose a changé."""
        try:
            names = (_labels(self.probe_in.ports), _labels(self.probe_out.ports))
        except Exception:  # noqa: BLE001 (un appareil parti pendant qu'on lisait son nom, ou au nom illisible)
            return False
        if names == self.names:
            return False
        self.names = names
        self.refused.clear()
        self._open()
        return True

    def report(self) -> dict:
        """Ce que l'interface doit savoir : les appareils branchés, et ceux qui se refusent."""
        return {
            "inputs": {name: self.inputs[name][0] if name in self.inputs else None for name in self.names[0]},
            "outputs": [n for n in self.names[1] if n != BUILT_IN],
            "refused": sorted(self.refused),
        }

    def _open(self) -> None:
        s, (ins, outs) = self.settings, self.names
        wanted = [n for n in ins if s["devices"].get(n, {}).get("on", True)]
        for name in [n for n in self.inputs if n not in wanted]:
            slot, port = self.inputs.pop(name)
            port.callback = None
            port.close_port()
            self.ears.gone(slot, time.perf_counter())
        for name in wanted:
            free = [k for k in range(N_DEVICES) if k not in {slot for slot, _ in self.inputs.values()}]
            if name in self.inputs or name in self.refused or not free:
                continue
            try:
                port = self.lib.MidiIn()
                port.ignore_types(midi_sysex=True, midi_time=False, midi_sense=True)
                port.callback = self._listener(free[0])
                port.open_port(ins.index(name))
                self.inputs[name] = (free[0], port)
            except Exception as e:  # noqa: BLE001 (la bibliothèque a ses propres erreurs)
                log.warning("entrée MIDI « %s » refusée : %s", name, e)
                self.refused.add(name)
        machines = {
            t: (d["port"], d["channel"] - 1)
            for t, d in ((int(k), d) for k, d in s["outs"].items())
            if d["port"] in outs
        }
        clocks = [n for n in s["clock_to"] if n in outs]
        used = {port for port, _ in machines.values()} | set(clocks)
        for name in used - set(self.outputs) - self.refused:
            try:
                port = self.lib.MidiOut()
                port.open_port(outs.index(name))
                self.outputs[name] = port
            except Exception as e:  # noqa: BLE001 (la bibliothèque a ses propres erreurs)
                log.warning("sortie MIDI « %s » refusée : %s", name, e)
                self.refused.add(name)
        self.mouth.setup(machines, clocks, s["lead"] / 1000)
        if self.stale and self.outputs:
            self.stale = False
            for port, channel in machines.values():
                for number in CC_SILENCE:
                    self._send(port, CONTROL | channel, number, 0)
                self._send(port, BEND | channel, 0, 64)
        for name in [n for n in self.outputs if n not in used]:
            self.outputs.pop(name).close_port()
        self.ears.accent = s["accent"]
        with self.ears.lock:
            self.ears.follow(self.inputs[s["follow"]][0] if s["follow"] in self.inputs else None)

    def _listener(self, slot: int) -> Callable[[Sequence[int], float], None]:
        def heard(msg: Sequence[int], _gap: float) -> None:
            try:
                self.ears.hear(slot, msg, time.perf_counter())
            except Exception:  # noqa: BLE001 (un message bancal ne coupe pas l'appareil)
                log.exception("message MIDI incompris : %s", msg)

        return heard

    def close(self) -> None:
        """Relâche les notes, puis ferme tous les appareils."""
        self.mouth.leave()
        for _, port in self.inputs.values():
            port.callback = None
            port.close_port()
        for port in self.outputs.values():
            port.close_port()


def _hurry() -> None:
    """Demande au système de nous réveiller à l'heure."""
    try:
        import ctypes

        if sys.platform == "darwin":
            ctypes.CDLL(None).pthread_set_qos_class_self_np(0x21, 0)  # comme ce que l'on touche du doigt
        elif sys.platform == "win32":
            ctypes.windll.winmm.timeBeginPeriod(1)
            ctypes.windll.kernel32.SetThreadPriority(ctypes.c_void_p(-2), 2)  # ce fil-ci, avant les autres
    except (OSError, AttributeError):
        pass


def midi_process(name: str, pipe: Connection, again: bool = False) -> None:
    """Le processus du MIDI : il écoute et fait jouer les appareils sans jamais attendre l'écran."""
    from .engine import Shared

    journal("midi")

    shared = Shared(name)
    try:
        import rtmidi2

        hub = Hub(shared, rtmidi2, again)
    except Exception as e:  # noqa: BLE001 (sans MIDI, Braise joue quand même)
        log.exception("départ du MIDI")
        pipe.send(("error", str(e)))
        os._exit(0)
    _hurry()
    look = ask = 0.0
    while True:
        now = time.perf_counter()
        try:
            if now >= ask:
                ask = now + 0.02
                while pipe.poll():
                    order, arg = pipe.recv()
                    if order == "quit":
                        raise EOFError  # noqa: TRY301 (même sortie que si l'interface avait disparu)
                    if order == "settings":
                        hub.configure(arg)
                        hub.look()  # un seul compte rendu, déjà complet
                        pipe.send(("ports", hub.report()))
                    elif order == "hush":
                        hub.mouth.hush()
            if now >= look:
                look = now + 1.0
                if hub.look():
                    pipe.send(("ports", hub.report()))
        except (EOFError, OSError, KeyboardInterrupt):
            break  # l'interface a disparu, ou nous congédie
        time.sleep(hub.mouth.pump(time.perf_counter()))
    hub.close()
    os._exit(0)


class Midi:
    """Ce que l'interface voit du processus MIDI."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared
        self.process: BaseProcess | None = None
        self.pipe: Connection | None = None
        self.heard = int(shared.MARK[K_HEARD])
        self.held: dict = {}  # (appareil, canal, touche) enfoncée -> la rangée et les notes qui sonnent
        self.settings_sent: dict | None = None
        self.born = 0.0  # quand le processus est parti ; 0 : jamais
        self.tries = 0
        self.again = 0.0  # l'heure du prochain essai ; 0 : aucun de prévu
        self.reason = ""  # ce qu'il a dit avant de s'arrêter

    def start(self) -> None:
        """Lance le processus du MIDI, et lui redonne ses réglages s'il en avait."""
        ctx = mp.get_context("spawn")
        self.pipe, child = ctx.Pipe()
        process = self.process = ctx.Process(
            target=midi_process, args=(self.shared.shm.name, child, self.born > 0), daemon=True, name="Braise MIDI"
        )
        self.born, self.again, self.reason = time.perf_counter(), 0.0, ""
        process.start()
        child.close()
        if self.settings_sent is not None:
            self.order("settings", self.settings_sent)

    def revive(self) -> None:
        """Repart pour une série d'essais, à la demande."""
        self.tries = 0
        if self.pipe is None:
            self.start()

    def order(self, what: str, arg: Any = None) -> None:
        """Envoie un ordre au processus ; les réglages sont gardés, pour qu'il les retrouve s'il redémarre."""
        if what == "settings":
            self.settings_sent = arg
        if self.pipe is not None:
            with contextlib.suppress(OSError):  # il vient de tomber : `poll` va s'en apercevoir
                self.pipe.send((what, arg))

    def poll(self) -> tuple[str, Any] | None:
        """Le prochain message du processus, ou None. S'il tombe : « fell » quand il va repartir, « error » quand on
        renonce."""
        if self.again and time.perf_counter() >= self.again:
            self.start()
        try:
            if self.pipe is not None and self.pipe.poll():
                what, arg = self.pipe.recv()
                if what != "error":
                    return what, arg
                self.reason = arg  # il s'arrête aussitôt après
        except (EOFError, OSError):
            return self._fell(time.perf_counter())
        return None

    def _fell(self, now: float) -> tuple[str, str]:
        if self.pipe is not None:
            self.pipe.close()
            self.pipe = None
        self._let_go(now)
        if now - self.born > CALM:
            self.tries = 0
        reason = self.reason or tr("le processus MIDI s'est arrêté")
        if self.tries >= len(WAITS):
            return "error", reason
        self.again = now + WAITS[self.tries]
        self.tries += 1
        return "fell", reason

    def _let_go(self, now: float) -> None:
        """Relâche à sa place ce que tenait le processus tombé : touches, molettes, horloge suivie."""
        self._read()
        ears = Ears(self.shared)
        ears.follow(None)
        for at, (row, notes) in list(self.held.items()):
            if row >= 0:
                ears.down[at] = (row, notes)
            ears._release(now, *at)
        self.shared.CTL[C_BEND : C_BEND + T_PADS - N_DRUMS] = 0

    def _read(self) -> tuple[list[tuple], int]:
        """Ce qui n'est pas encore lu, et jusqu'où cela va."""
        out, now = [], int(self.shared.MARK[K_HEARD])
        for i in range(max(self.heard, now - N_HEAR), now):
            e = self.shared.HEAR[i % N_HEAR]
            t, slot, what, channel, number, value, row = float(e[0]), *(int(v) for v in e[1:7])
            notes = tuple(int(n) for n in e[7 : 7 + MAX_NOTES] if n >= 0)
            out.append((t, slot, what, channel, number, value, row, notes))
            if what == HEAR_ON:
                self.held[slot, channel, number] = (row, notes)
            elif what == HEAR_OFF:
                self.held.pop((slot, channel, number), None)
        return out, now

    def events(self) -> list[tuple]:
        """Ce que les appareils ont fait depuis la dernière fois : (quand, appareil, quoi, canal, numéro, valeur,
        rangée, notes)."""
        out, self.heard = self._read()
        return out

    def beat(self) -> tuple[float, bool] | None:
        """Le tempo de la machine que l'on suit, et si elle joue ; None si elle se tait."""
        y = self.shared.BEAT
        step, when = float(y[Y_STEP]), float(y[Y_WHEN])
        if not self.shared.MARK[K_FOLLOW] or step <= 0 or time.perf_counter() - when > 0.6:
            return None
        return 15.0 / step, bool(y[Y_RUN])

    def stop(self) -> None:
        """Arrête le processus, de force s'il ne répond pas."""
        self.again = 0.0
        self.order("quit")
        if self.process is not None:
            self.process.join(1.0)
            if self.process.is_alive():
                self.process.terminate()
        self.pipe = None
