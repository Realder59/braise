"""Le moteur sonore, compilé en code machine par Numba.

Tout le son est calculé ici, sans aucun échantillon enregistré, hormis les sons importés sur les pads. `render` est la
seule entrée : elle avance le séquenceur, déclenche les voix à l'échantillon près et remplit la sortie stéréo. Aucune
fonction n'alloue de mémoire ni ne prend le verrou de Python (nogil).
"""

from __future__ import annotations

import math
from collections import namedtuple

import numpy as np
from numba import njit

from . import params as p
from .bricks import _J, TAU, _noise, _osc4, _square4, _svf, _wrap
from .machines import MODES, Q_OWN, Q_SIZE, _essaim, _ferraille, _givre, _gorge, _maree, _roam, tides

# isort: off
# fmt: off
from .params import (
    A_CUT, A_DECAY, A_DELAY, A_END, A_GROUP, A_LEVEL, A_MODE, A_PAN, A_REVERB, A_START, A_TUNE, B_ACC, B_CUT, B_DEC,
    B_DELAY, B_DRIVE, B_ENV, B_LEVEL, B_RES, B_REVERB, B_TUNE, B_WAVE, C_BANK, C_BAR, C_BEND, C_CLICK, C_EVENTS,
    C_HOLD, C_LAUNCH, C_LOOP, C_LOOPA, C_LOOPB, C_MIDI, C_MUTES, C_PATTERN, C_PLAY, C_REPEAT, C_RES, C_RESET,
    C_SEEK, C_SHIFT, C_SHIFTS, C_SONG, C_STEPROWS, C_STEPS, C_SWEEP, DRUM0, D_DECAY, D_DELAY, D_LEVEL, D_REVERB,
    D_STRIDE, D_TONE, D_TUNE, F_DDIV, F_DFB, F_DRIVE, F_COMP, F_DTONE, F_DUCK, F_MASTER, F_PHRATE, F_RTIME, F_RTONE,
    G_SWING, G_TEMPO, HIT, H_BEAT, H_BRAKE, H_EIGHTH, H_HALF, H_HUSH, H_QUARTER, H_THIN, H_THROW, LOCK_ONE, LOOPED,
    MAX_LOCKS, MAX_NOTES, MAX_STEPS, MIX0, MIX_STRIDE, MORPH0, MOVE_RES, M_HIGH, M_LOW, M_MID, M_PHASER, MUTE0,
    MX_CATT, MX_COMP, MX_CREL, MX_CUT, MX_HIGHF, MX_LOWF, MX_MIDF, MX_MIDQ, MX_PUMP, MX_SAT, N_DRUMS, N_EVENTS,
    N_MOVES, N_PADS, N_SAY, N_PARAMS, N_PATTERNS, N_ROWS, N_STEPS, N_TRACKS, OFF2, PAD0, PAD_STRIDE, RACK0,
    RACK_STRIDE, P_LEN, P_LOCK, P_MORE, P_NOTE, P_ODDS, P_ROLL, P_SHIFT, P_TIE, P_VEL, SAY_CLOCK, SAY_FIELDS,
    SAY_HUSH, SAY_NOTE, SAY_START, SAY_STOP, SOON, S_AA, S_AD, S_AOCT, S_AR, S_ARATE, S_ARP, S_AS, S_BRUTE,
    S_CHORUS, S_CUT, S_DELAY, S_END, S_ENV, S_FA, S_FD, S_FINE, S_FR, S_FS, S_FTYPE, S_GATE, S_GLIDE, S_KEY, S_LCUT,
    S_LEV1, S_LEV2, S_LEVEL, S_LPIT, S_LPW, S_LRATE, S_LSHAPE, S_LSYNC, S_LVOL, S_NOISE, S_PW, S_RES, S_REVERB,
    S_SEMI, S_SUB, S_VOICES, S_WAVE1, S_WAVE2, S_WIDTH, T_BASS, T_PADS, T_SYNTH, X_AT, X_BANK, X_CLOCK, X_FAULTS,
    X_HELD0, X_LEVEL0, X_ORIGIN, X_PATTERN, X_PEAKL, X_PEAKR, X_POS, X_SQUEEZE, X_STEP, X_TRIG0, X_TURN, MACRO0,
    N_KNOBS, N_MACROS, N_WIRES, S_A3, S_AMOUNT, S_D3, S_FROM, S_KNOBS, S_LRATE2, S_LSHAPE2, S_LSYNC2, S_MACHINE,
    S_TO, C_QUICK, C_RAW, G_FINE, KICK0, KICK_FALL, KK_CLICK, KK_DROP, KK_FALL, KK_GRIT, KK_HOLD, N_STEMS, T_ECHO,
    T_REVERB, LOG_AGAIN, LOG_FIELDS, LOG_KNOB, LOG_NOTE, LOG_SONG, LOG_STAGE, LOG_START, LOG_STEP, LOG_STOP,
    LS_GROUND, LS_HOLD, LS_SHIFT, LS_SWEEP, N_CELLS, N_FIELDS, N_LOG, N_STAGED, ST_BRAKE, ST_RES, ST_SHIFT, ST_STUTTER,
    ST_GROUND, ST_SWEEP, X_LOGGED, X_GROUND, C_GROUND, C_GROUNDS, FREED, G_FOLLOW, KEY_SCALE, KEY_TONIC,
    C_ALONE, LOG_ALONE, X_ALONE, X_FROM,
)
# isort: on

SEVENS = np.array(p.SEVENS)

CHUNK = 16  # les réglages sont lissés tous les 16 échantillons

Mem = namedtuple("Mem", "V B S seq iseq tf ti pv pi held rng dl rv ap fx bus fir hist ch cho chord sm isint islog lo hi now "
                        "due early lock lockv jump stage ring cap lfo arp eq ph mix rack say bend sync quiet tap tapz was wet "
                        "sharp hall hallap hallz q scrap waves raw src lfo2 kept log cells seen staged wrote alone owner tape")
# Le morceau, en deux banques : mesures (motif, puis une coupure par piste), longueur, mouvements des
# boutons (nombre de points, points). `hold` : boutons tenus à la main ; `now` : valeurs jouées.
# Et les gestes bouclés de chaque motif : quel bouton (son index + 1), combien de valeurs, lesquelles.
# `goal` : le second son de chaque ligne mélodique, la position de chacun de ses boutons, ou -1.
# `link` : de combien chaque macro pousse chaque bouton, en part de sa course.
Score = namedtuple("Score", "bars size count points hold now movers laps moves goal link")
Kit = namedtuple("Kit", "data size")  # les sons importés, un par pad, à SOUND_RATE ; et leur longueur
SOUND_RATE = 48000.0

# Une voix de batterie : ses cases dans V[d]
V_ON, V_T, V_VEL, V_RES, V_LAST, V_CHOKE = range(6)
V_PH = 6     # phases (6..11)
V_F = 12     # états de filtres (12..19)
_PAN = np.array([0.0, 0.0, 0.18, 0.28, -0.28, -0.22, 0.35, -0.35])
_METAL = np.array([213.0, 317.0, 386.0, 509.0, 571.0, 823.0])

# Les lignes mélodiques vont par paires : k vaut 0 pour la première basse et le premier synthé, 1 pour
# les seconds ; t = 0, 1, 2, 3 pour basse, synthé, basse 2, synthé 2. Leurs réglages sont lus dans une
# fenêtre du tableau général, décalée de k * OFF2.
F_GATE, F_AGE, F_PHASE = range(3)        # tf[t] : durée restante de la note, âge des voix, onde du chorus
# ti[t] : liaison en cours, accords, écriture du chorus, filtre, transposition, arpège, sol
J_TIE, J_POLY, J_CW, J_HP, J_SHIFT, J_ARP, J_GROUND = range(7)
# lfo[k] : valeur de l'instant, valeur tirée au hasard, volume qu'il donne au synthé
L_VALUE, L_DRAWN, L_GAIN = range(3)
_LFO_STEPS = np.array([0.0, 64.0, 32.0, 16.0, 8.0, 4.0, 2.0, 4.0 / 3.0, 1.0])  # le tour, en pas ; 0 : libre
# arp[k] : qui tient l'accord, où l'arpège a commencé (en pas), sa vitesse, son dernier coup, le rang de la note,
# le temps quand rien ne joue, la dernière note jouée ; puis l'accord écrit : début, force, nombre de notes, notes
(R_WHO, R_FROM, R_RATE, R_LAST, R_RANK, R_TIME, R_NOTE, R_START, R_VEL, R_COUNT) = range(10)
R_NOTES = 10
_ARP_STEPS = np.array([4.0, 2.0, 4.0 / 3.0, 1.0, 2.0 / 3.0, 0.5])
MAX_POOL = 12
H_LOW1, H_LOW2, H_AMOUNT, H_WIDTH = range(4)  # cho[k] : chorus et largeur
# Les cases d'une voix de basse ou de synthé
(M_PH1, M_PH2, M_PHS, M_PITCH, M_TARGET, M_GATE, M_AENV, M_FENV, M_ASTAGE, M_FSTAGE, M_VEL,
 M_ACC, M_ASW, M_BODY, M_LFO, M_FB, M_DR1, M_DR2, M_IN, M_HP, M_HPX, M_HOLD, M_LIVE) = range(23)
M_Z = 24     # états du filtre (24..31)
# Seulement pour les voix du synthé : le canal droit, puis l'attribution de la voix
(M_PHB1, M_PHB2, M_DRB1, M_DRB2, M_FBR, M_HPOS, M_PAN, M_LEV, M_GL, M_GR, M_OWN, M_NOTE, M_AGE,
 M_WIDE) = range(32, 46)
M_ZR = 48    # états du filtre droit (48..55)
N_VOICES = 8
# Ce qu'une voix de machine a en plus, dans q : troisième contour (sa valeur, monte-t-il), le hasard de cette note, sa
# dérive (trois cases), ce que chaque canal a de continu, puis les dix choses qu'une modulation déplace et les cinq
# boutons, d'avant et de maintenant
Q_ENV3, Q_RISE, Q_LUCK, Q_ROAM = range(4)
Q_DC = 6
Q_WAS, Q_NOW, Q_FROM, Q_AT = 8, 17, 26, 31
# dans l'ordre de params.MOVED, sans « Rien »
(W_PITCH, W_CUT, W_RES, W_BRUTE, W_SUB, W_HISS, W_GAIN, W_SIDE) = range(1, 9)
_ANALOG = np.array([S_SEMI, S_FINE, S_PW, S_LEV1, S_LEV2])  # les cinq boutons de la machine Braise
_LFO_KNOB = np.array([2, 1, 0, 4, 0, 3])  # le bouton que l'ondulation « Largeur » fait bouger, selon la machine
FREE, SEQ, LIVE = 0.0, 1.0, 2.0  # à qui est la voix : personne, le séquenceur, la main
# la note grave d'un accord reste au centre, les autres s'écartent quand la stéréo s'ouvre
_SPREAD = np.array([0.0, -0.55, 0.55, -0.25])

# Une voix de pad : deux par pad, pour que le coup précédent s'efface sous le nouveau
(K_ON, K_POS, K_FADE, K_BODY, K_VEL, K_STAGE, K_OWN, K_SIZE) = range(8)
K_F = 8      # états du filtre (8..11)
PLAYING, RELEASED, CUT = 0.0, 1.0, 2.0
Z_VOICE, Z_TIE = range(2)  # pi[pad] : voix en cours, liaison

Q_NEXT, Q_DUCK, Q_DUCKS, Q_LEN, Q_COUNT, Q_CLICK, Q_CLICKPH, Q_CLICKHZ, Q_FRAME, Q_SHIFT = range(10)
(
    I_STEP, I_PAT, I_PLAY, I_EV, I_DW, I_RW, I_RESET, I_BAR, I_SONG, I_SEEK, I_BANK, I_AT, I_DUE, I_LOCKS, I_RING,
    I_TURN, I_MIDI, I_SAID, I_HW, I_FINE, I_PUSHED, I_HAND, I_HELD, I_LOGGED, I_CELLS, I_ALONE,
) = range(26)
# alone[t] : le motif que cette piste joue à part (son numéro + 1 ; 0 : elle suit les autres), et le pas où elle en est.
# I_ALONE les compte
A_PAT, A_AT = range(2)
# L'horloge d'une autre machine : la suit-on, à quel pas elle en est à tel échantillon, sa vitesse (en pas par
# échantillon), joue-t-elle, combien de fois elle est partie, et combien de départs on a déjà suivis
SY_ON, SY_AT, SY_FRAME, SY_RATE, SY_RUN, SY_STARTS, SY_SEEN = range(7)

# Un coup qui attend son heure entre deux pas : deux cases par rangée, pour deux pas voisins
W_TIME, W_PAT, W_CELL, W_LEFT, W_GAP = range(5)  # échantillons à attendre, motif, pas, coups restants, écart
# La scène : effets généraux tenus à la main. À zéro, rien ne touche au son
(E_SWEEP, E_RES, E_THIN, E_HUSH, E_THROW, E_BEAT, E_LOOP, E_FROM, E_RATE, E_LAG, E_FIXL, E_FIXR, E_LASTL,
 E_LASTR, E_FADE) = range(15)
E_Z = 16     # états des filtres : huit pour le filtre général, huit pour « Sans graves »
# La table de mixage : mix[t] garde la crête de la piste, et si sa tranche travaille
Y_PEAK, Y_BUSY = range(2)
# rack[t] : l'échantillon d'avant pour la saturation (un par canal), puis ce que retient le compresseur (en dB)
Z_HELD = 4
CUT_OFF = 20.0  # le coupe-bas au repos
PH_STAGES = 6
PH_LOW, PH_BACK = PH_STAGES, PH_STAGES + 1  # après les étages : les graves épargnés, la réinjection
# dans fx : l'onde des phasers, ce que retient le compresseur (en dB)
G_PHASE, G_SQUASH, G_HALL, G_READY = range(24, 28)

_RV_LEN = np.array([1559, 1753, 1997, 2239, 2473, 2711, 2963, 3253])
_AP_LEN = np.array([149, 211, 347, 463])
# La réverb du moteur affiné : seize lignes, et six passe-tout de chaque côté
HALL = 16
_HALL_LEN = np.array([1201, 1319, 1433, 1567, 1709, 1867, 2039, 2221, 2423, 2647, 2897, 3163, 3449, 3767, 4111, 4507])
_HALL_AP = np.array([[113, 163, 241, 353, 509, 739], [127, 173, 229, 367, 491, 751]])
# hallz : graves retirés à l'entrée, ce que rend chaque ligne, son amorti, sa perte, son ondulation, son retard et le
# pas qui l'y mène
HZ_LOW, HZ_OUT, HZ_DAMP, HZ_LOSS, HZ_WAVE, HZ_LATE, HZ_PACE, HZ_IN = range(8)
# fmt: on


def _power(n: float) -> int:
    """La puissance de deux au-dessus de n : on y tourne en rond d'un simple masque."""
    return 1 << math.ceil(math.log2(n))


def _sharp_fir(n: int) -> np.ndarray:
    """Le filtre de décimation du moteur affiné. Il rend aussi aux aigus ce que l'adoucissement des sauts leur retire."""
    size = 4096
    f = np.arange(size // 2 + 1) / size  # en part de la fréquence interne
    want = np.where(f < 0.23, np.sinc(np.minimum(f, 0.21)) ** -4.0, 0.0)
    h = np.roll(np.fft.irfft(want), n // 2)[:n] * np.kaiser(n, 8.0)
    return h / h.sum()


@njit(**_J)
def _fresh_voices(m):
    m.B[:] = 0.0
    m.S[:] = 0.0
    m.q[:] = 0.0
    m.scrap[:] = 0.0
    m.src[:, 0] = 0.0
    m.src[:, 1] = 1.0
    for k in range(2):
        m.B[k, M_PITCH] = m.B[k, M_TARGET] = 36.0
        for v in range(N_VOICES):
            z = m.S[k, v]
            z[M_PITCH] = z[M_TARGET] = 60.0
            z[M_LEV] = z[M_GL] = z[M_GR] = 1.0
            # des phases de départ éparpillées : un accord n'attaque pas comme un seul bloc
            z[M_PH1], z[M_PH2], z[M_PHS] = (0.37 * v) % 1.0, (0.61 * v) % 1.0, (0.23 * v) % 1.0
            z[M_PHB1], z[M_PHB2] = (0.31 + 0.29 * v) % 1.0, (0.72 + 0.47 * v) % 1.0


def make_mem(rate: float) -> Mem:
    """Réserve toute la mémoire du moteur pour une fréquence d'échantillonnage."""
    scale = rate / 48000.0
    n = 63
    k = np.arange(n) - (n - 1) / 2
    fir = np.sinc(k * 0.46) * 0.46 * np.kaiser(n, 8.0)
    fir /= fir.sum()
    mem = Mem(
        V=np.zeros((N_DRUMS, 20)),
        B=np.zeros((2, 32)),
        S=np.zeros((2, N_VOICES, 56)),
        seq=np.zeros(10),
        iseq=np.zeros(26, np.int64),
        tf=np.zeros((4, 3)),
        ti=np.zeros((4, 7), np.int64),
        pv=np.zeros((N_PADS, 2, 12)),
        pi=np.zeros((N_PADS, 2), np.int64),
        held=np.zeros((32, 3), np.int64),
        rng=np.array(
            [
                11,
                222,
                3333,
                44444,
                555,
                66,
                777,
                8888,
                99,
                1010,
                11011,
                121212,
                1331,
                14641,
                1551,
                16061,
                17171,
                1818,
                191919,
                2020,
                212121,
                2222,
                232323,
                2424,
                252525,
                2626,
            ],
            np.int64,
        ),
        dl=np.zeros((2, int(rate * 2.4) + 8)),
        rv=np.zeros((8, int(3400 * scale) + 8)),
        ap=np.zeros((4, int(500 * scale) + 8)),
        fx=np.zeros(40),
        bus=np.zeros((16, CHUNK)),
        fir=fir,
        hist=np.zeros((2, 1 + 2 * N_VOICES, 2 * n)),
        ch=np.zeros((2, 2, int(rate * 0.03) + 8)),
        cho=np.zeros((2, 4)),
        chord=np.zeros(2 * MAX_NOTES, np.int64),  # celui qu'on joue, puis le même avant que le sol le déplace
        sm=np.array([q.default for q in p.PARAMS]),
        isint=np.array([1 if q.curve == "int" else 0 for q in p.PARAMS], np.int64),
        islog=np.array([1 if q.curve == "log" else 0 for q in p.PARAMS], np.int64),
        lo=np.array([float(q.lo) for q in p.PARAMS]),
        hi=np.array([float(q.hi) for q in p.PARAMS]),
        now=np.array([float(q.default) for q in p.PARAMS]),
        due=np.zeros((N_ROWS, 2, 5)),
        early=np.zeros(N_ROWS, np.int64),
        # par rangée, les réglages que le dernier pas joué impose : lesquels, puis leur valeur et celle d'avant
        lock=np.zeros((N_ROWS, MAX_LOCKS), np.int64),
        lockv=np.zeros((N_ROWS, MAX_LOCKS, 2)),
        # un volume qui saute claque, un filtre ou une hauteur non : ceux-là prennent leur valeur d'un coup
        jump=np.array(
            [
                0 if q.key.split(".")[-1] in ("level", "pan", "delay", "reverb", "width", "chorus", "lvol") else 1
                for q in p.PARAMS
            ],
            np.int64,
        ),
        stage=np.zeros(32),
        ring=np.zeros((2, int(rate * 2.0) + 8)),
        cap=np.zeros((2, int(rate * 1.5) + 64)),
        lfo=np.zeros((2, 3)),
        arp=np.zeros((2, R_NOTES + MAX_POOL)),
        # par piste et par canal (gauche, droite, écho, réverb) : deux états pour chacune des trois bandes, puis pour le
        # coupe-bas
        eq=np.zeros((N_TRACKS, 4, 8)),
        ph=np.zeros((N_TRACKS, 2, PH_STAGES + 2)),
        mix=np.zeros((N_TRACKS, 2)),
        rack=np.zeros((N_TRACKS, Z_HELD + 1)),
        # le MIDI : ce que le moteur dit aux machines, la hauteur de chaque ligne, l'horloge suivie, les pistes déjà
        # tues
        say=np.zeros((N_SAY, SAY_FIELDS)),
        bend=np.zeros(4),
        sync=np.zeros(7),
        quiet=np.zeros(N_TRACKS, np.int64),
        # l'export en pistes : ce que chacune ajoute au mélange. Vide, donc sans effet, quand on ne fait qu'écouter
        tap=np.zeros((0, 0, 0)),
        tape=np.zeros((0, 2)),  # le mélange tel que la bande le garde (voir tape.py)
        tapz=np.zeros((N_STEMS, 2)),
        was=np.zeros((2, CHUNK)),
        wet=np.zeros((2, CHUNK)),
        # le moteur affiné : son filtre de décimation, et sa réverb (les lignes, les passe-tout de chaque côté, les
        # états)
        sharp=_sharp_fir(n),
        hall=np.zeros((HALL, _power(4600 * scale + 64))),
        hallap=np.zeros((2, len(_HALL_AP[0]), _power(800 * scale))),
        hallz=np.zeros((8, HALL)),
        # les machines : leurs voix, ce qui vibre dans la ferraille, les ondes de la marée, un tampon (gauche, droite,
        # hauteur, note) ; par synthé, la machine qu'on entend et son volume pendant qu'on en change ; la seconde
        # ondulation ; les boutons avant les macros
        q=np.zeros((2, N_VOICES, Q_SIZE)),
        scrap=np.zeros((2, N_VOICES, 6, MODES)),
        waves=tides(),
        raw=np.zeros((4, 2 * CHUNK)),
        src=np.zeros((2, 2)),
        lfo2=np.zeros((2, 3)),
        kept=np.full(N_PARAMS, np.nan),
        # le journal : ses lignes, ce que chaque rangée a lu à chaque pas, et ce qu'il sait déjà des boutons et de la
        # scène. Une seule ligne, et il ne note rien : il faut quelqu'un pour le lire
        log=np.zeros((1, LOG_FIELDS)),
        cells=np.zeros((1, N_ROWS, N_FIELDS), np.int16),
        seen=np.full(N_PARAMS, np.nan),
        staged=np.full(N_STAGED, np.nan),
        wrote=np.zeros((4, N_VOICES)),  # la note de chaque voix avant que le sol la déplace
        alone=np.zeros((N_TRACKS, 2), np.int64),
        owner=np.array([p.owner_of(i) for i in range(N_PARAMS)], np.int64),  # la piste de chaque réglage
    )
    mem.lfo[:, L_GAIN] = 1.0
    mem.iseq[I_STEP] = mem.iseq[I_TURN] = -1
    _fresh_voices(mem)
    return mem


# --- Briques ------------------------------------------------------------------------------------


@njit(**_J)
def _blep(t, dt):
    """Correction polyBLEP : adoucit un saut de l'onde pour éviter le repliement."""
    if t < dt:
        t /= dt
        return t + t - t * t - 1.0
    if t > 1.0 - dt:
        t = (t - 1.0) / dt
        return t * t + t + t + 1.0
    return 0.0


@njit(**_J)
def _square(ph, dt, pw):
    y = 1.0 if ph < pw else -1.0
    return y + _blep(ph, dt) - _blep(_wrap(ph - pw), dt)


@njit(**_J)
def _osc(kind, ph, dt, pw):
    if kind == 0:
        return 2.0 * ph - 1.0 - _blep(ph, dt)
    if kind == 1:
        return _square(ph, dt, pw) - (2.0 * pw - 1.0)
    return 4.0 * abs(ph - 0.5) - 1.0


@njit(**_J)
def _sat(x):
    """tanh(x)/x, le gain local d'un étage qui sature."""
    x2 = x * x
    if x2 < 1e-8:
        return 1.0
    x = math.sqrt(x2)
    return math.tanh(x) / x


@njit(**_J)
def _ladder(z, k, x, f, r, fbdc):
    """Filtre en échelle à transistors, 24 dB, cinq saturations.

    Méthode de Teemu Voipio (« cheap non-linear zero-delay filters ») : chaque tanh devient un
    gain calculé sur l'état précédent, puis le système linéaire est résolu exactement.
    `fbdc` est la part continue retirée de la réinjection.
    """
    x = x + r * fbdc
    xh = 0.5 * (x + z[k + 4])
    z[k + 4] = x
    s0, s1, s2, s3 = z[k], z[k + 1], z[k + 2], z[k + 3]
    t0 = _sat(xh - r * s3)
    t1 = _sat(s0)
    t2 = _sat(s1)
    t3 = _sat(s2)
    t4 = _sat(s3)
    g0 = 1.0 / (1.0 + f * t1)
    g1 = 1.0 / (1.0 + f * t2)
    g2 = 1.0 / (1.0 + f * t3)
    g3 = 1.0 / (1.0 + f * t4)
    f3 = f * t3 * g3
    f2 = f * t2 * g2 * f3
    f1 = f * t1 * g1 * f2
    f0 = f * t0 * g0 * f1
    y3 = (g3 * s3 + f3 * g2 * s2 + f2 * g1 * s1 + f1 * g0 * s0 + f0 * x) / (1.0 + r * f0)
    xx = t0 * (x - r * y3)
    y0 = t1 * g0 * (s0 + f * xx)
    y1 = t2 * g1 * (s1 + f * y0)
    y2 = t3 * g2 * (s2 + f * y1)
    y4 = t4 * g3 * (s3 + f * y2)
    z[k] = s0 + 2.0 * f * (xx - y0)
    z[k + 1] = s1 + 2.0 * f * (y0 - y1)
    z[k + 2] = s2 + 2.0 * f * (y1 - y2)
    z[k + 3] = s3 + 2.0 * f * (y2 - y4)
    return y3


@njit(**_J)
def _push(hist, row, pos, x):
    n = hist.shape[1] // 2
    hist[row, pos] = x
    hist[row, pos + n] = x
    return pos + 1 if pos + 1 < n else 0


@njit(**_J)
def _decimate(hist, row, pos, fir):
    acc = 0.0
    for j in range(fir.shape[0]):
        acc += fir[j] * hist[row, pos + j]
    return acc


@njit(**_J)
def _gain(level):
    return 1.3 * level * level


# --- Ce que le moteur dit aux machines branchées en MIDI ----------------------------------------


@njit(**_J)
def _say(m, what, row, note, vel, short, wait):
    """Note un événement pour l'extérieur, qui aura lieu dans `wait` échantillons."""
    if what == SAY_NOTE and vel > 0 and row >= N_DRUMS and m.now[MUTE0 + min(row, T_PADS)] > 0.5:
        return  # une piste coupée se tait aussi dehors
    e = m.say[m.iseq[I_SAID] % N_SAY]
    e[0], e[1], e[2], e[3], e[4], e[5] = m.seq[Q_FRAME] + wait, what, row, note, vel, short
    m.iseq[I_SAID] += 1


# --- Le journal ---------------------------------------------------------------------------------


@njit(**_J)
def _log(m, what, a, b, c):
    """Note un événement pour la mémoire du jeu, à l'instant où le séquenceur en est."""
    e = m.log[m.iseq[I_LOGGED] % N_LOG]
    # un pas dont l'heure est venue n'a pas encore joué : ce qui arrive maintenant tombe pile sur lui
    late = max(0.0, m.seq[Q_NEXT]) / max(1.0, m.seq[Q_LEN])
    e[0], e[1], e[2], e[3], e[4] = m.seq[Q_COUNT] + 1.0 - late if m.iseq[I_PLAY] == 1 else -1.0, what, a, b, c
    m.iseq[I_LOGGED] += 1


@njit(**_J)
def _notice(m, P, CTL):
    """Note ce qui a changé aux boutons et à la scène : au début de chaque bloc, et juste avant chaque pas."""
    if m.log.shape[0] == 1:
        return
    for i in range(N_PARAMS):
        if P[i] != m.seen[i]:
            m.seen[i] = P[i]
            _log(m, LOG_KNOB, i, P[i], 0.0)
    for k in range(LS_GROUND):  # le sol, lui, se note au pas où il change : voir `_ground`
        if k == LS_HOLD:
            x = 1.0 * m.iseq[I_HAND]
        elif k < LS_SHIFT:
            x = 0.001 * CTL[C_SWEEP if k == LS_SWEEP else C_RES]
        else:
            x = 1.0 * CTL[C_SHIFT + k - LS_SHIFT]
        if x != m.staged[k]:
            m.staged[k] = x
            _log(m, LOG_STAGE, k, x, 0.0)


@njit(**_J)
def _log_step(m, PAT, turn, rows):
    """Note le pas que lit chaque rangée, boucle de pas comprise, tel qu'il joue à ce tour-ci."""
    page = m.iseq[I_CELLS] % N_CELLS
    for row in range(N_ROWS):
        pat, at = _reads(m, row)
        size, cell = _length(PAT, pat, row), m.cells[page, row]
        i = (turn if turn >= 0 and rows >> row & 1 else at) % size
        for j in range(N_FIELDS):
            cell[j] = PAT[pat, row, i, j]
        cell[P_LEN] = 0
        odds = int(cell[P_ODDS])
        if odds > 100:  # « une fois sur n » : on sait déjà si c'est cette fois
            cell[P_ODDS] = 0
            if at // size % (odds - 100) != odds - 101:
                cell[P_VEL] = 0
    _log(m, LOG_STEP, m.iseq[I_PAT], m.iseq[I_AT], m.iseq[I_CELLS])
    m.iseq[I_CELLS] += 1


@njit(**_J)
def _begin(m, row, z, note, vel, legato):
    """Joue une note sur une voix, et le dit."""
    was, sounding = z[M_TARGET], z[M_GATE] > 0.0
    _note_on(z, note, vel, legato)
    if sounding and legato and was == note:
        return  # la même note continue
    if sounding and not legato:
        _say(m, SAY_NOTE, row, was, 0, 0, 0.0)
    _say(m, SAY_NOTE, row, note, vel, 0, 0.0)
    if sounding and legato:  # l'ancienne ne s'arrête qu'après : un synthé branché glisse de l'une à l'autre
        _say(m, SAY_NOTE, row, was, 0, 0, 0.0)


@njit(**_J)
def _end(m, row, z):
    if z[M_GATE] > 0.0:
        _say(m, SAY_NOTE, row, z[M_TARGET], 0, 0, 0.0)
    _note_off(z)


# --- Batterie -----------------------------------------------------------------------------------


@njit(**_J)
def _drum_trigger(m, X, d, vel):
    _say(m, SAY_NOTE, d, 0, vel, 1, 0.0)
    v = m.V[d]
    v[V_ON] = 1.0
    v[V_T] = 0.0
    v[V_VEL] = 1.0 if vel >= 2 else 0.66
    v[V_CHOKE] = 1.0
    if d == 0 or d == 1 or d == 5 or d == 6:
        # la fin du coup précédent est fondue en 1,5 ms : pas de clic au redéclenchement
        v[V_RES] = v[V_LAST]
        for k in range(6):
            v[V_PH + k] = 0.0
    if d == 3:
        m.V[4, V_CHOKE] = 0.0  # le charley fermé étouffe l'ouvert
    if d == 0:
        m.seq[Q_DUCK] = 1.0
    X[X_TRIG0 + d] += 1.0


@njit(**_J)
def _plain_kick(sm):
    return (
        sm[KICK0 + KK_DROP] == 1.0
        and sm[KICK0 + KK_FALL] == KICK_FALL
        and sm[KICK0 + KK_CLICK] == 1.0
        and sm[KICK0 + KK_HOLD] == 0.0
        and sm[KICK0 + KK_GRIT] == 0.0
    )


@njit(**_J)
def _kick(m, v, n, sr, f0, tau, tone, out):
    """Le kick dont on a touché la suite des boutons. Rend son enveloppe."""
    own, t, dt, env = m.sm[KICK0:], v[V_T], 1.0 / sr, 0.0
    drop, fall, snap, hold, grit = own[KK_DROP], own[KK_FALL], own[KK_CLICK], own[KK_HOLD], own[KK_GRIT]
    gin = 1.7 * (1.0 + 2.5 * grit + 9.0 * grit * grit)
    gout = 0.74 * math.tanh(1.7) / math.tanh(gin)
    snap = 0.9 * tone * snap + 0.45 * max(0.0, snap - 1.0)
    for i in range(n):
        env = math.exp(-max(0.0, t - hold) / tau)
        f = f0 * (1.0 + 6.5 * tone * math.exp(-t / 0.006) + 0.9 * drop * math.exp(-t / fall))
        v[V_PH] = _wrap(v[V_PH] + f * dt)
        v[V_F] += 0.35 * (_noise(m.rng, 0) - v[V_F])
        x = gin * (math.sin(TAU * v[V_PH]) * env + snap * v[V_F] * math.exp(-t / 0.0022))
        step = x - v[V_F + 1]
        # comme pour la saturation d'une piste : la moyenne de la courbe entre deux échantillons
        y = (_softlog(x) - _softlog(v[V_F + 1])) / step if abs(step) > 1e-3 else math.tanh(x - 0.5 * step)
        v[V_F + 1] = x
        out[i] = gout * y
        t += dt
    return env


@njit(**_J)
def _drum_render(m, d, n, sr, out, sharp):
    v = m.V[d]
    for i in range(n):
        out[i] = 0.0
    if v[V_ON] == 0.0:
        return
    sm = m.sm
    base = DRUM0 + d * D_STRIDE
    tune = 2.0 ** (sm[base + D_TUNE] / 12.0)
    decay = sm[base + D_DECAY]
    tone = sm[base + D_TONE]
    vel = v[V_VEL]
    dt = 1.0 / sr
    t = v[V_T]
    kres = math.exp(-dt / 0.0015)
    tau = decay / 3.0
    env = 0.0

    if d == 0:  # kick : sinus dont la hauteur plonge, plus un clic
        f0 = 47.0 * tune
        if not _plain_kick(sm):
            env = _kick(m, v, n, sr, f0, tau, tone, out)
            t += n * dt
        for i in range(n if env == 0.0 else 0):
            env = math.exp(-t / tau)
            f = f0 * (1.0 + 6.5 * tone * math.exp(-t / 0.006) + 0.9 * math.exp(-t / 0.045))
            v[V_PH] = _wrap(v[V_PH] + f * dt)
            v[V_F] += 0.35 * (_noise(m.rng, 0) - v[V_F])
            click = tone * 0.9 * v[V_F] * math.exp(-t / 0.0022)
            y = 0.74 * math.tanh(1.7 * (math.sin(TAU * v[V_PH]) * env + click))
            out[i] = y
            t += dt
    elif d == 1:  # caisse claire : deux modes de peau et un timbre bruité
        g = math.tan(math.pi * min(0.45, 1500.0 * dt * (1.0 + tone)))
        tb = 0.030 + 0.22 * tau
        for i in range(n):
            env = math.exp(-t / tau)
            bend = 1.0 + 0.45 * math.exp(-t / 0.012)
            v[V_PH] = _wrap(v[V_PH] + 182.0 * tune * bend * dt)
            v[V_PH + 1] = _wrap(v[V_PH + 1] + 329.0 * tune * bend * dt)
            body = (0.75 * math.sin(TAU * v[V_PH]) + 0.42 * math.sin(TAU * v[V_PH + 1])) * math.exp(-t / tb)
            lp, bp, hp = _svf(v, V_F, _noise(m.rng, 1), g, 1.1)
            snap = (hp + 0.6 * bp) * env
            y = math.tanh(1.5 * (body * (1.0 - 0.55 * tone) + snap * (0.15 + 0.75 * tone)))
            out[i] = 0.75 * y
            t += dt
    elif d == 2:  # clap : trois rafales serrées puis une traîne
        fc = 1150.0 * tune * 2.0 ** (1.6 * (tone - 0.5))
        g = math.tan(math.pi * min(0.45, fc * dt))
        for i in range(n):
            if t < 0.0315:
                env = math.exp(-(t % 0.0105) / 0.0036)
            else:
                env = math.exp(-(t - 0.0315) / tau)
            lp, bp, hp = _svf(v, V_F, _noise(m.rng, 2), g, 0.55)
            _lp2, _bp2, hp2 = _svf(v, V_F + 2, bp, 0.35 * g, 1.2)
            out[i] = 0.95 * math.tanh(1.9 * hp2 * env)
            t += dt
    elif d == 3 or d == 4:  # charleys : six carrés désaccordés, filtrés très haut
        g = math.tan(math.pi * min(0.45, 8200.0 * 2.0 ** (1.3 * (tone - 0.5)) * dt))
        gh = math.tan(math.pi * min(0.45, 6200.0 * 2.0 ** (0.9 * (tone - 0.5)) * dt))
        kch = math.exp(-dt / 0.006)
        choked = v[V_CHOKE] < 1.0
        if choked and v[V_CHOKE] == 0.0:
            v[V_CHOKE] = 0.999
        for i in range(n):
            env = math.exp(-t / tau)
            if choked:
                v[V_CHOKE] *= kch
                env *= v[V_CHOKE]
            s = 0.0
            for k in range(6):
                inc = _METAL[k] * tune * dt * 1.9
                ph = _wrap(v[V_PH + k] + inc)
                v[V_PH + k] = ph
                s += _square(ph, inc, 0.5) if sharp is None else _square4(ph, inc, 0.5)
            s = 0.17 * s + 0.35 * _noise(m.rng, 3)
            lp, bp, hp = _svf(v, V_F, s, g, 0.7)
            _lp2, _bp2, hp2 = _svf(v, V_F + 2, bp + 0.35 * hp, gh, 1.2)
            out[i] = math.tanh(2.6 * hp2 * env)
            t += dt
    elif d == 5:  # tom
        f0 = 98.0 * tune
        for i in range(n):
            env = math.exp(-t / tau)
            f = f0 * (1.0 + 1.6 * tone * math.exp(-t / 0.010) + 0.45 * math.exp(-t / 0.060))
            v[V_PH] = _wrap(v[V_PH] + f * dt)
            v[V_F] += 0.12 * (_noise(m.rng, 4) - v[V_F])
            skin = v[V_F] * (0.35 * tone) * math.exp(-t / 0.020)
            out[i] = 0.78 * math.tanh(1.4 * (math.sin(TAU * v[V_PH]) * env + skin))
            t += dt
    elif d == 6:  # rim : deux modes de bois très courts
        for i in range(n):
            env = math.exp(-t / tau)
            v[V_PH] = _wrap(v[V_PH] + 478.0 * tune * dt)
            v[V_PH + 1] = _wrap(v[V_PH + 1] + 1720.0 * tune * (0.8 + 0.4 * tone) * dt)
            s = 0.6 * math.sin(TAU * v[V_PH]) + (0.3 + 0.7 * tone) * math.sin(TAU * v[V_PH + 1])
            out[i] = 0.8 * math.tanh(2.2 * s * env)
            t += dt
    else:  # cloche : deux carrés et un passe-bande
        g = math.tan(math.pi * min(0.45, 1250.0 * tune * 2.0 ** (1.6 * (tone - 0.5)) * dt))
        for i in range(n):
            env = 0.45 * math.exp(-t / 0.012) + 0.55 * math.exp(-t / tau)
            a = 566.0 * tune * dt
            b = 848.0 * tune * dt
            v[V_PH] = _wrap(v[V_PH] + a)
            v[V_PH + 1] = _wrap(v[V_PH + 1] + b)
            s = 0.5 * (_square(v[V_PH], a, 0.5) + _square(v[V_PH + 1], b, 0.5))
            lp, bp, hp = _svf(v, V_F, s, g, 0.8)
            out[i] = 0.95 * math.tanh(2.4 * bp * env)
            t += dt

    for i in range(n):
        y = out[i] * vel + v[V_RES]
        v[V_RES] *= kres
        out[i] = y
        v[V_LAST] = y
    v[V_T] = t
    if env < 1e-4 and t > 0.05 and abs(v[V_RES]) < 1e-5:
        v[V_ON] = 0.0
        v[V_LAST] = 0.0
        v[V_RES] = 0.0


# --- Basse et synthé : notes --------------------------------------------------------------------


@njit(**_J)
def _note_on(z, note, vel, legato):
    z[M_TARGET] = note
    z[M_VEL] = 1.0 if vel >= 2 else 0.72
    z[M_ACC] = 1.0 if vel >= 2 else 0.0
    if not legato:
        z[M_PITCH] = note
        z[M_ASTAGE] = 1.0
        z[M_FSTAGE] = 1.0
        z[M_BODY] = 1.0
        z[M_HOLD] = 1.0  # la basse relance son enveloppe de filtre
    z[M_GATE] = 1.0


@njit(**_J)
def _note_off(z):
    z[M_GATE] = 0.0
    if z[M_ASTAGE] > 0.0:
        z[M_ASTAGE] = 3.0
    if z[M_FSTAGE] > 0.0:
        z[M_FSTAGE] = 3.0


# --- Basse acid ---------------------------------------------------------------------------------


@njit(**_J)
def _bass_render(m, k, n, sr, out, sharp):
    z = m.B[k]
    sm = m.sm[k * OFF2 :]
    hist = m.hist[k]
    if z[M_GATE] == 0.0 and z[M_AENV] < 1e-5:
        for i in range(n):
            out[i] = 0.0
        return
    sr2 = 2.0 * sr
    kind = int(sm[B_WAVE])
    kglide = 1.0 - math.exp(-1.0 / (sr * 0.020))
    katt = 1.0 - math.exp(-1.0 / (sr * 0.0012))
    krel = 1.0 - math.exp(-1.0 / (sr * 0.0060))
    kbody = math.exp(-1.0 / (sr * 1.5))
    acc = z[M_ACC] * sm[B_ACC]
    dec = sm[B_DEC]
    if z[M_ACC] > 0.0:
        dec = min(dec, 0.20)  # une note accentuée claque plus court
    kdec = math.exp(-2.3 / (sr * dec))
    kasw = 1.0 - math.exp(-1.0 / (sr * 0.018))
    res = sm[B_RES]
    r = 4.25 * res**0.75
    lcut = math.log2(sm[B_CUT]) - 0.5 * sm[B_ENV]
    denv = 4.6 * sm[B_ENV]
    drive = 0.35 + 2.4 * sm[B_DRIVE] ** 2
    post = 1.0 + 4.0 * sm[B_DRIVE]
    comp = (1.0 + 0.55 * r) / (0.55 + 0.55 * drive)
    khp = 1.0 - math.exp(-TAU * 90.0 / sr2)
    kin = 1.0 - math.exp(-TAU * 35.0 / sr2)
    if z[M_HOLD] > 0.0:
        z[M_FENV] = 1.0
        z[M_HOLD] = 0.0
    hp = m.ti[2 * k, J_HP]
    fir = m.fir if sharp is None else sharp
    tune = sm[B_TUNE] + m.bend[2 * k]
    for i in range(n):
        z[M_PITCH] += kglide * (z[M_TARGET] - z[M_PITCH])
        freq = 440.0 * 2.0 ** ((z[M_PITCH] + tune - 69.0) / 12.0)
        inc = freq / sr2
        z[M_BODY] *= kbody
        z[M_FENV] *= kdec
        if z[M_GATE] > 0.0:
            z[M_AENV] += katt * (z[M_BODY] - z[M_AENV])
        else:
            z[M_AENV] -= krel * z[M_AENV]
        # l'accent s'accumule : des accents rapprochés ouvrent le filtre de plus en plus
        z[M_ASW] += kasw * (acc * z[M_FENV] - z[M_ASW])
        fc = 2.0 ** (lcut + denv * z[M_FENV] + 2.2 * z[M_ASW] * (0.4 + res))
        fc = min(max(fc, 25.0), 0.40 * sr)
        f = math.tan(math.pi * fc / sr2)
        for _ in range(2):
            z[M_PH1] = _wrap(z[M_PH1] + inc)
            x = _osc(kind, z[M_PH1], inc, 0.48) if sharp is None else _osc4(kind, z[M_PH1], inc, 0.48)
            z[M_HPX] += kin * (x - z[M_HPX])
            x = (x - z[M_HPX]) * drive
            y = _ladder(z, M_Z, x, f, r, z[M_HP])
            z[M_HP] += khp * (y - z[M_HP])
            hp = _push(hist, 0, hp, math.tanh(post * comp * y) / (1.0 + 0.45 * (post - 1.0)))
        out[i] = 1.15 * _decimate(hist, 0, hp, fir) * z[M_AENV] * (0.72 + 0.62 * acc)
    m.ti[2 * k, J_HP] = hp


# --- Synthé analogique virtuel ------------------------------------------------------------------


@njit(**_J)
def _adsr(z, kenv, kstage, ka, kd, kr, sus):
    st = z[kstage]
    e = z[kenv]
    if st == 1.0:
        e += ka * (1.3 - e)
        if e >= 1.0:
            e = 1.0
            z[kstage] = 2.0
    elif st == 2.0:
        e += kd * (sus - e)
    elif st == 3.0:
        e -= kr * e
        if e < 1e-5:
            e = 0.0
            z[kstage] = 0.0
    z[kenv] = e
    return e


@njit(**_J)
def _synth_filter(z, at, fed, x, kind, f, r, res, brute, comp):
    """Le filtre d'un canal ; ses états commencent à `at`, sa réinjection est dans `fed`."""
    if brute > 0.0:
        x += 1.5 * brute * math.tanh((1.0 + 5.0 * brute) * z[fed])
    if kind == 0:
        return _ladder(z, at, x, f, r, 0.0) * comp
    # la réinjection qui sature donne au 12 dB son côté rageur
    k = 2.06 * res * _sat(1.4 * z[at + 5])
    lp, bp, hpf = _svf(z, at + 5, math.tanh(1.3 * x), f, 2.0 - k)
    y = lp if kind == 1 else (1.5 * bp if kind == 2 else hpf)
    return math.tanh(1.15 * y)


@njit(**_J)
def _clock(m):
    """Le temps de lecture, en pas, depuis le début ; dans un morceau, depuis sa première mesure."""
    s = m.iseq[I_BAR] * N_STEPS + m.iseq[I_STEP] if m.iseq[I_SONG] == 1 else m.seq[Q_COUNT]
    return s + 1.0 - m.seq[Q_NEXT] / max(1.0, m.seq[Q_LEN])


@njit(**_J)
def _wave(m, k, n, sr):
    """Fait tourner le LFO d'un synthé et note sa valeur, de -1 à 1."""
    sm, was = m.sm[k * OFF2 :], m.S[k, 0, M_LFO]
    shape, turn = int(sm[S_LSHAPE]), _LFO_STEPS[int(sm[S_LSYNC])]
    if turn == 0.0:
        ph = _wrap(was + n * sm[S_LRATE] / sr)
    elif m.iseq[I_PLAY] == 1:
        ph = (_clock(m) / turn) % 1.0
    else:
        ph = _wrap(was + n * m.sm[G_TEMPO] / (15.0 * sr * turn))
    m.S[k, 0, M_LFO] = ph
    if shape == 0:
        m.lfo[k, L_VALUE] = math.sin(TAU * ph)
        return
    if ph < was:
        m.lfo[k, L_DRAWN] = _noise(m.rng, 12 + k)
    if shape == 1:
        y = 1.0 - 4.0 * abs((ph + 0.25) % 1.0 - 0.5)
    elif shape == 2:
        y = 2.0 * ph - 1.0
    elif shape == 3:
        y = 1.0 - 2.0 * ph
    elif shape == 4:
        y = 1.0 if ph < 0.5 else -1.0
    else:
        y = m.lfo[k, L_DRAWN]
    # les sauts sont adoucis sur une milliseconde : ils se sentent mais ne claquent pas
    m.lfo[k, L_VALUE] += (1.0 - math.exp(-n / (sr * 0.001))) * (y - m.lfo[k, L_VALUE])


@njit(**_J)
def _synth_render(m, k, n, sr, left, right, sharp):
    """Additionne les voix qui sonnent. Elles partagent le même LFO."""
    _wave(m, k, n, sr)
    for i in range(n):
        left[i] = right[i] = 0.0
    for v in range(N_VOICES):
        if m.S[k, v, M_ASTAGE] != 0.0:
            _synth_voice(m, k, v, n, sr, left, right, sharp)
    m.cho[k, H_WIDTH] = m.sm[k * OFF2 + S_WIDTH]
    depth, g = m.sm[k * OFF2 + S_LVOL], m.lfo[k, L_GAIN]
    if depth > 1e-5 or g != 1.0:
        goal = 1.0 - 0.5 * depth * (1.0 - m.lfo[k, L_VALUE]) if depth > 1e-5 else 1.0
        for i in range(n):
            y = g + (goal - g) * (i + 1.0) / n
            left[i] *= y
            right[i] *= y
        m.lfo[k, L_GAIN] = goal


@njit(**_J)
def _blend(width):
    """Part des oscillateurs de gauche et de droite dans le canal droit, à puissance constante."""
    norm = 1.0 / math.sqrt((1.0 - width) ** 2 + width**2)
    return (1.0 - width) * norm, width * norm


@njit(**_J)
def _synth_voice(m, k, v, n, sr, left, right, sharp):
    z = m.S[k, v]
    sm = m.sm[k * OFF2 :]
    hist = m.hist[k]
    r5 = 5 + 3 * k  # chaque synthé a ses propres tirages au hasard
    sr2 = 2.0 * sr
    w1 = int(sm[S_WAVE1])
    w2 = int(sm[S_WAVE2])
    kind = int(sm[S_FTYPE])
    kglide = 1.0 - math.exp(-3.0 / (sr * sm[S_GLIDE]))
    ka1 = 1.0 - math.exp(-1.466 / (sr * sm[S_AA]))
    kd1 = 1.0 - math.exp(-3.0 / (sr * sm[S_AD]))
    kr1 = 1.0 - math.exp(-3.0 / (sr * sm[S_AR]))
    ka2 = 1.0 - math.exp(-1.466 / (sr * sm[S_FA]))
    kd2 = 1.0 - math.exp(-3.0 / (sr * sm[S_FD]))
    kr2 = 1.0 - math.exp(-3.0 / (sr * sm[S_FR]))
    lfo = m.lfo[k, L_VALUE]
    pw = min(0.97, max(0.03, sm[S_PW] + 0.45 * sm[S_LPW] * lfo))
    # la dérive lente de deux oscillateurs analogiques, indépendante pour chacun (en cents)
    kdr = n / (sr * 0.7)
    z[M_DR1] += kdr * (9.0 * _noise(m.rng, r5) - z[M_DR1])
    z[M_DR2] += kdr * (9.0 * _noise(m.rng, r5 + 1) - z[M_DR2])
    bend = 12.0 * sm[S_LPIT] ** 2 * lfo + m.bend[2 * k + 1]
    # stéréo : à droite, deux autres oscillateurs, désaccordés en miroir, prennent peu à peu la place
    width = sm[S_WIDTH]
    wide = width > 1e-5
    fa = fb = da = db = rb1 = rb2 = 0.0
    if wide:
        if z[M_WIDE] == 0.0:  # le canal droit reprend là où en est le gauche : l'ouvrir ne claque pas
            for j in range(8):
                z[M_ZR + j] = z[M_Z + j]
            z[M_FBR] = z[M_FB]
            hist[1 + N_VOICES + v] = hist[1 + v]
        z[M_DRB1] += kdr * (9.0 * _noise(m.rng, r5) - z[M_DRB1])
        z[M_DRB2] += kdr * (9.0 * _noise(m.rng, r5 + 1) - z[M_DRB2])
        rb1 = 2.0 ** ((z[M_DRB1] - z[M_DR1] + 5.0 * width) / 1200.0)
        rb2 = 2.0 ** ((z[M_DRB2] - z[M_DR2] - 2.0 * sm[S_FINE]) / 1200.0)
        fa, fb = _blend(m.cho[k, H_WIDTH])  # d'où l'on vient : le mélange glisse au lieu de monter par paliers
        ta, tb = _blend(width)
        da, db = (ta - fa) / n, (tb - fb) / n
    z[M_WIDE] = 1.0 if wide else 0.0
    pan = z[M_PAN] * width
    kg = 1.0 - math.exp(-n / (sr * 0.004))
    dl = kg * (z[M_LEV] * min(1.0, 1.0 - pan) - z[M_GL]) / n
    dr = kg * (z[M_LEV] * min(1.0, 1.0 + pan) - z[M_GR]) / n
    res = sm[S_RES]
    r = 4.3 * res
    brute = sm[S_BRUTE]
    lcut = math.log2(sm[S_CUT]) + 2.5 * sm[S_LCUT] * lfo
    denv = 6.0 * sm[S_ENV] * (0.55 + 0.45 * z[M_VEL])
    l1, l2, ls, ln = sm[S_LEV1], sm[S_LEV2], sm[S_SUB], sm[S_NOISE]
    comp = 1.0 + 0.45 * r
    hp = int(z[M_HPOS])
    for i in range(n):
        z[M_PITCH] += kglide * (z[M_TARGET] - z[M_PITCH])
        note = z[M_PITCH] + bend
        f1 = 440.0 * 2.0 ** ((note - 69.0 + 0.01 * z[M_DR1]) / 12.0)
        f2 = 440.0 * 2.0 ** ((note - 69.0 + sm[S_SEMI] + 0.01 * (sm[S_FINE] + z[M_DR2])) / 12.0)
        i1 = min(0.45, f1 / sr2)
        i2 = min(0.45, f2 / sr2)
        amp = _adsr(z, M_AENV, M_ASTAGE, ka1, kd1, kr1, sm[S_AS])
        fen = _adsr(z, M_FENV, M_FSTAGE, ka2, kd2, kr2, sm[S_FS])
        fc = 2.0 ** (lcut + denv * fen + sm[S_KEY] * (note - 60.0) / 12.0)
        fc = min(max(fc, 20.0), 0.44 * sr)
        f = math.tan(math.pi * fc / sr2)
        for _ in range(2):
            z[M_PH1] = _wrap(z[M_PH1] + i1)
            z[M_PH2] = _wrap(z[M_PH2] + i2)
            z[M_PHS] = _wrap(z[M_PHS] + 0.5 * i1)
            if sharp is not None:
                pair = l1 * _osc4(w1, z[M_PH1], i1, pw) + l2 * _osc4(w2, z[M_PH2], i2, pw)
                sub = 0.9 * ls * _square4(z[M_PHS], 0.5 * i1, 0.5)
            else:
                pair = l1 * _osc(w1, z[M_PH1], i1, pw) + l2 * _osc(w2, z[M_PH2], i2, pw)
                sub = 0.9 * ls * _square(z[M_PHS], 0.5 * i1, 0.5)
            hiss = 0.9 * ln * _noise(m.rng, r5 + 2)
            x = 0.42 * (pair + sub + hiss)
            if wide:
                ib1, ib2 = min(0.45, i1 * rb1), min(0.45, i2 * rb2)
                z[M_PHB1] = _wrap(z[M_PHB1] + ib1)
                z[M_PHB2] = _wrap(z[M_PHB2] + ib2)
                if sharp is not None:
                    xr = 0.42 * (
                        fa * (pair + hiss)
                        + sub
                        + fb
                        * (
                            l1 * _osc4(w1, z[M_PHB1], ib1, pw)
                            + l2 * _osc4(w2, z[M_PHB2], ib2, pw)
                            + 0.9 * ln * _noise(m.rng, r5 + 2)
                        )
                    )
                else:
                    xr = 0.42 * (
                        fa * (pair + hiss)
                        + sub
                        + fb
                        * (
                            l1 * _osc(w1, z[M_PHB1], ib1, pw)
                            + l2 * _osc(w2, z[M_PHB2], ib2, pw)
                            + 0.9 * ln * _noise(m.rng, r5 + 2)
                        )
                    )
                yr = _synth_filter(z, M_ZR, M_FBR, xr, kind, f, r, res, brute, comp)
                z[M_FBR] = yr * amp
                if sharp is None:
                    _push(hist, 1 + N_VOICES + v, hp, yr)
                else:
                    _push(hist, 1 + N_VOICES + v, hp, 1.55 * math.tanh(1.1 * yr))
            y = _synth_filter(z, M_Z, M_FB, x, kind, f, r, res, brute, comp)
            z[M_FB] = y * amp
            if sharp is None:
                hp = _push(hist, 1 + v, hp, y)
            else:
                hp = _push(hist, 1 + v, hp, 1.55 * math.tanh(1.1 * y))
        fa += da
        fb += db
        g = amp * (0.35 + 0.65 * z[M_VEL])
        # déjà saturé, avant la décimation : ce que la saturation crée de trop aigu est filtré avec le reste
        if sharp is not None:
            yl = _decimate(hist, 1 + v, hp, sharp) * g
            yr = _decimate(hist, 1 + N_VOICES + v, hp, sharp) * g if wide else yl
        else:
            yl = 1.55 * math.tanh(1.1 * _decimate(hist, 1 + v, hp, m.fir)) * g
            yr = 1.55 * math.tanh(1.1 * _decimate(hist, 1 + N_VOICES + v, hp, m.fir)) * g if wide else yl
        z[M_GL] += dl
        z[M_GR] += dr
        left[i] += z[M_GL] * yl
        right[i] += z[M_GR] * yr
    z[M_HPOS] = hp


# --- Les machines imaginaires et les modulations libres -----------------------------------------


@njit(**_J)
def _wanted(m, k):
    """Ce qu'un synthé demande : 0, ses oscillateurs tels quels ; sinon une machine, plus un. Des modulations branchées
    comptent."""
    sm = m.sm[k * OFF2 :]
    machine = int(sm[S_MACHINE])
    if machine > 0:
        return machine + 1
    for j in range(N_WIRES):
        if sm[S_FROM + j] > 0.5 and sm[S_TO + j] > 0.5:
            return 1
    return 0


@njit(**_J)
def _ripple(m, k, n, sr):
    """Fait tourner la seconde ondulation : sa valeur, le hasard tiré, où elle en est."""
    sm, st = m.sm[k * OFF2 :], m.lfo2[k]
    shape, turn, was = int(sm[S_LSHAPE2]), _LFO_STEPS[int(sm[S_LSYNC2])], st[2]
    if turn == 0.0:
        ph = _wrap(was + n * sm[S_LRATE2] / sr)
    elif m.iseq[I_PLAY] == 1:
        ph = (_clock(m) / turn) % 1.0
    else:
        ph = _wrap(was + n * m.sm[G_TEMPO] / (15.0 * sr * turn))
    st[2] = ph
    if ph < was:
        st[1] = _noise(m.rng, 24 + k)
    if shape == 0:
        y = math.sin(TAU * ph)
    elif shape == 1:
        y = 1.0 - 4.0 * abs((ph + 0.25) % 1.0 - 0.5)
    elif shape == 2:
        y = 2.0 * ph - 1.0
    elif shape == 3:
        y = 1.0 - 2.0 * ph
    elif shape == 4:
        y = 1.0 if ph < 0.5 else -1.0
    else:
        y = st[1]
    st[0] += (1.0 - math.exp(-n / (sr * 0.001))) * (y - st[0])


@njit(**_J)
def _clean(m, k):
    """Oublie tout ce que les filtres et les machines d'un synthé ont en mémoire."""
    m.hist[k, 1:] = 0.0
    m.q[k, :, Q_OWN:] = 0.0
    m.q[k, :, Q_DC : Q_DC + 2] = 0.0
    m.scrap[k] = 0.0
    m.S[k, :, M_Z : M_Z + 8] = 0.0
    m.S[k, :, M_ZR : M_ZR + 8] = 0.0
    m.S[k, :, M_FB] = 0.0
    m.S[k, :, M_FBR] = 0.0


@njit(**_J)
def _machine_render(m, k, want, n, sr, left, right, sharp):
    """Comme `_synth_render`, pour un synthé dont la source n'est pas ses deux oscillateurs. Quand on en change en jouant,
    l'ancienne s'éteint en quelques millisecondes, puis la nouvelle s'allume."""
    st = m.src[k]
    _wave(m, k, n, sr)
    _ripple(m, k, n, sr)
    sounding = False
    for v in range(N_VOICES):
        sounding = sounding or m.S[k, v, M_ASTAGE] != 0.0
    if st[0] != want and (st[1] <= 0.0 or not sounding):
        st[0] = want
        st[1] = 0.0 if sounding else 1.0
        _clean(m, k)
    now, full = int(st[0]), st[1]
    st[1] = min(1.0, full + n / (sr * 0.004)) if now == want else max(0.0, full - n / (sr * 0.004))
    for i in range(n):
        left[i] = right[i] = 0.0
    for v in range(N_VOICES):
        if m.S[k, v, M_ASTAGE] != 0.0:
            if now == 0:
                _synth_voice(m, k, v, n, sr, left, right, sharp)
            else:
                _machine_voice(m, k, v, now - 1, n, sr, left, right)
    m.cho[k, H_WIDTH] = m.sm[k * OFF2 + S_WIDTH]
    depth, g = m.sm[k * OFF2 + S_LVOL], m.lfo[k, L_GAIN]
    m.lfo[k, L_GAIN] = goal = 1.0 - 0.5 * depth * (1.0 - m.lfo[k, L_VALUE]) if depth > 1e-5 else 1.0
    for i in range(n):
        s = (i + 1.0) / n
        y = (g + (goal - g) * s) * (full + (st[1] - full) * s)
        left[i] *= y
        right[i] *= y


@njit(**_J)
def _mover(m, k, z, q, source):
    """Ce que vaut une source de modulation à cet instant, pour cette voix. Dans l'ordre de params.MOVERS."""
    if source == 1:
        return z[M_FENV]
    if source == 2:
        return z[M_AENV]
    if source == 3:
        return q[Q_ENV3]
    if source == 4:
        return m.lfo[k, L_VALUE]
    if source == 5:
        return m.lfo2[k, 0]
    if source == 6:
        return z[M_ACC]
    if source == 7:
        return min(1.0, max(-1.0, (z[M_PITCH] - 48.0) / 36.0))
    if source == 8:
        return q[Q_LUCK]
    return q[Q_ROAM + 1] + (q[Q_ROAM + 2] - q[Q_ROAM + 1]) * q[Q_ROAM] ** 2 * (3.0 - 2.0 * q[Q_ROAM])


@njit(**_J)
def _wire(m, k, z, q, machine, fresh, n, sr):
    """Branche les modulations : ce que chaque chose valait à la fin du tampon d'avant, et ce qu'elle vaudra à la fin de
    celui-ci."""
    sm, off, r = m.sm[k * OFF2 :], k * OFF2, 16 + 4 * k
    if fresh:
        q[Q_ENV3], q[Q_RISE] = 0.0, 1.0
        q[Q_LUCK] = _noise(m.rng, r + 1)
    if q[Q_RISE] == 1.0:
        q[Q_ENV3] += n / (sr * sm[S_A3])
        if q[Q_ENV3] >= 1.0:
            q[Q_ENV3], q[Q_RISE] = 1.0, 0.0
    else:
        q[Q_ENV3] *= math.exp(-3.0 * n / (sr * sm[S_D3]))
    _roam(q, Q_ROAM, m.rng, r + 1, 0.8 * n / sr)
    for j in range(1, 9):
        q[Q_WAS + j] = q[Q_NOW + j]
        q[Q_NOW + j] = 0.0
    for j in range(N_KNOBS):
        q[Q_FROM + j] = q[Q_AT + j]
        q[Q_AT + j] = 0.0
    q[Q_AT + _LFO_KNOB[machine]] = 0.5 * sm[S_LPW] * m.lfo[k, L_VALUE]  # en part de la course du bouton
    for j in range(N_WIRES):
        source, to, amount = int(sm[S_FROM + j]), int(sm[S_TO + j]), sm[S_AMOUNT + j]
        if source == 0 or to == 0:
            continue
        y = _mover(m, k, z, q, source)
        if to >= 9:
            q[Q_AT + to - 9] += amount * y
        elif to == W_PITCH:  # deux octaves au plus, et de quoi doser un simple vibrato
            q[Q_NOW + to] += 24.0 * amount * abs(amount) * y
        else:
            q[Q_NOW + to] += amount * y
    for j in range(N_KNOBS):
        i = (_ANALOG[j] if machine == 0 else S_KNOBS + N_KNOBS * (machine - 1) + j) + off
        x, value = q[Q_AT + j], m.sm[i]
        if x != 0.0:
            if m.islog[i] == 1:
                value = min(m.hi[i], max(m.lo[i], value * (m.hi[i] / m.lo[i]) ** x))
            else:
                value = min(m.hi[i], max(m.lo[i], value + x * (m.hi[i] - m.lo[i])))
        q[Q_AT + j] = value
    if fresh:
        for j in range(1, 9):
            q[Q_WAS + j] = q[Q_NOW + j]
        for j in range(N_KNOBS):
            q[Q_FROM + j] = q[Q_AT + j]


@njit(**_J)
def _braise(m, k, z, a, b, inc, n, sr2, wide, rb1, rb2, w1, w2, out):
    """La machine de toujours : deux oscillateurs. Ton 2, Écart 2, Largeur, Osc 1, Osc 2."""
    for i in range(n):
        s = (i + 1.0) / n
        semi, fine = a[0] + (b[0] - a[0]) * s, a[1] + (b[1] - a[1]) * s
        pw = min(0.97, max(0.03, a[2] + (b[2] - a[2]) * s))
        l1, l2 = a[3] + (b[3] - a[3]) * s, a[4] + (b[4] - a[4]) * s
        i1 = inc[i]
        i2 = min(0.45, i1 * 2.0 ** ((semi + 0.01 * (fine + z[M_DR2] - z[M_DR1])) / 12.0))
        z[M_PH1] = _wrap(z[M_PH1] + i1)
        z[M_PH2] = _wrap(z[M_PH2] + i2)
        out[0, i] = 0.42 * (l1 * _osc4(w1, z[M_PH1], i1, pw) + l2 * _osc4(w2, z[M_PH2], i2, pw))
        if wide:
            i1, i2 = min(0.45, i1 * rb1), min(0.45, i2 * rb2)
            z[M_PHB1] = _wrap(z[M_PHB1] + i1)
            z[M_PHB2] = _wrap(z[M_PHB2] + i2)
            out[1, i] = 0.42 * (l1 * _osc4(w1, z[M_PHB1], i1, pw) + l2 * _osc4(w2, z[M_PHB2], i2, pw))


@njit(**_J)
def _machine_voice(m, k, v, machine, n, sr, left, right):
    """Une voix dont la source est une machine, ou dont les réglages bougent d'eux-mêmes. Le filtre et les contours sont
    ceux de `_synth_voice`, toujours dans la qualité du moteur affiné."""
    z, q, sm, hist, fir = m.S[k, v], m.q[k, v], m.sm[k * OFF2 :], m.hist[k], m.sharp
    r5, r = 5 + 3 * k, 16 + 4 * k
    sr2 = 2.0 * sr
    fresh = z[M_HOLD] == 1.0
    z[M_HOLD] = 0.0
    _wire(m, k, z, q, machine, fresh, n, sr)
    kind = int(sm[S_FTYPE])
    kglide = 1.0 - math.exp(-3.0 / (sr * sm[S_GLIDE]))
    ka1 = 1.0 - math.exp(-1.466 / (sr * sm[S_AA]))
    kd1 = 1.0 - math.exp(-3.0 / (sr * sm[S_AD]))
    kr1 = 1.0 - math.exp(-3.0 / (sr * sm[S_AR]))
    ka2 = 1.0 - math.exp(-1.466 / (sr * sm[S_FA]))
    kd2 = 1.0 - math.exp(-3.0 / (sr * sm[S_FD]))
    kr2 = 1.0 - math.exp(-3.0 / (sr * sm[S_FR]))
    lfo = m.lfo[k, L_VALUE]
    kdr = n / (sr * 0.7)
    z[M_DR1] += kdr * (9.0 * _noise(m.rng, r5) - z[M_DR1])
    z[M_DR2] += kdr * (9.0 * _noise(m.rng, r5 + 1) - z[M_DR2])
    bend = 12.0 * sm[S_LPIT] ** 2 * lfo + m.bend[2 * k + 1]
    width = sm[S_WIDTH]
    wide = width > 1e-5
    fa = fb = da = db = 0.0
    rb1 = rb2 = 1.0
    if wide:
        if z[M_WIDE] == 0.0:
            for j in range(8):
                z[M_ZR + j] = z[M_Z + j]
            z[M_FBR] = z[M_FB]
            q[Q_DC + 1] = q[Q_DC]
            hist[1 + N_VOICES + v] = hist[1 + v]
        z[M_DRB1] += kdr * (9.0 * _noise(m.rng, r5) - z[M_DRB1])
        z[M_DRB2] += kdr * (9.0 * _noise(m.rng, r5 + 1) - z[M_DRB2])
        rb1 = 2.0 ** ((z[M_DRB1] - z[M_DR1] + 5.0 * width) / 1200.0)
        rb2 = 2.0 ** ((z[M_DRB2] - z[M_DR2] - 2.0 * q[Q_AT + 1]) / 1200.0)
        fa, fb = _blend(m.cho[k, H_WIDTH])
        ta, tb = _blend(width)
        da, db = (ta - fa) / n, (tb - fb) / n
    z[M_WIDE] = 1.0 if wide else 0.0
    pan = z[M_PAN] * width
    kg = 1.0 - math.exp(-n / (sr * 0.004))
    dl = kg * (z[M_LEV] * min(1.0, 1.0 - pan) - z[M_GL]) / n
    dr = kg * (z[M_LEV] * min(1.0, 1.0 + pan) - z[M_GR]) / n
    lcut = math.log2(sm[S_CUT]) + 2.5 * sm[S_LCUT] * lfo
    denv = 6.0 * sm[S_ENV] * (0.55 + 0.45 * z[M_VEL])

    # la hauteur d'abord, puis la source remplit son tampon
    raw, inc = m.raw, m.raw[2]
    for i in range(n):
        z[M_PITCH] += kglide * (z[M_TARGET] - z[M_PITCH])
        note = z[M_PITCH] + bend + q[Q_WAS + W_PITCH] + (q[Q_NOW + W_PITCH] - q[Q_WAS + W_PITCH]) * (i + 1.0) / n
        raw[3, i] = note
        inc[2 * i] = inc[2 * i + 1] = min(0.45, 440.0 * 2.0 ** ((note - 69.0 + 0.01 * z[M_DR1]) / 12.0) / sr2)
    a, b = q[Q_FROM : Q_FROM + N_KNOBS], q[Q_AT : Q_AT + N_KNOBS]
    if machine == 0:
        _braise(m, k, z, a, b, inc, 2 * n, sr2, wide, rb1, rb2, int(sm[S_WAVE1]), int(sm[S_WAVE2]), raw)
    elif machine == 1:
        _givre(q, a, b, inc, 2 * n, sr2, wide, fresh, raw)
    elif machine == 2:
        _gorge(q, a, b, inc, 2 * n, sr2, m.rng, r, wide, fresh, raw)
    elif machine == 3:
        _essaim(q, a, b, inc, 2 * n, sr2, m.rng, r, wide, fresh, raw)
    elif machine == 4:
        _maree(q, a, b, inc, 2 * n, sr2, m.rng, r, wide, fresh, m.waves, raw)
    else:
        _ferraille(q, m.scrap[k, v], a, b, inc, 2 * n, sr2, m.rng, r, wide, fresh, z[M_AENV], z[M_VEL], raw)

    kdc = TAU * 8.0 / sr2 if machine > 0 else 0.0  # une machine peut laisser traîner du continu, deux oscillateurs non
    hp = int(z[M_HPOS])
    for i in range(n):
        s = (i + 1.0) / n
        res = min(1.0, max(0.0, sm[S_RES] + q[Q_WAS + W_RES] + (q[Q_NOW + W_RES] - q[Q_WAS + W_RES]) * s))
        brute = min(1.0, max(0.0, sm[S_BRUTE] + q[Q_WAS + W_BRUTE] + (q[Q_NOW + W_BRUTE] - q[Q_WAS + W_BRUTE]) * s))
        low = 0.378 * min(1.0, max(0.0, sm[S_SUB] + q[Q_WAS + W_SUB] + (q[Q_NOW + W_SUB] - q[Q_WAS + W_SUB]) * s))
        air = 0.378 * min(1.0, max(0.0, sm[S_NOISE] + q[Q_WAS + W_HISS] + (q[Q_NOW + W_HISS] - q[Q_WAS + W_HISS]) * s))
        up = 6.0 * (q[Q_WAS + W_CUT] + (q[Q_NOW + W_CUT] - q[Q_WAS + W_CUT]) * s)
        r_ = 4.3 * res
        comp = 1.0 + 0.45 * r_
        amp = _adsr(z, M_AENV, M_ASTAGE, ka1, kd1, kr1, sm[S_AS])
        fen = _adsr(z, M_FENV, M_FSTAGE, ka2, kd2, kr2, sm[S_FS])
        fc = 2.0 ** (lcut + denv * fen + up + sm[S_KEY] * (raw[3, i] - 60.0) / 12.0)
        fc = min(max(fc, 20.0), 0.44 * sr)
        f = math.tan(math.pi * fc / sr2)
        for j in range(2 * i, 2 * i + 2):
            z[M_PHS] = _wrap(z[M_PHS] + 0.5 * inc[j])
            sub = low * _square4(z[M_PHS], 0.5 * inc[j], 0.5)
            hiss = air * _noise(m.rng, r5 + 2)
            x = raw[0, j]
            q[Q_DC] += kdc * (x - q[Q_DC])
            x = x - q[Q_DC] + hiss
            if wide:
                xr = raw[1, j]
                q[Q_DC + 1] += kdc * (xr - q[Q_DC + 1])
                xr = fa * x + sub + fb * (xr - q[Q_DC + 1] + air * _noise(m.rng, r5 + 2))
                yr = _synth_filter(z, M_ZR, M_FBR, xr, kind, f, r_, res, brute, comp)
                z[M_FBR] = yr * amp
                _push(hist, 1 + N_VOICES + v, hp, 1.55 * math.tanh(1.1 * yr))
            y = _synth_filter(z, M_Z, M_FB, x + sub, kind, f, r_, res, brute, comp)
            z[M_FB] = y * amp
            hp = _push(hist, 1 + v, hp, 1.55 * math.tanh(1.1 * y))
        fa += da
        fb += db
        g = (
            amp
            * (0.35 + 0.65 * z[M_VEL])
            * min(2.0, max(0.0, 1.0 + q[Q_WAS + W_GAIN] + (q[Q_NOW + W_GAIN] - q[Q_WAS + W_GAIN]) * s))
        )
        side = min(1.0, max(-1.0, q[Q_WAS + W_SIDE] + (q[Q_NOW + W_SIDE] - q[Q_WAS + W_SIDE]) * s))
        yl = _decimate(hist, 1 + v, hp, fir) * g
        yr = _decimate(hist, 1 + N_VOICES + v, hp, fir) * g if wide else yl
        z[M_GL] += dl
        z[M_GR] += dr
        left[i] += z[M_GL] * yl * min(1.0, 1.0 - side)
        right[i] += z[M_GR] * yr * min(1.0, 1.0 + side)
    z[M_HPOS] = hp


# --- Le sol -------------------------------------------------------------------------------------


@njit(**_J)
def _grounded(m, note, by):
    """La même note quand le sol passe `by` degrés plus haut : elle reste dans la gamme."""
    steps, tonic = SEVENS[int(m.now[KEY_SCALE])], max(0, int(m.now[KEY_TONIC]))
    octave, above, i = (int(note) - tonic) // 12, (int(note) - tonic) % 12, 6
    while steps[i] > above:
        i -= 1
    j = i + by
    return tonic + 12 * (octave + j // 7) + steps[j % 7] + above - steps[i]


@njit(**_J)
def _reground(m, t, by):
    """Le sol change pour cette ligne. Une note qui dure glisse vers sa nouvelle hauteur, sans repartir."""
    if by == m.ti[t, J_GROUND]:
        return
    m.ti[t, J_GROUND] = by
    synth, poly = t % 2 == 1, m.ti[t, J_POLY] == 1
    if m.ti[t, J_ARP] == 1:
        return  # l'arpège prend le nouveau sol à sa prochaine note
    for v in range(N_VOICES if synth and poly else 1):
        z = m.S[t // 2, v] if synth else m.B[t // 2]
        if z[M_GATE] == 0.0 or (z[M_OWN] != SEQ if poly else z[M_LIVE] > 0.0):
            continue  # muette, ou jouée à la main
        was, note = z[M_TARGET], float(_grounded(m, m.wrote[t, v], by))
        if was == note:
            continue
        z[M_TARGET] = note
        if synth:
            z[M_NOTE] = note
        _say(m, SAY_NOTE, N_DRUMS + t, note, 2 if z[M_ACC] > 0.0 else 1, 0, 0.0)
        _say(m, SAY_NOTE, N_DRUMS + t, was, 0, 0, 0.0)


@njit(**_J)
def _ground(m, X, CTL):
    """Le sol de ce pas : celui que tient la main, sinon celui du geste bouclé ou du morceau."""
    by = CTL[C_GROUND] - SOON if CTL[C_GROUND] != 0 else int(m.now[ST_GROUND])
    if m.log.shape[0] > 1 and by != m.staged[LS_GROUND]:
        m.staged[LS_GROUND] = by
        _log(m, LOG_STAGE, LS_GROUND, by, 0.0)
    for t in range(4):
        _reground(m, t, by if m.now[G_FOLLOW + t] > 0.5 else 0)
    X[X_GROUND] = by


# --- Séquenceur ---------------------------------------------------------------------------------


@njit(**_J)
def _melodic_step(m, X, cell, z, t, on, tie, steplen, gate):
    """Un pas d'une ligne à une seule note."""
    tied = m.ti[t, J_TIE] == 1
    if on:
        note = cell[P_NOTE] + m.ti[t, J_SHIFT]
        m.wrote[t, 0] = note
        if m.ti[t, J_GROUND] != 0:
            note = _grounded(m, note, m.ti[t, J_GROUND])
        _begin(m, N_DRUMS + t, z, float(note), cell[P_VEL], tied and z[M_GATE] > 0.0)
        m.tf[t, F_GATE] = 1e18 if tie else max(32.0, gate * steplen)
        m.ti[t, J_TIE] = 1 if tie else 0
        z[M_LIVE] = 0.0
        X[X_TRIG0 + N_DRUMS + t] += 1.0
    elif tied:  # la liaison mène à un silence : la note s'arrête ici
        _end(m, N_DRUMS + t, z)
        m.tf[t, F_GATE] = 0.0
        m.ti[t, J_TIE] = 0


@njit(**_J)
def _voice_on(m, k, note, vel, owner, pan, level):
    """Joue une note sur une voix, et rend laquelle : la sienne si elle sonne déjà, une libre, sinon la plus ancienne."""
    t, width = 2 * k + 1, m.sm[k * OFF2 + S_WIDTH]
    best, rank = 0, -1.0
    for v in range(N_VOICES):
        z = m.S[k, v]
        age = 1.0 - 1.0 / (2.0 + m.tf[t, F_AGE] - z[M_AGE])  # entre 0,5 et 1, grandit avec l'âge
        if z[M_ASTAGE] == 0.0:
            score = 2.0
        elif z[M_NOTE] == note and (z[M_OWN] == owner or z[M_GATE] == 0.0):
            score = 3.0
        else:
            score = age + (1.0 if z[M_GATE] == 0.0 else 0.0)
        if score > rank:
            best, rank = v, score
    z = m.S[k, best]
    m.tf[t, F_AGE] += 1.0
    z[M_AGE], z[M_OWN], z[M_NOTE], z[M_PAN], z[M_LEV] = m.tf[t, F_AGE], owner, note, pan, level
    if z[M_ASTAGE] == 0.0:  # voix muette : elle démarre droit à sa place
        z[M_GL] = level * min(1.0, 1.0 - pan * width)
        z[M_GR] = level * min(1.0, 1.0 + pan * width)
    _begin(m, N_DRUMS + t, z, note, vel, False)
    return best


@njit(**_J)
def _synth_off(m, k, owner):
    """Relâche ce que le séquenceur (ou la main) tient à ce synthé."""
    row = N_DRUMS + 2 * k + 1
    if m.ti[2 * k + 1, J_POLY] == 0:
        _end(m, row, m.S[k, 0])
        return
    for v in range(N_VOICES):
        if m.S[k, v, M_OWN] == owner and m.S[k, v, M_GATE] > 0.0:
            _end(m, row, m.S[k, v])


@njit(**_J)
def _voicing(m, P):
    """Passe de Mono à Poly, met ou enlève l'arpège : ce qui sonne s'éteint naturellement."""
    for k in range(2):
        t = 2 * k + 1
        poly = 1 if P[k * OFF2 + S_VOICES] > 0.5 else 0
        arp = 1 if P[k * OFF2 + S_ARP] > 0.5 else 0
        if poly == m.ti[t, J_POLY] and arp == m.ti[t, J_ARP]:
            continue
        m.ti[t, J_POLY], m.ti[t, J_ARP] = poly, arp
        m.arp[k, R_WHO] = m.arp[k, R_COUNT] = 0.0
        for v in range(N_VOICES):
            z = m.S[k, v]
            if z[M_GATE] > 0.0:
                _end(m, N_DRUMS + t, z)
            z[M_LIVE] = 0.0
            z[M_OWN] = FREE
        z = m.S[k, 0]
        z[M_PAN], z[M_LEV] = 0.0, 1.0  # la voix de Mono, toujours au centre
        if poly == 0 and z[M_ASTAGE] == 0.0:
            z[M_GL] = z[M_GR] = 1.0
        m.tf[t, F_GATE] = 0.0
        m.ti[t, J_TIE] = 0


@njit(**_J)
def _chord_step(m, X, cell, k, on, tie, steplen, gate):
    """Un pas d'un synthé en Poly. Une liaison tient les notes communes aux deux accords."""
    t = 2 * k + 1
    tied = m.ti[t, J_TIE] == 1
    if not on:
        if tied:
            _synth_off(m, k, SEQ)
            m.tf[t, F_GATE] = 0.0
            m.ti[t, J_TIE] = 0
        return
    count, shift = 1, m.ti[t, J_SHIFT]
    m.chord[0] = cell[P_NOTE] + shift
    for j in range(MAX_NOTES - 1):
        if cell[P_MORE + j] > 0:
            m.chord[count] = cell[P_MORE + j] + shift
            count += 1
    for j in range(count):
        m.chord[MAX_NOTES + j] = m.chord[j]
        if m.ti[t, J_GROUND] != 0:
            m.chord[j] = _grounded(m, m.chord[j], m.ti[t, J_GROUND])
    level = 1.0 / math.sqrt(count)  # un accord n'est pas plus fort qu'une note seule
    for v in range(N_VOICES):
        z = m.S[k, v]
        if z[M_OWN] != SEQ or z[M_GATE] == 0.0:
            continue
        kept = False
        for j in range(count):
            if tied and m.chord[j] > 0 and z[M_NOTE] == m.chord[j]:
                kept = True
                m.chord[j] = 0
                m.wrote[t, v] = m.chord[MAX_NOTES + j]
                z[M_LEV], z[M_PAN] = level, _SPREAD[j]
        if not kept:
            _end(m, N_DRUMS + t, z)
    for j in range(count):
        if m.chord[j] > 0:
            v = _voice_on(m, k, float(m.chord[j]), cell[P_VEL], SEQ, _SPREAD[j], level)
            m.wrote[t, v] = m.chord[MAX_NOTES + j]
    m.tf[t, F_GATE] = 1e18 if tie else max(32.0, gate * steplen)
    m.ti[t, J_TIE] = 1 if tie else 0
    X[X_TRIG0 + N_DRUMS + t] += 1.0


@njit(**_J)
def _live_chord(m, X, k, note, vel):
    """Une note jouée à la main en Poly, enfoncée ou relâchée. Les niveaux suivent le nombre de notes."""
    held = 0
    for v in range(N_VOICES):
        z = m.S[k, v]
        if z[M_OWN] == LIVE and z[M_GATE] > 0.0:
            if z[M_NOTE] == note:
                _end(m, T_SYNTH + 2 * k, z)
            else:
                held += 1
    if vel == 0:
        return
    level = 1.0 / math.sqrt(held + 1.0)
    for v in range(N_VOICES):
        z = m.S[k, v]
        if z[M_OWN] == LIVE and z[M_GATE] > 0.0:
            z[M_LEV] = level
    _voice_on(m, k, note, vel, LIVE, _SPREAD[held % MAX_NOTES], level)
    X[X_TRIG0 + T_SYNTH + 2 * k] += 1.0


# --- L'arpégiateur ------------------------------------------------------------------------------


@njit(**_J)
def _arp_chord(m, k, cell, on):
    """Un pas d'un synthé en arpège : il pose l'accord à égrener, ou le retire."""
    a = m.arp[k]
    if not on:
        a[R_COUNT] = 0.0
        return
    if a[R_COUNT] == 0.0:
        a[R_START] = m.seq[Q_COUNT] + 1.0 - m.seq[Q_NEXT] / max(1.0, m.seq[Q_LEN])
    shift, count = m.ti[2 * k + 1, J_SHIFT], 1
    a[R_NOTES], a[R_VEL] = cell[P_NOTE] + shift, cell[P_VEL]
    for j in range(MAX_NOTES - 1):
        if cell[P_MORE + j] > 0:
            a[R_NOTES + count] = cell[P_MORE + j] + shift
            count += 1
    a[R_COUNT] = count


@njit(**_J)
def _arp_pool(m, k):
    """Range par hauteur les notes à égrener, dans `pool` : (celles de la main, sinon l'accord écrit)."""
    row, a, pool = N_DRUMS + 2 * k + 1, m.arp[k], m.bus[11]
    count, vel, who = 0, 1.0, 2.0
    for h in range(m.held.shape[0]):
        if m.held[h, 0] == row + 1 and count < MAX_POOL:
            pool[count] = m.held[h, 1]
            vel = max(vel, float(m.held[h, 2]))
            count += 1
    if count == 0:
        who, count, vel = 1.0, int(a[R_COUNT]), a[R_VEL]
        for j in range(count):
            pool[j] = a[R_NOTES + j]
            if m.ti[2 * k + 1, J_GROUND] != 0:
                pool[j] = _grounded(m, pool[j], m.ti[2 * k + 1, J_GROUND])
    for i in range(1, count):
        x, j = pool[i], i
        while j > 0 and pool[j - 1] > x:
            pool[j] = pool[j - 1]
            j -= 1
        pool[j] = x
    return count, vel, who


@njit(**_J)
def _arp_note(m, k, count):
    """La note suivante de l'arpège."""
    a, mode, pool = m.arp[k], int(m.now[k * OFF2 + S_ARP]), m.bus[11]
    size = count * (1 + int(m.now[k * OFF2 + S_AOCT]))
    if mode == 4:
        j = min(size - 1, int(0.5 * (_noise(m.rng, 14 + k) + 1.0) * size))
        if size > 1 and pool[j % count] + 12.0 * (j // count) == a[R_NOTE]:  # jamais deux fois la même de suite
            j = (j + 1) % size
    else:
        j = int(a[R_RANK]) % (size if mode < 3 or size < 3 else 2 * size - 2)
        if j >= size:
            j = 2 * size - 2 - j
        if mode == 2:
            j = size - 1 - j
    a[R_RANK] += 1.0
    a[R_NOTE] = pool[j % count] + 12.0 * (j // count)
    return a[R_NOTE]


@njit(**_J)
def _arpeggio(m, X, k, c, sr):
    """Joue la note de l'arpège si c'est l'heure. Rend le nombre d'échantillons à calculer d'ici la suivante."""
    a, t = m.arp[k], 2 * k + 1
    count, vel, who = _arp_pool(m, k)
    if count == 0:
        a[R_WHO] = 0.0
        return c
    play = m.iseq[I_PLAY] == 1
    if play:
        unit = max(1.0, m.seq[Q_LEN])
        pos = m.seq[Q_COUNT] + 1.0 - m.seq[Q_NEXT] / unit
    else:
        unit, pos = 15.0 / m.now[G_TEMPO] * sr, a[R_TIME]
    rate = _ARP_STEPS[int(m.now[k * OFF2 + S_ARATE])]
    if who != a[R_WHO]:
        if a[R_WHO] == 0.0:
            a[R_RANK] = 0.0
        a[R_WHO], a[R_RATE] = who, rate
        a[R_FROM] = a[R_START] if who == 1.0 else (0.0 if play else pos)
        # la main se cale sur la grille ; un accord posé juste après le coup part tout de suite
        x = (pos - a[R_FROM]) / rate + 1e-6
        a[R_LAST] = math.floor(x) - (1.0 if x - math.floor(x) < 0.35 else 0.0)
    now = math.floor((pos - a[R_FROM]) / rate + 1e-6)
    if rate != a[R_RATE]:
        a[R_RATE], a[R_LAST] = rate, now
    if now != a[R_LAST]:
        a[R_LAST] = now
        rank = int(a[R_RANK])
        note = min(120.0, _arp_note(m, k, count))
        if m.ti[t, J_POLY] == 1:
            _synth_off(m, k, SEQ)
            _voice_on(m, k, note, vel, SEQ, _SPREAD[rank % 4], 1.0)
        else:
            _begin(m, N_DRUMS + t, m.S[k, 0], note, vel, False)
            m.S[k, 0, M_LIVE] = 0.0
        m.tf[t, F_GATE] = max(32.0, m.now[k * OFF2 + S_GATE] * rate * unit)
        X[X_TRIG0 + N_DRUMS + t] += 1.0
    return min(c, max(1, int(math.ceil((a[R_FROM] + (now + 1.0) * rate - pos) * unit))))


# --- Pads : les sons importés -------------------------------------------------------------------


@njit(**_J)
def _pad_on(m, X, kit, i, vel, owner):
    X[X_TRIG0 + T_PADS + i] += 1.0
    if kit.size[i] == 0:
        return
    base = PAD0 + i * PAD_STRIDE
    group = m.now[base + A_GROUP]
    for j in range(N_PADS):
        if j == i or (group > 0.0 and m.now[PAD0 + j * PAD_STRIDE + A_GROUP] == group):
            m.pv[j, 0, K_STAGE] = m.pv[j, 1, K_STAGE] = CUT
    w = 1 - m.pi[i, Z_VOICE]
    m.pi[i, Z_VOICE] = w
    z = m.pv[i, w]
    z[:] = 0.0
    z[K_ON], z[K_BODY], z[K_OWN], z[K_SIZE] = 1.0, 1.0, owner, kit.size[i]
    z[K_VEL] = 1.0 if vel >= 2 else 0.66
    z[K_POS] = m.now[base + A_START] * kit.size[i]
    _say(m, SAY_NOTE, T_PADS + i, 0, vel, 1 if m.now[base + A_MODE] == HIT else 0, 0.0)


@njit(**_J)
def _pad_off(m, i, owner, everything):
    """Relâche un pad. Un son joué d'un coup va jusqu'à sa fin, sauf si on arrête tout."""
    z = m.pv[i, m.pi[i, Z_VOICE]]
    if z[K_OWN] == owner and z[K_STAGE] == PLAYING and (everything or m.now[PAD0 + i * PAD_STRIDE + A_MODE] != HIT):
        z[K_STAGE] = RELEASED
        _say(m, SAY_NOTE, T_PADS + i, 0, 0, 0, 0.0)


@njit(**_J)
def _pad_step(m, X, kit, i, vel, on, tie):
    tied = m.pi[i, Z_TIE] == 1
    if not on or not tied:
        _pad_off(m, i, SEQ, False)
    if on and not tied and m.now[MUTE0 + T_PADS] == 0.0:
        _pad_on(m, X, kit, i, vel, SEQ)
    m.pi[i, Z_TIE] = 1 if on and tie else 0


@njit(**_J)
def _pads_render(m, kit, n, sr, left, right, dsend, rsend):
    sm = m.sm
    for i in range(N_PADS):
        if m.pv[i, 0, K_ON] == 0.0 and m.pv[i, 1, K_ON] == 0.0:
            continue
        base = PAD0 + i * PAD_STRIDE
        level = _gain(sm[base + A_LEVEL]) * (1.0 - sm[MUTE0 + T_PADS])
        pan = sm[base + A_PAN]
        gl, gr = level * min(1.0, 1.0 - pan), level * min(1.0, 1.0 + pan)
        gd, gv = 0.5 * sm[base + A_DELAY], 0.5 * sm[base + A_REVERB]
        inc = SOUND_RATE / sr * 2.0 ** (sm[base + A_TUNE] / 12.0)
        dur = sm[base + A_DECAY]
        kbody = 1.0 if dur > 29.0 else math.exp(-3.0 / (sr * dur))
        fc = sm[base + A_CUT]
        dull = fc < 19000.0
        f = math.tan(math.pi * min(fc, 0.44 * sr) / sr)
        loop = sm[base + A_MODE] == LOOPED
        katt, krel, kcut = 1.0 / (0.0004 * sr), 1.0 / (0.020 * sr), 1.0 / (0.003 * sr)
        kend = 1.0 / (0.002 * sr)
        for w in range(2):
            z = m.pv[i, w]
            if z[K_ON] == 0.0:
                continue
            if kit.size[i] != z[K_SIZE]:
                z[K_STAGE] = CUT  # le son du pad est en train de changer
            last = int(z[K_SIZE]) - 1
            beg = min(sm[base + A_START] * z[K_SIZE], z[K_SIZE] - 64.0)
            end = min(z[K_SIZE], max(beg + 64.0, sm[base + A_END] * z[K_SIZE]))
            for j in range(n):
                if z[K_STAGE] == PLAYING:
                    z[K_FADE] = min(1.0, z[K_FADE] + katt)
                else:
                    z[K_FADE] -= krel if z[K_STAGE] == RELEASED else kcut
                    if z[K_FADE] <= 0.0:
                        z[K_ON] = 0.0
                        break
                if z[K_POS] >= end:
                    if not loop:
                        z[K_ON] = 0.0
                        break
                    z[K_POS] = beg + (z[K_POS] - end) % (end - beg)
                g = z[K_FADE] * z[K_BODY] * z[K_VEL]
                if not loop:
                    g *= min(1.0, (end - z[K_POS]) / inc * kend)  # la coupe de fin ne claque pas
                z[K_BODY] *= kbody
                # lecture à une position fractionnaire : courbe d'Hermite à quatre points
                a = int(z[K_POS])
                u = z[K_POS] - a
                z[K_POS] += inc
                for c in range(2):
                    y0, y1 = kit.data[i, max(0, a - 1), c], kit.data[i, min(last, a), c]
                    y2, y3 = kit.data[i, min(last, a + 1), c], kit.data[i, min(last, a + 2), c]
                    c1, c2 = 0.5 * (y2 - y0), y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3
                    y = ((0.5 * (y3 - y0) + 1.5 * (y1 - y2)) * u + c2) * u * u + c1 * u + y1
                    if dull:
                        y = _svf(z, K_F + 2 * c, y, f, 1.41)[0]
                    y *= g * (gl if c == 0 else gr)
                    if c == 0:
                        left[j] += y
                    else:
                        right[j] += y
                    dsend[j] += gd * y
                    rsend[j] += gv * y


@njit(**_J)
def _lane(pts, n, steps, pos):
    """La position d'un bouton (0 à 1) à cet instant du morceau."""
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi) // 2
        if pts[mid, 0] <= pos:
            lo = mid + 1
        else:
            hi = mid
    if lo == 0:
        return pts[0, 1]
    if lo == n or steps:
        return pts[lo - 1, 1]
    return pts[lo - 1, 1] + (pts[lo, 1] - pts[lo - 1, 1]) * (pos - pts[lo - 1, 0]) / (pts[lo, 0] - pts[lo - 1, 0])


@njit(**_J)
def _position(m):
    return m.iseq[I_BAR] + (m.iseq[I_STEP] + 1.0 - m.seq[Q_NEXT] / max(1.0, m.seq[Q_LEN])) / N_STEPS


@njit(**_J)
def _settings(m, P, sc):
    """Les réglages de l'instant, puis par-dessus les gestes bouclés, puis ce que des pas imposent."""
    _base_settings(m, P, sc)
    looped = _looping(m, sc)
    if looped:
        _gestures(m, sc, True)
    _morph(m, sc)
    if looped:
        _gestures(m, sc, False)
    if m.iseq[I_LOCKS] > 0:
        for row in range(N_ROWS):
            for j in range(MAX_LOCKS):
                i = m.lock[row, j] - 1
                if i >= 0:
                    m.lockv[row, j, 1] = m.now[i]
                    m.now[i] = m.lockv[row, j, 0]


@njit(**_J)
def _looping(m, sc):
    """Des gestes bouclés tournent-ils en ce moment ?"""
    if m.iseq[I_PLAY] == 0 or m.iseq[I_AT] < 0:
        return False
    return sc.movers[m.iseq[I_BANK], m.iseq[I_PAT], 0] > 0 or m.iseq[I_ALONE] > 0


@njit(**_J)
def _gestures(m, sc, fades):
    """Rejoue les gestes de chaque motif qui joue : celui que suivent les pistes, puis ceux des pistes à part.

    `fades` : ceux des fondus, à jouer avant les autres. Les autres bougent autour du son qui en résulte.
    """
    _gestures_of(m, sc, fades, m.iseq[I_PAT], m.iseq[I_AT], -1)
    if m.iseq[I_ALONE] > 0:
        for t in range(N_TRACKS):
            if m.alone[t, A_PAT] > 0:
                _gestures_of(m, sc, fades, m.alone[t, A_PAT] - 1, m.alone[t, A_AT], t)


@njit(**_J)
def _gestures_of(m, sc, fades, pat, step, track):
    """Ceux d'un motif. Chacun bouge autour de la position du bouton, qui reste à la main.

    `track` : la piste qui le joue à part, et dont lui seul fait bouger les boutons ; -1 pour les autres.
    """
    b = m.iseq[I_BANK]
    at = MOVE_RES * (step + 1.0 - m.seq[Q_NEXT] / max(1.0, m.seq[Q_LEN]))
    for j in range(N_MOVES):
        i, n = sc.movers[b, pat, j] - 1, sc.laps[b, pat, j]
        if i < 0:
            return
        if i >= MUTE0 or n < 1 or sc.hold[i] != 0 or (MORPH0 <= i < MIX0) != fades:
            continue
        own = m.owner[i]
        if own != track and (track >= 0 or (own >= 0 and m.alone[own, A_PAT] > 0)):
            continue
        pos = at % n
        a = min(n - 1, int(pos))
        y = sc.moves[b, pat, j, a]
        y += (pos - a) * (sc.moves[b, pat, j, a + 1 if a + 1 < n else 0] - y)
        m.now[i] = _place(m, i, min(1.0, max(0.0, _where(m, i) + y)))


@njit(**_J)
def _linked(m, sc):
    """Une macro pousse-t-elle quelque chose dans ce morceau ? Oublie sinon ce que la dernière a déplacé."""
    if m.iseq[I_PUSHED] == 1:
        m.kept[:] = np.nan
    m.iseq[I_PUSHED] = 0
    for k in range(N_MACROS):
        for i in range(MUTE0):
            if sc.link[k, i] != 0.0:
                m.iseq[I_PUSHED] = 1
                return


@njit(**_J)
def _pushed_settings(m, P, sc):
    """Comme `_settings`, macros comprises. À part : l'autre doit calculer au bit près comme avant qu'elles existent."""
    _base_settings(m, P, sc)
    looped = _looping(m, sc)
    if looped:
        _gestures(m, sc, True)
    _macros(m, sc, True)
    _morph(m, sc)
    if looped:
        _gestures(m, sc, False)
    _macros(m, sc, False)
    if m.iseq[I_LOCKS] > 0:
        for row in range(N_ROWS):
            for j in range(MAX_LOCKS):
                i = m.lock[row, j] - 1
                if i >= 0:
                    m.lockv[row, j, 1] = m.now[i]
                    m.now[i] = m.lockv[row, j, 0]


@njit(**_J)
def _macros(m, sc, fades):
    """Pousse les boutons liés aux macros, autour de la position où ils sont. `fades` : ceux des fondus, avant les
    autres."""
    first, last = (MORPH0, MACRO0) if fades else (0, MUTE0)
    for i in range(first, last):
        x = 0.0
        for k in range(N_MACROS):
            x += sc.link[k, i] * m.now[MACRO0 + k]
        if fades or not MORPH0 <= i < MIX0:
            m.kept[i] = m.now[i]
        if x != 0.0 and (fades or not MORPH0 <= i < MIX0):
            m.now[i] = _place(m, i, min(1.0, max(0.0, _where(m, i) + x)))


@njit(**_J)
def _where(m, i):
    """La position d'un bouton, de 0 à 1."""
    if m.islog[i] == 1:
        return math.log(m.now[i] / m.lo[i]) / math.log(m.hi[i] / m.lo[i])
    return (m.now[i] - m.lo[i]) / (m.hi[i] - m.lo[i])


@njit(**_J)
def _morph(m, sc):
    """Fait glisser chaque ligne mélodique vers son second son. Les choix, eux, basculent à mi-chemin."""
    for t in range(4):
        f = m.now[MORPH0 + t]
        if f <= 0.0:
            continue
        off = t // 2 * OFF2
        first, last = (B_WAVE, B_REVERB) if t % 2 == 0 else (S_WAVE1, S_END)
        for i in range(first + off, last + off + 1):
            goal = sc.goal[i]
            if goal < 0.0:
                continue
            if m.isint[i] == 1:
                if f >= 0.5:
                    m.now[i] = _place(m, i, goal)
            else:
                x = _where(m, i)
                m.now[i] = _place(m, i, x + f * (goal - x))


@njit(**_J)
def _place(m, i, x):
    """La valeur d'un bouton placé à x, de 0 à 1."""
    if m.islog[i] == 1:
        return m.lo[i] * (m.hi[i] / m.lo[i]) ** x
    v = m.lo[i] + x * (m.hi[i] - m.lo[i])
    return math.floor(v + 0.5) if m.isint[i] == 1 else v


@njit(**_J)
def _unlock(m, row):
    """Rend leurs réglages habituels à cette rangée."""
    for j in range(MAX_LOCKS):
        i = m.lock[row, j] - 1
        if i >= 0:
            m.lock[row, j] = 0
            m.iseq[I_LOCKS] -= 1
            m.now[i] = m.lockv[row, j, 1]
            if m.jump[i] == 1:
                m.sm[i] = m.now[i]


@njit(**_J)
def _lock(m, row, cell):
    """Donne à la rangée les réglages propres à ce pas. Ils restent jusqu'à son prochain coup."""
    if m.lock[row, 0] == 0 and cell[P_LOCK] == 0:
        return
    _unlock(m, row)
    for j in range(MAX_LOCKS):
        i = int(cell[P_LOCK + 2 * j]) - 1
        if 0 <= i < MUTE0:
            m.lock[row, j] = i + 1
            m.iseq[I_LOCKS] += 1
            m.lockv[row, j, 1] = m.now[i]
            m.now[i] = m.lockv[row, j, 0] = _place(m, i, cell[P_LOCK + 2 * j + 1] / LOCK_ONE)
            if m.jump[i] == 1:
                m.sm[i] = m.now[i]


@njit(**_J)
def _base_settings(m, P, sc):
    """Les réglages de l'interface, ou ceux du morceau pendant qu'il joue."""
    if m.iseq[I_PLAY] == 0 or m.iseq[I_SONG] == 0:
        for i in range(N_PARAMS):
            m.now[i] = P[i]
        return
    b, bar = m.iseq[I_BANK], m.iseq[I_BAR]
    pos = _position(m)
    for i in range(MUTE0):
        n = sc.count[b, i]
        if n == 0 or sc.hold[i] != 0:
            m.now[i] = P[i]
            continue
        x = min(1.0, max(0.0, _lane(sc.points[b, i], n, m.isint[i] == 1, pos)))
        if m.islog[i] == 1:
            m.now[i] = m.lo[i] * (m.hi[i] / m.lo[i]) ** x
        else:
            v = m.lo[i] + x * (m.hi[i] - m.lo[i])
            m.now[i] = math.floor(v + 0.5) if m.isint[i] == 1 else v
    for t in range(N_TRACKS):
        i = MUTE0 + t
        m.now[i] = 1.0 if P[i] > 0.0 or sc.bars[b, bar, 1 + t] > 0 else 0.0
        if sc.count[b, i] > 0 and _lane(sc.points[b, i], sc.count[b, i], True, pos) > 0.5:
            m.now[i] = 1.0  # coupée au milieu d'une mesure


@njit(**_J)
def _length(PAT, pat, row):
    """Les pas que joue une rangée avant de recommencer."""
    n = int(PAT[pat, row, 0, P_LEN])
    return min(MAX_STEPS, n) if n > 0 else N_STEPS


@njit(**_J)
def _next_bar(m, PAT, CTL, sc):
    """Ce que jouera la prochaine mesure : (y en a-t-il une, est-ce le morceau, mesure, motif, pas du motif)."""
    bar = m.iseq[I_BAR]
    if CTL[C_SONG] == 1:
        b = m.iseq[I_BANK]
        size = sc.size[b]
        bar += 1
        if m.iseq[I_SONG] == 0 or m.iseq[I_SEEK] != CTL[C_SEEK]:
            bar = CTL[C_BAR]
        elif CTL[C_LOOP] == 1 and bar == min(size, CTL[C_LOOPB]):
            bar = CTL[C_LOOPA] if CTL[C_LOOPA] < size else 0  # le morceau a pu raccourcir depuis
        if bar < 0 or bar >= size:
            return False, 1, bar, 0, 0
        pat, first = sc.bars[b, bar, 0], bar
        while first > 0 and sc.bars[b, first - 1, 0] == pat:  # un motif long se déroule sur plusieurs mesures
            first -= 1
        return True, 1, bar, min(N_PATTERNS - 1, max(0, pat)), (bar - first) * N_STEPS
    want, now, at = min(N_PATTERNS - 1, max(0, CTL[C_PATTERN])), m.iseq[I_PAT], m.iseq[I_AT] + 1
    if m.iseq[I_STEP] < 0:
        return True, 0, bar, want, 0
    if want != now:
        turn = N_STEPS
        if CTL[C_LAUNCH] == 1:
            for row in range(N_ROWS):
                if m.alone[min(row, T_PADS), A_PAT] == 0:
                    turn = max(turn, _length(PAT, now, row))
            turn = (turn + N_STEPS - 1) // N_STEPS * N_STEPS
        if at % turn == 0:
            return True, 0, bar, want, 0
    return True, 0, bar, now, at


@njit(**_J)
def _next_alone(m, PAT, CTL, t, song):
    """Ce que jouera cette piste à la prochaine mesure : (le motif qu'elle joue à part, ou 0 si elle suit ; son pas).

    À lire avant de changer de motif. `song` : c'est le morceau qui joue, et personne n'y est à part.
    """
    if song == 1:
        return 0, 0
    want, now, at = min(N_PATTERNS, max(0, CTL[C_ALONE + t])), m.alone[t, A_PAT], m.alone[t, A_AT] + 1
    if want == now or m.iseq[I_STEP] < 0:
        return want, at if want == now else 0
    playing = now - 1
    if now == 0:
        playing, at = m.iseq[I_PAT], m.iseq[I_AT] + 1
        if want - 1 == playing:  # elle garde ce qu'elle joue : rien ne reprend du début
            return want, at
    if CTL[C_LAUNCH] == 1:
        turn = N_STEPS
        for row in range(t, N_ROWS if t == T_PADS else t + 1):
            turn = max(turn, _length(PAT, playing, row))
        if at % ((turn + N_STEPS - 1) // N_STEPS * N_STEPS) != 0:
            return now, at
    return want, 0


@njit(**_J)
def _part(m, PAT, CTL, song):
    """À la barre, donne à chaque piste le motif qu'on lui a lancé, ou la rend aux autres."""
    m.iseq[I_ALONE] = 0
    for t in range(N_TRACKS):
        was = m.alone[t, A_PAT]
        pat, at = _next_alone(m, PAT, CTL, t, song)
        m.alone[t, A_PAT], m.alone[t, A_AT] = pat, at
        if pat > 0:
            m.iseq[I_ALONE] += 1
        if pat != was and m.log.shape[0] > 1:
            _log(m, LOG_ALONE, t, pat, at)


@njit(**_J)
def _reads(m, row):
    """Où lit cette rangée : son motif, et le pas où elle en est."""
    t = min(row, T_PADS)
    if m.alone[t, A_PAT] > 0:
        return m.alone[t, A_PAT] - 1, m.alone[t, A_AT]
    return m.iseq[I_PAT], m.iseq[I_AT]


@njit(**_J)
def _advance(m, P, PAT, CTL, sc):
    """Passe au pas suivant. Rend False quand le morceau est fini."""
    s = (m.iseq[I_STEP] + 1) % N_STEPS
    # avance ou retour rapide : la mesure change tout de suite, le pas continue, et le rythme avec lui
    quick = CTL[C_QUICK] == 1 and CTL[C_SONG] == 1 and m.iseq[I_SONG] == 1 and m.iseq[I_SEEK] != CTL[C_SEEK]
    if s == 0 or quick:
        ok, m.iseq[I_SONG], bar, pat, at = _next_bar(m, PAT, CTL, sc)
        if m.iseq[I_SONG] == 1:
            m.iseq[I_SEEK] = CTL[C_SEEK]
        if not ok:
            return False
        if s == 0:
            _part(m, PAT, CTL, m.iseq[I_SONG])
        m.iseq[I_BAR], m.iseq[I_PAT], m.iseq[I_AT] = bar, pat, at + s
    else:
        m.iseq[I_AT] += 1
        for t in range(N_TRACKS):
            m.alone[t, A_AT] += 1
    if s == 0:
        for t in range(N_TRACKS):  # les coupures préparées tombent sur la barre
            if CTL[C_MUTES + t] > 0:
                P[MUTE0 + t] = 1.0 if CTL[C_MUTES + t] == 2 else 0.0
                CTL[C_MUTES + t] = 0
        for t in range(4):  # et les transpositions aussi
            if CTL[C_SHIFTS + t] != 0:
                CTL[C_SHIFT + t] = CTL[C_SHIFTS + t] - SOON
                CTL[C_SHIFTS + t] = 0
        if CTL[C_GROUNDS] != 0:  # et le sol
            CTL[C_GROUND] = 0 if CTL[C_GROUNDS] == FREED else CTL[C_GROUNDS]
            CTL[C_GROUNDS] = 0
    m.iseq[I_STEP] = s
    return True


@njit(**_J)
def _lucky(m, odds, lap):
    """Ce pas joue-t-il à ce tour de boucle ?"""
    if odds == 0:
        return True
    if odds > 100:
        return lap % (odds - 100) == odds - 101
    return 50.0 * (_noise(m.rng, 11) + 1.0) < odds


@njit(**_J)
def _hit(m, X, PAT, kit, row, pat, i, on, last, steplen):
    """Joue un coup d'une rangée, ou son silence. `last` : c'est le dernier coup de ce pas."""
    cell = PAT[pat, row, i]
    vel, tie = int(cell[P_VEL]), last and cell[P_TIE] > 0
    if on:
        _lock(m, row, cell)
    if row < N_DRUMS:
        if on and m.now[MUTE0 + row] == 0.0:
            _drum_trigger(m, X, row, vel)
    elif row >= T_PADS:
        _pad_step(m, X, kit, row - T_PADS, vel, on, tie)
    else:
        t = row - N_DRUMS
        k = t // 2
        if t % 2 == 0:
            _melodic_step(m, X, cell, m.B[k], t, on, tie, steplen, 0.55)
        elif m.ti[t, J_ARP] == 1:
            _arp_chord(m, k, cell, on)
        elif m.ti[t, J_POLY] == 1:
            _chord_step(m, X, cell, k, on, tie, steplen, m.now[k * OFF2 + S_GATE])
        else:
            _melodic_step(m, X, cell, m.S[k, 0], t, on, tie, steplen, m.now[k * OFF2 + S_GATE])


@njit(**_J)
def _cue(m, X, PAT, kit, row, pat, at, turn, steplen, ahead):
    """Joue le pas `at` d'une rangée, ou le programme s'il est décalé ou roulé.

    `ahead` : c'est le pas d'après, qui ne compte que s'il part en avance. `turn` : le pas que la
    boucle de pas joue à sa place, ou -1.
    """
    size = _length(PAT, pat, row)
    i = (turn if turn >= 0 else at) % size
    cell = PAT[pat, row, i]
    on, shift, name = cell[P_VEL] > 0, 0.01 * cell[P_SHIFT], pat * MAX_STEPS + i + 1
    wait = 0.0
    if ahead:
        if not on or shift >= 0.0:
            return
        on = _lucky(m, int(cell[P_ODDS]), at // size)
        m.early[row] = name if on else -name
        if not on:
            return
        wait = (1.0 + shift) * steplen
    else:
        was = m.early[row]
        m.early[row] = 0
        if on and shift < 0.0 and was == name:
            return  # il est déjà parti
        on = on and not (shift < 0.0 and was == -name) and _lucky(m, int(cell[P_ODDS]), at // size)
        if on and shift > 0.0:
            wait = shift * steplen
    hits = max(1, int(cell[P_ROLL])) if on else 1
    gap = steplen if hits == 1 else steplen * (1.0 - shift) / hits  # un roulement tient avant le pas suivant
    if wait == 0.0:
        _hit(m, X, PAT, kit, row, pat, i, on, hits == 1, gap)
        hits -= 1
        wait = gap
        if hits == 0:
            return
    elif not ahead and row >= T_PADS and m.pi[row - T_PADS, Z_TIE] == 0:
        _pad_off(m, row - T_PADS, SEQ, False)  # le son d'avant s'arrête à l'heure
    w = m.due[row, at & 1]
    if w[W_LEFT] == 0.0:
        m.iseq[I_DUE] += 1
    w[W_TIME], w[W_PAT], w[W_CELL], w[W_LEFT], w[W_GAP] = wait, pat, i, hits, gap


@njit(**_J)
def _fire(m, X, PAT, kit):
    """Joue les coups dont l'heure est venue."""
    for row in range(N_ROWS):
        for a in range(2):
            w = m.due[row, a]
            while w[W_LEFT] > 0.0 and w[W_TIME] <= 0.0:
                w[W_LEFT] -= 1.0
                _hit(m, X, PAT, kit, row, int(w[W_PAT]), int(w[W_CELL]), True, w[W_LEFT] == 0.0, w[W_GAP])
                w[W_TIME] += w[W_GAP]
                if w[W_LEFT] == 0.0:
                    m.iseq[I_DUE] -= 1


@njit(**_J)
def _forget(m):
    """Oublie ce qui était programmé entre deux pas."""
    m.due[:, :, W_LEFT] = 0.0
    m.early[:] = 0
    m.iseq[I_DUE] = 0


@njit(**_J)
def _turning(CTL, k):
    """Le pas que joue la boucle de pas à son k-ième tour, ou -1 si aucun pas n'est tenu."""
    count = 0
    for s in range(MAX_STEPS):
        count += CTL[C_STEPS + s // 32] >> (s % 32) & 1
    if count == 0:
        return -1
    k %= count
    for s in range(MAX_STEPS):
        if CTL[C_STEPS + s // 32] >> (s % 32) & 1:
            if k == 0:
                return s
            k -= 1
    return -1


@njit(**_J)
def _elsewhere(m):
    """À quel pas en est la machine que l'on suit."""
    return m.sync[SY_AT] + (m.seq[Q_FRAME] - m.sync[SY_FRAME]) * m.sync[SY_RATE]


@njit(**_J)
def _entry(m):
    """Combien d'échantillons attendre avant le premier pas, pour tomber avec la machine que l'on suit."""
    m.seq[Q_SHIFT] = 0.0
    if m.sync[SY_ON] == 0.0:
        return 0.0
    here = _elsewhere(m)
    if m.sync[SY_RUN] == 0.0:  # elle ne donne que le tempo : on se cale sur son prochain pas
        first = math.ceil(here)
    elif here < 1.0:  # elle vient de partir
        first = 0.0
    else:  # elle joue déjà : on la rejoint à la prochaine mesure
        first = N_STEPS * math.ceil(here / N_STEPS)
    m.seq[Q_SHIFT] = first
    return max(0.0, (first - here) / m.sync[SY_RATE])


@njit(**_J)
def _pulled(m, s, swing):
    """La durée d'un pas quand on suit une autre machine : celle qui fait tomber le pas suivant avec elle."""
    here, late = _elsewhere(m), swing if s % 2 == 1 else 0.0
    n = m.seq[Q_COUNT] + 1.0 + m.seq[Q_SHIFT]
    if abs(here - n - late) > 1.5:  # trop loin pour se rattraper : on repart d'où elle en est
        m.seq[Q_SHIFT] += math.floor(here - n - late + 0.5)
        n = m.seq[Q_COUNT] + 1.0 + m.seq[Q_SHIFT]
    usual = 1.0 - swing if s % 2 == 1 else 1.0 + swing
    long = n + 1.0 + (0.0 if s % 2 == 1 else swing) - here
    return min(1.6 * usual, max(0.4 * usual, long)) / m.sync[SY_RATE]


@njit(**_J)
def _step(m, X, P, PAT, CTL, sc, kit, sr):
    s = m.iseq[I_STEP]
    swing = P[G_SWING] * 0.66
    steplen = 15.0 / P[G_TEMPO] * sr * (1.0 + swing if s % 2 == 0 else 1.0 - swing)
    if m.sync[SY_ON] > 0.0:
        steplen = _pulled(m, s, swing)
    if s % 2 == 0:  # l'horloge des machines ignore le swing : deux pas à la fois
        _say(m, SAY_CLOCK, -1, steplen / (1.0 + swing), 0, 0, 0.0)
    m.seq[Q_NEXT] += steplen
    m.seq[Q_LEN] = steplen
    m.seq[Q_COUNT] += 1.0
    if s % 4 == 0:
        m.stage[E_BEAT] = 0.0
    if m.iseq[I_PUSHED] == 1:
        _pushed_settings(m, P, sc)
    else:
        _settings(m, P, sc)  # avant de déclencher : les coupures et la tenue valent dès ce pas
    _voicing(m, m.now)
    pat, at = m.iseq[I_PAT], m.iseq[I_AT]
    for t in range(4):
        m.ti[t, J_SHIFT] = CTL[C_SHIFT + t] + int(m.now[ST_SHIFT + t])
    _ground(m, X, CTL)
    turn, after = _turning(CTL, m.iseq[I_TURN] + 1), -1
    m.iseq[I_TURN] = m.iseq[I_TURN] + 1 if turn >= 0 else -1
    if turn >= 0:
        after = _turning(CTL, m.iseq[I_TURN] + 1)
    rows = CTL[C_STEPROWS]
    if m.log.shape[0] > 1:
        if m.iseq[I_SONG] == 1:
            _log(m, LOG_SONG, pat, at, 0.0)
        else:
            _log_step(m, PAT, turn, rows)
    # l'ouvert avant le fermé : sur un même pas, le charley fermé l'emporte
    for k in range(N_ROWS):
        row = 4 if k == 3 else (3 if k == 4 else k)
        own, here = _reads(m, row)
        _cue(m, X, PAT, kit, row, own, here, turn if rows >> row & 1 else -1, steplen, False)
    # puis les notes du pas d'après qui partent en avance
    ok, song, nextpat, nextat = True, 0, pat, at + 1
    if s == N_STEPS - 1:
        ok, song, _, nextpat, nextat = _next_bar(m, PAT, CTL, sc)
    if ok:
        for row in range(N_ROWS):
            own, there = nextpat, nextat
            if s == N_STEPS - 1:
                alone, first = _next_alone(m, PAT, CTL, min(row, T_PADS), song)
                if alone > 0:
                    own, there = alone - 1, first
            elif m.iseq[I_ALONE] > 0:
                own, there = _reads(m, row)
                there += 1
            _cue(m, X, PAT, kit, row, own, there, after if rows >> row & 1 else -1, steplen, True)
    if CTL[C_REPEAT] > 0 and s % CTL[C_REPEAT] == 0:
        for h in range(m.held.shape[0]):
            row = m.held[h, 0] - 1
            own, here = _reads(m, max(0, row))
            if (row >= N_DRUMS and row < T_PADS) or (
                row >= 0 and PAT[own, row, here % _length(PAT, own, row), P_VEL] == 0
            ):
                _play(m, X, kit, row, m.held[h, 1], m.held[h, 2], True)
    if CTL[C_CLICK] == 1 and s % 4 == 0:
        m.seq[Q_CLICK], m.seq[Q_CLICKPH] = 1.0, 0.0
        m.seq[Q_CLICKHZ] = 1760.0 if s == 0 else 1175.0
    X[X_STEP] = s
    X[X_PATTERN] = pat
    X[X_ORIGIN] = m.seq[Q_COUNT] - at
    X[X_AT] = at
    X[X_TURN] = turn
    for t in range(N_TRACKS):
        X[X_ALONE + t], X[X_FROM + t] = m.alone[t, A_PAT], m.seq[Q_COUNT] - m.alone[t, A_AT]


@njit(**_J)
def _halt(m, X, CTL):
    if m.iseq[I_PLAY] == 1:
        if m.log.shape[0] > 1:
            _log(m, LOG_STOP, 0.0, 0.0, 0.0)
        m.iseq[I_PLAY] = 0
        for k in range(2):
            _end(m, N_DRUMS + 2 * k, m.B[k])
            _synth_off(m, k, SEQ)
        for i in range(N_PADS):
            _pad_off(m, i, SEQ, True)
            m.pi[i, Z_TIE] = 0
        m.tf[:, F_GATE] = 0.0
        m.ti[:, J_TIE] = 0
        _forget(m)
        m.lock[:] = 0
        m.iseq[I_LOCKS] = 0
        m.arp[:, R_COUNT] = m.arp[:, R_WHO] = 0.0
        _say(m, SAY_STOP, -1, 0, 0, 0, 0.0)
    m.iseq[I_PAT] = CTL[C_PATTERN]
    X[X_STEP] = X[X_AT] = X[X_TURN] = -1.0
    m.iseq[I_TURN] = -1
    X[X_PATTERN] = CTL[C_PATTERN]
    m.alone[:] = 0
    m.iseq[I_ALONE] = 0
    for t in range(N_TRACKS):
        X[X_ALONE + t] = CTL[C_ALONE + t]


@njit(**_J)
def _play(m, X, kit, row, note, vel, again):
    """Joue à la main une rangée quelconque, ou la relâche. `again` : la note tenue est répétée."""
    if m.log.shape[0] > 1 and m.iseq[I_PLAY] == 1:
        _log(m, LOG_NOTE, row, note, vel + LOG_AGAIN if again else vel)
    if vel > 0 and m.iseq[I_LOCKS] > 0:
        _unlock(m, row)
    if row < N_DRUMS:
        if vel > 0:
            _drum_trigger(m, X, row, vel)
        return
    if row >= T_PADS:
        if vel > 0:
            _pad_on(m, X, kit, row - T_PADS, vel, LIVE)
        else:
            _pad_off(m, row - T_PADS, LIVE, False)
        return
    t = row - N_DRUMS
    k = t // 2
    if m.ti[t, J_ARP] == 1:
        return  # l'arpège lit lui-même les touches tenues
    if t % 2 == 1 and m.ti[t, J_POLY] == 1:
        _live_chord(m, X, k, float(note), vel)
        return
    z = m.B[k] if t % 2 == 0 else m.S[k, 0]
    if vel > 0:
        _begin(m, row, z, float(note), vel, not again and z[M_LIVE] > 0.0 and z[M_GATE] > 0.0)
        z[M_LIVE] = float(note)
        m.tf[t, F_GATE] = 1e18
        X[X_TRIG0 + row] += 1.0
    elif z[M_LIVE] == float(note):
        _end(m, row, z)
        z[M_LIVE] = 0.0
        m.tf[t, F_GATE] = 0.0


@njit(**_J)
def _events(m, X, CTL, EV, kit, seen, told, first):
    """Joue les notes arrivées dans une file : celle de la main (0 à 255), ou celle des claviers MIDI (la suite)."""
    while m.iseq[seen] < CTL[told]:
        e = first + m.iseq[seen] % N_EVENTS
        row, note, vel = EV[e, 0], EV[e, 1], EV[e, 2]
        m.iseq[seen] += 1
        free = -1
        for h in range(m.held.shape[0]):  # ce qui est tenu, pour la répétition
            if m.held[h, 0] == row + 1 and m.held[h, 1] == note:
                m.held[h, 0] = 0
            if m.held[h, 0] == 0:
                free = h
        if vel > 0 and free >= 0:
            m.held[free, 0], m.held[free, 1], m.held[free, 2] = row + 1, note, vel
        # avec la répétition, le premier coup attend lui aussi la grille
        if vel == 0 or CTL[C_REPEAT] == 0 or m.iseq[I_PLAY] == 0:
            _play(m, X, kit, row, note, vel, False)


# --- Effets et mixage ---------------------------------------------------------------------------


@njit(**_J)
def _pads_track(m, kit, n, sr, left, right, dsend, rsend):
    """Les pads, à part s'ils passent dans leur tranche de la table de mixage."""
    peak = 0.0
    if not _busy(m, T_PADS) and not _pumped(m, T_PADS):
        for i in range(n):  # ce que les pads ajoutent se lit par différence
            m.bus[7, i], m.bus[8, i] = left[i], right[i]
        _pads_render(m, kit, n, sr, left, right, dsend, rsend)
        for i in range(n):
            peak = max(peak, abs(left[i] - m.bus[7, i]), abs(right[i] - m.bus[8, i]))
        m.mix[T_PADS, Y_PEAK] = max(m.mix[T_PADS, Y_PEAK], peak)
        return
    for c in range(7, 11):
        for i in range(n):
            m.bus[c, i] = 0.0
    _pads_render(m, kit, n, sr, m.bus[7], m.bus[8], m.bus[9], m.bus[10])
    for c in range(4):
        _bite(m, T_PADS, c, m.bus[7 + c], n, sr)
        _equal(m, T_PADS, c, m.bus[7 + c], n, sr)
    if _squeeze(m, T_PADS, m.bus[7], m.bus[8], n, sr):
        for c in range(7, 11):
            for i in range(n):
                m.bus[c, i] *= m.bus[12, i]
    for c in range(2):
        _phase(m, T_PADS, c, m.bus[7 + c], n, sr)
    pan = m.sm[MIX0 + T_PADS * MIX_STRIDE]
    if _pumped(m, T_PADS):
        dip = _ducking(m, T_PADS, n)
        for c in range(7, 11):
            for i in range(n):
                m.bus[c, i] *= dip[i]
    for i in range(n):
        left[i] += m.bus[7, i] * min(1.0, 1.0 - pan)
        right[i] += m.bus[8, i] * min(1.0, 1.0 + pan)
        dsend[i] += m.bus[9, i]
        rsend[i] += m.bus[10, i]
    _peak(m, T_PADS, m.bus[7], n, 1.0)
    _peak(m, T_PADS, m.bus[8], n, 1.0)


@njit(**_J)
def _chorus(m, k, n, sr, left, right):
    """Une copie retardée par canal, dont le retard ondule en sens inverse à gauche et à droite.

    Le retard tourne même à zéro : ouvrir le bouton en jouant ne claque pas. Les graves de la copie
    sont retirés, sinon elle creuserait les notes basses.
    """
    t, ch, cho = 2 * k + 1, m.ch[k], m.cho[k]
    amount = m.sm[k * OFF2 + S_CHORUS]
    amt = cho[H_AMOUNT]
    ramp = (amount - amt) / n
    cho[H_AMOUNT] = amount
    size = ch.shape[1]
    khp = 1.0 - math.exp(-TAU * 160.0 / sr)
    w = m.ti[t, J_CW]
    for i in range(n):
        ch[0, w], ch[1, w] = left[i], right[i]
        m.tf[t, F_PHASE] = _wrap(m.tf[t, F_PHASE] + 0.55 / sr)
        amt += ramp
        if amt > 0.0:
            norm = 1.0 / math.sqrt(1.0 + 0.8 * amt * amt)
            wave = math.sin(TAU * m.tf[t, F_PHASE])
            for c in range(2):
                pos = w - sr * (0.0075 + (0.0024 if c == 0 else -0.0024) * wave)
                if pos < 0.0:
                    pos += size
                a = int(pos)
                b = a + 1 if a + 1 < size else 0
                y = ch[c, a] + (pos - a) * (ch[c, b] - ch[c, a])
                cho[H_LOW1 + c] += khp * (y - cho[H_LOW1 + c])
                y = 0.9 * amt * (y - cho[H_LOW1 + c])
                if c == 0:
                    left[i] = norm * (left[i] + y)
                else:
                    right[i] = norm * (right[i] + y)
        w = w + 1 if w + 1 < size else 0
    m.ti[t, J_CW] = w


@njit(**_J)
def _glide(m, k, goal, amount):
    """Rapproche une valeur de la scène de son but, puis l'y pose : à zéro, l'effet est vraiment absent."""
    v = m.stage[k] + amount * (goal - m.stage[k])
    m.stage[k] = goal if abs(goal - v) < 1e-3 else v


@njit(**_J)
def _repeat_length(hold, beat):
    """La longueur du bégaiement tenu ; la plus courte l'emporte. 0 : aucun."""
    if hold & H_EIGHTH:
        return beat // 8
    if hold & H_QUARTER:
        return beat // 4
    if hold & H_HALF:
        return beat // 2
    return beat if hold & H_BEAT else 0


@njit(**_J)
def _held(m):
    """Les effets de scène tenus : ceux de la main, et ceux du morceau."""
    hold, k = m.iseq[I_HAND], int(m.now[ST_STUTTER])
    if k > 0:
        hold |= H_BEAT << (k - 1)
    for j in range(4):
        if m.now[ST_BRAKE + j] > 0.5:
            hold |= H_BRAKE << j
    return hold


@njit(**_J)
def _stage(m, CTL, tempo, n, sr):
    """Les effets tenus à la main ou par le morceau, sur tout le mélange. Au repos, le son passe sans y toucher."""
    e, ring, cap, hold = m.stage, m.ring, m.cap, m.iseq[I_HELD]
    size = ring.shape[1]
    w = m.iseq[I_RING]
    beat = min(cap.shape[1] - 1, int(60.0 / tempo * sr))
    # le bégaiement rejoue la dernière case de la grille : celle que la main vient d'attraper
    loop = _repeat_length(hold, beat)
    was = int(e[E_LOOP])
    if loop > 0 and was == 0:
        since = min(int(e[E_BEAT]) % loop, size - 1)
        for c in range(2):
            for j in range(since):
                cap[c, j] = ring[c, (w - since + j) % size]
        e[E_FROM] = since
    jump = was > 0 and loop != was
    e[E_LOOP] = loop
    # le frein ralentit la bande jusqu'à l'arrêt, puis le son reprend là où il en est vraiment
    brake = hold & H_BRAKE != 0
    if brake and e[E_RATE] == 0.0 and e[E_LAG] == 0.0:
        e[E_RATE] = 1.0
    elif not brake and e[E_LAG] > 0.0:
        e[E_RATE] = e[E_LAG] = 0.0
        jump = True
    slow = 1.0 / (0.9 * sr)
    kfix = 1.0 / (0.005 * sr)
    for i in range(n):
        x0, x1 = m.bus[0, i], m.bus[1, i]
        ring[0, w], ring[1, w] = x0, x1
        y0, y1 = x0, x1
        if loop > 0:
            at = int(e[E_FROM])
            if at < beat:
                cap[0, at], cap[1, at] = x0, x1
            k = at % loop
            y0, y1 = cap[0, k], cap[1, k]
            jump = jump or (k == 0 and at > 0)
            e[E_FROM] += 1.0
        if brake:
            e[E_RATE] = max(0.0, e[E_RATE] - slow)
            e[E_LAG] += 1.0 - e[E_RATE]
            pos = w - min(e[E_LAG], size - 4.0)
            if pos < 0.0:
                pos += size
            a = int(pos)
            u, b = pos - a, a + 1 if a + 1 < size else 0
            fade = min(1.0, 4.0 * e[E_RATE])
            y0 = fade * (ring[0, a] + u * (ring[0, b] - ring[0, a]))
            y1 = fade * (ring[1, a] + u * (ring[1, b] - ring[1, a]))
        w = w + 1 if w + 1 < size else 0
        if jump:  # tout saut est rattrapé en douceur : l'écart s'efface en cinq millisecondes
            e[E_FIXL], e[E_FIXR], e[E_FADE] = e[E_LASTL] - y0, e[E_LASTR] - y1, 1.0
            jump = False
        if e[E_FADE] > 0.0:
            fade = e[E_FADE] * e[E_FADE] * (3.0 - 2.0 * e[E_FADE])
            y0 += fade * e[E_FIXL]
            y1 += fade * e[E_FIXR]
            e[E_FADE] = max(0.0, e[E_FADE] - kfix)
        e[E_LASTL], e[E_LASTR] = y0, y1
        m.bus[0, i], m.bus[1, i] = y0, y1
        e[E_BEAT] += 1.0
    m.iseq[I_RING] = w

    k = 1.0 - math.exp(-n / (sr * 0.012))
    _glide(m, E_THIN, 1.0 if hold & H_THIN else 0.0, k)
    if e[E_THIN] > 0.0:
        g = math.tan(math.pi * 230.0 / sr)
        for c in range(2):
            z = E_Z + 8 + 4 * c
            for i in range(n):
                x = m.bus[c, i]
                y = _svf(e, z + 2, _svf(e, z, x, g, 1.85)[2], g, 0.77)[2]
                m.bus[c, i] = x + e[E_THIN] * (y - x)
    aim = min(1.0, max(-1.0, 0.001 * CTL[C_SWEEP] + m.now[ST_SWEEP]))
    _glide(m, E_SWEEP, aim, 1.0 - math.exp(-n / (sr * 0.020)))
    _glide(m, E_RES, min(1.0, 0.001 * CTL[C_RES] + m.now[ST_RES]), k)
    x = e[E_SWEEP]
    if x != 0.0:
        # à gauche les aigus partent, à droite les graves
        fc = 18000.0 * 0.0045**-x if x < 0.0 else 25.0 * 240.0**x
        g, wet = math.tan(math.pi * min(0.44 * sr, fc) / sr), min(1.0, abs(x) / 0.05)
        damp = 1.3 - 1.16 * e[E_RES]
        side = 0 if x < 0.0 else 2
        for c in range(2):
            z = E_Z + 4 * c
            for i in range(n):
                x = m.bus[c, i]
                y = _svf(e, z + 2, _svf(e, z, x, g, 1.6)[side], g, damp)[side]
                m.bus[c, i] = x + wet * (y - x)


@njit(**_J)
def _band(z, k, x, g, r, m0, m1, m2):
    """Une bande d'égaliseur : un filtre à variable d'état dont on mélange les sorties."""
    a1 = 1.0 / (1.0 + g * (g + r))
    v3 = x - z[k + 1]
    v1 = a1 * z[k] + g * a1 * v3
    v2 = z[k + 1] + g * v1
    z[k], z[k + 1] = 2.0 * v1 - z[k], 2.0 * v2 - z[k + 1]
    return m0 * x + m1 * v1 + m2 * v2


@njit(**_J)
def _equal(m, t, c, x, n, sr):
    """Graves, médiums et aigus d'une piste, sur un canal. Une bande à zéro n'est pas calculée."""
    base, own, z = MIX0 + t * MIX_STRIDE, RACK0 + t * RACK_STRIDE, m.eq[t, c]
    low, mid, high = m.sm[base + M_LOW], m.sm[base + M_MID], m.sm[base + M_HIGH]
    if low != 0.0:
        a = 10.0 ** (low / 40.0)
        g = math.tan(math.pi * m.sm[own + MX_LOWF] / sr) / math.sqrt(a)
        for i in range(n):
            x[i] = _band(z, 0, x[i], g, 1.41, 1.0, 1.41 * (a - 1.0), a * a - 1.0)
    if mid != 0.0:
        a = 10.0 ** (mid / 40.0)
        g, r = math.tan(math.pi * m.sm[own + MX_MIDF] / sr), 1.6 / (m.sm[own + MX_MIDQ] * a)
        for i in range(n):
            x[i] = _band(z, 2, x[i], g, r, 1.0, r * (a * a - 1.0), 0.0)
    if high != 0.0:
        a = 10.0 ** (high / 40.0)
        g = math.tan(math.pi * m.sm[own + MX_HIGHF] / sr) * math.sqrt(a)
        for i in range(n):
            x[i] = _band(z, 4, x[i], g, 1.41, a * a, 1.41 * (1.0 - a) * a, 1.0 - a * a)


@njit(**_J)
def _phase(m, t, c, x, n, sr):
    """Le phaser d'une piste, sur un canal : six étages qui tournent la phase, mêlés au son direct.

    Les graves passent à côté, sinon la basse et le kick y perdraient leur assise.
    """
    amount = m.sm[MIX0 + t * MIX_STRIDE + M_PHASER]
    if amount == 0.0:
        return
    z = m.ph[t, c]
    wave = 0.5 + 0.5 * math.sin(TAU * (m.fx[G_PHASE] + 0.25 * c))
    g = math.tan(math.pi * 280.0 * 2.0 ** (3.3 * wave) / sr)
    a = (g - 1.0) / (g + 1.0)
    klow = 1.0 - math.exp(-TAU * 170.0 / sr)
    back, wet = 0.62 * amount, 0.5 * amount
    for i in range(n):
        z[PH_LOW] += klow * (x[i] - z[PH_LOW])
        high = x[i] - z[PH_LOW]
        y = high - back * z[PH_BACK]
        for j in range(PH_STAGES):
            v = a * y + z[j]
            z[j] = y - a * v
            y = v
        z[PH_BACK] = y
        x[i] = z[PH_LOW] + (1.0 - wet) * high + wet * y


@njit(**_J)
def _busy(m, t):
    """La tranche de cette piste travaille-t-elle ? Au repos, le son ne la traverse pas."""
    base = MIX0 + t * MIX_STRIDE
    busy = False
    for i in range(base, base + MIX_STRIDE):
        if m.now[i] == 0.0 and abs(m.sm[i]) < 1e-4:
            m.sm[i] = 0.0
        busy = busy or m.sm[i] != 0.0
    own = RACK0 + t * RACK_STRIDE
    for k in (MX_CUT, MX_SAT, MX_COMP):  # les fréquences et les durées, seules, ne font rien
        i, rest = own + k, CUT_OFF if k == MX_CUT else 0.0
        if m.now[i] == rest and abs(m.sm[i] - rest) < (0.01 if k == MX_CUT else 1e-4):
            m.sm[i] = rest
        busy = busy or m.sm[i] != rest
    if not busy and m.mix[t, Y_BUSY] == 1.0:
        m.eq[t] = 0.0
        m.ph[t] = 0.0
        m.rack[t] = 0.0
    m.mix[t, Y_BUSY] = 1.0 if busy else 0.0
    return busy


@njit(**_J)
def _peak(m, t, x, n, gain):
    top = 0.0
    for i in range(n):
        top = max(top, abs(x[i]))
    m.mix[t, Y_PEAK] = max(m.mix[t, Y_PEAK], top * gain)


@njit(**_J)
def _bite(m, t, c, x, n, sr):
    """Le coupe-bas puis la saturation, sur un canal : ce qui passe avant l'égaliseur."""
    own, z = RACK0 + t * RACK_STRIDE, m.eq[t, c]
    low, hot = m.sm[own + MX_CUT], m.sm[own + MX_SAT]
    if low == CUT_OFF:
        z[6] = z[7] = 0.0
    else:
        g = math.tan(math.pi * low / sr)
        for i in range(n):
            x[i] = _svf(z, 6, x[i], g, 1.414)[2]
    was = m.rack[t, c]
    if hot != 0.0:
        gin = 1.0 + 3.0 * hot + 22.0 * hot * hot
        # le niveau de référence ressort inchangé : pousser le bouton épaissit sans tout monter
        gout, wet = 0.35 / math.tanh(gin * 0.35), min(1.0, 6.0 * hot)
        for i in range(n):
            now, step = x[i], gin * (x[i] - was)
            if abs(step) > 1e-3:
                # la moyenne de la courbe entre deux échantillons, et non sa valeur en un point : presque plus de
                # repliement
                y = (_softlog(gin * now) - _softlog(gin * was)) / step
            else:
                y = math.tanh(0.5 * gin * (now + was))
            was = now
            x[i] = now + wet * (gout * y - now)
    elif n > 0:
        was = x[n - 1]
    m.rack[t, c] = was


@njit(**_J)
def _softlog(x):
    """log(cosh(x)), la primitive de tanh."""
    x = abs(x)
    return x + math.log1p(math.exp(-2.0 * x)) - 0.6931471805599453


@njit(**_J)
def _squeeze(m, t, x, y, n, sr):
    """Le compresseur d'une piste : écrit dans bus[12] le volume à appliquer. Rend faux s'il ne travaille pas."""
    own, z = RACK0 + t * RACK_STRIDE, m.rack[t]
    amount = m.sm[own + MX_COMP]
    if amount == 0.0:
        z[Z_HELD] = 0.0
        return False
    floor, hold = -12.0 - 20.0 * amount, 0.85 * amount * (2.0 - amount)
    lift = -0.40 * floor * hold
    katt, krel = 1.0 - math.exp(-1.0 / (sr * m.sm[own + MX_CATT])), 1.0 - math.exp(-1.0 / (sr * m.sm[own + MX_CREL]))
    for i in range(n):
        over = 20.0 * math.log10(max(abs(x[i]), abs(y[i]), 1e-6)) - floor
        want = 0.0 if over < -4.0 else hold * (over if over > 4.0 else 0.0625 * (over + 4.0) ** 2)
        z[Z_HELD] += (katt if want > z[Z_HELD] else krel) * (want - z[Z_HELD])
        m.bus[12, i] = 10.0 ** (0.05 * (lift - z[Z_HELD]))
    return True


@njit(**_J)
def _ducking(m, t, n):
    """La courbe de la pompe sur une piste : la générale pour les lignes mélodiques, plus ou moins ce que la piste
    demande."""
    i = RACK0 + t * RACK_STRIDE + MX_PUMP
    if m.now[i] == 0.0 and abs(m.sm[i]) < 1e-4:
        m.sm[i] = 0.0
    if m.sm[i] == 0.0:
        return m.bus[6]
    amount = m.sm[i] + (m.sm[F_DUCK] if N_DRUMS <= t < T_PADS else 0.0)
    amount, curve = min(1.0, max(0.0, amount)), m.bus[14]
    for i in range(n):
        curve[i] = 1.0 - 0.95 * amount * m.bus[13, i]
    return curve


@njit(**_J)
def _pumped(m, t):
    """Une percussion ou les pads suivent-ils le kick ? Au départ, non."""
    i = RACK0 + t * RACK_STRIDE + MX_PUMP
    return t != 0 and (m.now[i] != 0.0 or m.sm[i] >= 1e-4)


@njit(**_J)
def _pair(m, t, x, y, n, sr):
    """Passe une piste stéréo dans sa tranche ; la compression tient les deux côtés ensemble."""
    _bite(m, t, 0, x, n, sr)
    _bite(m, t, 1, y, n, sr)
    _equal(m, t, 0, x, n, sr)
    _equal(m, t, 1, y, n, sr)
    if _squeeze(m, t, x, y, n, sr):
        for i in range(n):
            x[i] *= m.bus[12, i]
            y[i] *= m.bus[12, i]
    _phase(m, t, 0, x, n, sr)
    _phase(m, t, 1, y, n, sr)


@njit(**_J)
def _strip(m, t, x, y, n, sr):
    """Passe une piste mono dans sa tranche. `y` : le canal droit, à remplir si le phaser l'ouvre."""
    _bite(m, t, 0, x, n, sr)
    _equal(m, t, 0, x, n, sr)
    if _squeeze(m, t, x, x, n, sr):
        for i in range(n):
            x[i] *= m.bus[12, i]
    if m.sm[MIX0 + t * MIX_STRIDE + M_PHASER] != 0.0:
        for i in range(n):
            y[i] = x[i]
        _phase(m, t, 1, y, n, sr)
        _phase(m, t, 0, x, n, sr)
        return True
    return False


@njit(**_J)
def _glue(m, n, sr):
    """Le compresseur général : un seul bouton descend le seuil, serre le rapport et rattrape le niveau."""
    fx, amount, left, right = m.fx, m.sm[F_COMP], m.bus[0], m.bus[1]
    if m.now[F_COMP] == 0.0 and amount < 1e-4:
        m.sm[F_COMP] = fx[G_SQUASH] = 0.0
        return
    floor, hold = -6.0 - 16.0 * amount, 0.75 * amount
    lift = -0.58 * floor * hold
    katt, krel = 1.0 - math.exp(-1.0 / (sr * 0.008)), 1.0 - math.exp(-1.0 / (sr * 0.130))
    for i in range(n):
        level = 20.0 * math.log10(max(abs(left[i]), abs(right[i]), 1e-6))
        over = level - floor
        # genou doux de 10 dB : la retenue s'installe peu à peu autour du seuil
        want = 0.0 if over < -5.0 else hold * (over if over > 5.0 else 0.05 * (over + 5.0) ** 2)
        fx[G_SQUASH] += (katt if want > fx[G_SQUASH] else krel) * (want - fx[G_SQUASH])
        g = 10.0 ** (0.05 * (lift - fx[G_SQUASH]))
        left[i] *= g
        right[i] *= g


@njit(**_J)
def _aside(m, x, y, n, gl, gr):
    """Moteur affiné : ce qui distingue la gauche de la droite part aussi dans la réverb. Le départ commun, lui, est la
    moyenne."""
    side = m.bus[15]
    for i in range(n):
        side[i] += 0.5 * (gl * x[i] - gr * y[i])


@njit(**_J)
def _hall(m, f0, f1, n, sr):
    """La réverb du moteur affiné : seize lignes bouclées entre elles, dont les longueurs ondulent, et une entrée de
    chaque côté.

    Deux fois plus de lignes que la première, et qui bougent : plus de résonances, jamais longtemps à la même hauteur.
    La queue ne sonne donc plus comme un tuyau. `f0` et `f1` : son volume au début et à la fin de ces échantillons.
    """
    z, lines, ap = m.hallz, m.hall, m.hallap
    mask, amask, w = lines.shape[1] - 1, ap.shape[2] - 1, m.iseq[I_HW]
    scale, rt = sr / 48000.0, m.sm[F_RTIME]
    kdamp = 1.0 - math.exp(-TAU * min(0.45 * sr, m.sm[F_RTONE]) / sr)
    klow = 1.0 - math.exp(-TAU * 70.0 / sr)
    for j in range(HALL):
        long = _HALL_LEN[j] * scale
        z[HZ_LOSS, j] = 10.0 ** (-3.0 * long / (sr * rt))
        z[HZ_WAVE, j] = _wrap(z[HZ_WAVE, j] + n * (0.35 + 0.019 * j) / sr)
        late = long + 10.0 * scale * (1.0 + math.sin(TAU * (z[HZ_WAVE, j] + j / HALL)))
        if z[HZ_LATE, j] == 0.0:
            z[HZ_LATE, j] = late
        z[HZ_PACE, j] = (late - z[HZ_LATE, j]) / n
    out = z[HZ_OUT]
    for i in range(n):
        both = 0.5 * m.bus[3, i] + 0.03 * (m.wet[0, i] + m.wet[1, i])
        for c in range(2):
            x = both + (0.5 if c == 0 else -0.5) * m.bus[15, i]
            z[HZ_LOW, c] += klow * (x - z[HZ_LOW, c])
            x -= z[HZ_LOW, c]
            for j in range(_HALL_AP.shape[1]):
                y = ap[c, j, (w - int(_HALL_AP[c, j] * scale)) & amask]
                v = x + 0.6 * y
                ap[c, j, w & amask] = v
                x = y - 0.6 * v
            z[HZ_IN, c] = x
        vl = vr = 0.0
        for j in range(HALL):
            z[HZ_LATE, j] += z[HZ_PACE, j]
            late = z[HZ_LATE, j]
            a = int(late)
            u = late - a
            a = w - a
            y0, y1, y2, y3 = (
                lines[j, (a + 1) & mask],
                lines[j, a & mask],
                lines[j, (a - 1) & mask],
                lines[j, (a - 2) & mask],
            )
            c1, c2 = 0.5 * (y2 - y0), y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3
            y = ((0.5 * (y3 - y0) + 1.5 * (y1 - y2)) * u + c2) * u * u + c1 * u + y1
            z[HZ_DAMP, j] += kdamp * (y - z[HZ_DAMP, j])
            y = z[HZ_DAMP, j] * z[HZ_LOSS, j]
            out[j] = y
            if (j >> 1) & 1:
                y = -y
            if j & 1:
                vr += y
            else:
                vl += y
        h = 1
        while h < HALL:  # chaque ligne se déverse dans toutes les autres, sans gain ni perte
            for a in range(0, HALL, 2 * h):
                for b in range(a, a + h):
                    x, y = out[b], out[b + h]
                    out[b], out[b + h] = x + y, x - y
            h *= 2
        for j in range(HALL):
            x = z[HZ_IN, j & 1]
            lines[j, w & mask] = (-x if (j >> 1) & 1 else x) + 0.25 * out[j]
        g = 0.39 * (f0 + (f1 - f0) * (i + 1.0) / n) * m.bus[6, i]
        m.bus[0, i] += g * vl
        m.bus[1, i] += g * vr
        w += 1
    m.iseq[I_HW] = w


@njit(**_J)
def _tap(m, t, at, n):
    """Relève ce que la piste vient d'ajouter au mélange, par différence : la somme des pistes redonne donc le mélange."""
    if m.tap.shape[0] == 0:
        return
    for c in range(2):
        for i in range(n):
            m.tap[t, at + i, c] = m.bus[c, i] - m.was[c, i]
            m.was[c, i] = m.bus[c, i]


@njit(**_J)
def _tape(m, at, n):
    """Relève le mélange, effets de scène compris, avant la colle, la chaleur et le volume : repris sur un pad, il y
    repassera, et sonnera donc comme la première fois."""
    if m.tape.shape[0] == 0:
        return
    for c in range(2):
        for i in range(n):
            m.tape[at + i, c] = m.bus[c, i]


@njit(**_J)
def _tap_out(m, at, n, sr):
    """Sépare l'écho de la réverb, puis donne à chaque piste ce que la sortie fait au mélange : sans continu, au volume
    général."""
    if m.tap.shape[0] == 0:
        return
    _tap(m, T_REVERB, at, n)
    kdc = 1.0 - math.exp(-TAU * 12.0 / sr)
    vol = 1.15 * m.sm[F_MASTER] ** 2 / 0.5625
    for c in range(2):
        for i in range(n):
            y = 0.85 * m.wet[c, i] * m.bus[6, i]
            m.tap[T_ECHO, at + i, c] = y
            m.tap[T_REVERB, at + i, c] -= y
        for t in range(N_STEMS):
            z = m.tapz[t, c]
            for i in range(n):
                x = m.tap[t, at + i, c]
                z += kdc * (x - z)
                m.tap[t, at + i, c] = vol * (x - z)
            m.tapz[t, c] = z


@njit(**_J)
def _mix_chunk(m, P, CTL, kit, out, at, n, sr, sharp):
    """Calcule n échantillons (16 au plus) de toutes les voix, des effets et de la sortie.

    `sharp` : le filtre du moteur affiné, ou None pour celui d'origine. Numba compile alors deux fonctions distinctes.
    Une simple condition ferait ranger autrement les calculs de l'ancien, et un morceau d'avant ne sortirait plus tout à
    fait pareil.
    """
    sm = m.sm
    k = 1.0 - math.exp(-n / (sr * 0.008))
    for i in range(N_PARAMS):
        if m.isint[i] == 1 and i < MUTE0 and i != G_TEMPO:
            sm[i] = P[i]
        else:
            sm[i] += k * (P[i] - sm[i])
    left, right, dsend, rsend, tmp, dry = m.bus[0], m.bus[1], m.bus[2], m.bus[3], m.bus[4], m.bus[5]
    for i in range(n):
        left[i] = right[i] = dsend[i] = rsend[i] = 0.0
    if sharp is not None:
        for i in range(n):
            m.bus[15, i] = 0.0
    if m.tap.shape[0] > 0:
        m.was[:] = 0.0
        m.tap[:, at : at + n] = 0.0

    # la basse et le synthé d'abord : la pompe ne touche ni le kick ni la batterie
    duckk = 1.0 - math.exp(-1.0 / (sr * 0.0020))
    duckd = math.exp(-1.0 / (sr * 0.110))
    duck = m.bus[6]
    for i in range(n):
        m.seq[Q_DUCK] *= duckd
        m.seq[Q_DUCKS] += duckk * (m.seq[Q_DUCK] - m.seq[Q_DUCKS])
        m.bus[13, i] = m.seq[Q_DUCKS]
        duck[i] = 1.0 - 0.95 * sm[F_DUCK] * m.seq[Q_DUCKS]
    m.fx[G_PHASE] = _wrap(m.fx[G_PHASE] + n * sm[F_PHRATE] / sr)

    for k in range(2):
        sk = sm[k * OFF2 :]
        t = T_BASS + 2 * k
        _bass_render(m, k, n, sr, tmp, sharp)
        g = _gain(sk[B_LEVEL]) * (1.0 - sm[MUTE0 + t])
        dip = _ducking(m, t, n)
        if _busy(m, t):
            pan = sm[MIX0 + t * MIX_STRIDE]
            wide = _strip(m, t, tmp, dry, n, sr)
            for i in range(n):
                yl, yr = tmp[i] * g, (dry[i] if wide else tmp[i]) * g
                left[i] += yl * dip[i] * min(1.0, 1.0 - pan)
                right[i] += yr * dip[i] * min(1.0, 1.0 + pan)
                dsend[i] += 0.5 * (yl + yr) * sk[B_DELAY]
                rsend[i] += 0.5 * (yl + yr) * sk[B_REVERB]
            if sharp is not None:
                _aside(
                    m,
                    tmp,
                    dry if wide else tmp,
                    n,
                    g * min(1.0, 1.0 - pan) * sk[B_REVERB],
                    g * min(1.0, 1.0 + pan) * sk[B_REVERB],
                )
        else:
            for i in range(n):
                y = tmp[i] * g
                left[i] += y * dip[i]
                right[i] += y * dip[i]
                dsend[i] += y * sk[B_DELAY]
                rsend[i] += y * sk[B_REVERB]
        _peak(m, t, tmp, n, g)
        _tap(m, t, at, n)
        t += 1
        want = _wanted(m, k)
        if want == 0 and m.src[k, 0] == 0.0 and m.src[k, 1] >= 1.0:  # revenu aux oscillateurs, et tout à fait rallumé
            _synth_render(m, k, n, sr, tmp, dry, sharp)
        else:
            _machine_render(m, k, want, n, sr, tmp, dry, sharp)
        _chorus(m, k, n, sr, tmp, dry)
        g = _gain(sk[S_LEVEL]) * (1.0 - sm[MUTE0 + t])
        if _busy(m, t):
            pan = sm[MIX0 + t * MIX_STRIDE]
            _pair(m, t, tmp, dry, n, sr)
            for i in range(n):
                tmp[i] *= min(1.0, 1.0 - pan)
                dry[i] *= min(1.0, 1.0 + pan)
        _peak(m, t, tmp, n, g)
        _peak(m, t, dry, n, g)
        dip = _ducking(m, t, n)
        for i in range(n):
            yl, yr = tmp[i] * g, dry[i] * g
            left[i] += yl * dip[i]
            right[i] += yr * dip[i]
            dsend[i] += 0.5 * (yl + yr) * sk[S_DELAY]
            rsend[i] += 0.5 * (yl + yr) * sk[S_REVERB]
        if sharp is not None:
            _aside(m, tmp, dry, n, g * sk[S_REVERB], g * sk[S_REVERB])
        _tap(m, t, at, n)
    _pads_track(m, kit, n, sr, left, right, dsend, rsend)
    _tap(m, T_PADS, at, n)

    for d in range(N_DRUMS):
        busy = _busy(m, d)
        if m.V[d, V_ON] == 0.0 and not busy:
            continue
        if m.V[d, V_ON] == 0.0:  # la voix est finie, mais sa tranche résonne encore un peu
            for i in range(n):
                tmp[i] = 0.0
        else:
            _drum_render(m, d, n, sr, tmp, sharp)
        base = DRUM0 + d * D_STRIDE
        g = _gain(sm[base + D_LEVEL])
        gl, gr = g * (1.0 - max(0.0, _PAN[d])), g * (1.0 + min(0.0, _PAN[d]))
        gd, gv = g * sm[base + D_DELAY], g * sm[base + D_REVERB]
        if busy:
            pan = min(1.0, max(-1.0, _PAN[d] + sm[MIX0 + d * MIX_STRIDE]))
            gl, gr = g * min(1.0, 1.0 - pan), g * min(1.0, 1.0 + pan)
            if _strip(m, d, tmp, dry, n, sr):
                if _pumped(m, d):
                    dip = _ducking(m, d, n)
                    for i in range(n):
                        tmp[i] *= dip[i]
                        dry[i] *= dip[i]
                for i in range(n):
                    left[i] += tmp[i] * gl
                    right[i] += dry[i] * gr
                    dsend[i] += 0.5 * (tmp[i] + dry[i]) * gd
                    rsend[i] += 0.5 * (tmp[i] + dry[i]) * gv
                if sharp is not None:
                    _aside(m, tmp, dry, n, gv * min(1.0, 1.0 - pan), gv * min(1.0, 1.0 + pan))
                _peak(m, d, tmp, n, g)
                _tap(m, d, at, n)
                continue
        if _pumped(m, d):
            dip = _ducking(m, d, n)
            for i in range(n):
                tmp[i] *= dip[i]
        _peak(m, d, tmp, n, g)
        for i in range(n):
            left[i] += tmp[i] * gl
            right[i] += tmp[i] * gr
            dsend[i] += tmp[i] * gd
            rsend[i] += tmp[i] * gv
        if sharp is not None:
            pan = _PAN[d] + sm[MIX0 + d * MIX_STRIDE]
            _aside(m, tmp, tmp, n, gv * min(1.0, max(0.0, 1.0 - pan)), gv * min(1.0, max(0.0, 1.0 + pan)))
        _tap(m, d, at, n)

    # la scène : « Silence » ferme les instruments mais laisse mourir l'écho et la réverbération
    hold = m.iseq[I_HELD]
    ks = 1.0 - math.exp(-n / (sr * 0.004))
    hush, throw = m.stage[E_HUSH], m.stage[E_THROW]
    _glide(m, E_HUSH, 1.0 if hold & H_HUSH else 0.0, ks)
    _glide(m, E_THROW, 1.0 if hold & H_THROW else 0.0, ks)
    if hush > 0.0 or m.stage[E_HUSH] > 0.0:
        for i in range(n):
            g = 1.0 - hush - (m.stage[E_HUSH] - hush) * (i + 1.0) / n
            left[i] *= g
            right[i] *= g
            dsend[i] *= g
            rsend[i] *= g
        if sharp is not None:
            for i in range(n):
                m.bus[15, i] *= 1.0 - hush - (m.stage[E_HUSH] - hush) * (i + 1.0) / n
    if throw > 0.0 or m.stage[E_THROW] > 0.0:
        for i in range(n):
            dsend[i] += 0.4 * (throw + (m.stage[E_THROW] - throw) * (i + 1.0) / n) * (left[i] + right[i])

    # écho ping-pong calé sur le tempo
    fx = m.fx
    size = m.dl.shape[1]
    div = int(sm[F_DDIV])
    beats = 0.25 if div == 0 else (0.5 if div == 1 else (0.75 if div == 2 else (1.0 if div == 3 else 1.5)))
    want = min(size - 4.0, beats * 60.0 / P[G_TEMPO] * sr)
    if fx[0] == 0.0:
        fx[0] = want
    klen = 1.0 - math.exp(-1.0 / (sr * 0.12))
    klp = 1.0 - math.exp(-TAU * min(0.45 * sr, sm[F_DTONE]) / sr)
    khp = 1.0 - math.exp(-TAU * 140.0 / sr)
    fb = sm[F_DFB]
    if m.stage[E_THROW] > 0.0:
        fb += m.stage[E_THROW] * (max(fb, 0.78) - fb)
    w = m.iseq[I_DW]
    # réverbération : quatre passe-tout, puis huit lignes bouclées entre elles
    scale = sr / 48000.0
    rw = m.iseq[I_RW]
    rsize = m.rv.shape[1]
    asize = m.ap.shape[1]
    kdamp = 1.0 - math.exp(-TAU * min(0.45 * sr, sm[F_RTONE]) / sr)
    rt = sm[F_RTIME]
    first, fade, f0, f1 = True, 1.0, 0.0, 0.0
    if sharp is not None:  # quand on change de moteur en jouant, une réverb s'efface pendant que l'autre monte
        f0, f1 = fx[G_HALL], 1.0 if P[G_FINE] > 0.5 else 0.0
        if fx[G_READY] == 0.0:
            f0 = f1
        elif f0 != f1:
            f1 = min(f1, f0 + n / (sr * 0.05)) if f1 > f0 else max(f1, f0 - n / (sr * 0.05))
        first, fade = f0 < 1.0 or f1 < 1.0, 1.0 - f1
    for i in range(n):
        fx[0] += klen * (want - fx[0])
        pos = w - fx[0]
        if pos < 0.0:
            pos += size
        a = int(pos)
        frac = pos - a
        b = a + 1 if a + 1 < size else 0
        el = m.dl[0, a] + frac * (m.dl[0, b] - m.dl[0, a])
        er = m.dl[1, a] + frac * (m.dl[1, b] - m.dl[1, a])
        fx[1] += klp * (er - fx[1])
        fx[2] += khp * (fx[1] - fx[2])
        m.dl[0, w] = math.tanh(dsend[i] + fb * (fx[1] - fx[2]))
        fx[3] += klp * (el - fx[3])
        m.dl[1, w] = fx[3]
        w = w + 1 if w + 1 < size else 0

        vl = vr = 0.0
        if sharp is None or first:
            x = 0.5 * rsend[i] + 0.03 * (el + er)
            for j in range(4):
                q = (rw - int(_AP_LEN[j] * scale)) % asize
                y = m.ap[j, q]
                v = x + 0.6 * y
                m.ap[j, rw % asize] = v
                x = y - 0.6 * v
            tot = 0.0
            for j in range(8):
                ln = int(_RV_LEN[j] * scale)
                y = m.rv[j, (rw - ln) % rsize]
                fx[8 + j] += kdamp * (y - fx[8 + j])
                fx[16 + j] = fx[8 + j] * 10.0 ** (-3.0 * ln / (sr * rt))
                tot += fx[16 + j]
            for j in range(8):
                m.rv[j, rw % rsize] = x + fx[16 + j] - 0.25 * tot
            vl = fx[16] - fx[18] + fx[20] - fx[22]
            vr = fx[17] - fx[19] + fx[21] - fx[23]
            if sharp is not None:
                vl *= fade
                vr *= fade
        rw += 1
        left[i] += (0.85 * el + 0.65 * vl) * duck[i]
        right[i] += (0.85 * er + 0.65 * vr) * duck[i]
        m.wet[0, i], m.wet[1, i] = el, er
    m.iseq[I_DW] = w
    m.iseq[I_RW] = rw
    if sharp is not None:
        _hall(m, f0, f1, n, sr)
        if f0 != f1 and f1 == 1.0:  # celle qui s'est tue repartira de zéro
            m.rv[:] = 0.0
            m.ap[:] = 0.0
            fx[8:24] = 0.0
        elif f0 != f1 and f1 == 0.0:
            m.hall[:] = 0.0
            m.hallap[:] = 0.0
            m.hallz[:] = 0.0
        fx[G_HALL] = f1
    fx[G_READY] = 1.0
    _tap_out(m, at, n, sr)
    _stage(m, CTL, P[G_TEMPO], n, sr)
    _tape(m, at, n)
    _glue(m, n, sr)

    # sortie : coupe le continu, chauffe, puis arrondit les crêtes au lieu de les écrêter
    kdc = 1.0 - math.exp(-TAU * 12.0 / sr)
    drv = sm[F_DRIVE]
    gin = 1.0 + 4.0 * drv
    gout = 1.0 / (1.0 + 1.9 * drv)
    vol = 1.15 * sm[F_MASTER] ** 2 / 0.5625
    bad = False
    kclick = math.exp(-1.0 / (sr * 0.012))
    whole = sharp is not None and CTL[C_RAW] == 1  # la finition d'un export retiendra les crêtes elle-même
    for i in range(n):
        click = 0.0
        if m.seq[Q_CLICK] > 1e-4:
            m.seq[Q_CLICK] *= kclick
            m.seq[Q_CLICKPH] += m.seq[Q_CLICKHZ] / sr
            click = 0.3 * m.seq[Q_CLICK] * math.sin(TAU * m.seq[Q_CLICKPH])
        for c in range(2):
            x = m.bus[c, i]
            fx[4 + c] += kdc * (x - fx[4 + c])
            x -= fx[4 + c]
            x = vol * ((1.0 - drv) * x + drv * math.tanh(gin * x) * gout * 1.4) + click
            a = abs(x)
            if a > 0.7 and (sharp is None or not whole):
                y = 0.7 + 0.28 * math.tanh((a - 0.7) / 0.28)
                x = y if x > 0.0 else -y
            if not math.isfinite(x):
                bad = True
                x = 0.0
            out[at + i, c] = x
    return bad


@njit(**_J)
def _silence(m):
    m.V[:] = 0.0
    m.dl[:] = 0.0
    m.rv[:] = 0.0
    m.ap[:] = 0.0
    m.hall[:] = 0.0
    m.hallap[:] = 0.0
    m.hallz[:] = 0.0
    m.fx[:] = 0.0
    m.hist[:] = 0.0
    m.ch[:] = 0.0
    m.cho[:] = 0.0
    m.pv[:] = 0.0
    m.held[:] = 0
    m.stage[:] = 0.0
    m.ring[:] = 0.0
    m.eq[:] = 0.0
    m.ph[:] = 0.0
    m.rack[:] = 0.0
    m.arp[:] = 0.0
    m.lfo[:] = 0.0
    m.lfo[:, L_GAIN] = 1.0
    m.tapz[:] = 0.0
    m.seq[Q_CLICK] = 0.0
    _fresh_voices(m)
    _say(m, SAY_HUSH, -1, 0, 0, 0, 0.0)


@njit(**_J)
def _pass_on(m, fine):
    """Change de moteur en jouant. L'affiné sature un synthé avant sa décimation, l'autre après : ce que le filtre a en
    mémoire est converti, sinon il mêlerait un instant les deux, et une note tenue claquerait."""
    m.iseq[I_FINE] = fine
    for k in range(m.hist.shape[0]):
        if m.src[k, 0] > 0.0:  # une machine sature toujours avant
            continue
        # la ligne 0 est celle de la basse, saturée au même endroit dans les deux moteurs
        for row in range(1, m.hist.shape[1]):
            for j in range(m.hist.shape[2]):
                y = m.hist[k, row, j]
                if fine == 1:
                    m.hist[k, row, j] = 1.55 * math.tanh(1.1 * y)
                else:
                    m.hist[k, row, j] = math.atanh(min(0.9999, max(-0.9999, y / 1.55))) / 1.1


@njit(**_J)
def render(m, P, PAT, CTL, EV, X, sc, kit, out, sr):
    """Remplit `out` (n x 2, float32) et avance le temps d'autant."""
    n = out.shape[0]
    if CTL[C_RESET] != m.iseq[I_RESET]:
        m.iseq[I_RESET] = CTL[C_RESET]
        _silence(m)
    # la banque ne change qu'ici : l'interface sait ainsi laquelle elle peut réécrire
    m.iseq[I_BANK] = 1 if CTL[C_BANK] == 1 else 0
    _linked(m, sc)
    m.iseq[I_HAND] = CTL[C_HOLD]  # lue une fois par bloc : le journal dit ainsi l'instant exact où elle a changé
    X[X_BANK] = m.iseq[I_BANK]
    if m.sync[SY_STARTS] != m.sync[SY_SEEN]:  # la machine que l'on suit repart du début
        m.sync[SY_SEEN] = m.sync[SY_STARTS]
        if CTL[C_PLAY] == 1:
            _halt(m, X, CTL)
    if CTL[C_PLAY] == 1 and m.iseq[I_PLAY] == 0:
        m.iseq[I_PLAY] = 1
        m.iseq[I_STEP] = m.iseq[I_AT] = -1
        _forget(m)
        m.seq[Q_NEXT] = _entry(m)
        _say(m, SAY_START, -1, 0, 0, 0, m.seq[Q_NEXT])
        m.seq[Q_COUNT] = -1.0
        m.ti[:, J_TIE] = 0
        m.pi[:, Z_TIE] = 0
        m.arp[:, R_COUNT] = m.arp[:, R_WHO] = 0.0
        m.iseq[I_SONG] = 0  # la première mesure sera celle de C_BAR
        if m.log.shape[0] > 1:
            _log(m, LOG_START, 0.0, 0.0, 0.0)
    elif CTL[C_PLAY] == 0:
        _halt(m, X, CTL)
    if m.iseq[I_PLAY] == 0:
        if m.iseq[I_PUSHED] == 1:
            _pushed_settings(m, P, sc)
        else:
            _settings(m, P, sc)
        _voicing(m, m.now)  # avant les touches du clavier, pour qu'elles tombent sur le bon jeu de voix
    _notice(m, P, CTL)
    _events(m, X, CTL, EV, kit, I_EV, C_EVENTS, 0)
    _events(m, X, CTL, EV, kit, I_MIDI, C_MIDI, N_EVENTS)

    for t in range(N_DRUMS, N_TRACKS):  # une piste qu'on coupe fait taire la machine qu'elle joue
        off = 1 if m.now[MUTE0 + t] > 0.5 else 0
        if off == 1 and m.quiet[t] == 0:
            _say(m, SAY_HUSH, t, 0, 0, 0, 0.0)
        m.quiet[t] = off

    i = 0
    bad = False
    m.mix[:, Y_PEAK] = 0.0
    while i < n:
        c = min(CHUNK, n - i)
        if m.iseq[I_PLAY] == 1 and m.seq[Q_NEXT] <= 0.0:
            ok = _advance(m, P, PAT, CTL, sc)
            _notice(m, P, CTL)
            if ok:
                _step(m, X, P, PAT, CTL, sc, kit, sr)
            else:
                CTL[C_PLAY] = 0
                _halt(m, X, CTL)
        if m.iseq[I_PLAY] == 1:
            c = min(c, max(1, int(math.ceil(m.seq[Q_NEXT]))))
        if m.iseq[I_DUE] > 0:
            _fire(m, X, PAT, kit)
            for row in range(N_ROWS):
                for a in range(2):
                    if m.due[row, a, W_LEFT] > 0.0:
                        c = min(c, max(1, int(math.ceil(m.due[row, a, W_TIME]))))
        if m.iseq[I_PUSHED] == 1:
            _pushed_settings(m, P, sc)
        else:
            _settings(m, P, sc)
        _voicing(m, m.now)
        for k in range(2):
            if m.ti[2 * k + 1, J_ARP] == 1:
                c = _arpeggio(m, X, k, c, sr)
        for t in range(4):
            if 0.0 < m.tf[t, F_GATE] < 1e17:
                c = min(c, max(1, int(math.ceil(m.tf[t, F_GATE]))))
        if m.iseq[I_PLAY] == 0:  # à l'arrêt, les arpèges ont leur propre horloge ; `c` ne changera plus
            for k in range(2):
                if m.ti[2 * k + 1, J_ARP] == 1:
                    m.arp[k, R_TIME] += c * m.now[G_TEMPO] / (15.0 * sr)
        for t in range(4):
            goal = 0.01 * CTL[C_BEND + t]
            if m.bend[t] != goal:
                m.bend[t] += (goal - m.bend[t]) * (1.0 - math.exp(-c / (sr * 0.004)))
                if abs(goal - m.bend[t]) < 1e-4:
                    m.bend[t] = goal
        m.iseq[I_HELD] = _held(m)
        fine = 1 if m.now[G_FINE] > 0.5 or m.fx[G_HALL] > 0.0 else 0
        if fine != m.iseq[I_FINE]:
            _pass_on(m, fine)
        if fine == 1:
            bad = _mix_chunk(m, m.now, CTL, kit, out, i, c, sr, m.sharp) or bad
        else:
            bad = _mix_chunk(m, m.now, CTL, kit, out, i, c, sr, None) or bad
        i += c
        m.seq[Q_FRAME] += c
        m.seq[Q_NEXT] -= c
        if m.iseq[I_DUE] > 0:
            m.due[:, :, W_TIME] -= c
        for t in range(4):
            if 0.0 < m.tf[t, F_GATE] < 1e17:
                m.tf[t, F_GATE] -= c
                if m.tf[t, F_GATE] <= 0.0:
                    m.tf[t, F_GATE] = 0.0
                    if t % 2 == 0:
                        _end(m, N_DRUMS + t, m.B[t // 2])
                    else:
                        _synth_off(m, t // 2, SEQ)
    if bad:
        _silence(m)
        X[X_FAULTS] += 1.0
    for j in range(N_PARAMS):
        sc.now[j] = m.now[j]
    if m.iseq[I_LOCKS] > 0:  # les boutons ne sautillent pas avec les réglages des pas
        for row in range(N_ROWS):
            for j in range(MAX_LOCKS):
                if m.lock[row, j] > 0:
                    sc.now[m.lock[row, j] - 1] = m.lockv[row, j, 1]
    # ni ne montrent ce qu'une macro leur ajoute : elle l'ajouterait une seconde fois à qui les prend
    if m.iseq[I_PUSHED] == 1:
        for i in range(MUTE0):
            if m.kept[i] == m.kept[i]:
                sc.now[i] = m.kept[i]
    X[X_LOGGED] = m.iseq[I_LOGGED]
    X[X_POS] = _position(m) if m.iseq[I_PLAY] == 1 and m.iseq[I_SONG] == 1 else CTL[C_BAR]
    X[X_CLOCK] = m.seq[Q_COUNT] + 1.0 - m.seq[Q_NEXT] / max(1.0, m.seq[Q_LEN]) if m.iseq[I_PLAY] == 1 else -1.0
    for t in range(N_TRACKS):
        X[X_LEVEL0 + t] = max(m.mix[t, Y_PEAK], X[X_LEVEL0 + t] * 0.93)
    X[X_SQUEEZE] = m.fx[G_SQUASH]
    for t in range(N_TRACKS):
        X[X_HELD0 + t] = m.rack[t, Z_HELD]
    pl = pr = 0.0
    for j in range(n):
        pl = max(pl, abs(out[j, 0]))
        pr = max(pr, abs(out[j, 1]))
    X[X_PEAKL] = max(pl, X[X_PEAKL] * 0.93)
    X[X_PEAKR] = max(pr, X[X_PEAKR] * 0.93)
