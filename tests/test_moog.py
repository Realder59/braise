"""L'ondulation calée au tempo, l'arpégiateur et le fondu entre deux sons, dans le moteur."""

import itertools

import numpy as np
import pytest
from rig import SR, STEP, Rig, chord, db, goal, moves, near, norm, steps_rig

from braise import dsp, project
from braise import params as p
from braise.song import Song

SY, BA = p.T_SYNTH, p.T_BASS
TICK = STEP / SR


def plays(rig, steps, row=SY, block=32):
    """Les notes jouées : (instant en pas, note)."""
    k, out = (row - p.N_DRUMS) // 2, []
    count = p.X_TRIG0 + row
    seen = rig.X[count]
    for i in range(round(steps * STEP / block)):
        rig.run(block / SR, block)
        if rig.X[count] != seen:
            seen = rig.X[count]
            out.append((i * block / STEP, int(rig.mem.arp[k, 6])))
    return out


# --- ondulation ---


def lfo(rig, count=16):
    out = []
    for _ in range(count * 4):
        rig.run(TICK / 4, 125)
        out.append(float(rig.mem.lfo[0, 0]))
    return np.array(out)


@pytest.mark.parametrize("sync, turn", [(3, 16), (5, 4), (6, 2), (7, 4 / 3)])
def test_a_synced_lfo_turns_with_the_tempo(sync, turn):
    rig = steps_rig(**{"synth.lsync": sync, "swing": 0})
    y = lfo(rig)
    t = np.arange(1, len(y) + 1) / 4
    assert np.allclose(y, np.sin(2 * np.pi * t / turn), atol=0.12 if turn < 3 else 0.05)


def test_the_free_lfo_ignores_the_tempo():
    a, b = steps_rig(**{"synth.lrate": 3}), steps_rig(**{"synth.lrate": 3, "tempo": 90})
    assert np.allclose([a.run(0.3), a.mem.lfo[0, 0]][1], [b.run(0.3), b.mem.lfo[0, 0]][1])


def test_every_shape_has_its_own_drawing():
    seen = {}
    for shape in range(6):
        rig = steps_rig(**{"synth.lsync": 5, "synth.lshape": shape})
        seen[p.LFO_SHAPES[shape]] = lfo(rig)
        assert np.abs(seen[p.LFO_SHAPES[shape]]).max() <= 1.0
    up, down = seen["Monte"][:15], seen["Descend"][:15]
    assert (np.diff(up[1:]) > 0).all() and np.allclose(up, -down, atol=1e-9)
    square = seen["Carré"]
    assert (square[1:7] > 0.98).all() and (square[9:15] < -0.98).all()
    steps = seen["Hasard"].reshape(4, 16)[:, 2:15]
    assert (np.ptp(steps, axis=1) < 0.02).all() and len({round(float(v), 2) for v in steps[1:, 5]}) == 3


def test_a_square_lfo_chops_the_volume_without_a_click():
    whole = Rig(**{"synth.lsync": 6, "synth.lshape": 4, "synth.lvol": 0.0, "tempo": 120})
    cut = Rig(**{"synth.lsync": 6, "synth.lshape": 4, "synth.lvol": 1.0, "tempo": 120})
    for rig in (whole, cut):
        rig.note(SY, 57)
        rig.run(0.5)
    a, b = whole.run(1.0)[:, 0], cut.run(1.0)[:, 0]

    def level(x):
        return np.abs(x).reshape(-1, 480).max(axis=1)

    assert (level(b) < 0.02 * level(a).max()).mean() == pytest.approx(0.5, abs=0.12)
    assert np.abs(np.diff(b)).max() < 1.6 * np.abs(np.diff(a)).max()


# --- arpège ---

ORDERS = {1: [57, 60, 64], 2: [64, 60, 57], 3: [57, 60, 64, 60]}


@pytest.mark.parametrize("mode", ORDERS)
def test_the_arpeggio_walks_the_chord(mode):
    rig = steps_rig(**{"synth.arp": mode, "synth.voices": 1})
    chord(rig, range(16))
    got = plays(rig, 12)
    order = ORDERS[mode]
    assert near([t for t, _ in got], list(range(12)))
    assert [n for _, n in got] == [order[i % len(order)] for i in range(12)]


@pytest.mark.parametrize("rate, gap", [(0, 4), (1, 2), (2, 4 / 3), (3, 1), (4, 2 / 3), (5, 0.5)])
def test_arpeggio_speeds_are_on_the_grid(rate, gap):
    rig = steps_rig(**{"synth.arp": 1, "synth.arate": rate})
    chord(rig, range(16))
    assert near([t for t, _ in plays(rig, 16)], list(np.arange(round(16 / gap)) * gap))


def test_octaves_and_chance():
    rig = steps_rig(**{"synth.arp": 1, "synth.aoct": 2})
    chord(rig, range(16), (57, 64))
    assert [n for _, n in plays(rig, 8)] == [57, 64, 69, 76, 81, 88, 57, 64]
    rig = steps_rig(**{"synth.arp": 4, "synth.arate": 5})
    chord(rig, range(16))
    notes = [n for _, n in plays(rig, 16)]
    assert set(notes) == {57, 60, 64} and all(a != b for a, b in itertools.pairwise(notes))


def test_the_arpeggio_lasts_as_long_as_the_chord():
    rig = steps_rig(**{"synth.arp": 1})
    chord(rig, range(2, 6))
    chord(rig, range(10, 12), (62, 65))
    got = plays(rig, 16)
    assert near([t for t, _ in got], [2, 3, 4, 5, 10, 11]) and [n for _, n in got] == [57, 60, 64, 57, 62, 65]


def test_repeated_short_chords_keep_the_walk_going():
    rig = steps_rig(**{"synth.arp": 1})
    for s in range(16):
        chord(rig, [s])
    assert [n for _, n in plays(rig, 6)] == [57, 60, 64, 57, 60, 64]


def test_held_keys_take_over_and_follow_the_grid():
    rig = steps_rig(**{"synth.arp": 1})
    chord(rig, range(16))
    plays(rig, 4.5)
    for n in (72, 69):
        rig.note(SY, n)
    got = plays(rig, 4)
    assert near([t for t, _ in got], [0.5, 1.5, 2.5, 3.5]) and {n for _, n in got} == {69, 72}
    for n in (72, 69):
        rig.note(SY, n, 0)
    assert {n for _, n in plays(rig, 4)} <= {57, 60, 64}


def test_held_keys_arpeggiate_when_nothing_plays():
    rig = Rig(**{"synth.arp": 1, "tempo": 120})
    for n in (60, 67):
        rig.note(SY, n)
    got = plays(rig, 4)
    assert near([t for t, _ in got], [0, 1, 2, 3]) and [n for _, n in got] == [60, 67, 60, 67]
    for n in (60, 67):
        rig.note(SY, n, 0)
    assert not plays(rig, 4)
    assert np.abs(rig.run(3.0)[-4800:]).max() < 1e-4  # rien ne reste accroché


@pytest.mark.parametrize("voices", [0, 1])
def test_switching_the_arpeggio_never_leaves_a_note_hanging(voices):
    rig = steps_rig(**{"synth.arp": 0, "synth.voices": voices, "synth.ar": 0.05})
    chord(rig, range(16))
    rig.note(SY, 72)
    for k in range(9):
        rig.P[p.S_ARP] = k % 2
        rig.run(1.3 * TICK)
    rig.PAT[:] = 0
    rig.note(SY, 72, 0)
    rig.run(2 * TICK)
    rig.CTL[p.C_PLAY] = 0
    assert np.abs(rig.run(3.0)[-4800:]).max() < 1e-4


def test_the_second_synth_has_its_own_arpeggio():
    rig = steps_rig(**{"synth2.arp": 2})
    chord(rig, range(16), row=p.T_SYNTH2)
    assert [n for _, n in plays(rig, 4, p.T_SYNTH2)] == [64, 60, 57, 64]
    assert rig.X[p.X_TRIG0 + SY] == 0


# --- fondu ---


def test_the_fade_moves_every_knob_and_flips_choices_half_way():
    rig = Rig(**{"synth.cutoff": 200, "synth.reso": 0.2, "synth.wave1": 0})
    goal(rig, cutoff=5000, reso=0.8, wave1=2)
    a, b = (p.PARAMS[p.S_CUT].to_norm(v) for v in (200, 5000))
    for f in (0.0, 0.25, 0.49, 0.5, 1.0):
        rig.P[p.morph_of(SY)] = f
        rig.run(0.01)
        assert norm(rig) == pytest.approx(a + f * (b - a)) and rig.sh.NOW[p.S_RES] == pytest.approx(0.2 + 0.6 * f)
        assert rig.sh.NOW[p.S_WAVE1] == (2 if f >= 0.5 else 0)
    assert rig.P[p.S_CUT] == 200


def test_the_far_end_of_the_fade_is_exactly_the_second_sound():
    other = {"bass.cutoff": 900, "bass.reso": 0.7, "bass.wave": 1, "bass.decay": 0.2}
    plain, faded = Rig(**other), Rig(**{"bass.morph": 1.0})
    goal(faded, BA, **{k.split(".")[1]: v for k, v in other.items()})
    for rig in (plain, faded):
        rig.mem.sm[:] = rig.P
        rig.run(0.3)
        rig.note(BA, 40)
    assert np.abs(plain.run(0.5) - faded.run(0.5)).max() < 1e-4


def test_a_fade_without_a_second_sound_does_nothing():
    a, b = Rig(), Rig(**{"synth.morph": 1.0})
    for rig in (a, b):
        rig.note(SY, 57)
    assert np.array_equal(a.run(0.4), b.run(0.4))


def test_a_looped_fade_carries_the_other_gestures():
    rig = steps_rig(**{"synth.cutoff": 200})
    song = Song()
    song.goals[SY] = "Autre", {p.S_CUT: 0.9}
    song.moves[0] = {p.morph_of(SY): np.full(64, 0.5), p.S_CUT: np.full(64, 0.05)}
    song.write(rig.sh, int(rig.CTL[p.C_BANK]))
    rig.run(0.2)
    a = p.PARAMS[p.S_CUT].to_norm(200)
    assert norm(rig) == pytest.approx(a + 0.5 * (0.9 - a) + 0.05, abs=1e-6)


def test_the_fade_can_be_drawn_in_a_song():
    params, patterns, song, pads = project.demo()
    song.goals[SY] = "Autre", {p.S_LEVEL: 0.0}
    song.lanes[p.morph_of(SY)] = [(0.0, 0.0), (4.0, 1.0)]
    back = project.from_dict(project.to_dict(params, patterns, song, pads))[2]
    assert back.lanes[p.morph_of(SY)] == [(0.0, 0.0), (4.0, 1.0)] and back.goals == {SY: ("Autre", {p.S_LEVEL: 0.0})}


def test_the_fade_does_not_flicker_between_mono_and_poly():
    rig = Rig(**{"synth.morph": 0.8, "synth.voices": 0})
    goal(rig, voices=1)
    rig.run(0.05)
    for n in (57, 60, 64):
        rig.note(SY, n)
    rig.run(0.3)
    assert sum(z[5] > 0 for z in rig.mem.S[0]) == 3  # les trois notes sont tenues


def test_gestures_still_move_what_the_fade_leaves_alone():
    rig = steps_rig(**{"synth.cutoff": 1000})
    moves(rig, synth_cutoff=[0.1] * 64)
    rig.run(0.2)
    assert norm(rig) == pytest.approx(p.PARAMS[p.S_CUT].to_norm(1000) + 0.1, abs=1e-6)


def test_everything_at_once_stays_sane():
    """Tous les nouveaux réglages au hasard, sur un motif plein : ni valeur folle, ni saturation dure."""
    rng = np.random.default_rng(5)
    rig = steps_rig()
    rig.P[:], rig.PAT[:] = project.demo()[:2]
    rig.CTL[p.C_PATTERN] = 2
    chord(rig, range(16), pattern=2)
    goal(rig, cutoff=8000, reso=0.9, arp=3, voices=1)
    new = [
        i
        for t in p.SYNTHS
        for i in p.settings_of(t)
        if "arp" in p.PARAMS[i].key
        or p.PARAMS[i].key.split(".")[1] in ("lshape", "lsync", "lvol", "arate", "aoct", "voices")
    ]
    new += [*range(p.MORPH0, p.MUTE0), p.F_COMP, p.F_PHRATE]
    for _ in range(60):
        for i in rng.choice(new, 12):
            rig.P[i] = p.PARAMS[i].from_norm(float(rng.random()))
        out = rig.run(0.05)
        assert np.isfinite(out).all() and np.abs(out).max() <= 1.0
    rig.P[p.ST_STUTTER : p.ST_END] = 0  # le bégaiement répète parfois un silence : on lâche les effets, le son revient
    assert rig.X[p.X_FAULTS] == 0 and db(rig.run(0.5)) > -60


@pytest.mark.parametrize("gate", (0.13, 0.5))
def test_the_resting_arpeggios_keep_the_tempo(gate):
    """À l'arrêt, chaque arpège a sa propre horloge. La fin d'une note, ou l'autre arpège, coupe le calcul en route :
    le temps déjà compté ne doit pas l'être deux fois."""
    rig = Rig(tempo=127, synth__arp=1, synth__arate=1, synth2__arp=1, synth2__arate=4)
    rig.set(synth__gate=gate, synth2__gate=gate)
    for track in (p.T_SYNTH, p.T_SYNTH2):
        for note in (57, 60, 64):
            rig.note(track, note)
    rig.run(4.0)
    assert rig.mem.arp[:, dsp.R_TIME] == pytest.approx(4 * 127 / 15, abs=1e-6)


def test_a_loop_left_behind_by_a_shorter_song_starts_over():
    rig = steps_rig()
    rig.sh.SIZE[0], rig.sh.BARS[0, :4, 0] = 4, 0
    rig.CTL[p.C_SONG] = rig.CTL[p.C_LOOP] = 1
    rig.CTL[p.C_LOOPA], rig.CTL[p.C_LOOPB] = 10, 12  # posée quand le morceau en faisait douze
    rig.run(9.0)  # quatre mesures de deux secondes, puis une de plus
    assert 0.3 < rig.X[p.X_POS] < 0.8
