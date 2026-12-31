"""« Premières braises » : le morceau qui vient avec Braise, et un exemple de composition par script.

    uv run python demos/premieres_braises.py

126 BPM, do dièse phrygien. Une 303 presque fermée couve sous une grosse caisse sèche. Cinq notes pincées tournent sur quatre
mesures et butent sur le ré, le demi-ton du phrygien, sans jamais s'y reposer. Une pause laisse la nappe seule ; puis la 303 s'ouvre.

Le morceau montre un peu de tout : les deux basses, les deux synthés, des pads faits par calcul, un fondu vers un second son, des
mouvements de boutons et des coupures. Il est dans le domaine public (CC0) : reprends-le, casse-le, garde ce qui te plaît.
"""

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

from atelier import AH, OH, Morceau, boom, click, publish, rise, whisper

from braise.params import T_BASS, T_BASS2, T_SYNTH, T_SYNTH2

TEMPO = 126
BAR = 240 / TEMPO
KICK, OPEN = "X...X...X...X...", "..X...X...X...X."
FIRST = {T_BASS: "Acide", T_BASS2: "Grave pure", T_SYNTH: "Pincé", T_SYNTH2: "Eaux noires"}

# --- la partition ---------------------------------------------------------------------------------
ACID = ("37 . 37 49! . 37 . 38~ 37 . 44! . 37 . 40 .", "37 . 37 49! . 37 . 38~ 37 . 47! 44 . 37 . 35")
WILD = ("37 37 49! 37 . 38~ 37 49! . 37 44! . 37 50~ 49! 37", "37 37 49! 37 . 38~ 37 52! . 37 44! 47~ 49! . 38~ 37")
LOW = ". . {0} . . . {0} . . . {0} . . . {0} {0}"
ROOTS = (25, 25, 26, 25)
PINCH = ("56 . . 61! . . 59 . . . 56 . . . . .", "56 . . 61! . . 64 . . . 62 . . . . .",
         "57 . . 62! . . 59 . . . 57 . . . . .", "56 . . 61! . . 59 . . . 52 . . . 50 .")
CHORDS = ((49, 56, 59, 64), (49, 56, 59, 64), (50, 57, 61, 64), (49, 56, 61, 64))

SOUND = {
    "tempo": TEMPO, "swing": 0.05, "moteur": 1,
    "kick.tune": 1, "kick.decay": 0.34, "kick.tone": 0.42, "kick.level": 0.80, "clap.level": 0.62, "clap.reverb": 0.2,
    "hat.level": 0.56, "hat.decay": 0.03, "openhat.level": 0.58, "openhat.decay": 0.16, "rim.level": 0.44, "rim.delay": 0.35, "rim.pan": 0.35,
    "bass.level": 0.66, "bass.delay": 0.14, "bass.pump": 0.25, "bass2.level": 0.56, "bass2.pump": 0.3,
    "synth.level": 0.52, "synth.delay": 0.42, "synth.reverb": 0.3, "synth.low": -5, "synth2.level": 0.46, "synth2.reverb": 0.45, "synth2.low": -6,
    "pad1.level": 0.42, "pad1.delay": 0.3, "pad1.pan": -0.35, "pad2.level": 0.40, "pad2.reverb": 0.4, "pad2.delay": 0.35,
    "pad3.level": 0.50, "pad4.level": 0.62,
    "fx.ddiv": 2, "fx.dfb": 0.46, "fx.dtone": 2600, "fx.rtime": 3.2, "fx.rtone": 3800, "fx.duck": 0.5, "fx.drive": 0.14, "fx.comp": 0.3,
}


def premieres_braises():
    """Quatre mesures qui tournent : calmes (1 à 4), en pause (5 à 8), puis ouvertes (9 à 12)."""
    m = Morceau("Sec", FIRST, SOUND, {T_SYNTH: "Corde de fer"}, {T_SYNTH: 0.58})
    for i in range(4):
        for motif, line in ((1 + i, ACID), (5 + i, ACID), (9 + i, WILD)):
            m.drums(motif, kick=KICK, clap="....x.......x...", hat="x.xxx.xxx.xxx.xx", openhat=OPEN, rim=("...x......x.....", "......x......x..")[i % 2])
            m.line(motif, T_BASS, line[i % 2])
            m.line(motif, T_BASS2, LOW.format(ROOTS[i]))
            m.line(motif, T_SYNTH, PINCH[i])
            m.chord(motif, T_SYNTH2, CHORDS[i])
            m.hits(motif, p1=("..........x..x..", ".......x........")[i % 2])
        if i == 1:
            m.hits(1 + i, p2="............x..."), m.hits(5 + i, p2="............x...")
    m.copy(7, 13), m.hits(13, p3="X...............")  # la montée dure deux mesures
    m.copy(9, 14), m.hits(14, p4="X...............")
    m.copy(4, 15), m.drums(15, kick="X...X...X.......", tom="..........x..x.x")
    calm, still, wild = [1, 2, 3, 4], [5, 6, 7, 8], [9, 10, 11, 12]
    form = [(8, calm), (8, calm), (8, calm), (15, calm), (1, [15]), (6, still), (1, [13]), (1, [8]), (1, [14]), (15, [10, 11, 12, 9]), (8, wild), (8, calm)]
    m.arrange(form, {
        "bass.cutoff": [(8, 110), (24, 260), (39, 420), (40, 150), (47.9, 700), (48, 420), (63, 1500), (71, 1900), (72, 320), (80, 90)],
        "bass.reso": [(8, 0.45), (24, 0.62), (48, 0.68), (63, 0.80), (72, 0.60)],
        "synth.cutoff": [(16, 260), (39, 900), (40, 420), (47.9, 1800), (48, 800), (71, 1700), (80, 240)],
        "synth.level": [(16, 0.0), (20, 0.42), (39, 0.54), (72, 0.54), (80, 0.0)],
        "synth.morph": [(40, 0.0), (47.9, 1.0), (72, 1.0), (80, 0.3)],
        "synth2.cutoff": [(24, 200), (39, 420), (40, 360), (47.9, 1500), (48, 380), (71, 800), (80, 200)],
        "synth2.level": [(24, 0.0), (32, 0.36), (40, 0.48), (47.9, 0.60), (48, 0.34), (72, 0.38), (80, 0.0)],
        "fx.dfb": [(40, 0.46), (47.5, 0.66), (48, 0.46)],
    }, {
        "kick": [(40, 48)], "hat": [(0, 4), (40, 48), (76, 80)], "openhat": [(0, 16), (40, 48), (72, 80)], "clap": [(0, 24), (40, 48), (76, 80)],
        "rim": [(40, 48)], "bass": [(0, 8), (40, 44)], "bass2": [(0, 8), (40, 48), (76, 80)], "synth": [(0, 16)], "synth2": [(0, 24)],
    })
    rng = np.random.default_rng(TEMPO)
    m.load({"Bois": click(rng), "Murmure": whisper((OH, AH), 1.2, rng), "Montée": rise(2 * BAR, rng), "Impact": boom(rng)})
    return m.parts


if __name__ == "__main__":
    publish("Premières braises", premieres_braises)
