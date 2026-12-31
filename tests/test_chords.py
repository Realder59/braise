"""Le synthé épaissi : accords, stéréo, chorus."""

import numpy as np
import pytest
from rig import SR, Rig, db, heard

from braise import dsp, project
from braise import params as p

PURE = {
    "synth__wave1": 2,
    "synth__lev2": 0.0,
    "synth__sub": 0.0,
    "synth__cutoff": 900,
    "synth__env": 0.0,
    "synth__reso": 0.0,
    "synth__as": 1.0,
    "synth__ad": 0.05,
    "synth__ar": 0.05,
    "synth__level": 0.5,
}


def held(rig, owner=None):
    """Les notes tenues en ce moment, voix par voix."""
    z = rig.mem.S[0]
    return sorted(int(v[dsp.M_NOTE]) for v in z if v[dsp.M_GATE] > 0 and (owner is None or v[dsp.M_OWN] == owner))


def put(rig, step, notes, tie=0, vel=1):
    cell = rig.PAT[0, p.T_SYNTH, step]
    cell[p.P_VEL], cell[p.P_TIE] = vel, tie
    project.set_notes(cell, notes)


def test_a_chord_sounds_every_note_and_is_no_louder_than_one():
    level = {}
    for notes in ([57], [57, 60, 64, 67]):
        rig = Rig(synth__voices=1, **PURE)
        for s in range(16):
            put(rig, s, notes, tie=1)
        rig.CTL[p.C_PLAY] = 1
        x = rig.run(2.0)[SR // 2 :]
        assert heard(x, range(55, 70)) == notes and held(rig) == notes
        level[len(notes)] = db(x)
    assert level[4] == pytest.approx(level[1], abs=2.0)


def test_mono_plays_only_the_lowest_note():
    rig = Rig(synth__voices=0, **PURE)
    for s in range(16):
        put(rig, s, [64, 57, 60], tie=1)
    rig.CTL[p.C_PLAY] = 1
    assert heard(rig.run(2.0)[SR // 2 :], range(55, 70)) == [57]


def test_tie_holds_the_common_notes():
    rig = Rig(synth__voices=1, synth__aa=0.3, **{**PURE, "synth__as": 0.6})
    for s in range(16):
        put(rig, s, [57, 60, 64] if s < 8 else [57, 60, 65], tie=1)
    rig.CTL[p.C_PLAY] = 1
    half = 8 * 15 / 126 / 1  # huit pas
    rig.P[p.G_TEMPO] = 126
    rig.run(half - 0.02)
    before = {int(v[dsp.M_NOTE]): v[dsp.M_AGE] for v in rig.mem.S[0] if v[dsp.M_GATE] > 0}
    rig.run(0.04)
    after = {int(v[dsp.M_NOTE]): v[dsp.M_AGE] for v in rig.mem.S[0] if v[dsp.M_GATE] > 0}
    assert sorted(before) == [57, 60, 64] and sorted(after) == [57, 60, 65]
    assert before[57] == after[57] and before[60] == after[60]  # pas réattaquées


def test_gate_and_stop_release_the_chord():
    rig = Rig(synth__voices=1, synth__gate=0.5, **PURE)
    put(rig, 0, [57, 60, 64])
    put(rig, 4, [57, 60, 64], tie=1)  # la liaison mène à un silence
    rig.CTL[p.C_PLAY] = 1
    step = 15 / rig.P[p.G_TEMPO]
    rig.run(0.25 * step)
    assert held(rig) == [57, 60, 64]
    rig.run(0.5 * step)
    assert held(rig) == []
    rig.run(4 * step)
    assert held(rig) == [57, 60, 64]
    rig.run(1 * step)
    assert held(rig) == []
    for s in range(16):
        put(rig, s, [57, 60, 64], tie=1)
    rig.run(4 * step)
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.5)
    assert held(rig) == [] and np.abs(rig.run(0.3)).max() < 1e-3


def test_voices_run_out_gracefully():
    """Bien plus de notes que de voix : les plus anciennes cèdent la place, l'accord neuf sonne entier."""
    rig = Rig(synth__voices=1, synth__gate=0.3, **{**PURE, "synth__ar": 6.0})
    for s in range(16):
        put(rig, s, [48 + s, 55 + s, 62 + s, 67 + s])
    rig.CTL[p.C_PLAY] = 1
    x = rig.run(3.0)
    assert (rig.mem.S[0, :, dsp.M_ASTAGE] > 0).all() and np.abs(x).max() < 0.98
    step = 15 / rig.P[p.G_TEMPO]
    rig = Rig(synth__voices=1, synth__gate=1.0, **{**PURE, "synth__ar": 6.0})
    rig.PAT[0, p.T_SYNTH, :, p.P_VEL] = 0
    for s in range(4):
        put(rig, s, [48 + s, 55 + s, 62 + s, 67 + s])
    rig.CTL[p.C_PLAY] = 1
    rig.run(3.5 * step)
    assert held(rig) == [51, 58, 65, 70]


def test_playing_chords_by_hand():
    rig = Rig(synth__voices=1, **PURE)
    for i, note in enumerate((57, 60, 64)):
        rig.note(p.T_SYNTH, note)
        rig.run(0.2)
        assert held(rig) == [57, 60, 64][: i + 1]
    assert heard(rig.run(1.0), range(55, 70)) == [57, 60, 64]
    rig.note(p.T_SYNTH, 60, 0)
    rig.run(0.3)
    assert held(rig) == [57, 64] and heard(rig.run(1.0), range(55, 70)) == [57, 64]
    put(rig, 0, [52, 72], tie=0)  # le séquenceur ne vole pas les touches tenues
    rig.CTL[p.C_PLAY] = 1
    rig.run(0.01)
    assert held(rig) == [52, 57, 64, 72]
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.3)
    assert held(rig) == [57, 64]


def test_changing_voices_leaves_no_note_hanging():
    rig = Rig(**PURE)
    for s in range(16):
        put(rig, s, [57, 60, 64], tie=1)
    rig.CTL[p.C_PLAY] = 1
    for voices, notes in ((0, 1), (1, 3), (0, 1), (1, 3)):
        rig.P[p.S_VOICES] = voices
        rig.run(0.6)
        assert (rig.mem.S[0, :, dsp.M_GATE] > 0).sum() == notes
    rig.note(p.T_SYNTH, 72)
    rig.run(0.1)
    rig.P[p.S_VOICES] = 0  # touche enfoncée pendant le changement, relâchée après
    rig.run(0.1)
    rig.note(p.T_SYNTH, 72, 0)
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.5)
    assert (rig.mem.S[0, :, dsp.M_GATE] == 0).all() and np.abs(rig.run(0.3)).max() < 1e-3


SAW = {"synth__cutoff": 6000, "synth__env": 0.0, "synth__as": 1.0, "synth__level": 0.5, "synth__sub": 0.3}


def stereo(x):
    left, right = x.T.astype(float)
    return np.corrcoef(left, right)[0, 1], db(left) - db(right), db(0.5 * (left + right)) - db(x)


@pytest.mark.parametrize("voices", [0, 1])
def test_width(voices):
    sound = {}
    for width in (0.0, 0.5, 1.0):
        rig = Rig(synth__voices=voices, synth__width=width, **SAW)
        for note in (57, 60, 64) if voices else (57,):
            rig.note(p.T_SYNTH, note)
        sound[width] = rig.run(6.0)[SR:]
    corr = {w: stereo(x)[0] for w, x in sound.items()}
    assert corr[0.0] > 0.999999 and corr[1.0] < corr[0.5] < 0.97 and corr[1.0] < 0.45
    for x in sound.values():
        _, balance, mono = stereo(x)
        assert abs(balance) < 1.5 and mono > -4.0  # bien au centre, et rien ne disparaît en mono
        assert db(x) == pytest.approx(db(sound[0.0]), abs=2.0)


def test_width_keeps_the_pitch_centered():
    for width in (0.0, 1.0):
        rig = Rig(synth__width=width, **{**SAW, "synth__sub": 0.0})
        rig.note(p.T_SYNTH, 69)
        x = rig.run(9.0)[SR:].astype(float)
        f = np.fft.rfftfreq(len(x), 1 / SR)
        near = (f > 430) & (f < 450)
        spec = (np.abs(np.fft.rfft(x * np.hanning(len(x))[:, None], axis=0)) ** 2).sum(axis=1)[near]
        assert abs(1200 * np.log2((f[near] * spec).sum() / spec.sum() / 440)) < 8


def test_chorus_widens_and_spares_the_low_end():
    x = {}
    for amount in (0.0, 1.0):
        rig = Rig(synth__chorus=amount, **SAW)
        rig.note(p.T_SYNTH, 45)
        x[amount] = rig.run(6.0)[SR:]
    assert stereo(x[0.0])[0] > 0.999999 and stereo(x[1.0])[0] < 0.9
    assert abs(stereo(x[1.0])[1]) < 1.5 and db(x[1.0]) == pytest.approx(db(x[0.0]), abs=2.5)

    def low(s):
        return db(np.fft.irfft(np.fft.rfft(s, axis=0) * (np.fft.rfftfreq(len(s), 1 / SR) < 90)[:, None], axis=0))

    assert low(x[1.0]) > low(x[0.0]) - 4.0


@pytest.mark.parametrize("key", ["synth.width", "synth.chorus"])
def test_turning_the_knob_does_not_click(key):
    rig = Rig(synth__voices=1, **PURE)
    for note in (57, 60, 64):
        rig.note(p.T_SYNTH, note)
    rig.run(1.0)

    def crack(x):
        return np.abs(np.diff(x, 3, axis=0)).max()

    calm = crack(rig.run(0.5))
    for value in (0.02, 0.6, 1.0, 0.0):
        rig.P[p.BY_KEY[key].index] = value
        assert crack(rig.run(0.3)) < 4 * calm + 1e-4


def test_projects_keep_their_chords(tmp_path):
    params, pat, song, _ = project.demo()
    project.set_notes(pat[0, p.T_SYNTH, 3], [67, 57, 60, 57, 64])
    pat[0, p.T_SYNTH, 3, p.P_VEL] = 2
    params[p.S_VOICES], params[p.S_WIDTH] = 1, 0.7
    path = tmp_path / "x.braise"
    project.save(path, params, pat, song)
    p2, pat2, *_ = project.load(path)
    assert p2[p.S_VOICES] == 1 and p2[p.S_WIDTH] == 0.7
    assert project.notes_of(pat2[0, p.T_SYNTH, 3]) == [57, 60, 64, 67]
    on = pat[..., p.P_VEL] > 0
    assert np.array_equal(pat[on], pat2[on])
    wild = project.to_dict(params, pat)
    wild["motifs"][0]["synth"][3] = [1, 57, 0, 999, -5, 60, 61, 62, 63]
    wild["motifs"][0]["bass"][0] = [1, 33, 0, 40, 45]
    pat3 = project.from_dict(wild)[1]
    assert project.notes_of(pat3[0, p.T_SYNTH, 3]) == [36, 57, 60, 61]
    assert project.notes_of(pat3[0, p.T_BASS, 0]) == [33]


def test_random_chords():
    import random

    for seed in range(60):
        pat = project.empty_patterns()
        project.randomize(pat, 0, p.T_SYNTH, random.Random(seed), chords=True)
        cells = [project.notes_of(c) for c in pat[0, p.T_SYNTH]]
        assert any(cells) and all(len(c) in (0, 3, 4) for c in cells)
        assert {n % 12 for c in cells for n in c} <= {9, 11, 0, 2, 4, 5, 7}  # la mineur
