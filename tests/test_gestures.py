"""Les gestes bouclés, la boucle de pas et la transposition, dans le moteur."""

import json

import numpy as np
import pytest
from rig import HAT, KICK, SR, STEP, hits, moves, near, norm, put, steps_rig

from braise import dsp, project
from braise import params as p
from braise.engine import Engine, render_offline
from braise.song import Song, loop_gesture

CUT = p.S_CUT


def test_the_test_rig_shares_the_engine_tables():
    rig = steps_rig()
    assert rig.sh.MOVERS.shape == (2, p.N_PATTERNS, p.N_MOVES) and rig.sh.NOW.shape == (p.N_PARAMS,)


# --- gestes ---


def test_a_gesture_moves_around_the_knob():
    rig = steps_rig(**{"synth.cutoff": 1000})
    base = p.PARAMS[CUT].to_norm(1000)
    ramp = np.linspace(-0.2, 0.2, 64)
    moves(rig, synth_cutoff=ramp)
    seen = []
    for _ in range(32):
        rig.run(STEP / SR, STEP)
        seen.append(norm(rig) - base)
    at = np.array([(k + 1) * 4 % 64 for k in range(32)])
    assert np.allclose(seen[:15], ramp[at][:15], atol=0.02)
    assert np.allclose(seen[:15], seen[16:31], atol=0.01)  # le tour suivant est le même
    rig.P[CUT] = 2000  # on tourne le bouton : tout le geste se déplace avec lui
    rig.run(8 * STEP / SR, STEP)
    assert norm(rig) - p.PARAMS[CUT].to_norm(2000) == pytest.approx(ramp[32], abs=0.02)
    assert rig.P[CUT] == 2000


def test_a_gesture_stays_within_the_knob():
    rig = steps_rig(**{"synth.cutoff": p.PARAMS[CUT].hi})
    moves(rig, synth_cutoff=[0.9, -1.0] * 32)
    for _ in range(40):
        rig.run(0.031, 64)
        assert -1e-9 <= norm(rig) <= 1 + 1e-9


def test_a_held_knob_or_a_stop_silences_the_gesture():
    rig = steps_rig(**{"synth.cutoff": 1000})
    moves(rig, synth_cutoff=[0.3] * 64)
    rig.run(0.2)
    assert rig.sh.NOW[CUT] > 1500
    rig.sh.HOLD[CUT] = 1
    rig.run(0.05)
    assert rig.sh.NOW[CUT] == 1000
    rig.sh.HOLD[CUT] = 0
    rig.run(0.05)
    assert rig.sh.NOW[CUT] > 1500
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.05)
    assert rig.sh.NOW[CUT] == 1000


def test_each_pattern_has_its_own_gestures():
    rig = steps_rig(**{"synth.cutoff": 1000})
    moves(rig, 1, synth_cutoff=[0.3] * 64)
    rig.run(4 * STEP / SR)
    assert rig.sh.NOW[CUT] == 1000
    rig.CTL[p.C_PATTERN] = 1
    rig.run(13 * STEP / SR)
    assert rig.sh.NOW[CUT] > 1500


def test_a_step_setting_wins_over_the_gesture():
    rig = steps_rig(**{"synth.cutoff": 1000})
    put(rig, p.T_SYNTH, [4], note=60)
    project.set_locks(rig.PAT[0, p.T_SYNTH, 4], {CUT: 0.9})
    moves(rig, synth_cutoff=[-0.3] * 64)
    rig.run(5 * STEP / SR)
    assert rig.mem.now[CUT] == pytest.approx(p.PARAMS[CUT].from_norm(0.9), rel=1e-6)
    assert rig.sh.NOW[CUT] < 700  # l'écran, lui, suit le geste


def test_gestures_play_in_the_song_and_in_the_file():
    params, pat = project.default_params(), project.empty_patterns()
    params[p.G_TEMPO] = 120
    pat[0, p.T_SYNTH, ::2, p.P_VEL], pat[0, p.T_SYNTH, ::2, p.P_NOTE] = 1, 48
    plain = render_offline(params, pat, Song([0, 0]), tail=0)
    song = Song([0, 0])
    song.moves[0] = {CUT: np.sin(np.linspace(0, 6.28, 64)) * 0.3}
    moved = render_offline(params, pat, song, tail=0)
    assert np.abs(moved - plain).max() > 0.02
    data = json.loads(json.dumps(project.to_dict(params, pat, song)))
    again = project.from_dict(data)[2]
    assert np.allclose(again.moves[0][CUT], song.moves[0][CUT], atol=1e-4)
    assert np.abs(render_offline(params, pat, again, tail=0) - moved).max() < 1e-3
    assert "gestes" not in data["motifs"][1] and song.copy().moves[0].keys() == {CUT}


def test_a_broken_gesture_in_a_file_is_ignored():
    params, pat = project.default_params(), project.empty_patterns()
    data = project.to_dict(params, pat)
    data["motifs"][0]["gestes"] = {
        "synth.cutoff": [float("nan")] * 8,
        "tempo": [0.1] * 8,
        "rien": [0.0],
        "synth.res": [],
        "synth.wave1": [0.1] * 8,
        "bass.cutoff": [5.0, -7.0],
    }
    song = project.from_dict(data)[2]
    assert list(song.moves[0]) == [p.B_CUT] and list(song.moves[0][p.B_CUT]) == [1.0, -1.0]


# --- refermer un geste sur la boucle ---


def test_a_gesture_loops_as_it_was_heard():
    y = loop_gesture([(4, 0.2), (8, 0.6)], 16, rest=0.2) + 0.6
    assert np.allclose(y[:16], 0.2) and np.allclose(y[32:], 0.6)  # il reste en haut, puis repart d'en bas
    assert np.allclose(y[16:33], np.linspace(0.2, 0.6, 17))


def test_a_gesture_across_the_bar_line():
    y = loop_gesture([(14, 0.0), (18, 1.0)], 16, rest=0.0) + 1.0
    assert y[56] == 0.0 and y[63] == pytest.approx(7 / 16) and y[0] == pytest.approx(0.5) and np.allclose(y[8:56], 1.0)


def test_only_the_last_turn_of_a_long_gesture_counts():
    pts = [(t, 0.1 if t < 16 else 0.9) for t in np.arange(0, 40, 0.25)]
    assert np.allclose(loop_gesture(pts, 16, rest=0.5) + 0.9, 0.9)


def test_what_the_hand_did_not_touch_keeps_the_old_gesture():
    before = np.linspace(0, 1, 64)
    y = loop_gesture([(4, 0.5), (6, 0.5)], 16, rest=0.3, before=before) + 0.5
    assert np.allclose(y[16:25], 0.5) and np.allclose(y[:16], before[:16]) and np.allclose(y[25:], before[25:])


# --- boucle de pas ---


def hold(rig, steps, rows):
    Engine.hold_steps(rig, steps, rows)


def test_held_steps_play_in_turn():
    rig = steps_rig()
    put(rig, KICK, [0, 4])
    put(rig, HAT, [2, 10])
    rig.run(7.5 * STEP / SR)
    hold(rig, [0, 1, 2], [KICK])
    got = {row: [] for row in (KICK, HAT)}
    seen = rig.X[p.X_TRIG0 + np.array([KICK, HAT])].copy()
    turns = []
    for k in range(9):
        rig.run(STEP / SR, 16)
        turns.append(int(rig.X[p.X_TURN]))
        for j, row in enumerate((KICK, HAT)):
            if rig.X[p.X_TRIG0 + row] != seen[j]:
                got[row].append(k)
        seen = rig.X[p.X_TRIG0 + np.array([KICK, HAT])].copy()
    assert turns == [0, 1, 2] * 3 and got[KICK] == [0, 3, 6]
    assert got[HAT] == [2]  # une rangée hors de la boucle suit son cours : le pas 11
    hold(rig, [], [])
    rig.run(STEP / SR)
    assert rig.X[p.X_TURN] == -1


def test_time_keeps_running_under_the_loop():
    """Relâcher retombe exactement là où le motif en serait."""
    a, b = steps_rig(), steps_rig()
    for rig in (a, b):
        put(rig, KICK, [0, 4, 8, 12])
        rig.run(2.5 * STEP / SR)
    hold(b, [0], [KICK])
    a.run(5 * STEP / SR)
    b.run(5 * STEP / SR)
    hold(b, [], [])
    assert hits(a, KICK, 20) == hits(b, KICK, 20) and a.X[p.X_AT] == b.X[p.X_AT]


def test_one_held_step_is_a_roll():
    rig = steps_rig()
    put(rig, KICK, [40], length=64)
    hold(rig, [40], range(p.N_ROWS))
    assert near(hits(rig, KICK, 8), list(range(8)))


def test_loop_accepts_rolls_and_shifts():
    rig = steps_rig()
    put(rig, KICK, [3], roll=2)
    put(rig, KICK, [5], shift=-40)
    hold(rig, [3, 5], [KICK])
    got = hits(rig, KICK, 6)
    assert len(got) in (8, 9) and np.isfinite(rig.run(0.2)).all()


def test_stopping_ends_the_loop():
    rig = steps_rig()
    hold(rig, [1], [KICK])
    rig.run(0.3)
    assert rig.X[p.X_TURN] == 1
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.05)
    assert rig.X[p.X_TURN] == -1


# --- transposition ---


@pytest.mark.parametrize("poly", [0, 1])
def test_a_line_is_transposed_from_the_next_step(poly):
    rig = steps_rig(**{"synth.voices": poly, "synth.lev2": 0, "synth.noise": 0, "synth.sub": 0, "synth.glide": 0})
    rig.CTL[p.C_PLAY] = 0
    for track in (p.T_SYNTH, p.T_BASS):
        put(rig, track, range(16), note=48, tie=1)
    rig.CTL[p.C_PLAY] = 1
    rig.P[p.MUTE0 + p.T_BASS] = 1
    rig.run(3 * STEP / SR)

    def note():
        return max(float(z[dsp.M_TARGET]) for z in rig.mem.S[0] if z[dsp.M_GATE] > 0)

    before = note()
    Engine.transpose(rig, 1, 7)
    rig.run(2 * STEP / SR)
    assert before == 48 and note() == 55 and rig.mem.B[0, dsp.M_TARGET] == 48
    Engine.transpose(rig, 1, -5, later=True)
    assert Engine.transposed(rig, 1) == (7, -5)
    rig.run(STEP / SR)
    assert note() == 55
    rig.run(12 * STEP / SR)
    assert Engine.transposed(rig, 1) == (-5, None)
    held = [float(z[dsp.M_TARGET]) for z in rig.mem.S[0] if z[dsp.M_GATE] > 0]
    assert held == [43.0]
