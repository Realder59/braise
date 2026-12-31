"""Le moteur sur l'établi : de quoi le faire tourner sans carte son, lui donner à jouer, et mesurer ce qui sort."""

import numpy as np

from braise import dsp, project
from braise import params as p
from braise.engine import BLOCK, Engine, Shared
from braise.song import Song
from braise.tape import Reel

SR = 48000
STEP = 6000  # échantillons par pas à 120 BPM
KICK, HAT, SY = 0, 3, p.T_SYNTH


class Player(Engine):
    """Un moteur complet, mais qui avance à la main au lieu de suivre une carte son."""

    def __init__(self):
        super().__init__()
        self.X[p.X_READY] = 1
        self.owed = 0.0
        self.mem = dsp.make_mem(float(SR))._replace(log=self.shared.LOG, cells=self.shared.CELLS, **Reel.taps(BLOCK))
        self.reel, self.played = Reel(self.shared, dsp, float(SR)), 0
        self.score, self.kit = self.shared.score(dsp), self.shared.kit(dsp)

    def run(self, seconds):
        self.owed += seconds * SR / BLOCK  # ce qu'un bloc entier ne couvre pas est dû à l'appel suivant
        blocks = int(self.owed)
        self.owed -= blocks
        out = np.zeros((blocks * BLOCK, 2), np.float32)
        for at in range(0, len(out), BLOCK):
            dsp.render(
                self.mem,
                self.P,
                self.PAT,
                self.CTL,
                self.EV,
                self.X,
                self.score,
                self.kit,
                out[at : at + BLOCK],
                float(SR),
            )
            self.played += BLOCK
            self.reel.write(self.mem, BLOCK, self.played / SR)  # l'heure du moteur : celle de ses échantillons
            self.shared.note_peaks()
            self.X[p.X_BEAT] += 1
        return out

    def bars(self, count):
        """Les mesures traversées, échantillonnées au milieu de chacune (120 BPM : 2 s)."""
        seen = []
        self.run(1.0)
        for _ in range(count):
            seen.append(int(self.position) if self.playing else None)
            self.run(2.0)
        return seen

    def stop(self):
        self.score = self.kit = self.mem = None
        super().stop()


class Rig:
    """Un moteur piloté à la main."""

    def __init__(self, rate=SR, **values):
        self.rate = float(rate)
        self.mem = dsp.make_mem(self.rate)
        self.P = project.default_params()
        self.P[p.F_DRIVE] = self.P[p.F_DUCK] = 0.0
        for q in p.PARAMS:
            if q.key.endswith((".reverb", ".delay")):
                self.P[q.index] = 0.0
        self.set(**values)
        self.mem.sm[:] = self.P
        self.PAT = project.empty_patterns()
        self.CTL = np.zeros(p.N_CTL, np.int64)
        self.EV = np.zeros((p.N_EVENTS, 3), np.int64)
        self.X = np.zeros(p.N_STATUS)
        self.sh = Shared()  # pour le morceau
        self.score, self.kit = self.sh.score(dsp), self.sh.kit(dsp)

    def set(self, **values):
        for key, value in values.items():
            self.P[p.BY_KEY[key.replace("__", ".")].index] = value

    def note(self, track, note, vel=1):
        n = self.CTL[p.C_EVENTS]
        self.EV[n % p.N_EVENTS] = (track, note, vel)
        self.CTL[p.C_EVENTS] += 1

    def run(self, seconds, block=BLOCK):
        out = np.zeros((int(seconds * self.rate), 2), np.float32)
        for at in range(0, len(out), block):
            dsp.render(
                self.mem,
                self.P,
                self.PAT,
                self.CTL,
                self.EV,
                self.X,
                self.score,
                self.kit,
                out[at : at + block],
                self.rate,
            )
        return out


def pitch(x, rate=SR):
    """La fondamentale par autocorrélation, affinée par interpolation."""
    x = x - x.mean()
    n = len(x)
    c = np.fft.irfft(np.abs(np.fft.rfft(x, 2 * n)) ** 2)[:n] / np.arange(n, 0, -1)
    lo = int(rate / 1500)
    seg = c[lo : n // 3]
    k = lo + int(np.argmax(seg > 0.97 * seg.max()))
    while c[k + 1] > c[k]:
        k += 1
    a, b, d = c[k - 1], c[k], c[k + 1]
    return rate / (k + 0.5 * (a - d) / (a - 2 * b + d))


def cents(f, ref):
    return 1200 * np.log2(f / ref)


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def db(x):
    return 10 * np.log10(np.mean(np.asarray(x, float) ** 2) + 1e-15)


def heard(x, notes, floor=-30):
    """Parmi ces notes, celles dont la fondamentale sort nettement du spectre."""
    x = x.mean(axis=1) if x.ndim > 1 else x
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)), 4 * len(x)))
    f = np.fft.rfftfreq(4 * len(x), 1 / SR)
    peak = [spec[(f > hz(n - 0.35)) & (f < hz(n + 0.35))].max() / spec.max() for n in notes]
    return [n for n, v in zip(notes, peak, strict=True) if 20 * np.log10(v) > floor]


def tone(hz=440.0, seconds=1.0, level=0.5):
    t = np.arange(int(seconds * SR)) / SR
    return np.repeat((level * np.sin(2 * np.pi * hz * t))[:, None], 2, axis=1).astype(np.float32)


def sine(hz, amp=1.0, seconds=4.0, phase=0.0):
    x = amp * np.sin(2 * np.pi * hz * np.arange(int(SR * seconds)) / SR + phase)
    return np.stack([x, x], 1).astype(np.float32)


def steps_rig(**values):
    rig = Rig(**{"tempo": 120, **values})
    rig.CTL[p.C_PLAY] = 1
    return rig


def put(rig, row, steps, pattern=0, note=None, length=None, **extras):
    fields = {"odds": p.P_ODDS, "roll": p.P_ROLL, "shift": p.P_SHIFT, "vel": p.P_VEL, "tie": p.P_TIE}
    for s in steps:
        cell = rig.PAT[pattern, row, s]
        cell[p.P_VEL] = 1
        if note:
            cell[p.P_NOTE] = note
        for name, value in extras.items():
            cell[fields[name]] = value
    if length:
        project.set_length(rig.PAT[pattern, row], length)


def hits(rig, row, count):
    """Les instants, en pas, où une rangée se déclenche pendant `count` pas."""
    out, seen, block = [], rig.X[p.X_TRIG0 + row], 16
    for k in range(count * STEP // block):
        rig.run(block / SR, block)
        new = rig.X[p.X_TRIG0 + row]
        out += [k * block / STEP] * int(new - seen)
        seen = new
    return out


def near(got, want):
    return len(got) == len(want) and np.allclose(got, want, atol=0.006)


def moves(rig, pattern=0, **by_name):
    """Donne au moteur des gestes : `synth_cutoff=[écarts]`."""
    song = Song()
    song.moves[pattern] = {p.BY_KEY[k.replace("_", ".")].index: np.array(y, float) for k, y in by_name.items()}
    song.write(rig.sh, int(rig.CTL[p.C_BANK]))


def norm(rig, index=p.S_CUT):
    return p.PARAMS[index].to_norm(float(rig.sh.NOW[index]))


def chord(rig, steps, notes=(57, 60, 64), row=SY, pattern=0):
    """Un accord tenu d'un bout à l'autre de ces pas."""
    for s in steps:
        cell = rig.PAT[pattern, row, s]
        project.set_notes(cell, notes)
        cell[p.P_VEL], cell[p.P_TIE] = 1, 1 if s != steps[-1] else 0


def goal(rig, track=SY, **by_name):
    song = Song()
    name = p.TRACKS[track]
    song.goals[track] = (
        "Autre",
        {p.BY_KEY[f"{name}.{k}"].index: p.BY_KEY[f"{name}.{k}"].to_norm(v) for k, v in by_name.items()},
    )
    song.write(rig.sh, int(rig.CTL[p.C_BANK]))
