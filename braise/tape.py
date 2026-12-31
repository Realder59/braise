"""La bande : ce que Braise vient de jouer, instrument par instrument, et ce qui entre par le micro ou la prise ligne.

Le processus du son y écrit sans arrêt, en rond, dans la mémoire partagée : on décide de garder un passage après l'avoir
entendu. Il note aussi où commence chaque mesure, à l'échantillon près, et à quelle heure chaque échantillon s'entend :
une boucle reprise tombe juste, et ce qu'on joue au micro se recale sur ce qu'on écoutait.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator
from types import ModuleType
from typing import TYPE_CHECKING, Any

import numpy as np

from .params import F_MASTER, G_TEMPO, N_DRUMS, N_STEMS, N_STEPS, N_TRACKS, T_BASS, T_BASS2, T_PADS, T_SYNTH, T_SYNTH2

if TYPE_CHECKING:
    from .engine import Shared

SOUND = 48000  # la fréquence des sons des pads
LONGEST = 30 * SOUND  # ce que tient un pad
SIZE = 36 * SOUND  # échantillons gardés : trente secondes, plus la mesure en cours. Un nombre rond de blocs
SPARE = 0.5  # secondes au bout de la bande qu'on ne lit pas : le son est en train d'y écrire

# Les bandes : tout ce qu'on entend, la batterie, puis chaque ligne et les pads, sans leurs échos
ALL, DRUM_KIT = 0, 1
TAPE_OF = {T_BASS: 2, T_SYNTH: 3, T_BASS2: 4, T_SYNTH2: 5, T_PADS: 6}
N_TAPES = 7
# REEL et LINE_IN : combien d'échantillons écrits depuis l'ouverture, leur fréquence, l'heure du tout premier ;
# puis, pour la bande, combien de repères, et pour l'entrée, sa crête et si elle est ouverte
R_COUNT, R_RATE, R_ZERO, R_MARKS = range(4)
E_COUNT, E_RATE, E_ZERO, E_PEAK, E_OPEN = range(5)
N_MARKS = 128  # le début des dernières mesures : (échantillon, tempo), ou un tempo nul là où la lecture s'arrête


def spans(at: int, n: int, size: int) -> Iterator[tuple[slice, slice]]:
    """Où se trouvent `n` échantillons sur une bande qui tourne en rond : leur place sur elle, et dans le passage."""
    done = 0
    while done < n:
        start = (at + done) % size
        part = min(n - done, size - start)
        yield slice(start, start + part), slice(done, done + part)
        done += part


def steady(old: float, new: float) -> float:
    """Une heure qui tremble d'un bloc à l'autre, lissée ; un vrai saut est suivi d'un coup."""
    return new if abs(new - old) > 0.02 else old + 0.05 * (new - old)


class Reel:
    """Côté son : écrit chaque bloc sur les bandes, et note où commencent les mesures."""

    def __init__(self, shared: Shared, dsp: ModuleType, rate: float) -> None:
        self.shared, self.dsp, self.bar = shared, dsp, -1
        r = shared.REEL
        r[R_COUNT] = r[R_MARKS] = 0
        r[R_RATE] = rate

    @staticmethod
    def taps(block: int) -> dict[str, np.ndarray]:
        """Ce qu'il faut donner au moteur pour qu'il sépare ce qu'il joue."""
        return {"tap": np.zeros((N_STEMS, block, 2)), "tape": np.zeros((block, 2))}

    def write(self, mem: Any, n: int, when: float) -> None:
        """Après un bloc de `n` échantillons. `when` : l'heure à laquelle s'entendra le suivant."""
        r, tape, tap = self.shared.REEL, self.shared.TAPE, mem.tap
        count = int(r[R_COUNT])
        # le volume général se retire : un son repris y repassera en jouant sur son pad
        loud = 1.15 * float(mem.sm[F_MASTER]) ** 2 / 0.5625
        back = 1.0 / loud if loud > 1e-3 else 0.0
        for there, here in spans(count, n, tape.shape[1]):
            tape[ALL, there] = mem.tape[here]
            tape[DRUM_KIT, there] = back * tap[:N_DRUMS, here].sum(axis=0)
            for t in range(N_DRUMS, N_TRACKS):
                tape[TAPE_OF[t], there] = back * tap[t, here]
        count += n
        self._mark(mem, count)
        r[R_ZERO] = when - count / r[R_RATE]
        r[R_COUNT] = count

    def _mark(self, mem: Any, count: int) -> None:
        d, seq = self.dsp, mem.seq
        step = int(seq[d.Q_COUNT]) if mem.iseq[d.I_PLAY] == 1 else -1
        if step >= 0 and step // N_STEPS != self.bar:
            self.bar = step // N_STEPS
            back = float(seq[d.Q_LEN] - seq[d.Q_NEXT])  # depuis quand la mesure a commencé
            if step % N_STEPS == 0 and math.isfinite(back):  # rien ne doit pouvoir interrompre le son
                self._note(round(count - back), float(mem.now[G_TEMPO]))
        elif step < 0 <= self.bar:
            self.bar = -1
            self._note(count, 0.0)

    def _note(self, frame: int, tempo: float) -> None:
        r = self.shared.REEL
        self.shared.MARKS[int(r[R_MARKS]) % N_MARKS] = (frame, tempo)
        r[R_MARKS] += 1


class Tape:
    """Côté écran : relit la bande."""

    def __init__(self, shared: Shared) -> None:
        self.shared = shared

    @property
    def now(self) -> int:
        """L'échantillon que le son vient d'écrire."""
        return int(self.shared.REEL[R_COUNT])

    @property
    def rate(self) -> float:
        """La fréquence de la bande ; 0 tant que rien n'a joué."""
        return float(self.shared.REEL[R_RATE])

    def marks(self, since: int = 0) -> list[tuple[int, float]]:
        """Où a commencé chaque mesure depuis cet échantillon, et à quel tempo ; un tempo nul est un arrêt."""
        count = int(self.shared.REEL[R_MARKS])
        found = [self.shared.MARKS[k % N_MARKS] for k in range(max(0, count - N_MARKS + 1), count)]
        return [(int(at), float(tempo)) for at, tempo in found if at >= since]

    def bars(self) -> list[tuple[int, int]]:
        """Les dernières mesures entières d'une même lecture, encore sur la bande : (début, fin)."""
        out: list[tuple[int, int]] = []
        for (a, tempo), (b, after) in itertools.pairwise(self.marks()):
            if not tempo:  # un arrêt : ce qui suit est une autre lecture
                continue
            if out and out[-1][1] != a:
                out = []
            if after or b - a > 0.98 * self.rate * 240.0 / tempo:  # la lecture s'arrête rarement pile à la barre
                out.append((a, b))
        oldest = self.now - SIZE + SPARE * self.rate
        return [bar for bar in out if bar[0] >= oldest]

    def last(self, bars: int) -> tuple[int, int] | None:
        """Le passage que forment les `bars` dernières mesures ; None s'il n'y en a pas autant, ou s'il est trop long."""
        found = self.bars()
        if len(found) < bars:
            return None
        a, b = found[-bars][0], found[-1][1]
        return (a, b) if (b - a) * SOUND <= LONGEST * self.rate else None

    def read(self, which: int, a: int, b: int) -> np.ndarray:
        """Un passage d'une bande, en 48 kHz."""
        return resample(_cut(self.shared.TAPE[which], a, b), self.rate)

    # --- l'entrée ---
    @property
    def listening(self) -> bool:
        """L'entrée est-elle ouverte ?"""
        return bool(self.shared.LINE_IN[E_OPEN])

    def heard_since(self, at: int) -> bool:
        """L'entrée était-elle déjà ouverte quand s'est entendu cet échantillon de la bande ?"""
        r, e = self.shared.REEL, self.shared.LINE_IN
        return self.listening and e[E_COUNT] > 0 and float(e[E_ZERO]) <= float(r[R_ZERO]) + at / self.rate

    def loudest(self) -> float:
        """La crête de l'entrée depuis la dernière fois."""
        top = float(self.shared.LINE_IN[E_PEAK])
        self.shared.LINE_IN[E_PEAK] = 0.0
        return top

    def read_input(self, a: int, b: int) -> np.ndarray:
        """Ce qui est entré pendant que s'entendait ce passage de la bande, en 48 kHz et de la même durée."""
        r, e = self.shared.REEL, self.shared.LINE_IN
        rate = float(e[E_RATE])
        starts = (float(r[R_ZERO]) + a / self.rate - float(e[E_ZERO])) * rate
        first, n = round(starts), round((b - a) * rate / self.rate)
        x = resample(_cut(self.shared.LINE, first, first + n, int(e[E_COUNT])), rate)
        want = round((b - a) * SOUND / self.rate)
        return both_sides(np.pad(x, ((0, max(0, want - len(x))), (0, 0)))[:want])


def _cut(ring: np.ndarray, a: int, b: int, end: int | None = None) -> np.ndarray:
    """Un passage d'une bande qui tourne. Ce qui n'y est pas (avant l'ouverture, ou pas encore entré) reste muet."""
    out = np.zeros((b - a, 2), np.float32)
    low, high = max(a, 0), b if end is None else min(b, end)
    for there, here in spans(low, high - low, len(ring)):
        out[here.start + low - a : here.stop + low - a] = ring[there]
    return out


def resample(x: np.ndarray, rate: float) -> np.ndarray:
    """Le même son en 48 kHz, sans rien perdre de ce que l'oreille entend."""
    if rate == SOUND or not len(x):
        return x
    n, whole = len(x), int(rate) // math.gcd(int(rate), SOUND)  # autant d'échantillons donnent un compte rond en 48 kHz
    pad = -(-1024 // whole) * whole  # ce qui dépasse aux deux bouts n'a pas à se replier sur l'autre
    after = pad + -n % whole
    y = np.pad(x.astype(np.float64), ((pad, after), (0, 0)), "reflect" if n > after else "constant")
    size = round(len(y) * SOUND / rate)
    spectrum = np.fft.rfft(y, axis=0)
    keep = min(len(spectrum), size // 2 + 1)
    wide = np.zeros((size // 2 + 1, 2), complex)
    wide[:keep] = spectrum[:keep]
    out = np.fft.irfft(wide, size, axis=0) * (size / len(y))
    first = round(pad * SOUND / rate)
    return out[first : first + round(n * SOUND / rate)].astype(np.float32)


def both_sides(x: np.ndarray) -> np.ndarray:
    """Un micro branché dans la première prise d'une carte son n'arrive qu'à gauche : il jouera des deux côtés."""
    tops = np.abs(x).max(axis=0) if len(x) else np.zeros(2)
    if tops.min() < 0.003 * tops.max():
        x = np.repeat(x[:, [int(tops.argmax())]], 2, axis=1)
    return x


def trimmed(x: np.ndarray) -> np.ndarray:
    """Le son sans le silence d'avant ni celui d'après."""
    loud = np.abs(x).max(axis=1)
    top = float(loud.max()) if len(x) else 0.0
    if top < 1e-4:
        return x[:0]
    first = int(np.argmax(loud > 0.02 * top)) - SOUND // 200
    last = len(x) - int(np.argmax(loud[::-1] > 0.004 * top)) + SOUND // 20
    return x[max(0, first) : last]
