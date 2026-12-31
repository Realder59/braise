"""De quoi composer un morceau par un script : écrire des motifs, les enchaîner, fabriquer des voix, exporter.

Les lignes se notent comme dans `project._line`, avec un raccourci : `76*4` tient la note quatre pas, `.*2` fait deux
silences, et `>` après une note la fait glisser vers la suivante. À la batterie, un chiffre de 2 à 4 est un roulement.
"""

import re
import warnings

import numpy as np

from exporter import publish  # noqa: F401 (les morceaux s'en servent)

from braise import pads, project, sounds
from braise.factory import kind_of
from braise.pads import RATE, Pads
from braise.params import BY_KEY, LINES, P_ROLL, P_TIE, P_VEL, PARAMS, T_PADS, TRACKS, level_of, settings_of
from braise.song import Song

# Les quatre résonances de trois voyelles, en Hz
AH, OH, EH = (720, 1150, 2600, 3400), (430, 820, 2500, 3300), (540, 1750, 2550, 3400)


def spell(text):
    """Déplie les raccourcis d'une ligne."""
    out = []
    for word in text.split():
        slide = word.endswith(">")
        note, _, n = word.rstrip(">").partition("*")
        n = int(n or 1)
        out += [note] * n if note == "." else [note.rstrip("~") + "~"] * (n - 1) + [note + "~" * slide]
    assert len(out) == 16, (len(out), text)
    return " ".join(out)


class Morceau:
    """Un projet en cours d'écriture. Les motifs se comptent à partir de 1, comme à l'écran."""

    def __init__(self, kit, first, sound, second=None, louder=None):
        self.params, self.pat, self.pads = project.default_params(), project.empty_patterns(), Pads()
        self.second, self.louder, self.fixed = second or {}, louder or {}, {}
        sounds.write(self.params, 0, sounds.factory("batterie", kit))
        for track, name in first.items():
            sounds.write(self.params, track, sounds.factory(kind_of(track), name))
        own = {i for track in LINES for i in settings_of(track)}
        for key, value in sound.items():
            q = BY_KEY[key]
            assert q.lo <= value <= q.hi, key
            if q.index in own:  # réglé par le morceau : dans la vue Live, chaque son garde ainsi son nom
                self.fixed[key] = [(0, value)]
            else:
                self.params[q.index] = value

    def drums(self, motif, **rows):
        for name, text in rows.items():
            for s, c in enumerate(text):
                cell = self.pat[motif - 1, TRACKS.index(name), s]
                cell[P_VEL] = 1 if c.isdigit() else ".xX".index(c)
                cell[P_ROLL] = int(c) if c.isdigit() else 0

    def line(self, motif, track, text):
        lo, hi = project.NOTE_RANGE[track]
        if any(not lo <= int(n) <= hi for word in spell(text).split() for n in re.findall(r"\d+", word)):
            warnings.warn(f"motif {motif}, {TRACKS[track]} : une note sort de {lo}-{hi}, le projet la ramènera au bord ({text})", stacklevel=2)
        project._line(self.pat, motif - 1, track, spell(text))

    def chord(self, motif, track, notes):
        """Un accord tenu toute la mesure, et lié à la suivante."""
        self.line(motif, track, "+".join(map(str, notes)) + "*16>")

    def hits(self, motif, **rows):
        """Les coups des pads : p1="...x" ; X accentué, O et o tenus jusqu'au pas suivant."""
        for name, text in rows.items():
            for s, c in enumerate(text):
                k = ".xXoO".index(c)
                self.pat[motif - 1, T_PADS + int(name[1:]) - 1, s, [P_VEL, P_TIE]] = (k - 2, 1) if k > 2 else (k, 0)

    def copy(self, motif, to):
        self.pat[to - 1] = self.pat[motif - 1]

    def arrange(self, form, moves, muted):
        self.song = song = Song([loop[k % len(loop)] - 1 for bars, loop in form for k in range(bars)])
        for name, spans in muted.items():
            for a, b in spans:
                song.mute[a:b, TRACKS.index(name)] = True
        for key, points in {**self.fixed, **moves}.items():
            q = BY_KEY[key]
            assert all(q.lo <= v <= q.hi and 0 <= bar <= song.size for bar, v in points), key
            song.lanes[q.index] = [(float(bar), q.to_norm(v)) for bar, v in points]
        for track, name in self.second.items():
            other = self.params.copy()
            sounds.write(other, track, sounds.factory(kind_of(track), name))
            if track in self.louder:
                other[level_of(track)] = self.louder[track]
            song.goals[track] = name, {i: PARAMS[i].to_norm(float(other[i])) for i in settings_of(track)}

    def load(self, samples):
        """Donne leurs sons aux premiers pads. 14 bits suffisent, et le fichier du projet reste léger."""
        for i, (name, x) in enumerate(samples.items()):
            x = x if x.ndim == 2 else np.stack([x, x], 1)
            self.pads.sounds[i] = pads._keep(name, (np.round(0.9 * x / np.abs(x).max() * 8192) / 8192).astype(np.float32))

    @property
    def parts(self):
        return self.params, self.pat, self.song, self.pads


# --- les sons des pads, tous fabriqués par calcul -------------------------------------------------

def shape(x, bands):
    """Filtre un son par bandes : (fréquence, largeur en octaves, gain)."""
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    octave = np.log2(np.maximum(f, 1.0))
    return np.fft.irfft(np.fft.rfft(x) * sum(g * np.exp(-0.5 * ((octave - np.log2(c)) / w) ** 2) for c, w, g in bands), len(x))


def room(x, seconds, amount, rng):
    """Une petite salle : le son, puis une traîne différente à gauche et à droite."""
    n = int(seconds * RATE)
    size = len(x) + n
    dry = np.pad(x, (0, n))
    decay = np.exp(-5 * np.arange(n) / n)
    out = [dry + amount * np.fft.irfft(np.fft.rfft(dry, 2 * size) * np.fft.rfft(rng.normal(size=n) * decay, 2 * size), 2 * size)[:size] / 40
           for _ in range(2)]
    return np.stack(out, 1)


def voice(note, vowels, seconds, rng):
    """Une voix qui glisse d'une voyelle à l'autre."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    out = np.zeros(n)
    for k in range(3):  # trois chanteurs presque à l'unisson
        hz = 440 * 2 ** ((note - 69 + 0.09 * (k - 1)) / 12) * (1 + 0.006 * np.sin(2 * np.pi * (4.8 + 0.4 * k) * t + k) * np.minimum(1, t * 3))
        phase = np.cumsum(hz) / RATE
        out += sum(np.sin(2 * np.pi * h * phase + k) / h for h in range(1, 40) if h * hz.max() < 9000)
    out += 0.05 * rng.normal(size=n)
    a, b = (shape(out, [(f, 0.16, g) for f, g in zip(v, (1.0, 0.7, 0.35, 0.12))]) for v in vowels)
    mix = np.clip(t / seconds * 1.6 - 0.2, 0, 1)
    return (a * (1 - mix) + b * mix) * np.minimum(1, t / 0.05) * np.minimum(1, (seconds - t) / (0.45 * seconds)) ** 1.5


def whisper(vowels, seconds, rng):
    """Un murmure : du souffle qui glisse d'une voyelle à l'autre, sans note."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    breath = rng.normal(size=n)
    a, b = (shape(breath, [(f, 0.2, g) for f, g in zip(v, (1.0, 0.9, 0.7, 0.4))]) for v in vowels)
    mix = np.clip(t / seconds * 1.6 - 0.2, 0, 1)
    hiss = shape(breath, [(6500, 0.4, 0.6)]) * np.exp(-22 * t)
    return ((a * (1 - mix) + b * mix) * np.minimum(1, t / 0.07) + hiss) * np.minimum(1, (seconds - t) / (0.5 * seconds)) ** 1.5


def rise(seconds, rng):
    """Du souffle qui monte et s'ouvre, coupé net."""
    n = int(seconds * RATE)
    up = np.arange(n) / n
    out = np.zeros((n, 2))
    for side in range(2):
        noise = rng.normal(size=n)
        for k, c in enumerate(350 * 2 ** np.linspace(0, 4.6, 12)):
            out[:, side] += shape(noise, [(c, 0.35, 1.0)]) * np.exp(-0.5 * ((up * 11 - k) / 1.1) ** 2) * up ** 1.4
    return out * np.minimum(1, (1 - up) * 60)[:, None]


def boom(rng):
    """Un impact grave, pour poser le début d'une partie."""
    t = np.arange(int(2.4 * RATE)) / RATE
    return room(np.sin(2 * np.pi * np.cumsum(36 + 60 * np.exp(-9 * t)) / RATE) * np.exp(-2.4 * t)
                + 0.4 * shape(rng.normal(size=len(t)), [(400, 1.3, 1.0)]) * np.exp(-6 * t), 1.4, 1.4, rng)


def click(rng):
    """Un claquement de bois très court."""
    t = np.arange(int(0.12 * RATE)) / RATE
    return room(np.sin(2 * np.pi * 900 * t + 2 * np.exp(-120 * t)) * np.exp(-60 * t)
                + 0.3 * rng.normal(size=len(t)) * np.exp(-220 * t), 0.2, 0.6, rng)
