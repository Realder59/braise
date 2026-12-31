"""Tous les réglages de l'instrument : un index fixe, des bornes, une valeur de départ.

L'interface écrit les valeurs réelles (Hz, secondes...) dans un tableau partagé ; le moteur
audio lit ce même tableau. Les index sont des constantes de module, que Numba compile en dur.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .words import WordMap, Words, comma, known, tr

DEGREES = ("I", "II", "III", "IV", "V", "VI", "VII")


def _hertz(value: float) -> str:
    if value >= 1000:
        return comma(f"{value / 1000:.2f} kHz")
    return f"{value:.0f} Hz" if value >= 20 else comma(f"{value:.2f} Hz")


def _degree(by: int) -> str:
    """Un degré de la gamme, compté depuis la tonique. Au-delà d'une quarte, on dit de quel côté il est."""
    name = DEGREES[by % 7]
    if by < -3:
        return tr("{degree} grave", degree=name)
    return tr("{degree} aigu", degree=name) if by > 3 else name


@dataclass(frozen=True)
class Param:
    """Un réglage : sa clé dans les fichiers, son nom, sa course, et la façon de le dire."""

    index: int
    key: str
    french: str  # son nom ; `label` le rend dans la langue du moment
    lo: float
    hi: float
    default: float
    curve: str = "lin"  # "lin", "log" ou "int"
    unit: str = ""
    choices: Words = Words()  # noqa: RUF009 (immuable)
    hint: str = ""  # ce qu'il fait ; `help` le rend dans la langue du moment

    def to_norm(self, value: float) -> float:
        value = min(self.hi, max(self.lo, value))
        if self.curve == "log":
            return math.log(value / self.lo) / math.log(self.hi / self.lo)
        return (value - self.lo) / (self.hi - self.lo)

    def from_norm(self, norm: float) -> float:
        norm = min(1.0, max(0.0, norm))
        if self.curve == "log":
            return self.lo * (self.hi / self.lo) ** norm
        value = self.lo + norm * (self.hi - self.lo)
        return float(round(value)) if self.curve == "int" else value

    @property
    def label(self) -> str:
        return tr(self.french)

    @property
    def help(self) -> str:
        return tr(self.hint) if self.hint else ""

    def text(self, value: float, semitones: str | None = None) -> str:
        """La valeur telle qu'on la lit. `semitones` : ce qu'on écrit à la place de « demi-tons », là où il y a peu de
        place."""
        if self.choices:
            return self.choices[round(value)]
        if self.unit == "Hz":
            return _hertz(value)
        if self.unit == "s":
            if value < 1:
                return f"{value * 1000:.0f} ms"
            return comma(f"{value:.2f} s")
        if self.unit == "%":
            return f"{value * 100:.0f} %"
        if self.unit == "+%":
            return f"{value * 100:+.0f} %"
        if self.unit == "dt":
            number = f"{value:+.0f}" if self.curve == "int" else comma(f"{value:+.1f}")
            return f"{number} {tr('demi-tons') if semitones is None else semitones}".rstrip()
        if self.unit == "deg":
            return _degree(round(value))
        if self.unit == "ct":
            return f"{value:+.0f} {tr('cents') if semitones is None else 'ct'}"
        if self.unit == "dB":
            return comma(f"{value:+.1f} dB") if abs(value) >= 0.05 else "0 dB"
        if self.unit == "×":
            return comma(f"× {value:.2f}")
        if self.unit == "bpm":
            return f"{value:.0f} BPM"
        return comma(f"{value:.2f}")


PARAMS: list[Param] = []
BY_KEY: dict[str, Param] = {}


def _add(
    key: str,
    label: str,
    lo: float,
    hi: float,
    default: float,
    curve: str = "lin",
    unit: str = "",
    choices: tuple[str, ...] = (),
    help: str = "",  # noqa: A002 (fonction interne, appelée par nom)
) -> int:
    known(label, help)
    p = Param(len(PARAMS), key, label, lo, hi, default, curve, unit, Words(*choices), help)
    PARAMS.append(p)
    BY_KEY[key] = p
    return p.index


# Les tableaux qui suivent sont alignés à la main.
# fmt: off
# --- Batterie : huit voix, six réglages chacune, toujours dans le même ordre -------------------
DRUMS = ("kick", "snare", "clap", "hat", "openhat", "tom", "rim", "bell")
DRUM_LABELS = Words("Kick", "Caisse claire", "Clap", "Charley fermé", "Charley ouvert", "Tom",
               "Rim", "Cloche")
N_DRUMS = len(DRUMS)
D_TUNE, D_DECAY, D_TONE, D_LEVEL, D_DELAY, D_REVERB = range(6)
D_STRIDE = 6

_DECAYS = ((0.08, 2.5, 0.55), (0.04, 0.8, 0.18), (0.05, 1.0, 0.22), (0.015, 0.25, 0.05),
           (0.08, 1.5, 0.38), (0.06, 1.2, 0.28), (0.01, 0.15, 0.035), (0.05, 1.2, 0.30))
_TONES = (("Attaque", 0.45), ("Timbre", 0.55), ("Couleur", 0.5), ("Couleur", 0.5),
          ("Couleur", 0.5), ("Attaque", 0.3), ("Couleur", 0.5), ("Couleur", 0.5))
_LEVELS = (0.78, 0.68, 0.66, 0.50, 0.46, 0.62, 0.58, 0.48)
_REVERBS = (0.0, 0.12, 0.18, 0.02, 0.05, 0.15, 0.10, 0.08)

DRUM0 = len(PARAMS)
for _i, _d in enumerate(DRUMS):
    _add(f"{_d}.tune", "Accord", -12, 12, 0, unit="dt")
    _add(f"{_d}.decay", "Durée", *_DECAYS[_i], curve="log", unit="s")
    _add(f"{_d}.tone", _TONES[_i][0], 0, 1, _TONES[_i][1], unit="%")
    _add(f"{_d}.level", "Niveau", 0, 1, _LEVELS[_i], unit="%")
    _add(f"{_d}.delay", "Écho", 0, 1, 0.0, unit="%")
    _add(f"{_d}.reverb", "Réverb", 0, 1, _REVERBS[_i], unit="%")

# --- Basse acid ---------------------------------------------------------------------------------
B_WAVE = _add("bass.wave", "Onde", 0, 1, 0, "int", choices=("Scie", "Carré"))
B_TUNE = _add("bass.tune", "Accord", -12, 12, 0, "int", "dt")
B_CUT = _add("bass.cutoff", "Filtre", 60, 6000, 320, "log", "Hz")
B_RES = _add("bass.reso", "Réso", 0, 1, 0.72, unit="%")
B_ENV = _add("bass.env", "Env", 0, 1, 0.55, unit="%", help="Ouverture du filtre par l'enveloppe")
B_DEC = _add("bass.decay", "Durée", 0.06, 2.0, 0.32, "log", "s")
B_ACC = _add("bass.accent", "Accent", 0, 1, 0.65, unit="%")
B_DRIVE = _add("bass.drive", "Satur.", 0, 1, 0.30, unit="%", help="Saturation de la basse")
B_LEVEL = _add("bass.level", "Niveau", 0, 1, 0.62, unit="%")
B_DELAY = _add("bass.delay", "Écho", 0, 1, 0.12, unit="%")
B_REVERB = _add("bass.reverb", "Réverb", 0, 1, 0.04, unit="%")

# --- Synthé analogique virtuel ------------------------------------------------------------------
_WAVES = ("Scie", "Pulse", "Triangle")
S_WAVE1 = _add("synth.wave1", "Osc 1", 0, 2, 0, "int", choices=_WAVES)
S_WAVE2 = _add("synth.wave2", "Osc 2", 0, 2, 0, "int", choices=_WAVES)
S_SEMI = _add("synth.semi", "Ton 2", -24, 24, 0, "int", "dt", help="Transpose l'oscillateur 2")
S_FINE = _add("synth.fine", "Écart 2", -50, 50, 9, unit="ct", help="Désaccorde l'oscillateur 2 : le son s'élargit et bat")
S_PW = _add("synth.pw", "Largeur", 0.05, 0.95, 0.5, unit="%", help="Largeur d'impulsion des ondes Pulse")
S_LEV1 = _add("synth.lev1", "Osc 1", 0, 1, 0.8, unit="%")
S_LEV2 = _add("synth.lev2", "Osc 2", 0, 1, 0.7, unit="%")
S_SUB = _add("synth.sub", "Sub", 0, 1, 0.35, unit="%", help="Carré une octave sous l'oscillateur 1")
S_NOISE = _add("synth.noise", "Bruit", 0, 1, 0.0, unit="%")
S_FTYPE = _add("synth.ftype", "Filtre", 0, 3, 0, "int",
               choices=("Échelle", "Multi bas", "Multi bande", "Multi haut"),
               help="Échelle : 24 dB, rond et épais. Multi : 12 dB, plus agressif, passe-bas, bande ou haut")
S_CUT = _add("synth.cutoff", "Coupure", 30, 16000, 900, "log", "Hz")
S_RES = _add("synth.reso", "Réso", 0, 1, 0.30, unit="%")
S_ENV = _add("synth.env", "Env", -1, 1, 0.45, unit="+%", help="Effet de l'enveloppe sur le filtre")
S_KEY = _add("synth.key", "Suivi", 0, 1, 0.4, unit="%", help="Le filtre suit la hauteur de la note")
S_BRUTE = _add("synth.brute", "Brasier", 0, 1, 0.0, unit="%",
               help="Réinjecte la sortie dans le filtre : gras, puis chaos")
S_FA = _add("synth.fa", "A", 0.001, 4, 0.002, "log", "s", help="Attaque du filtre")
S_FD = _add("synth.fd", "D", 0.005, 6, 0.30, "log", "s", help="Déclin du filtre")
S_FS = _add("synth.fs", "S", 0, 1, 0.20, unit="%", help="Maintien du filtre")
S_FR = _add("synth.fr", "R", 0.005, 6, 0.25, "log", "s", help="Relâchement du filtre")
S_AA = _add("synth.aa", "A", 0.001, 4, 0.002, "log", "s", help="Attaque du volume")
S_AD = _add("synth.ad", "D", 0.005, 6, 0.40, "log", "s", help="Déclin du volume")
S_AS = _add("synth.as", "S", 0, 1, 0.70, unit="%", help="Maintien du volume")
S_AR = _add("synth.ar", "R", 0.005, 6, 0.18, "log", "s", help="Relâchement du volume")
S_LRATE = _add("synth.lrate", "Vitesse", 0.05, 30, 0.6, "log", "Hz")
S_LCUT = _add("synth.lcut", "Filtre", 0, 1, 0.0, unit="%", help="Le LFO fait onduler le filtre")
S_LPIT = _add("synth.lpit", "Hauteur", 0, 1, 0.0, unit="%", help="Le LFO fait onduler la note : vibrato, puis sirène")
S_LPW = _add("synth.lpw", "Largeur", 0, 1, 0.0, unit="%", help="Le LFO fait onduler la largeur des ondes Pulse")
S_GLIDE = _add("synth.glide", "Glissé", 0.001, 1.0, 0.05, "log", "s",
               help="Durée du passage entre deux notes liées")
S_GATE = _add("synth.gate", "Tenue", 0.05, 1.0, 0.6, unit="%", help="Durée des notes du séquenceur")
S_LEVEL = _add("synth.level", "Niveau", 0, 1, 0.50, unit="%")
S_DELAY = _add("synth.delay", "Écho", 0, 1, 0.25, unit="%")
S_REVERB = _add("synth.reverb", "Réverb", 0, 1, 0.20, unit="%")
S_WIDTH = _add("synth.width", "Stéréo", 0, 1, 0.0, unit="%",
               help="Deux oscillateurs de plus à droite, désaccordés dans l'autre sens : large et épais")
S_CHORUS = _add("synth.chorus", "Chorus", 0, 1, 0.0, unit="%", help="Dédouble le son et le fait respirer")
# Le LFO : sa forme, et le tour qu'il fait quand il suit le tempo
LFO_SHAPES = ("Sinus", "Triangle", "Monte", "Descend", "Carré", "Hasard")
LFO_SYNCS = ("Libre", "4 mes.", "2 mes.", "1 mes.", "1/2", "1/4", "1/8", "1/8 t", "1/16")
S_LSHAPE = _add("synth.lshape", "Forme", 0, 5, 0, "int", choices=LFO_SHAPES, help="Le dessin de l'ondulation")
S_LSYNC = _add("synth.lsync", "Calage", 0, 8, 0, "int", choices=LFO_SYNCS,
               help="La durée d'une ondulation. Libre : à la vitesse du bouton ; sinon elle suit le tempo et repart avec la lecture")
S_LVOL = _add("synth.lvol", "Volume", 0, 1, 0.0, unit="%", help="Le LFO fait onduler le volume ; en Carré, il hache le son")
S_VOICES = _add("synth.voices", "Voix", 0, 1, 0, "int", choices=("Mono", "Poly"),
                help="Mono : une note à la fois, qui glisse. Poly : des accords, jusqu'à quatre notes par pas")
# L'arpégiateur : il égrène l'accord d'un pas, ou celui que la main tient
ARPS = ("Non", "Monte", "Descend", "Zigzag", "Hasard")
S_ARP = _add("synth.arp", "Arpège", 0, 4, 0, "int", choices=ARPS,
             help="Joue une à une les notes de l'accord écrit, ou de celui que tu tiens ; Zigzag monte puis redescend")
S_ARATE = _add("synth.arate", "Pas§arpège", 0, 5, 3, "int", choices=("1/4", "1/8", "1/8 t", "1/16", "1/16 t", "1/32"),
               help="La vitesse de l'arpège, calée sur le tempo")
S_AOCT = _add("synth.aoct", "Octaves", 0, 2, 0, "int", choices=("1", "2", "3"), help="Sur combien d'octaves monte l'arpège")
# La machine : ce qui fabrique le son avant le filtre. « Braise », ce sont les deux oscillateurs ; les autres sont
# imaginaires.
# Chacune a ses cinq boutons, et les garde quand on en essaie une autre
MACHINES = Words("Braise", "Givre", "Gorge", "Essaim", "Marée", "Ferraille")
S_MACHINE = _add("synth.machine", "Machine", 0, len(MACHINES) - 1, 0, "int", choices=MACHINES,
                 help="Ce qui fabrique le son avant le filtre : les deux oscillateurs de Braise, ou l'une des cinq machines imaginaires")
S_KNOBS = len(PARAMS)
N_KNOBS = 5
# Givre : des ondes pures qui se secouent l'une l'autre. Métallique et froid
_add("synth.rapport", "Rapport", 0.25, 8, 1.0, "log", "×",
     help="La vitesse de l'onde qui secoue l'autre. Sur un nombre rond, le son est une note ; à côté, c'est une cloche")
_add("synth.gel", "Gel", 0, 1, 0.35, unit="%", help="La force de la secousse : une onde pure, puis du verre, puis de la glace qui casse")
_add("synth.eclat", "Éclat", 0, 1, 0.35, unit="%", help="Une secousse de plus au début de chaque note, qui retombe aussitôt")
_add("synth.cristal", "Cristal", 0, 1, 0.0, unit="%", help="Une troisième onde, très haute, qui fait tinter le tout")
_add("synth.felure", "Fêlure", 0, 1, 0.0, unit="%", help="L'onde se secoue elle-même : le son s'épaissit, puis se fend")
# Gorge : des cordes vocales et la forme d'une bouche. Des voix graves, sans paroles
_add("synth.voyelle", "Voyelle", 0, 1, 0.22, unit="%", help="La bouche s'ouvre et se ferme : fermée, « ou », « o », « a », « è », « i »")
_add("synth.taille", "Taille", 0.6, 1.7, 1.12, "log", "%", help="La taille de celui qui chante : petit et aigu, ou géant et sombre")
_add("synth.rale", "Râle", 0, 1, 0.0, unit="%", help="Une seconde voix gratte une octave plus bas, comme dans un chant de gorge")
_add("synth.souffle", "Souffle", 0, 1, 0.12, unit="%", help="De l'air dans la voix")
_add("synth.foule", "Foule", 0, 1, 0.35, unit="%", help="Un chanteur seul, puis trois qui ne sont pas tout à fait d'accord")
# Essaim : neuf ondes qui volent ensemble, deux autres plus bas. Des nappes sombres et des bourdons
_add("synth.nuee", "Nuée", 0, 1, 0.35, unit="%", help="L'écart entre les ondes : serrées, elles battent lentement ; écartées, elles grouillent")
_add("synth.nombre", "Nombre", 0, 1, 0.7, unit="%", help="Une onde seule, puis tout l'essaim autour d'elle")
_add("synth.agitation", "Agitation", 0, 1, 0.15, unit="%", help="Chaque onde s'éloigne et revient à son rythme ; à fond, la note se perd et revient")
_add("synth.profondeur", "Profondeur", 0, 1, 0.3, unit="%", help="Deux ondes de plus, une octave en dessous")
_add("synth.voile", "Voile", 0, 1, 0.45, unit="%", help="Étouffe l'essaim sans toucher au filtre : il suit la note")
# Marée : une onde qui se change en une autre
_add("synth.position", "Position", 0, 1, 0.3, unit="%", help="Douze ondes à la suite, de la plus lisse à la plus étrange : on glisse de l'une à l'autre")
_add("synth.courant", "Courant", 0, 1, 0.25, unit="%", help="La position dérive toute seule, lentement, et pas pareil à gauche et à droite")
_add("synth.pli", "Pli", 0, 1, 0.0, unit="%", help="Presse l'onde d'un côté et l'étire de l'autre : elle se durcit sans filtre")
_add("synth.remous", "Remous", 0, 1, 0.3, unit="%", help="La même onde une seconde fois, un rien plus haut : ça roule")
_add("synth.abysse", "Abysse", 0, 1, 0.2, unit="%", help="Une onde lisse une octave en dessous")
# Ferraille : ce qui sonne quand on le frappe ou qu'on le frotte
_add("synth.matiere", "Matière", 0, 1, 0.3, unit="%", help="Une corde, puis une barre, une cloche, une tôle ; entre deux, des objets qui n'existent pas")
_add("synth.resonance", "Résonance", 0.05, 8, 1.2, "log", "s", help="Le temps que l'objet met à se taire")
_add("synth.durete", "Dureté", 0, 1, 0.45, unit="%", help="Ce qui frappe : un maillet mou, puis du bois, puis du métal")
_add("synth.endroit", "Endroit", 0, 1, 0.25, unit="%", help="Où l'on frappe : près du bord le son est maigre, au milieu il est creux")
_add("synth.frottement", "Frottement", 0, 1, 0.0, unit="%", help="Un archet tient l'objet en vibration tant que la note dure")
# Les modulations libres : « ceci fait bouger cela ». D'abord de quoi bouger en plus : une seconde ondulation, un
# troisième contour
S_LRATE2 = _add("synth.lrate2", "Vitesse", 0.02, 30, 0.15, "log", "Hz", help="La seconde ondulation, quand elle ne suit pas le tempo")
S_LSHAPE2 = _add("synth.lshape2", "Forme", 0, 5, 1, "int", choices=LFO_SHAPES, help="Le dessin de la seconde ondulation")
S_LSYNC2 = _add("synth.lsync2", "Calage", 0, 8, 0, "int", choices=LFO_SYNCS, help="La durée de la seconde ondulation")
S_A3 = _add("synth.a3", "Montée", 0.001, 8, 0.002, "log", "s", help="Le troisième contour monte à chaque note en ce temps")
S_D3 = _add("synth.d3", "Descente", 0.005, 12, 0.25, "log", "s", help="Puis il redescend en ce temps")
N_WIRES = 4
MOVERS = Words("Rien", "Contour filtre", "Contour volume", "Contour 3", "Ondulation 1", "Ondulation 2", "Accent", "Note", "Hasard", "Dérive")
MOVED = Words("Rien", "Hauteur", "Coupure", "Réso", "Brasier", "Sub", "Bruit", "Volume", "Côté", "Bouton 1", "Bouton 2", "Bouton 3", "Bouton 4", "Bouton 5")
S_FROM = len(PARAMS)
for _i in range(1, N_WIRES + 1):
    _add(f"synth.from{_i}", f"Source {_i}", 0, len(MOVERS) - 1, 0, "int", choices=MOVERS,
         help="Ce qui fait bouger. Hasard : une valeur par note. Dérive : un hasard lent. Note : la hauteur jouée")
S_TO = len(PARAMS)
for _i in range(1, N_WIRES + 1):
    _add(f"synth.to{_i}", f"Vers {_i}", 0, len(MOVED) - 1, 0, "int", choices=MOVED, help="Ce qui bouge. Bouton 1 à 5 : ceux de la machine choisie")
S_AMOUNT = len(PARAMS)
for _i in range(1, N_WIRES + 1):
    _add(f"synth.amount{_i}", f"Force {_i}", -1, 1, 0.0, unit="+%", help="De combien, et dans quel sens")
S_END = len(PARAMS) - 1  # le dernier réglage d'un synthé

# --- Effets et général --------------------------------------------------------------------------
F_DDIV = _add("fx.ddiv", "Temps", 0, 4, 2, "int", choices=("1/16", "1/8", "1/8.", "1/4", "1/4."))
F_DFB = _add("fx.dfb", "Retour", 0, 0.95, 0.45, unit="%")
F_DTONE = _add("fx.dtone", "Couleur", 300, 12000, 3200, "log", "Hz")
F_RTIME = _add("fx.rtime", "Durée", 0.2, 10, 1.6, "log", "s")
F_RTONE = _add("fx.rtone", "Couleur", 500, 14000, 5000, "log", "Hz")
F_DUCK = _add("fx.duck", "Pompe", 0, 1, 0.25, unit="%",
              help="Le kick creuse le volume de la basse, du synthé et des effets")
F_DRIVE = _add("fx.drive", "Chaleur", 0, 1, 0.15, unit="%", help="Saturation générale")
F_MASTER = _add("fx.master", "Volume", 0, 1, 0.75, unit="%")
F_COMP = _add("fx.comp", "Colle", 0, 1, 0.0, unit="%", help="Compresseur général : il resserre le mélange et le fait respirer avec le kick")
F_PHRATE = _add("fx.phrate", "Phaser", 0.03, 8, 0.2, "log", "Hz", help="La vitesse du phaser ; sa force se règle par piste, dans Mixage")
G_TEMPO = _add("tempo", "Tempo", 40, 220, 126, "int", "bpm")
G_SWING = _add("swing", "Swing", 0, 0.5, 0.0, unit="%")

# --- La seconde basse et le second synthé -------------------------------------------------------
# Les mêmes réglages dans le même ordre, OFF2 cases plus loin. Leur son de départ complète celui des
# premiers : une basse ronde et courte, et un synthé en nappe.
OFF2 = len(PARAMS) - B_WAVE
_SECOND = {
    "bass.wave": 1, "bass.cutoff": 520, "bass.reso": 0.30, "bass.env": 0.35, "bass.decay": 0.18, "bass.accent": 0.4,
    "bass.drive": 0.12, "bass.level": 0.52, "bass.delay": 0.0,
    "synth.voices": 1, "synth.width": 0.7, "synth.chorus": 0.35, "synth.aa": 0.22, "synth.ar": 0.9, "synth.as": 0.8,
    "synth.cutoff": 1300, "synth.env": 0.12, "synth.reso": 0.15, "synth.sub": 0.08, "synth.gate": 1.0,
    "synth.level": 0.46, "synth.delay": 0.10, "synth.reverb": 0.42,
}
for _q in PARAMS[B_WAVE:S_END + 1]:
    _add(_q.key.replace(".", "2.", 1), _q.french, _q.lo, _q.hi, _SECOND.get(_q.key, _q.default), _q.curve, _q.unit,
         _q.choices.raw, _q.hint)

# --- Seize pads pour les sons importés, toujours dans le même ordre ------------------------------
N_PADS = 16
(A_TUNE, A_START, A_END, A_DECAY, A_CUT, A_LEVEL, A_PAN, A_DELAY, A_REVERB, A_MODE, A_GROUP) = range(11)
PAD_STRIDE = 11
PAD0 = len(PARAMS)
HIT, GATED, LOOPED = range(3)
for _i in range(1, N_PADS + 1):
    _add(f"pad{_i}.tune", "Accord", -24, 24, 0, unit="dt", help="Plus aigu, le son va aussi plus vite")
    _add(f"pad{_i}.start", "Début", 0, 1, 0, unit="%", help="Où commence le son")
    _add(f"pad{_i}.end", "Fin", 0, 1, 1, unit="%", help="Où il s'arrête")
    _add(f"pad{_i}.decay", "Durée", 0.02, 30, 30, "log", "s", help="Le son s'éteint sur cette durée ; au maximum, il reste entier")
    _add(f"pad{_i}.cutoff", "Filtre", 60, 20000, 20000, "log", "Hz", help="Retire les aigus ; au maximum, rien n'est filtré")
    _add(f"pad{_i}.level", "Niveau", 0, 1, 0.75, unit="%")
    _add(f"pad{_i}.pan", "Côté", -1, 1, 0, unit="+%", help="À gauche ou à droite")
    _add(f"pad{_i}.delay", "Écho", 0, 1, 0.0, unit="%")
    _add(f"pad{_i}.reverb", "Réverb", 0, 1, 0.0, unit="%")
    _add(f"pad{_i}.mode", "Lecture", 0, 2, 0, "int", choices=("Coup", "Tenu", "Boucle"),
         help="Coup : joué en entier. Tenu : tant que le pad est enfoncé. Boucle : pareil, en tournant")
    _add(f"pad{_i}.group", "Groupe", 0, 4, 0, "int", choices=("Aucun", "1", "2", "3", "4"),
         help="Dans un même groupe, un pad coupe les autres, comme un charley fermé coupe l'ouvert")

# --- Pistes coupées : les voix de batterie, les quatre lignes mélodiques, puis les pads ensemble --
TRACKS = (*DRUMS, "bass", "synth", "bass2", "synth2", "pads")
TRACK_LABELS = DRUM_LABELS + ("Basse", "Synthé", "Basse 2", "Synthé 2", "Pads")  # noqa: RUF005 (reste un Words)
N_TRACKS = len(TRACKS)
T_BASS, T_SYNTH, T_BASS2, T_SYNTH2, T_PADS = range(N_DRUMS, N_TRACKS)
BASSES, SYNTHS = (T_BASS, T_BASS2), (T_SYNTH, T_SYNTH2)
# Un export en pistes séparées : celles de la table, puis ce que renvoient l'écho et la réverb
STEM_LABELS = TRACK_LABELS + ("Écho", "Réverb")  # noqa: RUF005 (reste un Words)
N_STEMS = len(STEM_LABELS)
T_ECHO, T_REVERB = N_TRACKS, N_TRACKS + 1
# Dans un motif, chaque pad a sa propre rangée, à partir de T_PADS
ROWS = TRACKS[:T_PADS] + tuple(f"pad{i}" for i in range(1, N_PADS + 1))
N_ROWS = len(ROWS)

# --- Le fondu de chaque ligne mélodique vers son second son (0 : le premier, 1 : le second) --------
LINES = (T_BASS, T_SYNTH, T_BASS2, T_SYNTH2)
MORPH0 = len(PARAMS)
for _t in LINES:
    _add(f"{TRACKS[_t]}.morph", "Fondu", 0, 1, 0.0, unit="%", help="Passe d'un son à l'autre, tous les boutons à la fois")
# Les quatre gros boutons : chacun en pousse plusieurs à la fois, qui restent où ils sont quand il est à zéro
N_MACROS = 4
MACRO0 = len(PARAMS)
for _i in range(1, N_MACROS + 1):
    _add(f"macro{_i}", f"Macro {_i}", 0, 1, 0.0, unit="%", help="Pousse d'un coup tous les boutons que tu lui as liés")

# --- La table de mixage : une tranche par piste, neutre au départ ----------------------------------
M_PAN, M_LOW, M_MID, M_HIGH, M_PHASER = range(5)
MIX_STRIDE = 5
MIX_DB = 15
MIX0 = len(PARAMS)
for _name in TRACKS:
    _add(f"{_name}.pan", "Côté", -1, 1, 0.0, unit="+%", help="À gauche ou à droite")
    _add(f"{_name}.low", "Graves", -MIX_DB, MIX_DB, 0.0, unit="dB", help="Sous 120 Hz environ")
    _add(f"{_name}.mid", "Médiums", -MIX_DB, MIX_DB, 0.0, unit="dB", help="Autour de 900 Hz")
    _add(f"{_name}.high", "Aigus", -MIX_DB, MIX_DB, 0.0, unit="dB", help="Au-dessus de 5 kHz environ")
    _add(f"{_name}.phaser", "Phaser", 0, 1, 0.0, unit="%", help="Des creux qui balaient le son ; leur vitesse est dans les effets")

# La suite de chaque tranche, dans l'ordre où le son la traverse. Tout est neutre au départ, et les fréquences de
# l'égaliseur
# partent de celles qu'il a toujours eues.
(MX_CUT, MX_SAT, MX_LOWF, MX_MIDF, MX_MIDQ, MX_HIGHF, MX_COMP, MX_CATT, MX_CREL, MX_PUMP) = range(10)
RACK_STRIDE = 10
RACK0 = len(PARAMS)
for _name in TRACKS:
    _add(f"{_name}.cut", "Coupe-bas", 20, 800, 20, "log", "Hz", help="Retire tout ce qui est plus grave ; à 20 Hz, rien n'est coupé")
    _add(f"{_name}.sat", "Saturation", 0, 1, 0.0, unit="%", help="Épaissit puis écrase la piste, avant l'égaliseur : il peut donc creuser ce qui agresse")
    _add(f"{_name}.lowf", "Graves à", 40, 400, 120, "log", "Hz", help="Sous quelle fréquence agit le bouton Graves")
    _add(f"{_name}.midf", "Médiums à", 150, 8000, 900, "log", "Hz", help="Autour de quelle fréquence agit le bouton Médiums")
    _add(f"{_name}.midq", "Finesse", 0.4, 12, 1.0, "log", help="Plus fin, le bouton Médiums ne touche qu'une petite zone : de quoi enlever un son qui crie")
    _add(f"{_name}.highf", "Aigus à", 1500, 14000, 5000, "log", "Hz", help="Au-dessus de quelle fréquence agit le bouton Aigus")
    _add(f"{_name}.comp", "Compression", 0, 1, 0.0, unit="%", help="Rapproche les sons faibles des sons forts ; le volume est rattrapé tout seul")
    _add(f"{_name}.catt", "Attaque", 0.001, 0.08, 0.010, "log", "s", help="Le temps laissé au coup avant que la compression le retienne : plus long, ça claque")
    _add(f"{_name}.crel", "Retour§compression", 0.02, 0.8, 0.12, "log", "s", help="Le temps que met la compression à lâcher : court, la piste respire vite")
    _own = _name in ("bass", "synth", "bass2", "synth2")
    _add(f"{_name}.pump", "Pompe", -1 if _own else 0, 1, 0.0, unit="+%" if _own else "%",
         help="Plus ou moins que la pompe générale : ce que le kick creuse dans cette piste" if _own else
         "Le kick n'a pas de pompe : c'est lui qui creuse les autres" if _name == "kick" else "Ce que le kick creuse dans cette piste ; la pompe générale ne la touche pas")

# --- La suite du kick : neutre au départ, comme la table ----------------------------------------------
KICK0 = len(PARAMS)
(KK_DROP, KK_FALL, KK_CLICK, KK_HOLD, KK_GRIT) = range(5)
KICK_FALL = 0.045
_add("kick.drop", "Plongeon", 0, 4, 1.0, unit="%", help="De combien la hauteur tombe au début du coup : à zéro, un grave pur ; à fond, un coup de poing")
_add("kick.fall", "Chute", 0.01, 0.3, KICK_FALL, "log", "s", help="Le temps que met la hauteur à tomber : court, ça claque ; long, ça fait « piou »")
_add("kick.click", "Clic", 0, 3, 1.0, unit="%", help="Le petit bruit sec de la batte : c'est lui qu'on entend sur de petites enceintes")
_add("kick.hold", "Tenue", 0, 0.25, 0.0, unit="s", help="Le grave reste entier pendant ce temps avant de s'éteindre : un kick plus lourd")
_add("kick.grit", "Grain", 0, 1, 0.0, unit="%", help="Sature le kick lui-même : épais, puis dur, jusqu'au hardcore")
KICK_END = len(PARAMS)

# Le moteur du morceau. Un projet d'avant n'a pas ce réglage : il garde donc celui avec lequel il a été fait
G_FINE = _add("moteur", "Moteur", 0, 1, 0, "int", choices=("D'origine", "Affiné"),
              help="Affiné : des aigus plus propres, une réverb plus dense et en stéréo, des crêtes entières à l'export")

# --- Le sol ---------------------------------------------------------------------------------------------
# Changer de sol déplace les lignes qui le suivent d'autant de degrés, sans sortir de la gamme ; les autres tiennent
# leur note. En mineur harmonique, le sol marche sur la gamme naturelle : la note sensible ne porte pas d'accord.
# Il faut donc que le moteur connaisse la tonalité. -1 : personne ne l'a choisie, elle se devine.
SEVENS = ((0, 2, 3, 5, 7, 8, 10), (0, 2, 3, 5, 7, 9, 10), (0, 1, 3, 5, 7, 8, 10), (0, 2, 3, 5, 7, 8, 10),
          (0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10), (0, 2, 3, 5, 7, 8, 10))  # voir scales.SCALES
KEY_TONIC = _add("key.tonic", "Tonique", -1, 11, -1, "int")
KEY_SCALE = _add("key.scale", "Gamme", 0, len(SEVENS) - 1, 0, "int")
G_FOLLOW = len(PARAMS)  # une par ligne mélodique, dans l'ordre de LINES
for _t in LINES:
    _add(f"{TRACKS[_t]}.follow", "Suit le sol", 0, 1, 1 if _t in BASSES else 0, "int", choices=("Non", "Oui"))

# --- La scène dans un morceau ---------------------------------------------------------------------------
# En jouant, elle se tient à la main (C_HOLD, C_SWEEP...). Ces réglages-ci n'ont pas de bouton : ils ne servent qu'à
# un morceau, qui les fait bouger comme les autres. Leur position s'ajoute à ce que fait la main.
ST_STUTTER = _add("stage.stutter", "Bégaie", 0, 4, 0, "int", choices=("Non", "1/4", "1/8", "1/16", "1/32"))
ST_BRAKE = _add("stage.brake", "Frein", 0, 1, 0, "int", choices=("Non", "Oui"))
ST_THROW = _add("stage.throw", "Tout dans l'écho", 0, 1, 0, "int", choices=("Non", "Oui"))
ST_THIN = _add("stage.thin", "Sans graves", 0, 1, 0, "int", choices=("Non", "Oui"))
ST_HUSH = _add("stage.hush", "Silence", 0, 1, 0, "int", choices=("Non", "Oui"))
ST_SWEEP = _add("stage.sweep", "Filtre général", -1, 1, 0.0, unit="+%")
ST_RES = _add("stage.res", "Réso générale", 0, 1, 0.0, unit="%")
ST_SHIFT = len(PARAMS)  # une par ligne mélodique, dans l'ordre de LINES
for _t in LINES:
    _add(f"{TRACKS[_t]}.shift", "Transposition", -36, 36, 0, "int", unit="dt")
ST_GROUND = _add("stage.ground", "Le sol", -7, 7, 0, "int", unit="deg")
ST_END = len(PARAMS)

MUTE0 = len(PARAMS)
for _name in TRACKS:
    _add(f"{_name}.mute", "Muet", 0, 1, 0, "int", choices=("Non", "Oui"))

N_PARAMS = len(PARAMS)
# fmt: on


def track_of(row: int) -> int:
    """La piste (donc la coupure) d'une rangée de motif."""
    return min(row, T_PADS)


def owner_of(index: int) -> int:
    """La piste à qui est un réglage, ou -1 s'il vaut pour toutes."""
    name = PARAMS[index].key.split(".")[0]
    if name in TRACKS:
        return TRACKS.index(name)
    return T_PADS if name.startswith("pad") else -1


def lockable(row: int) -> range | tuple:
    """Les réglages qu'un pas de cette rangée peut avoir à lui."""
    if row == 0:
        return (*range(DRUM0, DRUM0 + D_STRIDE), *range(KICK0, KICK_END))
    if row < N_DRUMS:
        return range(DRUM0 + row * D_STRIDE, DRUM0 + (row + 1) * D_STRIDE)
    if row >= T_PADS:
        base = PAD0 + (row - T_PADS) * PAD_STRIDE
        return range(base, base + A_MODE)
    if row in BASSES:
        return range(B_WAVE + offset(row), S_WAVE1 + offset(row))
    return tuple(
        i + offset(row) for i in (*range(S_WAVE1, S_VOICES), *range(S_KNOBS, S_FROM), *range(S_AMOUNT, S_END + 1))
    )


def level_of(track: int) -> int | None:
    """Le bouton Niveau d'une piste ; les pads ont chacun le leur."""
    if track < N_DRUMS:
        return DRUM0 + track * D_STRIDE + D_LEVEL
    return None if track == T_PADS else (B_LEVEL if track in BASSES else S_LEVEL) + offset(track)


def morph_of(track: int) -> int:
    """Le bouton Fondu d'une ligne mélodique."""
    return MORPH0 + track - N_DRUMS


def can_link(index: int) -> bool:
    """Un gros bouton pousse tout ce qui se tourne, sauf lui-même et ses voisins ; pas ce qui se choisit."""
    return (
        index < ST_STUTTER
        and PARAMS[index].curve != "int"
        and not MACRO0 <= index < MACRO0 + N_MACROS
        and index != G_SWING
    )


def knobs_of(track: int, machine: int) -> tuple[int, ...]:
    """Les cinq boutons que « Bouton 1 à 5 » désigne sur ce synthé, dans l'ordre."""
    if machine == 0:
        return tuple(i + offset(track) for i in (S_SEMI, S_FINE, S_PW, S_LEV1, S_LEV2))
    first = S_KNOBS + N_KNOBS * (machine - 1) + offset(track)
    return tuple(range(first, first + N_KNOBS))


def settings_of(track: int) -> range:
    """Tous les réglages d'une ligne mélodique : son « son »."""
    first, last = (B_WAVE, B_REVERB) if track in BASSES else (S_WAVE1, S_END)
    return range(first + offset(track), last + offset(track) + 1)


def offset(track: int) -> int:
    """À ajouter à un réglage B_ ou S_ pour obtenir celui de cette piste."""
    return OFF2 if track in (T_BASS2, T_SYNTH2) else 0


# Les tableaux qui suivent sont alignés à la main.
# fmt: off
# --- Motifs -------------------------------------------------------------------------------------
N_PATTERNS = 64
N_GROUP = 8      # les motifs affichés à la fois
N_STEPS = 16    # les pas d'une mesure, et d'une page à l'écran
MAX_STEPS = 64  # les pas d'un motif
N_PAGES = MAX_STEPS // N_STEPS
# Champs d'un pas : force (0 rien, 1 normal, 2 accent), note MIDI, liaison vers le pas suivant
# puis les autres notes d'un accord (0 : aucune), que seul un synthé en Poly joue
P_VEL, P_NOTE, P_TIE, P_MORE = range(4)
MAX_NOTES = 4
# La suite vaut zéro quand le pas n'a rien de spécial :
# chance de jouer (0 toujours, 1 à 99 en %, 100 + n : une fois sur n), nombre de coups dans le pas,
# décalage en centièmes de pas (négatif : en avance)
P_ODDS, P_ROLL, P_SHIFT = range(P_MORE + MAX_NOTES - 1, P_MORE + MAX_NOTES + 2)
# longueur de la boucle de la rangée, écrite dans son premier pas seulement (0 : une mesure)
P_LEN = P_SHIFT + 1
# les réglages propres à ce pas : index du réglage + 1, puis sa position de 0 à LOCK_ONE
P_LOCK = P_LEN + 1
MAX_LOCKS = 4
LOCK_ONE = 10000
N_FIELDS = P_LOCK + 2 * MAX_LOCKS
ROLLS = (1, 2, 3, 4, 6, 8)
MAX_SHIFT = 50

# --- Morceau ------------------------------------------------------------------------------------
MAX_BARS = 256
MAX_POINTS = 2048  # par bouton : huit par mesure dans le plus long morceau

# --- Gestes bouclés : le mouvement d'un bouton, rejoué à chaque tour d'un motif -------------------
N_MOVES = 16   # par motif
MOVE_RES = 4   # valeurs par pas
MOVE_CELLS = MAX_STEPS * MOVE_RES

# --- Commandes de l'interface vers le moteur (entiers) ------------------------------------------
C_PLAY, C_PATTERN, C_EVENTS, C_RESET = range(4)
# Le morceau : 1 pour le jouer, mesure de départ, demande de saut, boucle (de A à B exclue), banque à lire
C_SONG, C_BAR, C_SEEK, C_LOOP, C_LOOPA, C_LOOPB, C_BANK = range(4, 11)
# Répétition des pads tenus (en pas, 0 : aucune) et métronome
C_REPEAT, C_CLICK = 11, 12
# La scène, jamais enregistrée : quand change le motif (0 à la mesure, 1 quand il a fini son tour),
# effets tenus (un bit chacun), filtre général (-1000 à 1000, 0 : rien) et sa résonance (0 à 1000)
C_LAUNCH, C_HOLD, C_SWEEP, C_RES = range(13, 17)
C_MUTES = 17  # une case par piste, appliquée à la prochaine mesure : 0 rien, 1 rétablir, 2 couper
# Boucle de pas : les pas tenus (deux fois 32 bits) et les rangées qui ne jouent plus qu'eux (un bit chacune)
C_STEPS = C_MUTES + N_TRACKS
C_STEPROWS = C_STEPS + 2
# Transposition des quatre lignes mélodiques, en demi-tons ; et celle qui attend la barre (0 rien, sinon SOON +
# demi-tons)
C_SHIFT = C_STEPROWS + 1
C_SHIFTS = C_SHIFT + 4
SOON = 1000
# Les notes venues d'un clavier MIDI ont leur propre file, rangée dans `EV` à la suite de celle de la main
C_MIDI = C_SHIFTS + 4
C_BEND = C_MIDI + 1  # la molette de hauteur de chaque ligne mélodique, en centièmes de demi-ton
C_RAW = C_BEND + 4  # hors ligne : laisser passer les crêtes entières, que la finition retiendra mieux
C_QUICK = C_RAW + 1  # le saut demandé n'attend pas la barre : avance et retour rapides
C_GROUND = C_QUICK + 1  # le sol que tient la main : SOON + ses degrés, ou 0 si elle ne tient rien
C_GROUNDS = C_GROUND + 1  # et celui qui attend la barre ; FREED : elle le lâchera
FREED = 1
# Le motif que chaque piste joue à part (son numéro + 1), ou 0 si elle suit les autres. Il prend la main à la barre
C_ALONE = C_GROUNDS + 1
N_CTL = C_ALONE + N_TRACKS
STAGE = Words("Bégaie 1/4", "Bégaie 1/8", "Bégaie 1/16", "Bégaie 1/32", "Frein", "Écho", "Sans graves", "Silence")
H_BEAT, H_HALF, H_QUARTER, H_EIGHTH, H_BRAKE, H_THROW, H_THIN, H_HUSH = (1 << _i for _i in range(8))
# File d'événements joués à la main : (rangée, note, force ; force 0 = relâcher)
N_EVENTS = 256

# --- État du moteur vers l'interface (flottants) ------------------------------------------------
X_STEP, X_PATTERN, X_PEAKL, X_PEAKR, X_LOAD, X_XRUNS, X_BEAT, X_READY, X_RATE, X_FAULTS = range(10)
X_POS, X_BANK = 10, 11  # position dans le morceau (en mesures), banque que le son est en train de lire
X_CLOCK = 12  # pas joués depuis le départ, fraction comprise (-1 à l'arrêt)
X_AT = 13     # le pas en cours, compté depuis le début du motif (-1 à l'arrêt)
X_ORIGIN = 14  # à quel pas depuis le départ ce motif a commencé
X_TURN = 15   # le pas que joue la boucle de pas (-1 : elle ne tourne pas)
X_TRIG0 = 16  # un compteur de déclenchements par rangée
X_LEVEL0 = X_TRIG0 + N_ROWS  # la crête de chaque piste, après la table de mixage
X_SQUEEZE = X_LEVEL0 + N_TRACKS  # ce que retient le compresseur général, en dB
X_HELD0 = X_SQUEEZE + 1          # et celui de chaque piste
X_LOGGED = X_HELD0 + N_TRACKS    # combien de lignes le moteur a écrites dans son journal
X_GROUND = X_LOGGED + 1          # le sol qu'on entend, en degrés
X_ALONE = X_GROUND + 1           # le motif que chaque piste joue à part (son numéro + 1), ou 0
X_FROM = X_ALONE + N_TRACKS      # et à quel pas depuis le départ elle l'a commencé
N_STATUS = X_FROM + N_TRACKS

# --- Le journal ---------------------------------------------------------------------------------
# Ce que le moteur note en jouant, pour la mémoire du jeu : quand (en pas depuis le départ, -1 à l'arrêt), quoi, puis
# trois nombres. LOG_STEP : motif, pas du motif, et la page de `CELLS` où sont les pas que chaque rangée a lus.
# LOG_KNOB : réglage, valeur. LOG_STAGE : lequel (LS_...), valeur. LOG_NOTE : rangée, note, force (0 : relâchée),
# plus LOG_AGAIN si c'est la répétition d'une note tenue. LOG_SONG : un pas joué par le morceau, et non par la main.
# LOG_ALONE : une piste, le motif qu'elle joue à part (son numéro + 1 ; 0 : elle suit les autres), et le pas où elle en est.
LOG_START, LOG_STOP, LOG_STEP, LOG_SONG, LOG_KNOB, LOG_STAGE, LOG_NOTE, LOG_ALONE = range(8)
LS_HOLD, LS_SWEEP, LS_RES, LS_SHIFT = range(4)
LS_GROUND = LS_SHIFT + 4  # celui qu'on entend, que la main le tienne ou qu'il tourne en boucle
N_STAGED = LS_GROUND + 1
LOG_AGAIN = 8
N_LOG, LOG_FIELDS = 8192, 5
N_CELLS = 512  # en pas : une minute de retard possible

# --- Le MIDI ------------------------------------------------------------------------------------
# Ce que le moteur dit aux machines branchées : quand, quoi, rangée (-1 : toutes), note, force (0 : relâcher),
# et 1 si le son est un coup, sans fin à attendre. Pour l'horloge, `note` est la durée d'un pas.
SAY_NOTE, SAY_START, SAY_STOP, SAY_CLOCK, SAY_HUSH = range(5)
N_SAY, SAY_FIELDS = 512, 6
# Ce que les claviers branchés ont fait, pour l'interface : quand, appareil, quoi, canal, numéro, valeur, rangée, notes
HEAR_ON, HEAR_OFF, HEAR_CC, HEAR_BEND = range(4)
N_HEAR, HEAR_FIELDS = 512, 7 + MAX_NOTES
N_DEVICES = 8  # appareils branchés à la fois
# Combien de lignes ont été écrites dans chacune de ces deux files, et si l'on suit l'horloge d'une autre machine
K_SAID, K_HEARD, K_FOLLOW = range(3)
# L'horloge d'une autre machine : (deux compteurs égaux quand la ligne est complète) à tel instant, elle en était à
# tel pas, chaque pas dure tant de secondes, elle joue ou non, et combien de fois elle est partie
Y_OPEN, Y_WHEN, Y_AT, Y_STEP, Y_RUN, Y_STARTS, Y_SHUT = range(7)

# --- Noms complets ------------------------------------------------------------------------------
_FULL = WordMap({
    "fx.ddiv": "Écho Temps", "fx.dfb": "Écho Retour", "fx.dtone": "Écho Couleur", "fx.rtime": "Réverb Durée",
    "fx.rtone": "Réverb Couleur", "fx.phrate": "Phaser Vitesse",
    # ceux d'un synthé : son nom vient devant
    "synth.wave1": "Onde 1", "synth.wave2": "Onde 2", "synth.ftype": "Type filtre", "synth.lrate": "LFO Vitesse", "synth.lcut": "LFO Filtre",
    "synth.lpit": "LFO Hauteur", "synth.lpw": "LFO Largeur", "synth.lshape": "LFO Forme", "synth.lsync": "LFO Calage",
    "synth.lvol": "LFO Volume", "synth.arate": "Arpège Pas", "synth.aoct": "Arpège Octaves", "synth.lrate2": "Ondulation 2 Vitesse",
    "synth.lshape2": "Ondulation 2 Forme", "synth.lsync2": "Ondulation 2 Calage", "synth.a3": "Contour 3 Montée", "synth.d3": "Contour 3 Descente",
    **{f"synth.f{k}": f"Filtre {k.upper()}" for k in "adsr"},
    **{f"synth.a{k}": f"Volume {k.upper()}" for k in "adsr"},
})
# fmt: on


def full_name(index: int) -> str:
    """Le nom d'un bouton hors de son panneau : « Synthé Coupure », « Kick Niveau »..."""
    q = PARAMS[index]
    owner = q.key.split(".")[0]
    if owner.startswith("pad"):
        return f"Pad {owner[3:]} {q.label}"
    name, first = (
        q.label,
        PARAMS[index - offset(T_SYNTH2)] if owner == "synth2" and index <= S_END + offset(T_SYNTH2) else q,
    )
    if first.key in _FULL:
        name = _FULL[first.key]
    elif S_KNOBS <= first.index < S_LRATE2:
        name = f"{MACHINES[1 + (first.index - S_KNOBS) // N_KNOBS]} {q.label}"
    return f"{TRACK_LABELS[TRACKS.index(owner)]} {name}" if owner in TRACKS else name
