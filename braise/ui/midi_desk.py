"""Relie les appareils MIDI à ce qui est à l'écran : ce que joue chaque touche, ce que règle chaque bouton."""

from __future__ import annotations

import math
import time
from collections.abc import Collection
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from .. import params as p
from .. import project
from ..midi import CC_PEDAL, CHANNELS, DRUM_KEYS, OUTS, PAD_KEY, Midi, load_settings, save_settings
from ..words import WordMap, tr
from .canvas import note_name
from .ground import COUNT, LOWEST, follow_of
from .launch_board import CELLS, LaunchBoard
from .live_grid import LINES
from .live_view import MUTES
from .panels import LIVE
from .partner_board import KEYS, NAMES
from .sampling import BARS
from .take_board import RECORD

if TYPE_CHECKING:
    from .main import Window


_LINES = {p.T_BASS: "Basse 1", p.T_SYNTH: "Synthé 1", p.T_BASS2: "Basse 2", p.T_SYNTH2: "Synthé 2"}
LINE_NAMES = WordMap(_LINES)
OUT_NAMES = WordMap({0: "Batterie", **_LINES, p.T_PADS: "Pads"})
# Ce que peuvent jouer les touches d'un appareil
PLAYS = WordMap(
    {
        "shown": "L'instrument affiché",
        "channels": "Un instrument par canal",
        **{str(t): n for t, n in _LINES.items()},
        "0": "La batterie",
        str(p.T_PADS): "Les pads",
    }
)
PAD_CHANNEL = 9  # le canal 10 : celui des pads de presque tous les contrôleurs
# Sans association, les numéros que le standard MIDI réserve à ces réglages, sur l'instrument affiché
USUAL = {
    5: "glide",
    7: "level",
    10: "pan",
    71: "reso",
    72: "ar",
    73: "aa",
    74: "cutoff",
    75: "decay",
    91: "reverb",
    93: "chorus",
    94: "delay",
}
SAME = {"decay": "ad"}  # le réglage voisin, quand l'instrument n'a pas celui-là
MODULATION = 1
LOST = 0.5  # secondes sans bouger au bout desquelles la main a lâché un bouton

ACTIONS = WordMap(
    {
        "play": "Lecture ou arrêt",
        "record": "Enregistrer",
        "click": "Métronome",
        "gestures": "Boucler mes gestes",
        "wipe": "Effacer les gestes",
        "sweep": "Filtre général",
        "bite": "Résonance du filtre général",
    }
)


def action(to: str) -> tuple[str, int]:
    """« do:stage:3 » : l'action, et sur lequel elle porte."""
    _, name, *rest = to.split(":")
    return name, int(rest[0]) if rest and rest[0].isdigit() else 0


def label(to: str, line: bool = False) -> str:
    """Le nom d'une cible, pour l'écran."""
    if to.startswith("do:"):
        name, k = action(to)
        return {
            "pattern": tr("Motif, touche {n}", n=k + 1),
            "group": tr("Motifs {first} à {last}", first=k * p.N_GROUP + 1, last=(k + 1) * p.N_GROUP),
            "stage": tr("Effet : {name}", name=p.STAGE[k % 8]),
            "mute": tr("Couper : {name}", name=LINE_NAMES.get(k, p.TRACK_LABELS[k % p.N_TRACKS])),
            "key": tr("Vue Live, touche {n}", n=k + 1),
            "pad": tr("Pad {n}", n=k + 1),
            "clip": tr("{name} seule, motif {n}", name=LaunchBoard.name(k // 8), n=k % 8 + 1),
            "ground": tr("Sol : {degree}", degree=p.PARAMS[p.ST_GROUND].text(LOWEST + k)),
            "partner": tr("Partenaire : {name}", name=NAMES[k % KEYS]),
            "take": tr("Reprendre {n} mes.", n=BARS[k]) if k < RECORD else tr("Enregistrer sur un pad"),
        }.get(name) or ACTIONS.get(name, name)
    q = p.BY_KEY[to]
    owner = to.split(".", maxsplit=1)[0] if "." in to else ""
    if line:
        place = tr("Instrument affiché")
    elif owner in p.TRACKS:
        place = LINE_NAMES.get(p.TRACKS.index(owner), p.TRACK_LABELS[p.TRACKS.index(owner)])
    else:
        place = tr("Pad {n}", n=owner[3:]) if owner.startswith("pad") else ""
    return f"{place}, {q.label}" if place else q.label


def exists(to: str) -> bool:
    """Cette cible d'association existe-t-elle encore dans cette version ?"""
    if not to.startswith("do:"):
        return to in p.BY_KEY
    name, k = action(to)
    return name in ACTIONS or 0 <= k < {
        "pattern": 8,
        "group": 4,
        "stage": 8,
        "mute": p.N_TRACKS,
        "key": 16,
        "pad": 16,
        "ground": COUNT,
        "clip": CELLS,
        "take": RECORD + 1,
        "partner": KEYS,
    }.get(name, 0)


class Desk(QObject):
    """Le pont entre l'écran et le MIDI : appareils, réglages et associations de boutons."""

    changed = Signal()  # les appareils, les réglages ou les associations
    learned = Signal()  # le mode Associer s'ouvre, se ferme, ou attend un autre bouton

    def __init__(self, window: Window, path: Path | None) -> None:
        super().__init__(window)
        self.window, self.model, self.path = window, window.model, path
        self.settings = load_settings(path)
        self.settings["links"] = [d for d in self.settings["links"] if exists(d["to"])]
        self.midi = Midi(window.engine.shared)
        self.inputs: dict[str, int | None] = {}  # appareil branché -> son numéro ; None s'il est ignoré
        self.outputs: list[str] = []
        self.refused: list[str] = []
        self.error = ""  # ce qui ne va pas, en une phrase
        self.stuck = False  # le MIDI est tombé et ne repart plus tout seul
        self.heard: dict[str, tuple[float, str]] = {}  # par appareil, quand et ce qu'il a fait en dernier
        self.learning = False
        self.armed: tuple[str, bool] | None = None  # la cible qui attend son bouton
        self.sounding: dict = {}  # touche -> ce qu'elle fait sonner
        self.pressed: set = set()  # boutons enfoncés, pour ceux qui commandent une action
        self.touched: dict[int, float] = {}  # réglages tenus par un bouton physique, et quand il a bougé
        self.grips: dict = {}  # bouton physique -> [sa dernière position, là où il a laissé le réglage]
        self.last_line = p.T_SYNTH
        self.tempo: float | None = None  # celui de l'horloge suivie
        self._routed: tuple = ()  # ce que disait la table des touches
        self._spoke = 0.0
        self._dials: list | None = None
        self._index()
        self.ear = QTimer(self, interval=5)  # assez court pour qu'un bouton d'effet réponde aussitôt
        self.ear.timeout.connect(self.listen)

    # --- le processus ---
    def start(self) -> None:
        """Lance le processus du MIDI avec les réglages gardés."""
        self.midi.start()
        self.midi.order("settings", self.settings)

    def revive(self) -> None:
        """Relance le MIDI après une panne, à la demande."""
        self.midi.revive()
        self.stuck, self.error = False, tr("Le MIDI redémarre...")
        self.changed.emit()

    def stop(self) -> None:
        """Cesse d'écouter, et arrête le processus."""
        self.ear.stop()
        self.midi.stop()

    def _let_go(self, devices: Collection[str]) -> None:
        """Relâche ce que ces appareils tenaient : débranchés, ou réglés autrement, ils ne le feront plus."""
        for control in [c for c in self.pressed if c[0] in devices]:
            if link := self.links.get(control):
                self._press(control, link, False, 0)
        self.pressed = {c for c in self.pressed if c[0] not in devices}
        for control in [c for c in self.sounding if c[0] in devices]:
            self.model.unhear(*self.sounding.pop(control))

    def save(self) -> None:
        """Un réglage a changé : on le garde, et les appareils suivent."""
        self._let_go(list(self.inputs))
        self._index()
        self._routed = ()
        self.midi.order("settings", self.settings)
        try:
            save_settings(self.path, self.settings)
        except OSError as e:
            self.model.hint.emit(tr("Réglages MIDI impossibles à enregistrer : {error}", error=e))
        self.changed.emit()

    def _index(self) -> None:
        self.links = {(d["device"], d["channel"], d["kind"], d["number"]): d for d in self.settings["links"]}

    # --- à chaque instant ---
    def tick(self) -> None:
        """À chaque tour de l'écran : lit ce que disent le processus et les appareils, et suit leur tempo."""
        while (msg := self.midi.poll()) is not None:
            kind, arg = msg
            if kind == "ports":
                back, self.error, self.stuck = self.error, "", False
                self._ports(arg)
                if back and (self.inputs or self.outputs):
                    self.say(tr("Le MIDI est reparti"))
            else:
                self.stuck = kind == "error"
                self.error = (
                    tr("Le MIDI ne repart pas : {error}", error=arg)
                    if self.stuck
                    else tr("Le MIDI s'est arrêté, il redémarre tout seul...")
                )
                if self.inputs or self.outputs:
                    self.say(self.error)
                self.changed.emit()
        self.listen()
        self._route()
        now = time.perf_counter()
        for index in [i for i, t in self.touched.items() if now - t > LOST]:
            del self.touched[index]
            self.model.let_go(index)
        if self._spoke and now - self._spoke > 2.5:
            self._spoke = 0.0
            self.model.hint.emit("")
        beat = self.midi.beat()
        tempo = round(beat[0], 1) if beat else None
        if tempo != self.tempo:
            self.tempo = tempo
            if tempo:
                q = p.PARAMS[p.G_TEMPO]
                self.model.P[p.G_TEMPO] = min(q.hi, max(q.lo, tempo))
            self._repaint(p.G_TEMPO)
            self.changed.emit()

    def _ports(self, found: dict) -> None:
        new = [n for n in found["inputs"] if n not in self.inputs] if self.inputs or self.outputs else []
        gone = [n for n in self.inputs if n not in found["inputs"]]
        self._let_go(gone)
        self.inputs, self.outputs, self.refused = found["inputs"], found["outputs"], found["refused"]
        self.heard = {n: v for n, v in self.heard.items() if n in self.inputs}
        self._routed = ()
        self.ear.start() if any(s is not None for s in self.inputs.values()) else self.ear.stop()
        for text, names in ((tr("branché"), new), (tr("débranché"), gone)):
            if names:
                self.say(f"{', '.join(names)} : {text}")
        self.changed.emit()

    def say(self, text: str) -> None:
        """Écrit dans la ligne du bas, et l'y laisse un moment."""
        self.model.hint.emit(text)
        self._spoke = time.perf_counter()

    def name_of(self, slot: int) -> str | None:
        """Le nom de l'appareil qui porte ce numéro."""
        return next((n for n, s in self.inputs.items() if s == slot), None)

    # --- ce que joue chaque touche ---
    def line(self) -> int:
        """L'instrument affiché, celui que suivent les touches et les boutons."""
        w = self.window
        shown = w.live.sixteen.track if w.view == LIVE else self.model.keyboard_track
        if shown in LINES:
            self.last_line = shown
        return self.last_line

    def _route(self) -> None:
        """Écrit la table des touches quand ce qu'elle doit jouer a changé."""
        m = self.model
        state = (
            tuple(self.inputs.items()),
            self.line(),
            m.bank,
            tuple(m.pads.live),
            tuple(bool(s) for s in m.pads.sounds),
            tuple(m.poly(t) for t in LINES),
            self.learning,
        )
        if state == self._routed:
            return
        self._routed = state
        for name, slot in self.inputs.items():
            if slot is not None:
                self.midi.shared.KEYS[slot] = self.table(name)

    def table(self, name: str) -> np.ndarray:
        """Pour chaque canal et chaque touche d'un appareil : la rangée jouée (-1 : aucune), et ses notes."""
        out = np.full((16, 128, 1 + p.MAX_NOTES), -1, np.int16)
        if self.learning:
            return out  # les touches servent à choisir, elles ne sonnent pas
        plays = self.settings["devices"].get(name, {}).get("plays", "shown")
        for channel in range(16):
            if plays == "channels":
                what = next((t for t, c in CHANNELS.items() if c - 1 == channel), self.line())
            elif plays in ("0", str(p.T_PADS)):
                what = int(plays)
            elif channel == PAD_CHANNEL:
                what = p.T_PADS
            else:
                what = int(plays) if plays in PLAYS and plays != "shown" else self.line()
            for key in range(128):
                row, notes = self._key(what, key, exact=plays == "channels")
                if row >= 0:
                    out[channel, key, 0] = row
                    out[channel, key, 1 : 1 + len(notes)] = notes
        for (device, channel, kind, number), d in self.links.items():
            if device == name and kind == "note":
                out[channel, number] = -1
                what, k = action(d["to"]) if d["to"].startswith("do:") else ("", 0)
                if what == "pad" and (hit := self._pad(k))[0] >= 0:  # un pad associé sonne sans attendre l'écran
                    out[channel, number, 0] = hit[0]
                    out[channel, number, 1 : 1 + len(hit[1])] = hit[1]
        return out

    def _key(self, what: int, key: int, exact: bool) -> tuple[int, tuple]:
        if what == 0:
            return (DRUM_KEYS[key], (0,)) if key in DRUM_KEYS else (-1, ())
        if what == p.T_PADS:
            return self._pad(key - PAD_KEY) if 0 <= key - PAD_KEY < 16 else (-1, ())
        lo, hi = project.NOTE_RANGE[what]
        note = key - 12 if what in p.BASSES and not exact else key  # au clavier, une basse se joue une octave plus bas
        while note < lo:
            note += 12
        while note > hi:
            note -= 12
        return what, (note,)

    def _pad(self, i: int) -> tuple[int, tuple]:
        m = self.model
        if m.bank and m.pads.sounds[i] is None:
            return -1, ()
        row, notes = m.pad_target(m.bank, i)
        return row, m._voiced(row, notes)

    # --- ce qui arrive ---
    def listen(self) -> None:
        """Relit ce que les appareils ont joué : les boutons agissent, les notes s'enregistrent."""
        for t, slot, what, channel, number, value, row, notes in self.midi.events():
            name = self.name_of(slot)
            if name is None:
                continue
            kind = "cc" if what == p.HEAR_CC else "note"
            if what != p.HEAR_OFF:
                self.heard[name] = (t, self.spell(what, channel, number, value))
            control = (name, channel, kind, number)
            if self.learning:
                if what in (p.HEAR_ON, p.HEAR_CC):
                    self._learn(control, value)
                continue
            link = self.links.get(control)
            pad = link and link["to"].startswith("do:pad:")
            if what in (p.HEAR_ON, p.HEAR_OFF):
                if link and not pad:
                    self._press(control, link, what == p.HEAR_ON, value)
                elif row >= 0:
                    self._note(control, what == p.HEAR_ON, value, row, notes, t)
            elif what == p.HEAR_CC and link:
                self._press(control, link, value >= 64, value) if link["to"].startswith("do:") and not self.slides(
                    link["to"]
                ) else (self._turn(control, link["to"], link["line"], value, link["endless"]))
            elif what == p.HEAR_CC and number == MODULATION:
                line = p.TRACKS[self.line()]  # la molette mène au second son ; sans second son, elle ouvre le filtre
                self._turn(
                    control, f"{line}.{'morph' if self.line() in self.model.song.goals else 'cutoff'}", False, value
                )
            elif what == p.HEAR_CC and number in USUAL:
                self._turn(control, f"synth.{USUAL[number]}", True, value)

    @staticmethod
    def spell(what: int, channel: int, number: int, value: int) -> str:
        """Ce qu'un appareil vient de faire, en mots."""
        text = {
            p.HEAR_ON: tr("touche {note}, force {value}", note=note_name(number), value=value),
            p.HEAR_CC: tr("bouton {number}, valeur {value}", number=number, value=value),
            p.HEAR_BEND: tr("molette de hauteur"),
        }[what]
        if what == p.HEAR_CC and number == CC_PEDAL:
            text = tr("pédale")
        return tr("{text}, canal {channel}", text=text, channel=channel + 1)

    def _note(self, control: tuple, on: bool, force: int, row: int, notes: tuple, t: float) -> None:
        m = self.model
        if not on:
            self.sounding.pop(control, None)
            return m.unhear(row, notes)
        self.sounding[control] = (row, notes)
        m.hear(row, notes, 2 if force >= self.settings["accent"] else 1, max(0.0, time.perf_counter() - t))
        if m.keyboard_track == p.T_PADS and control[1] == PAD_CHANNEL and 0 <= control[3] - PAD_KEY < 16:
            m.pick_pad(control[3] - PAD_KEY)
        return None

    # --- les boutons et curseurs ---
    @staticmethod
    def slides(to: str) -> bool:
        """Cette commande se règle-t-elle sur toute une course, au lieu de se déclencher ?"""
        return to in ("do:sweep", "do:bite")

    def index_of(self, to: str, line: bool) -> int | None:
        """Le réglage visé : tel quel, ou le même sur l'instrument affiché."""
        if line:
            owner, what = p.TRACKS[self.line()], to.split(".")[1]
            for name in (what, SAME.get(what), next((a for a, b in SAME.items() if b == what), None)):
                if f"{owner}.{name}" in p.BY_KEY:
                    return p.BY_KEY[f"{owner}.{name}"].index
            return None
        return p.BY_KEY[to].index if to in p.BY_KEY else None

    def _turn(self, control: tuple, to: str, line: bool, value: int, endless: bool = False) -> None:
        """Un bouton physique tourne. Il ne prend la main qu'en passant par la position affichée : rien ne saute."""
        m = self.model
        if self.slides(to):
            pad = self.window.live.filter

            def get() -> float:
                return (pad.side + 1) / 2 if to == "do:sweep" else pad.ring

            def put(x: float) -> None:
                return pad.set(2 * x - 1, pad.ring) if to == "do:sweep" else pad.set(pad.side, x)

            show, steps, name = (
                (lambda x: f"{(2 * x - 1) * 100:+.0f} %" if to == "do:sweep" else f"{x * 100:.0f} %"),
                0,
                label(to),
            )
        else:
            index = self.index_of(to, line)
            if index is None:
                return self.say(tr("{name} n'a pas ce réglage", name=p.TRACK_LABELS[self.line()]))
            q = p.PARAMS[index]

            def get() -> float:
                return q.to_norm(m.shown(index))

            def put(x: float) -> None:
                return self._set(index, x)

            show, steps, name = (lambda x: q.text(q.from_norm(x))), q.hi - q.lo if q.curve == "int" else 0, label(q.key)
        grip, now = self.grips.setdefault(control, [None, None]), get()
        if endless:
            by = value if value < 32 else value - 128 if value > 96 else value - 64
            if not by:
                return None
            x = min(1.0, max(0.0, now + (math.copysign(1 / steps, by) if steps else by / 128)))
        else:
            x, was = value / 127, grip[0]
            grip[0] = x
            holds = grip[1] is not None and abs(now - grip[1]) < 2e-3
            if not holds and not 0 < steps <= 8:
                meets = abs(x - now) < 0.03 or (was is not None and (was - now) * (x - now) <= 0)
                if not meets:
                    spot = show(now)
                    return self.say(
                        tr("{name} est à {spot} : tourne encore vers la droite pour le reprendre", name=name, spot=spot)
                        if x < now
                        else tr(
                            "{name} est à {spot} : tourne encore vers la gauche pour le reprendre", name=name, spot=spot
                        )
                    )
        put(x)
        grip[1] = get()
        self.say(tr("{name} : {value}", name=name, value=show(grip[1])))
        return None

    def _set(self, index: int, x: float) -> None:
        m = self.model
        if index not in self.touched:
            m.touch(index)
        self.touched[index] = time.perf_counter()
        m.set_param(index, p.PARAMS[index].from_norm(x))
        self._repaint(index)

    def _repaint(self, index: int) -> None:
        if self._dials is None:
            self._dials = [w for w in self.window.findChildren(QObject) if isinstance(getattr(w, "q", None), p.Param)]
        for w in self._dials:
            if w.q.index == index and w.isVisible():
                w.update()

    def _press(self, control: tuple, link: dict, on: bool, force: int) -> None:
        """Un bouton ou une touche associés à une action, enfoncés ou relâchés."""
        if on == (control in self.pressed):
            return None
        self.pressed.add(control) if on else self.pressed.discard(control)
        w, m, to = self.window, self.model, link["to"]
        if not to.startswith("do:"):  # un choix : chaque appui passe au suivant
            index = self.index_of(to, link["line"])
            if on and index is not None:
                q = p.PARAMS[index]
                now = m.shown(index)
                self._set(index, q.to_norm(q.lo if now + 1 > q.hi else now + 1))
                self.say(tr("{name} : {value}", name=label(q.key), value=q.text(m.shown(index))))
            return None
        name, k = action(to)
        if name == "stage":
            w.live.stage.press(k, control) if on else w.live.stage.release(control)
        elif name == "key":
            if on and w.view != LIVE:
                return self.say(tr("Les seize touches ne servent qu'en vue Live"))
            w.live.sixteen.press(k, force >= self.settings["accent"], control) if on else w.live.sixteen.release(
                control
            )
        elif name == "pad":
            m.pad_down(k, 2 if force >= self.settings["accent"] else 1) if on else m.pad_up(k)
        elif on:
            {
                "play": w.toggle_play,
                "record": w.toggle_recording,
                "gestures": w.live.toggle_gestures,
                "wipe": w.live.clear_gestures,
                "click": w.toggle_click,
                "pattern": lambda: w.choose_pattern(m.group * p.N_GROUP + k),
                "group": lambda: m.show_group(k),
                "clip": lambda: w.live.clips.press(k),
                "take": lambda: w.live.takes.press(k),
                "partner": lambda: w.live.partner.press(k),
                "ground": lambda: m.ground.go(LOWEST + k, w.live.later and w.view == LIVE),
                "mute": lambda: m.cut({k: not m.will_be_cut(k)}, w.live.later and w.view == LIVE),
            }[name]()
        return None

    # --- associer ---
    def set_learning(self, on: bool) -> None:
        """Ouvre ou ferme le mode où l'on associe des boutons."""
        if on != self.learning:
            self._let_go(list(self.inputs))
            self.learning, self.armed = on, None
            self._routed = ()
            self._route()
            self.learned.emit()

    def arm(self, to: str, line: bool) -> None:
        """Cette cible attend maintenant son bouton physique."""
        self.armed = (to, line)
        self.say(tr("{name} : tourne ou appuie maintenant sur le bouton de ton contrôleur", name=label(to, line)))
        self.learned.emit()

    def _learn(self, control: tuple, value: int) -> None:
        device, channel, kind, number = control
        if kind == "cc" and (number == CC_PEDAL or number >= 120):
            return None
        what = (
            tr("La touche {note}", note=note_name(number))
            if kind == "note"
            else tr("Le bouton {number}", number=number)
        )
        if self.armed is None:
            link = self.links.get(control)
            return self.say(
                tr("{name} : {value}", name=what, value=label(link["to"], link["line"]))
                if link
                else tr("{what} n'est pas associé : clique d'abord sur un bouton de l'écran", what=what)
            )
        to, line = self.armed
        if kind == "note" and (self.slides(to) or (not to.startswith("do:") and p.BY_KEY[to].curve != "int")):
            return self.say(
                tr("{name} se tourne : associe-lui une molette ou un curseur, pas une touche", name=label(to, line))
            )
        self.settings["links"] = [
            d for d in self.settings["links"] if (d["device"], d["channel"], d["kind"], d["number"]) != control
        ]
        self.settings["links"].append(
            {
                "device": device,
                "channel": channel,
                "kind": kind,
                "number": number,
                "to": to,
                "line": line,
                "endless": False,
            }
        )
        self.armed = None
        self.grips.pop(control, None)
        if value and kind == "cc":
            self.pressed.discard(control)
        self.save()
        self.say(tr("{what} de {device} : {name}", what=what, device=device, name=label(to, line)))
        self.learned.emit()
        return None

    def forget(self, link: dict) -> None:
        """Efface une association."""
        self.settings["links"] = [d for d in self.settings["links"] if d is not link]
        self.save()
        self.learned.emit()

    def bound(self, to: str, line: bool) -> str:
        """Les boutons physiques associés à une cible, en court."""
        return " ".join(
            note_name(d["number"]) if d["kind"] == "note" else f"n° {d['number']}"
            for d in self.settings["links"]
            if d["to"] == to and d["line"] == line
        )

    # --- les cibles à l'écran ---
    def spots(self) -> list[tuple]:
        """Tout ce qu'on peut associer et qui est visible : (cible, suit l'instrument affiché, élément, sa zone dedans)."""
        w, out = self.window, []
        follow = {k for page in w.live.sculptor.pages.values() for k in page.controls} | {
            k for k, _ in w.live.line_strip
        }
        if self._dials is None:
            self._repaint(-1)
        for k in self._dials or ():
            if k.isVisible():
                key = k.q.key
                out.append(
                    (f"synth.{key.split('.')[1]}" if k in follow and self._twin(key) else key, k in follow, k, k.rect())
                )
        for widget, name in (
            (w.play_button, "play"),
            (w.rec_button, "record"),
            (w.click_button, "click"),
            (w.live.loop_tag, "gestures"),
            (w.live.wipe_tag, "wipe"),
        ):
            if widget.isVisible():
                out.append((f"do:{name}", False, widget, widget.rect()))
        for widget, name, which in (
            (w.live.tiles, "pattern", range(8)),
            (w.live.stage, "stage", range(8)),
            (w.live.keys16, "key", range(16)),
            (w.live.clips, "clip", range(CELLS)),
            (w.pads_panel.board, "pad", range(16)),
            (w.live.takes, "take", range(RECORD + 1)),
            (w.live.partner, "partner", range(KEYS)),
            (w.groups, "group", w.groups.shown()),
            (w.live.groups, "group", w.live.groups.shown()),
        ):
            if widget.isVisible():
                out += [(f"do:{name}:{k}", False, widget, widget.rect_of(k).toRect()) for k in which]
        if w.patterns.isVisible():
            out += [(f"do:pattern:{k}", False, w.patterns, w.patterns.rect_of(k).toRect()) for k in range(8)]
        if w.live.mutes.isVisible():
            out += [
                (f"do:mute:{t}", False, w.live.mutes, w.live.mutes.rect_of(k).toRect()) for k, t in enumerate(MUTES)
            ]
        for tag in w.mute_buttons:
            if tag.isVisible():
                out.append((f"do:mute:{tag.index - p.MUTE0}", False, tag, tag.rect()))
        if w.live.filter.isVisible():
            r = w.live.filter.rect()
            half = r.height() // 2
            out += [
                ("do:bite", False, w.live.filter, r.adjusted(0, 0, 0, half - r.height() - 1)),
                ("do:sweep", False, w.live.filter, r.adjusted(0, half + 1, 0, 0)),
            ]
        return out + self._floor()

    def _floor(self) -> list[tuple]:
        """Les huit sols, et les lignes qui les suivent."""
        board = self.window.live.floor
        if not board.isVisible():
            return []
        names = [*(f"do:ground:{k}" for k in range(COUNT)), *(p.PARAMS[follow_of(t)].key for t in LINES)]
        return [(name, False, board, board.rect_of(k).toRect()) for k, name in enumerate(names)]

    @staticmethod
    def _twin(key: str) -> bool:
        """Les basses et les synthés ont-ils tous ce réglage ? Alors une seule association sert aux quatre."""
        what = key.split(".")[1]
        return f"bass.{what}" in p.BY_KEY and f"synth.{what}" in p.BY_KEY


__all__ = ["OUTS", "OUT_NAMES", "PLAYS", "Desk", "label", "note_name"]
