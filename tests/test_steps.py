"""Le séquenceur : longueurs, chance, roulements, décalages, réglages propres à un pas."""

import json

import numpy as np
import pytest
from rig import HAT, KICK, SR, STEP, cents, db, hits, near, pitch, put, steps_rig

from braise import params as p
from braise import project
from braise.engine import render_offline
from braise.song import Song


def test_each_row_loops_on_its_own_length():
    rig = steps_rig()
    put(rig, KICK, [0], length=5)
    put(rig, HAT, [0])
    assert near(hits(rig, KICK, 33), [0, 5, 10, 15, 20, 25, 30])
    rig = steps_rig()
    put(rig, HAT, [0])
    assert near(hits(rig, HAT, 33), [0, 16, 32])


def test_a_four_bar_pattern_unrolls_then_starts_again():
    rig = steps_rig()
    put(rig, KICK, [0, 17, 40, 63], length=64)
    assert near(hits(rig, KICK, 66), [0, 17, 40, 63, 64])
    assert rig.X[p.X_AT] == 65 and rig.X[p.X_ORIGIN] == 0 and rig.X[p.X_STEP] == 1


def test_a_new_pattern_starts_from_its_first_step():
    rig = steps_rig()
    put(rig, KICK, [0, 17], length=32)
    put(rig, KICK, [0, 17], pattern=1, length=32)
    rig.run(18 * STEP / SR)
    rig.CTL[p.C_PATTERN] = 1
    assert near(hits(rig, KICK, 32), [14, 31])  # à la mesure 3, le second motif depuis son début
    assert rig.X[p.X_PATTERN] == 1 and rig.X[p.X_ORIGIN] == 32


def test_a_pattern_can_wait_for_the_end_of_the_other():
    for launch, bar in ((0, 1), (1, 3)):
        rig = steps_rig()
        rig.CTL[p.C_LAUNCH] = launch
        put(rig, HAT, [0], length=40)  # trois mesures entamées
        put(rig, KICK, [0], pattern=1)
        rig.run(STEP / SR)
        rig.CTL[p.C_PATTERN] = 1
        assert hits(rig, KICK, 50)[0] == pytest.approx(16 * bar - 1, abs=0.01)


def test_song_unrolls_long_patterns_from_any_bar():
    pat, params = project.empty_patterns(), project.default_params()
    params[p.G_TEMPO] = 120
    put(type("R", (), {"PAT": pat}), KICK, [16], length=32)
    song = Song([1, 0, 0, 0, 0, 1])
    x = np.abs(render_offline(params, pat, song, tail=0)[:, 0])
    bars = [float(x[k * 16 * STEP : k * 16 * STEP + STEP].max()) for k in range(6)]
    assert [v > 0.05 for v in bars] == [False, False, True, False, True, False]
    rig = steps_rig()
    rig.PAT[...] = pat
    song.write(rig.sh, 0)
    rig.CTL[p.C_SONG], rig.CTL[p.C_BAR] = 1, 4
    assert near(hits(rig, KICK, 40), [0])  # partie de la mesure 5, elle joue la seconde moitié du motif


@pytest.mark.parametrize("shift", [-50, -20, 20, 50])
def test_shifted_steps_land_between_the_steps(shift):
    rig = steps_rig()
    put(rig, KICK, [0, 4, 15], shift=shift)
    first = max(0, shift / 100)  # au tout début, rien ne peut partir en avance
    want = [first, 4 + shift / 100, 15 + shift / 100, 16 + shift / 100, 20 + shift / 100]
    assert near(hits(rig, KICK, 21), want)


def test_an_early_note_of_the_next_pattern_plays_once():
    rig = steps_rig()
    put(rig, KICK, [0], pattern=1, shift=-30)
    rig.run(STEP / SR)
    rig.CTL[p.C_PATTERN] = 1
    assert near(hits(rig, KICK, 40), [14.7, 30.7])


def test_shift_keeps_ties_and_gates():
    """Une note liée tient jusqu'à la suivante, même décalée, et ne se réattaque pas."""
    rig = steps_rig(bass__cutoff=3000, bass__reso=0, bass__env=0, bass__decay=2)
    put(rig, p.T_BASS, [0], note=45, tie=1)
    put(rig, p.T_BASS, [1], note=57, shift=40)
    x = rig.run(4 * STEP / SR)[:, 0]
    assert abs(cents(pitch(x[int(0.6 * STEP) : int(1.35 * STEP)]), 110)) < 20
    assert db(x[int(3 * STEP) :]) < db(x[:STEP]) - 25


@pytest.mark.parametrize("roll", p.ROLLS[1:])
def test_rolls_divide_the_step(roll):
    rig = steps_rig()
    put(rig, HAT, [2], roll=roll)
    assert near(hits(rig, HAT, 5), [2 + k / roll for k in range(roll)])
    rig = steps_rig()
    put(rig, p.T_SYNTH, [2], roll=roll)
    assert near(hits(rig, p.T_SYNTH, 5), [2 + k / roll for k in range(roll)])


def test_a_shifted_roll_ends_before_the_next_step():
    rig = steps_rig()
    put(rig, HAT, [2], roll=4, shift=40)
    put(rig, HAT, [3])
    assert near(hits(rig, HAT, 5), [2.4, 2.55, 2.7, 2.85, 3])
    rig = steps_rig()
    put(rig, HAT, [2], roll=3, shift=-50)
    assert near(hits(rig, HAT, 5), [1.5, 2, 2.5])


def test_chance_plays_about_that_often():
    rig = steps_rig(tempo=220)
    put(rig, HAT, [0], odds=30, length=1)
    before = rig.X[p.X_TRIG0 + HAT]
    rig.run(40)
    count = rig.X[p.X_CLOCK]
    assert 0.24 < (rig.X[p.X_TRIG0 + HAT] - before) / count < 0.36


def test_one_time_out_of_n():
    rig = steps_rig()
    put(rig, KICK, [0], odds=104, length=4)
    assert near(hits(rig, KICK, 34), [12, 28])
    rig = steps_rig()
    put(rig, KICK, [1], odds=102, shift=-25, length=4)
    assert near(hits(rig, KICK, 16), [4.75, 12.75])


def test_an_unlucky_step_is_a_real_silence():
    rig = steps_rig(synth__as=1, synth__ar=0.01)
    put(rig, p.T_SYNTH, [0], note=57, tie=1)
    put(rig, p.T_SYNTH, [1], note=57, odds=102)
    x = rig.run(3 * STEP / SR)[:, 0]
    assert db(x[int(1.5 * STEP) : 2 * STEP]) < db(x[:STEP]) - 40  # le premier tour, la note s'arrête au pas 2


# --- réglages propres à un pas ---


def lock(rig, row, step, pattern=0, **values):
    cells = {p.BY_KEY[k.replace("__", ".")].index: v for k, v in values.items()}
    project.set_locks(rig.PAT[pattern, row, step], {i: p.PARAMS[i].to_norm(v) for i, v in cells.items()})


def test_a_locked_setting_only_changes_its_step():
    plain, rig = steps_rig(kick__decay=0.1), steps_rig(kick__decay=0.1)
    for r in (plain, rig):
        put(r, KICK, [0, 4, 8])
    lock(rig, KICK, 4, kick__tune=12)
    x, y = (r.run(12 * STEP / SR)[:, 0].astype(float) for r in (plain, rig))
    assert np.array_equal(x[: 4 * STEP - 1], y[: 4 * STEP - 1])

    def waves(z):
        return int((np.diff(np.sign(z[4 * STEP + 100 : 4 * STEP + 9000])) != 0).sum())

    assert waves(y) > 1.6 * waves(x)
    assert np.abs(x[8 * STEP :] - y[8 * STEP :]).max() < 0.02  # au coup suivant, tout est revenu
    assert rig.score.now[p.BY_KEY["kick.tune"].index] == 0  # le bouton, lui, n'a pas bougé


def test_a_filter_lock_opens_at_once():
    bright = []
    for value in (None, 6000):
        rig = steps_rig(bass__cutoff=100, bass__env=0, bass__reso=0)
        put(rig, p.T_BASS, [0], note=33)
        if value:
            lock(rig, p.T_BASS, 0, bass__cutoff=value)
        x = rig.run(0.05)[:, 0]
        bright.append(np.abs(np.diff(x[:1200])).max())
    assert bright[1] > 6 * bright[0]


def test_locks_are_let_go_when_playing_by_hand_or_stopping():
    i = p.BY_KEY["synth.cutoff"].index
    for gesture in ("hand", "stop", "next"):
        rig = steps_rig(synth__cutoff=500)
        put(rig, p.T_SYNTH, [0])
        put(rig, p.T_SYNTH, [2])
        lock(rig, p.T_SYNTH, 0, synth__cutoff=8000)
        rig.run(1.5 * STEP / SR)
        assert rig.mem.now[i] == pytest.approx(8000, rel=1e-3)
        if gesture == "hand":
            rig.note(p.T_SYNTH, 64)
        elif gesture == "stop":
            rig.CTL[p.C_PLAY] = 0
        rig.run(1.0 * STEP / SR)
        assert rig.mem.now[i] == 500 and rig.mem.iseq[13] == 0


def test_lock_wins_over_the_song_then_gives_back():
    rig = steps_rig()
    i = p.BY_KEY["bass.cutoff"].index
    put(rig, p.T_BASS, [4])
    put(rig, p.T_BASS, [8])
    lock(rig, p.T_BASS, 4, bass__cutoff=5000)
    song = Song([0, 0])
    song.lanes[i] = [(0.0, 0.2), (2.0, 0.2)]
    song.write(rig.sh, 0)
    rig.CTL[p.C_SONG] = 1
    rest = p.PARAMS[i].from_norm(0.2)
    seen = []
    for _ in range(3):
        rig.run(3 * STEP / SR)
        seen.append(float(rig.mem.now[i]))
    assert np.allclose(seen, [rest, 5000, rest], rtol=1e-3)
    assert rig.score.now[i] == pytest.approx(rest, rel=1e-3)


# --- le fichier ---


def test_everything_survives_a_save(tmp_path):
    rng = np.random.default_rng(3)
    params, pat = project.default_params(), project.empty_patterns()
    for i in range(p.N_PATTERNS):
        for row in range(p.N_ROWS):
            project.set_length(pat[i, row], int(rng.integers(1, 65)))
            for s in rng.choice(64, 12, replace=False):
                cell = pat[i, row, s]
                cell[p.P_VEL], cell[p.P_TIE] = rng.integers(1, 3), rng.integers(0, 2)
                cell[p.P_ODDS] = rng.choice([0, 50, 99, 102, 108])
                cell[p.P_ROLL], cell[p.P_SHIFT] = rng.choice([0, 2, 8]), rng.integers(-50, 51)
                some = rng.choice(list(p.lockable(row)), int(rng.integers(0, 5)), replace=False)
                project.set_locks(cell, {int(k): float(rng.random()) for k in some})
    project.save(tmp_path / "a.braise", params, pat)
    again = project.load(tmp_path / "a.braise")[1]
    assert np.array_equal(again, pat)
    assert pat.dtype == np.int16


def test_an_ordinary_pattern_is_written_as_before():
    params, pat, song, pads = project.demo()
    motifs = project.to_dict(params, pat, song, pads)["motifs"]
    assert all(set(m) <= set(p.ROWS) and all(len(v) == 16 for v in m.values()) for m in motifs)


def test_a_damaged_file_cannot_break_the_engine():
    data = project.to_dict(*project.demo())
    data["motifs"][0]["longueurs"] = {"kick": 4000, "hat": -3, "nimporte": 5}
    data["motifs"][0]["pas"] = {
        "kick": {
            "1": {
                "chance": 700,
                "coups": 5,
                "decalage": -900,
                "reglages": {"bass.cutoff": 0.5, "kick.tune": 9, "inconnu": 1},
            },
            "99": {"chance": 5},
        }
    }
    pat = project.from_dict(json.loads(json.dumps(data)))[1]
    cell = pat[0, 0, 0]
    assert project.length(pat[0, 0]) == 64 and project.length(pat[0, 3]) == 1
    assert cell[p.P_ODDS] == 0 and cell[p.P_ROLL] == 0 and cell[p.P_SHIFT] == -50
    assert project.locks_of(cell) == {p.BY_KEY["kick.tune"].index: 1.0}


def test_random_patterns_never_break_the_sound():
    rng = np.random.default_rng(5)
    rig = steps_rig(tempo=200)
    for k in range(8):
        rig.PAT[..., p.P_VEL] = rng.integers(0, 3, rig.PAT.shape[:3])
        rig.PAT[..., p.P_NOTE] = rng.integers(24, 85, rig.PAT.shape[:3])
        rig.PAT[..., p.P_TIE] = rng.integers(0, 2, rig.PAT.shape[:3])
        rig.PAT[..., p.P_ODDS] = rng.choice([0, 0, 50, 102, 104], rig.PAT.shape[:3])
        rig.PAT[..., p.P_ROLL] = rng.choice([0, 0, 2, 3, 8], rig.PAT.shape[:3])
        rig.PAT[..., p.P_SHIFT] = rng.integers(-50, 51, rig.PAT.shape[:3])
        rig.PAT[:, :, 0, p.P_LEN] = rng.integers(0, 65, rig.PAT.shape[:2])
        for row in range(p.N_ROWS):
            for s in range(0, 64, 3):
                project.set_locks(
                    rig.PAT[0, row, s], {int(i): float(rng.random()) for i in rng.choice(list(p.lockable(row)), 3)}
                )
        rig.CTL[p.C_PATTERN] = k % 2
        x = rig.run(2.0)
        assert np.isfinite(x).all() and np.abs(x).max() < 1
    assert rig.X[p.X_FAULTS] == 0
    assert rig.mem.iseq[12] == (rig.mem.due[:, :, 3] > 0).sum() and rig.mem.iseq[13] == (rig.mem.lock > 0).sum()
