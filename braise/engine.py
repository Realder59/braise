"""Le processus audio et sa mémoire partagée avec l'interface.

L'interface et le son vivent dans deux processus (le MIDI dans un troisième, voir `midi.py`). Ils partagent un bloc de
mémoire (réglages, motifs, commandes, état) que chacun lit et écrit directement : aucun message à attendre, et un
ralentissement de l'interface ne peut pas interrompre le son.
"""

from __future__ import annotations

import contextlib
import gc
import multiprocessing as mp
import os
import time
import wave
from collections.abc import Callable, Iterable
from multiprocessing import shared_memory
from multiprocessing.connection import Connection
from multiprocessing.process import BaseProcess
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np

from . import compiled

# isort: off
# fmt: off
from .params import (
    C_ALONE, C_BANK, C_BAR, C_CLICK, C_EVENTS, C_GROUND, C_GROUNDS, C_HOLD, C_LAUNCH, C_LOOP, C_LOOPA, C_LOOPB, C_MIDI,
    C_MUTES, C_PATTERN, C_PLAY, C_REPEAT, C_RES, C_QUICK, C_RAW, C_RESET, C_SEEK, C_SHIFT, C_SHIFTS, C_SONG,
    C_STEPROWS, C_STEPS, C_SWEEP, FREED, G_TEMPO, HEAR_FIELDS, K_FOLLOW, K_SAID, LOG_FIELDS, MAX_BARS, MAX_NOTES,
    MAX_POINTS, MAX_STEPS, MOVE_CELLS, N_CELLS, N_CTL, N_LOG, N_MACROS, N_DEVICES, N_EVENTS, N_FIELDS, N_HEAR,
    N_MOVES, N_PADS, N_PARAMS, N_PATTERNS, N_ROWS, N_SAY, N_STATUS, N_STEMS, N_TRACKS, SAY_CLOCK, SAY_FIELDS,
    SAY_HUSH, SOON, X_AT, X_BANK, X_BEAT, X_CLOCK, X_FAULTS, X_LEVEL0, X_LOAD, X_LOGGED, X_PEAKL, X_PEAKR, X_POS,
    X_ALONE, X_FROM, X_ORIGIN, X_PATTERN, X_RATE, X_READY, X_STEP, X_TURN, X_XRUNS, Y_AT, Y_OPEN, Y_RUN, Y_SHUT, Y_STARTS, Y_STEP, Y_WHEN,
)
# fmt: on
# isort: on
from .ear import Ear, inputs
from .files import replacing
from .pads import MAX_FRAMES, Pads
from .places import journal, log
from .song import Song
from .tape import E_OPEN, N_MARKS, N_TAPES, R_MARKS, Reel
from .tape import SIZE as TAPE
from .words import tr

BLOCK = 256
_LAYOUT = (
    ("P", (N_PARAMS,), np.float64),
    ("PAT", (N_PATTERNS, N_ROWS, MAX_STEPS, N_FIELDS), np.int16),
    ("CTL", (N_CTL,), np.int64),
    ("EV", (2 * N_EVENTS, 3), np.int64),  # les notes de la main, puis celles des claviers MIDI
    ("X", (N_STATUS,), np.float64),
    # le morceau, en deux exemplaires : le son lit l'un pendant que l'interface réécrit l'autre
    ("BARS", (2, MAX_BARS, 1 + N_TRACKS), np.int64),
    ("SIZE", (2,), np.int64),
    ("COUNT", (2, N_PARAMS), np.int64),
    ("POINTS", (2, N_PARAMS, MAX_POINTS, 2), np.float64),
    # les gestes bouclés de chaque motif, publiés avec le morceau
    ("MOVERS", (2, N_PATTERNS, N_MOVES), np.int64),
    ("LAPS", (2, N_PATTERNS, N_MOVES), np.int64),
    ("MOVES", (2, N_PATTERNS, N_MOVES, MOVE_CELLS), np.float64),
    # le second son des lignes mélodiques : la position de chaque bouton, ou -1
    ("GOAL", (N_PARAMS,), np.float64),
    # ce que chaque macro pousse, en part de la course de chaque bouton
    ("LINK", (N_MACROS, N_PARAMS), np.float64),
    ("HOLD", (N_PARAMS,), np.int64),
    ("NOW", (N_PARAMS,), np.float64),
    # le MIDI (voir params.py) : ce que le moteur dit, ce que les claviers font, ce que joue chaque touche
    ("SAY", (N_SAY, SAY_FIELDS), np.float64),
    ("HEAR", (N_HEAR, HEAR_FIELDS), np.float64),
    ("KEYS", (N_DEVICES, 16, 128, 1 + MAX_NOTES), np.int16),
    ("BEAT", (Y_SHUT + 1,), np.float64),
    ("MARK", (K_FOLLOW + 1,), np.int64),
    # les plus hautes crêtes depuis que l'écran les a prises (les pistes, puis la sortie) : le son écrit d'un côté,
    # l'écran lit l'autre
    ("TOPS", (2, N_TRACKS + 2), np.float64),
    ("SIDE", (1,), np.int64),
    # le journal du moteur, pour la mémoire du jeu (voir params.py et impro.py)
    ("LOG", (N_LOG, LOG_FIELDS), np.float64),
    ("CELLS", (N_CELLS, N_ROWS, N_FIELDS), np.int16),
    # les sons des pads
    ("LENGTH", (N_PADS,), np.int64),
    # la bande (voir tape.py) : où elle en est, le début des mesures, et où en est l'entrée
    ("REEL", (R_MARKS + 1,), np.float64),
    ("MARKS", (N_MARKS, 2), np.float64),
    ("LINE_IN", (E_OPEN + 1,), np.float64),
    # les plus gros, en dernier : le système n'en réserve que les pages vraiment écrites
    ("SOUND", (N_PADS, MAX_FRAMES, 2), np.float32),
    ("TAPE", (N_TAPES, TAPE, 2), np.float32),
    ("LINE", (TAPE, 2), np.float32),
)
_BIG = ("SOUND", "TAPE", "LINE")
_SIZE = sum(int(np.prod(shape)) * np.dtype(kind).itemsize for _, shape, kind in _LAYOUT)


RATE = 48000.0  # celle des exports, et la plus haute à laquelle le moteur joue


def use_cache() -> None:
    """À appeler avant d'importer numba : le code compilé est gardé d'un lancement à l'autre."""
    compiled.use()


class Shared:
    """Les tableaux partagés. Le processus de l'interface les crée, celui du son s'y attache."""

    # ceux de _LAYOUT, dans le même ordre
    P: np.ndarray
    PAT: np.ndarray
    CTL: np.ndarray
    EV: np.ndarray
    X: np.ndarray
    BARS: np.ndarray
    SIZE: np.ndarray
    COUNT: np.ndarray
    POINTS: np.ndarray
    MOVERS: np.ndarray
    LAPS: np.ndarray
    MOVES: np.ndarray
    GOAL: np.ndarray
    LINK: np.ndarray
    HOLD: np.ndarray
    NOW: np.ndarray
    SAY: np.ndarray
    HEAR: np.ndarray
    KEYS: np.ndarray
    BEAT: np.ndarray
    MARK: np.ndarray
    TOPS: np.ndarray
    SIDE: np.ndarray
    LOG: np.ndarray
    CELLS: np.ndarray
    LENGTH: np.ndarray
    REEL: np.ndarray
    MARKS: np.ndarray
    LINE_IN: np.ndarray
    SOUND: np.ndarray
    TAPE: np.ndarray
    LINE: np.ndarray

    def __init__(self, name: str | None = None) -> None:
        self.owner = name is None
        self.shm = (
            shared_memory.SharedMemory(create=True, size=_SIZE)
            if self.owner
            else shared_memory.SharedMemory(name=name, track=False)
        )
        at = 0
        for key, shape, kind in _LAYOUT:
            view = np.ndarray(shape, kind, self.shm.buf, at)
            setattr(self, key, view)
            at += view.nbytes
        if self.owner:
            for key, _, _ in _LAYOUT:
                if key not in _BIG:
                    getattr(self, key)[...] = 0
            self.X[X_STEP] = self.X[X_AT] = self.X[X_TURN] = -1
            self.GOAL[:] = -1.0
            self.KEYS[:] = -1

    def score(self, dsp: ModuleType) -> tuple:
        """Le morceau, sous la forme que lit le moteur."""
        return dsp.Score(
            self.BARS,
            self.SIZE,
            self.COUNT,
            self.POINTS,
            self.HOLD,
            self.NOW,
            self.MOVERS,
            self.LAPS,
            self.MOVES,
            self.GOAL,
            self.LINK,
        )

    def kit(self, dsp: ModuleType) -> tuple:
        """Les sons importés, sous la forme que lit le moteur."""
        return dsp.Kit(self.SOUND, self.LENGTH)

    def note_peaks(self) -> None:
        """Après chaque bloc : l'écran passe trop rarement pour voir lui-même toutes les crêtes."""
        top = self.TOPS[self.SIDE[0]]
        np.maximum(top[:N_TRACKS], self.X[X_LEVEL0 : X_LEVEL0 + N_TRACKS], out=top[:N_TRACKS])
        np.maximum(top[N_TRACKS:], self.X[X_PEAKL : X_PEAKR + 1], out=top[N_TRACKS:])

    def take_peaks(self) -> np.ndarray:
        """Les crêtes du tour précédent. Le son ne touche plus à ce côté-là depuis un tour d'écran : rien ne se perd."""
        side = 1 - int(self.SIDE[0])
        out = self.TOPS[side].copy()
        self.TOPS[side] = 0.0
        self.SIDE[0] = side
        return out

    def put_sound(self, pad: int, data: np.ndarray | None) -> None:
        """Pose un son sur un pad que le moteur ne lit plus."""
        n = 0
        if data is not None:
            n = min(len(data), MAX_FRAMES)
            self.SOUND[pad, :n] = data[:n]
        self.LENGTH[pad] = n

    def close(self) -> None:
        """Rend la mémoire partagée ; celui qui l'a créée la supprime."""
        for key, _, _ in _LAYOUT:
            setattr(self, key, None)
        with contextlib.suppress(BufferError):  # une vue survit encore : le système libère le bloc à la fin
            self.shm.close()
        if self.owner:
            self.shm.unlink()


def _warm_up(dsp: ModuleType, rate: float) -> None:
    """Fait compiler (ou relire du cache) le moteur avant d'ouvrir la sortie audio."""
    a = Shared()
    try:
        from .project import default_params

        a.P[:] = default_params()
        dsp.render(
            dsp.make_mem(rate),
            a.P,
            a.PAT,
            a.CTL,
            a.EV,
            a.X,
            a.score(dsp),
            a.kit(dsp),
            np.zeros((BLOCK, 2), np.float32),
            rate,
        )
    finally:
        a.close()


class Watch:
    """Fait le lien entre les échantillons et l'heure : ce que le moteur dit partira quand on l'entendra."""

    def __init__(
        self, shared: Shared, mem: Any, dsp: ModuleType, rate: float, clock: Callable[[], float] = time.perf_counter
    ) -> None:
        self.shared, self.mem, self.dsp, self.rate, self.clock = shared, mem, dsp, rate, clock
        self.said = 0
        self.when = 0.0  # l'heure à laquelle sortira le premier échantillon du prochain bloc
        self.first = 0.0  # son numéro
        self._write((clock(), SAY_HUSH, -1, 0, 0, 0))  # ce que tenait la sortie d'avant s'arrête

    def before(self, when: float) -> None:
        """`when` : l'heure annoncée de sortie de ce bloc. Elle tremble un peu ; on la lisse."""
        guess = self.when
        self.when = when if abs(when - guess) > 0.02 else guess + 0.05 * (when - guess)
        self.first = float(self.mem.seq[self.dsp.Q_FRAME])
        self._listen()

    def _listen(self) -> None:
        """Dit au moteur où en est la machine que l'on suit."""
        d, y, sync = self.dsp, self.shared.BEAT, self.mem.sync
        if not self.shared.MARK[K_FOLLOW]:
            sync[d.SY_ON] = 0.0
            sync[d.SY_SEEN] = sync[d.SY_STARTS]
            return
        shut = float(y[Y_SHUT])
        at, when, step, runs, starts = (
            float(y[Y_AT]),
            float(y[Y_WHEN]),
            float(y[Y_STEP]),
            float(y[Y_RUN]),
            float(y[Y_STARTS]),
        )
        if float(y[Y_OPEN]) != shut:
            return  # la ligne est en train d'être réécrite : celle d'avant vaut encore
        sync[d.SY_STARTS] = starts
        if step <= 0.0 or self.clock() - when > 0.6:  # elle se tait : on garde le dernier tempo
            sync[d.SY_ON] = 0.0
            return
        sync[d.SY_ON], sync[d.SY_RUN], sync[d.SY_RATE] = 1.0, runs, 1.0 / (step * self.rate)
        sync[d.SY_AT], sync[d.SY_FRAME] = at + (self.when - when) / step, self.first

    def after(self, frames: int) -> None:
        """Le bloc est calculé : note à quelle heure s'entendra chaque chose que le moteur vient d'annoncer."""
        said = int(self.mem.iseq[self.dsp.I_SAID])
        self.said = max(self.said, said - N_SAY)
        while self.said < said:
            e = self.mem.say[self.said % N_SAY]
            when, long = self.when + (e[0] - self.first) / self.rate, e[3] / self.rate if e[1] == SAY_CLOCK else e[3]
            self._write((when, e[1], e[2], long, e[4], e[5]))
            self.said += 1
        self.when += frames / self.rate

    def _write(self, line: tuple) -> None:
        n = int(self.shared.MARK[K_SAID])
        self.shared.SAY[n % N_SAY] = line
        self.shared.MARK[K_SAID] = n + 1


def _outputs(sd: ModuleType) -> tuple[list[tuple[int, str]], int | None, bool]:
    """Les sorties stéréo, celle par défaut, et si ce sont celles de WASAPI.

    Windows montre chaque carte son une fois par pilote : WASAPI est le seul à la fois rapide et partagé.
    """
    api = next((i for i, a in enumerate(sd.query_hostapis()) if "WASAPI" in a["name"]), None)
    found = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_output_channels"] >= 2 and (api is None or d["hostapi"] == api)
    ]
    if api is None or not found:
        return found, None, False
    first = sd.query_hostapis(api)["default_output_device"]
    return found, first if first in [i for i, _ in found] else found[0][0], True


def _choose_output(sd: ModuleType, wanted: str | None) -> tuple[int | None, bool, str, float]:
    """La sortie qui porte ce nom, sinon celle par défaut : son numéro, si elle passe par WASAPI, son nom, sa fréquence."""
    found, device, wasapi = _outputs(sd)
    for i, label in found:
        if label == wanted:
            device = i
    info = sd.query_devices(device, "output")
    rate = float(info["default_samplerate"])
    if not 32000 <= rate <= 192000:
        rate = 44100.0  # un casque Bluetooth en mode appel annonce 16 ou 24 kHz
    return device, wasapi, info["name"], rate


def _open_output(sd: ModuleType, device: int | None, wasapi: bool, rate: float, callback: Callable) -> Any:
    def opened(**more: Any) -> Any:
        return sd.OutputStream(
            samplerate=rate,
            blocksize=BLOCK,
            device=device,
            channels=2,
            dtype="float32",
            latency="low",
            callback=callback,
            **more,
        )

    if not wasapi:
        return opened()
    try:
        return opened()
    except sd.PortAudioError:  # une autre fréquence, ou plus de deux voies : Windows convertit
        return opened(extra_settings=sd.WasapiSettings(auto_convert=True))


class Speaker:
    """La sortie audio, de son ouverture à sa fermeture.

    `X_READY` dit à l'interface si un moteur lit le morceau en ce moment : il l'est un instant avant le premier bloc, et
    ne l'est plus dès que la sortie se ferme ou refuse de s'ouvrir.
    """

    def __init__(self, sd: ModuleType, dsp: ModuleType, shared: Shared, tell: Callable[[str, object], None]) -> None:
        self.sd, self.dsp, self.sh, self.tell = sd, dsp, shared, tell
        self.stream: Any = None  # la sortie ouverte
        self.ear = Ear(sd, shared, tell)
        self.used = False

    def play_on(self, wanted: str | None) -> None:
        """Joue sur cette sortie, ou sur celle par défaut. Dit « ok », ou « error » : l'interface reste utilisable."""
        try:
            self.close()
            self.ear.close()
            if self.used:  # PortAudio ne voit les appareils branchés depuis son départ qu'après une relance
                self.sd._terminate()
                self.sd._initialize()
            self.used = True
            # la mémoire du moteur d'avant se rend ici, dans le silence : pendant qu'il joue, rien ne doit l'interrompre
            gc.unfreeze()
            gc.collect()
            gc.freeze()
            said = self._open(wanted)
        except Exception as e:  # noqa: BLE001 (une carte son a mille façons de refuser)
            log.exception("ouverture de la sortie audio « %s »", wanted or "par défaut")
            self.close()
            self.tell("error", str(e))
        else:
            self.tell("ok", said)
        self.ear.resume()

    def close(self) -> None:
        """Ferme la sortie, même si elle a disparu."""
        stream, self.stream = self.stream, None
        try:
            if stream is not None:
                stream.close()
        finally:
            self.sh.X[X_READY] = 0

    def names(self) -> list[str]:
        """Les sorties qu'on peut choisir."""
        return [label for _, label in _outputs(self.sd)[0]]

    def _open(self, wanted: str | None) -> dict:
        device, wasapi, label, rate = _choose_output(self.sd, wanted)
        # au-delà de 48 kHz, le moteur travaillerait le double pour un son que l'export n'aurait pas
        for r in (RATE, rate) if rate > RATE else (rate,):
            try:
                self._start(device, wasapi, r)
                break
            except self.sd.PortAudioError:
                self.close()
                if r == rate:
                    raise
        return {"device": label, "rate": r, "latency": float(self.stream.latency)}

    def _start(self, device: int | None, wasapi: bool, rate: float) -> None:
        dsp, sh = self.dsp, self.sh
        _warm_up(dsp, rate)
        mem = dsp.make_mem(rate)._replace(log=sh.LOG, cells=sh.CELLS, **Reel.taps(BLOCK))
        reel = Reel(sh, dsp, rate)
        mem.iseq[dsp.I_LOGGED] = sh.X[X_LOGGED]  # le journal continue là où l'autre moteur l'a laissé
        P, PAT, CTL, EV, X, score, kit = sh.P, sh.PAT, sh.CTL, sh.EV, sh.X, sh.score(dsp), sh.kit(dsp)
        mem.sm[:] = P
        mem.iseq[dsp.I_EV] = CTL[C_EVENTS]  # les notes jouées avant l'ouverture ne partent pas en rafale
        mem.iseq[dsp.I_MIDI] = CTL[C_MIDI]
        mem.sync[dsp.SY_STARTS] = mem.sync[dsp.SY_SEEN] = sh.BEAT[Y_STARTS]
        mem.iseq[dsp.I_RESET] = CTL[C_RESET]
        render = dsp.render
        clock = time.perf_counter
        watch, late = Watch(sh, mem, dsp, rate), [0.0]

        def callback(out: np.ndarray, frames: int, at: Any, status: Any) -> None:
            t0 = clock()
            lead = at.outputBufferDacTime - at.currentTime
            watch.before(t0 + (lead if 0.0 < lead < 1.0 else late[0]))  # certains pilotes ne disent rien
            render(mem, P, PAT, CTL, EV, X, score, kit, out, rate)
            load = (clock() - t0) * rate / frames
            watch.after(frames)
            reel.write(mem, frames, watch.when)
            sh.note_peaks()
            X[X_LOAD] += 0.05 * (load - X[X_LOAD])
            X[X_BEAT] += 1
            if status.output_underflow:
                X[X_XRUNS] += 1

        self.stream = _open_output(self.sd, device, wasapi, rate, callback)
        late[0] = float(self.stream.latency)
        X[X_RATE] = rate
        X[X_READY] = 1
        self.stream.start()


def audio_process(name: str, pipe: Connection, wanted: str | None = None) -> None:
    """Le processus du son : une sortie audio, et des ordres rares (changer de sortie, finir)."""
    journal("son")
    use_cache()
    import sounddevice as sd

    from . import dsp

    speaker = Speaker(sd, dsp, Shared(name), lambda *said: pipe.send(said))
    gc.disable()
    speaker.play_on(wanted)
    while True:
        try:
            order, arg = pipe.recv()
        except (EOFError, OSError, KeyboardInterrupt):
            break  # l'interface a disparu
        if order == "quit":
            break
        if order == "device":
            speaker.play_on(arg)
        elif order == "listen":
            speaker.ear.listen(arg)
        elif order == "devices":
            pipe.send(("devices", speaker.names()))
            pipe.send(("inputs", [name for _, name in inputs(sd)]))
    speaker.ear.close()
    speaker.close()
    os._exit(0)


class Engine:
    """Ce que l'interface voit du moteur."""

    def __init__(self) -> None:
        self.shared = Shared()
        self.P, self.PAT = self.shared.P, self.shared.PAT
        self.CTL, self.EV, self.X = self.shared.CTL, self.shared.EV, self.shared.X
        self.HOLD, self.NOW, self.GOAL, self.LINK = (
            self.shared.HOLD,
            self.shared.NOW,
            self.shared.GOAL,
            self.shared.LINK,
        )
        self._sounds: dict[int, tuple[float, np.ndarray | None]] = {}
        self.process: BaseProcess | None = None
        self.pipe: Connection | None = None

    def start(self, wanted: str | None = None) -> None:
        """Lance le processus du son. `wanted` : la sortie voulue, si ce n'est pas celle par défaut."""
        ctx = mp.get_context("spawn")
        self.pipe, child = ctx.Pipe()
        process = self.process = ctx.Process(
            target=audio_process, args=(self.shared.shm.name, child, wanted), daemon=True, name="Braise audio"
        )
        process.start()
        child.close()

    def poll(self) -> tuple[str, Any] | None:
        """Le prochain message du processus audio, ou None."""
        try:
            if self.pipe is not None and self.pipe.poll():
                return self.pipe.recv()
        except (EOFError, OSError):
            self._fell()
            return ("error", tr("le processus audio s'est arrêté"))
        return None

    def order(self, what: str, arg: Any = None) -> None:
        """Envoie un ordre au processus du son. S'il est tombé, choisir une sortie le relance."""
        if self.pipe is not None:
            try:
                self.pipe.send((what, arg))
            except OSError:
                self._fell()
        if self.pipe is None and self.process is not None and what == "device":
            self.start(arg)  # choisir une sortie relance un processus tombé

    def _fell(self) -> None:
        """Le processus du son n'est plus là : plus personne ne lit le morceau, qui peut changer sans attendre."""
        self.pipe = None
        self.X[X_READY] = 0
        self.shared.LINE_IN[E_OPEN] = 0.0
        if self.process is not None and self.process.is_alive():
            self.process.terminate()

    def peaks(self) -> np.ndarray:
        """La crête de chaque piste, puis de la sortie à gauche et à droite, depuis la dernière fois."""
        return self.shared.take_peaks()

    def play(self, on: bool) -> None:
        """Lance ou arrête la lecture."""
        self.CTL[C_PLAY] = 1 if on else 0

    @property
    def playing(self) -> bool:
        """La lecture tourne-t-elle ?"""
        return bool(self.CTL[C_PLAY])

    def select(self, pattern: int) -> None:
        """Choisit le motif à jouer. En lecture, il attend la barre, ou la fin du tour de l'autre (`patient`)."""
        self.CTL[C_PATTERN] = pattern

    # --- morceau ---
    @property
    def song_mode(self) -> bool:
        """Joue-t-on le morceau, plutôt qu'un seul motif ?"""
        return bool(self.CTL[C_SONG])

    @song_mode.setter
    def song_mode(self, on: bool) -> None:
        """En lecture, le passage se fait sur la barre suivante."""
        self.CTL[C_SONG] = 1 if on else 0

    @property
    def position(self) -> float:
        """Où en est le morceau, en mesures."""
        return float(self.X[X_POS])

    @property
    def cue(self) -> int:
        """La mesure d'où part la lecture."""
        return int(self.CTL[C_BAR])

    def seek(self, bar: int) -> None:
        """Choisit la mesure de départ ; en lecture, le morceau y saute à la barre suivante."""
        self.CTL[C_BAR], self.CTL[C_QUICK] = bar, 0
        self.CTL[C_SEEK] += 1

    def skip(self, bar: int) -> None:
        """Avance ou retour rapide : y saute dès le pas suivant, au même endroit de la mesure, sans casser le rythme."""
        self.CTL[C_BAR], self.CTL[C_QUICK] = bar, 1
        self.CTL[C_SEEK] += 1

    def loop(self, on: bool, a: int = 0, b: int = MAX_BARS) -> None:
        """Fait tourner en boucle les mesures de `a` à `b`, ou cesse de le faire."""
        self.CTL[C_LOOPA], self.CTL[C_LOOPB] = a, b
        self.CTL[C_LOOP] = 1 if on else 0

    @property
    def up_to_date(self) -> bool:
        """Vrai quand le son lit bien le dernier morceau publié (ou qu'aucun son ne tourne)."""
        return not self.X[X_READY] or int(self.X[X_BANK]) == int(self.CTL[C_BANK])

    def publish(self, song: Song) -> bool:
        """Donne le morceau au moteur. False si le son lit encore l'autre banque : réessayer plus tard."""
        if not self.up_to_date:
            return False
        bank = 1 - int(self.CTL[C_BANK])
        song.write(self.shared, bank)
        self.CTL[C_BANK] = bank
        return True

    def note(self, track: int, note: int, vel: int) -> None:
        """Joue une note de la main ; `vel` à 0 la relâche."""
        n = int(self.CTL[C_EVENTS])
        self.EV[n % N_EVENTS] = (track, note, vel)
        self.CTL[C_EVENTS] = n + 1

    # --- pads ---
    @property
    def clock(self) -> float:
        """Les pas joués depuis le départ, fraction comprise ; négatif à l'arrêt."""
        return float(self.X[X_CLOCK])

    @property
    def repeat(self) -> int:
        """Un pad tenu rejoue tous les tant de pas ; 0 : jamais."""
        return int(self.CTL[C_REPEAT])

    @repeat.setter
    def repeat(self, steps: int) -> None:
        self.CTL[C_REPEAT] = steps

    @property
    def click(self) -> bool:
        """Le métronome est-il en marche ?"""
        return bool(self.CTL[C_CLICK])

    @click.setter
    def click(self, on: bool) -> None:
        """Le métronome est-il en marche ?"""
        self.CTL[C_CLICK] = 1 if on else 0

    # --- scène ---
    @property
    def stage(self) -> int:
        """Les effets tenus en ce moment, un bit chacun, dans l'ordre de `STAGE`."""
        return int(self.CTL[C_HOLD])

    @stage.setter
    def stage(self, held: int) -> None:
        self.CTL[C_HOLD] = held

    @property
    def sweep(self) -> tuple[float, float]:
        """Le filtre général : de -1 (plus d'aigus) à 1 (plus de graves), et sa résonance de 0 à 1."""
        return int(self.CTL[C_SWEEP]) / 1000, int(self.CTL[C_RES]) / 1000

    @sweep.setter
    def sweep(self, xy: tuple[float, float]) -> None:
        self.CTL[C_SWEEP], self.CTL[C_RES] = round(1000 * xy[0]), round(1000 * xy[1])

    @property
    def patient(self) -> bool:
        """Un motif choisi attend-il que l'autre ait fini son tour ?"""
        return bool(self.CTL[C_LAUNCH])

    @patient.setter
    def patient(self, on: bool) -> None:
        self.CTL[C_LAUNCH] = 1 if on else 0

    def launch(self, track: int, pattern: int | None) -> None:
        """Lance un motif sur cette seule piste, à la barre comme les autres. None : elle suit de nouveau les autres."""
        self.CTL[C_ALONE + track] = 0 if pattern is None else pattern + 1

    def alone(self, track: int) -> int | None:
        """Le motif lancé sur cette seule piste, même s'il attend encore la barre ; None si elle suit les autres."""
        return int(self.CTL[C_ALONE + track]) - 1 if self.CTL[C_ALONE + track] else None

    @property
    def apart(self) -> dict[int, int]:
        """Les pistes qui ne suivent pas les autres, et le motif lancé sur chacune."""
        own = self.CTL[C_ALONE : C_ALONE + N_TRACKS]
        return {int(t): int(own[t]) - 1 for t in own.nonzero()[0]}

    def plays(self, track: int) -> tuple[int, int]:
        """Le motif qu'on entend sur cette piste, et à quel pas depuis le départ elle l'a commencé."""
        own = int(self.X[X_ALONE + track])
        return (own - 1, int(self.X[X_FROM + track])) if own else (int(self.X[X_PATTERN]), int(self.X[X_ORIGIN]))

    def at_in(self, track: int) -> int:
        """Le pas où en est cette piste, compté depuis le début du motif qu'elle joue ; -1 à l'arrêt."""
        at = int(self.X[X_AT])
        return at + int(self.X[X_ORIGIN]) - self.plays(track)[1] if at >= 0 else -1

    def hold_steps(self, steps: Iterable[int], rows: Iterable[int]) -> None:
        """Ne joue plus que ces pas (0 à 63), en boucle, sur ces rangées. Aucun pas : tout redevient normal."""
        mask = sum(1 << s for s in set(steps))
        self.CTL[C_STEPROWS] = sum(1 << r for r in set(rows))
        self.CTL[C_STEPS], self.CTL[C_STEPS + 1] = mask & 0xFFFFFFFF, mask >> 32

    @property
    def turn(self) -> int:
        """Le pas que joue la boucle de pas, ou -1."""
        return int(self.X[X_TURN])

    def turns(self, row: int) -> bool:
        """Cette rangée fait-elle partie de la boucle de pas en cours ?"""
        return bool(int(self.CTL[C_STEPROWS]) >> row & 1)

    def transpose(self, line: int, semitones: int, later: bool = False) -> None:
        """Décale une ligne mélodique (0 à 3), au prochain pas ou à la prochaine mesure."""
        self.CTL[C_SHIFTS + line] = SOON + semitones if later else 0
        if not later:
            self.CTL[C_SHIFT + line] = semitones

    def transposed(self, line: int) -> tuple[int, int | None]:
        """La transposition d'une ligne, et celle qui attend la barre."""
        soon = int(self.CTL[C_SHIFTS + line])
        return int(self.CTL[C_SHIFT + line]), soon - SOON if soon else None

    def hold_ground(self, degrees: int | None, later: bool = False) -> None:
        """Tient un sol, au prochain pas ou à la prochaine mesure. None : le rend à sa boucle, ou au morceau."""
        want = 0 if degrees is None else SOON + degrees
        self.CTL[C_GROUNDS] = (want or FREED) if later else 0
        if not later:
            self.CTL[C_GROUND] = want

    @property
    def ground(self) -> int | None:
        """Le sol que tient la main, même s'il attend encore la barre."""
        kept = int(self.CTL[C_GROUNDS]) or int(self.CTL[C_GROUND])
        return None if kept in (0, FREED) else kept - SOON

    @property
    def ground_waits(self) -> bool:
        """Attend-il la barre ?"""
        return bool(self.CTL[C_GROUNDS])

    @property
    def waiting(self) -> bool:
        """Une coupure, une transposition ou un sol attend-il la prochaine mesure ?"""
        due = self.CTL[C_MUTES : C_MUTES + N_TRACKS].any() or self.CTL[C_SHIFTS : C_SHIFTS + 4].any()
        return bool(due) or self.ground_waits

    def set_sound(self, pad: int, data: np.ndarray | None) -> None:
        """Change le son d'un pad. Le moteur finit d'abord d'éteindre l'ancien : voir `send_sounds`."""
        self.shared.LENGTH[pad] = 0
        self._sounds[pad] = (float(self.X[X_BEAT]), data)

    def send_sounds(self) -> None:
        """À appeler souvent : pose les sons en attente dès que le moteur ne lit plus les anciens."""
        for pad, (beat, data) in list(self._sounds.items()):
            if not self.X[X_READY] or self.X[X_BEAT] >= beat + 4:
                self.shared.put_sound(pad, data)
                del self._sounds[pad]

    def panic(self) -> None:
        """Fait taire tout de suite tout ce qui sonne."""
        self.CTL[C_RESET] += 1

    def stop(self) -> None:
        """Arrête le processus du son, de force s'il ne répond pas."""
        self.order("quit")
        if self.process is not None:
            self.process.join(1.5)
            if self.process.is_alive():
                self.process.terminate()
        self.shared.close()


# --- Rendu hors temps réel ----------------------------------------------------------------------


def length_of(params: np.ndarray, bars: int, tail: float, rate: float = 48000.0) -> int:
    """La longueur d'un rendu, en échantillons."""
    return round(240.0 / params[G_TEMPO] * rate * bars) + int(tail * rate)


def render_offline(
    params: np.ndarray,
    patterns: np.ndarray,
    song: Song | list[int],
    pads: Pads | None = None,
    rate: float = 48000.0,
    tail: float = 2.5,
    listen: Callable | None = None,
    whole: bool = False,
) -> np.ndarray:
    """Joue un morceau (ou une simple suite de motifs) et le rend, avec `tail` secondes de résonance.

    `listen` reçoit au fur et à mesure chaque piste à part (piste, échantillon, canal), le mélange, et les notes jouées.
    `whole` : le moteur affiné laisse alors passer les crêtes entières, pour une finition qui les retiendra mieux que
    lui.
    """
    use_cache()
    from . import dsp

    if not isinstance(song, Song):
        song = Song(song)
    a = Shared()
    try:
        a.P[:], a.PAT[...] = params, patterns
        song.write(a, 0)
        a.CTL[C_SONG] = a.CTL[C_PLAY] = 1
        a.CTL[C_RAW] = int(whole)
        mem = dsp.make_mem(rate)
        if listen:
            mem = mem._replace(tap=np.zeros((N_STEMS, BLOCK, 2)))
        mem.sm[:] = a.P
        score, kit = a.score(dsp), a.kit(dsp)
        for i, sound in enumerate(pads.sounds if pads else ()):
            if sound is not None:
                a.put_sound(i, sound.data)
        out = np.zeros((length_of(params, song.size, tail, rate), 2), np.float32)
        told = 0
        for at in range(0, len(out), BLOCK):  # le moteur s'arrête de lui-même à la fin du morceau
            part = out[at : at + BLOCK]
            dsp.render(mem, a.P, a.PAT, a.CTL, a.EV, a.X, score, kit, part, rate)
            if listen:
                said = int(mem.iseq[dsp.I_SAID])
                listen(mem.tap[:, : len(part)], part, [tuple(mem.say[k % N_SAY]) for k in range(told, said)])
                told = said
        if a.X[X_FAULTS]:  # mieux vaut le dire que de rendre un son troué
            raise ArithmeticError(tr("le calcul du son s'est emballé, le fichier aurait un trou"))
        return out
    finally:
        score = kit = None
        a.close()


def write_wav(path: str | Path, audio: np.ndarray, rate: float = 48000.0) -> None:
    """WAV 24 bits. Le fichier n'apparaît qu'une fois complet."""
    ints = np.clip(np.round(audio * 8388607.0), -8388608, 8388607).astype("<i4")
    raw = ints.reshape(-1, 1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with replacing(Path(path)) as fresh, wave.open(str(fresh), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(3)
        f.setframerate(int(rate))
        f.writeframes(raw)
