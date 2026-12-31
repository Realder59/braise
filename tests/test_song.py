"""Le morceau : ses mesures, ses mouvements, et ce que le moteur en fait."""

import numpy as np
import pytest
from rig import KICK, SR, Player

from braise import dsp, project
from braise import params as p
from braise.engine import render_offline
from braise.song import Song, can_move, simplify, value_at


def curve(song, index, n=400):
    steps = p.PARAMS[index].curve == "int"
    return np.array([value_at(song.lanes[index], b, steps) for b in np.linspace(0, song.size - 1e-6, n)])


def four_on_the_floor(tempo=120):
    params, pats = project.default_params(), project.empty_patterns()
    params[p.G_TEMPO] = tempo
    pats[:, KICK, ::4, p.P_VEL] = 1
    return params, pats


# --- la liste des mesures et les mouvements ---


def test_put_extends_the_song():
    s = Song([0, 1])
    s.put(5, 3)
    assert list(s.chain[: s.size]) == [0, 1, 3, 3, 3, 3]
    s.resize(3)
    assert s.size == 3
    s.resize(5)
    assert list(s.chain[: s.size]) == [0, 1, 3, 3, 3]
    s.put(p.MAX_BARS, 1)
    assert s.size == 5


def test_value_at_jumps_and_steps():
    pts = [(1.0, 0.2), (3.0, 0.6), (3.0, 0.1), (5.0, 0.3)]
    assert value_at(pts, 0) == 0.2 and value_at(pts, 9) == 0.3
    assert value_at(pts, 2) == pytest.approx(0.4)
    assert value_at(pts, 3) == 0.1 and value_at(pts, 3, before=True) == pytest.approx(0.6)
    assert value_at(pts, 2.9, steps=True) == 0.2


def test_removing_bars_keeps_the_rest_of_each_movement():
    s = Song(range(8))
    s.mute[6, 2] = True
    s.lanes[p.S_CUT] = [(0.0, 0.0), (8.0, 0.8)]
    s.lanes[p.F_DDIV] = [(0.0, 0.0), (3.0, 0.5), (6.0, 1.0)]
    s.remove(2, 5)
    assert list(s.chain[: s.size]) == [0, 1, 5, 6, 7] and s.mute[3, 2]

    def at(i, b):
        return value_at(s.lanes[i], b, i == p.F_DDIV)

    assert at(p.S_CUT, 1.5) == pytest.approx(0.15) and at(p.S_CUT, 2.5) == pytest.approx(0.55)
    assert (at(p.F_DDIV, 1.9), at(p.F_DDIV, 2.0), at(p.F_DDIV, 3.0)) == (0.0, 0.5, 1.0)


def test_inserting_a_copy_repeats_the_passage():
    s = Song(range(6))
    s.lanes[p.S_CUT] = [(0.0, 0.1), (2.0, 0.7), (4.0, 0.3)]
    before = curve(s, p.S_CUT, 601)
    clip = s.part(1, 3)
    s.insert(3, clip, rest=lambda i: 0.5)
    assert list(s.chain[: s.size]) == [0, 1, 2, 1, 2, 3, 4, 5]

    def at(b):
        return value_at(s.lanes[p.S_CUT], b)

    def was(b):
        return np.interp(b, np.linspace(0, 6, 601), before)

    for b in (0.5, 1.5, 2.5):
        assert at(b) == pytest.approx(was(b), abs=0.01)
    for b in (3.2, 4.2):
        assert at(b) == pytest.approx(was(b - 2), abs=0.01)
    for b in (5.3, 7.5):
        assert at(b) == pytest.approx(was(b - 2), abs=0.01)


def test_inserting_an_unknown_movement_leaves_the_rest_alone():
    s, clip = Song([0] * 4), Song([1] * 2)
    s.lanes[p.S_RES] = [(0.0, 0.2), (4.0, 0.6)]
    clip.lanes[p.B_CUT] = [(0.0, 0.9)]
    s.insert(2, clip, rest=lambda i: 0.25)

    def at(i, b):
        return value_at(s.lanes[i], b)

    assert [at(p.B_CUT, b) for b in (1.9, 2.0, 3.9, 4.0, 5.0)] == [0.25, 0.9, 0.9, 0.25, 0.25]
    assert at(p.S_RES, 3) == pytest.approx(0.4) and at(p.S_RES, 5) == pytest.approx(0.5)


def test_random_edits_never_break_a_song():
    rng = np.random.default_rng(4)
    keys = [q.index for q in p.PARAMS if can_move(q.index)]
    s = Song([0] * 8)
    clip = s.part(0, 2)
    for _ in range(600):
        a, b = sorted(rng.integers(0, max(1, s.size) + 1, 2))
        what, i = rng.integers(7), int(rng.choice(keys[:9]))
        if what == 0:
            s.remove(a, b)
        elif what == 1:
            clip = s.part(a, b)
        elif what == 2:
            s.insert(int(a), clip, rest=lambda _i: 0.5)
        elif what == 3:
            s.put(int(rng.integers(0, 60)), int(rng.integers(8)))
        elif what == 4:
            s.add_point(i, float(rng.uniform(0, max(1, s.size))), float(rng.random()))
        elif what == 5:
            x = np.sort(rng.uniform(0, max(1, s.size), 300))
            s.record(i, [(float(v), float(rng.random())) for v in x], 0.5)
        elif i in s.lanes:
            k = int(rng.integers(len(s.lanes[i])))
            s.move_point(i, k, float(rng.uniform(-5, 300)), float(rng.uniform(-1, 2)))
            s.drop_point(i, k)
        assert 0 <= s.size <= p.MAX_BARS
        for pts in s.lanes.values():
            x = [q[0] for q in pts]
            assert 0 < len(pts) <= p.MAX_POINTS and x == sorted(x) and x[0] >= 0 and x[-1] <= p.MAX_BARS
            assert all(0 <= q[1] <= 1 for q in pts)


def test_a_recorded_gesture_replaces_only_its_own_stretch():
    s = Song([0] * 8)
    s.record(p.S_CUT, [(2 + k / 40, 0.3 + 0.01 * k) for k in range(41)], rest=0.2)
    assert len(s.lanes[p.S_CUT]) <= 5

    def at(b):
        return value_at(s.lanes[p.S_CUT], b)

    assert at(1.99) == pytest.approx(0.2) and at(2.5) == pytest.approx(0.5, abs=0.01) and at(7) == pytest.approx(0.7)
    s.record(p.S_CUT, [(5.0, 0.9), (6.0, 0.9)], rest=0.2)
    assert at(2.5) == pytest.approx(0.5, abs=0.01) and at(4.9) == pytest.approx(0.7) and at(5.5) == 0.9


def test_simplify_stays_close():
    x = np.linspace(0, 8, 2000)
    y = 0.5 + 0.4 * np.sin(x)
    pts = simplify(list(zip(x, y, strict=True)), 0.004)
    assert len(pts) < 60 and np.abs(np.interp(x, *zip(*pts, strict=True)) - y).max() <= 0.004 + 1e-9


# --- dans le moteur ---


def test_engine_and_editor_agree_on_every_curve():
    """Le moteur (Numba) et l'interface (Python) calculent la même position."""
    rng = np.random.default_rng(1)
    for _ in range(50):
        x = np.sort(np.round(rng.uniform(0, 8, 12) * 4) / 4)  # beaucoup de points à la même mesure
        pts = [(float(a), float(b)) for a, b in zip(x, rng.random(12), strict=True)]
        arr = np.array(pts)
        for bar in [*rng.uniform(-1, 9, 20), *x]:
            for steps in (False, True):
                assert dsp._lane(arr, len(pts), steps, bar) == pytest.approx(value_at(pts, bar, steps), abs=1e-12)


def test_song_plays_its_patterns_in_order():
    params, pats = four_on_the_floor()
    pats[1, KICK, :, p.P_VEL] = 0
    x = render_offline(params, pats, [0, 1, 1, 0], tail=0.5)
    bar = 2 * SR
    assert len(x) == 4 * bar + SR // 2
    level = [np.abs(x[int((b + 0.5) * bar) : (b + 1) * bar]).max() for b in range(4)]
    assert level[0] > 0.3 and level[3] > 0.3 and max(level[1:3]) < 1e-3
    assert np.abs(x[4 * bar + 24000 - 2400 :]).max() < 0.05  # et s'arrête tout seul


def test_mutes_open_exactly_on_the_bar():
    """Le premier kick après une coupure doit sonner en entier."""
    params, pats = four_on_the_floor()
    song = Song([0] * 4)
    song.mute[1:3, KICK] = True
    x, full = render_offline(params, pats, song, tail=0.1), render_offline(params, pats, [0] * 4, tail=0.1)
    bar = 2 * SR
    assert np.abs(x[int(1.6 * bar) : 3 * bar]).max() < 1e-3
    assert np.abs(x[3 * bar : 3 * bar + 4800]).max() == pytest.approx(
        np.abs(full[3 * bar : 3 * bar + 4800]).max(), rel=0.02
    )


def test_movement_is_heard_and_leaves_the_project_alone():
    params, pats = four_on_the_floor()
    song = Song([0] * 3)
    song.lanes[p.F_MASTER] = [(0.0, 0.75), (1.0, 0.75), (1.0, 0.0), (2.0, 0.0), (2.0, 0.75)]
    x = render_offline(params, pats, song, tail=0.1)
    bar = 2 * SR

    def peak(a, b):
        return np.abs(x[int(a * bar) : int(b * bar)]).max()

    assert peak(0, 0.99) > 0.3 and peak(1.1, 1.99) < 1e-3 and peak(2.2, 3) > 0.3
    assert params[p.F_MASTER] == 0.75


@pytest.fixture
def player():
    made = []

    def make(song):
        e = Player()
        e.P[:], e.PAT[...] = four_on_the_floor()
        assert e.publish(song)
        e.run(0.01)
        e.song_mode = True
        made.append(e)
        return e

    yield make
    for e in made:
        e.stop()


def test_play_from_a_bar_and_stop_at_the_end(player):
    e = player(Song([0, 1, 2, 3, 4]))
    e.seek(2)
    e.play(True)
    assert e.bars(5) == [2, 3, 4, None, None]
    assert not e.playing and e.X[p.X_STEP] == -1
    e.play(True)
    assert e.bars(1) == [2]


def test_loop_and_jump_land_on_the_bar(player):
    e = player(Song(range(8)))
    e.loop(True, 1, 3)
    e.play(True)
    assert e.bars(6) == [0, 1, 2, 1, 2, 1]
    e.loop(False)
    e.seek(6)
    seen = []
    for _ in range(3):
        e.run(2.0)
        seen.append(int(e.position) if e.playing else None)
    assert seen == [6, 7, None]


def test_fast_moves_keep_the_beat(player):
    """L'avance et le retour rapides n'attendent pas la barre et gardent la place dans la mesure."""
    e = player(Song(range(16)))
    e.play(True)
    e.run(0.9)
    for goal in (9, 3, 12):
        before = e.position
        e.skip(goal)
        e.run(0.2)  # un dixième de mesure : le saut tombe au pas suivant
        assert e.position == pytest.approx(goal + before % 1 + 0.1, abs=0.01)
        e.run(0.05)
    e.run(1.0)
    assert int(e.position) == 13
    e.seek(5)  # un clic sur la règle attend toujours la barre
    e.run(0.4)
    assert int(e.position) == 13
    e.run(1.4)
    assert int(e.position) == 5


def test_fast_move_plays_what_is_there(player):
    """Au même endroit de la mesure, le pas joué est celui de la mesure d'arrivée."""
    song = Song([0] * 12)
    song.mute[6:, KICK] = True
    e = player(song)
    e.play(True)
    e.run(1.1)
    e.skip(8)
    e.run(0.9)  # le temps que le dernier kick s'éteigne
    assert np.abs(e.run(1.0)).max() < 0.01
    e.skip(1)
    e.run(0.2)
    assert np.abs(e.run(0.6)).max() > 0.1


def test_whole_song_loops(player):
    e = player(Song([0, 1]))
    e.loop(True)
    e.play(True)
    assert e.bars(5) == [0, 1, 0, 1, 0]


def test_switching_between_pattern_and_song_waits_for_the_bar(player):
    e = player(Song([3, 4, 5]))
    e.song_mode = False
    e.select(6)
    e.play(True)
    e.run(1.0)
    e.song_mode = True
    e.run(0.5)
    assert e.X[p.X_PATTERN] == 6
    e.run(1.0)
    assert e.X[p.X_PATTERN] == 3 and int(e.position) == 0
    e.song_mode = False
    e.run(2.0)
    assert e.X[p.X_PATTERN] == 6 and e.playing


def test_editing_while_playing_uses_the_free_bank(player):
    song = Song([0, 0, 0, 0])
    e = player(song)
    e.play(True)
    e.run(0.5)
    song.chain[1] = 5
    assert e.publish(song)
    song.chain[2] = 6
    assert not e.publish(song)  # le son n'a pas encore lâché l'autre exemplaire
    e.run(0.01)
    assert e.publish(song)
    e.run(2.0)
    assert e.X[p.X_PATTERN] == 5
    e.run(2.0)
    assert e.X[p.X_PATTERN] == 6


def test_a_held_knob_wins_over_the_movement(player):
    song = Song([0] * 4)
    song.lanes[p.S_CUT] = [(0.0, 0.0), (4.0, 1.0)]
    e = player(song)
    e.play(True)
    e.run(2.0)
    q = p.PARAMS[p.S_CUT]
    assert q.to_norm(e.NOW[p.S_CUT]) == pytest.approx(0.25, abs=0.01)
    e.HOLD[p.S_CUT], e.P[p.S_CUT] = 1, 5000
    e.run(0.1)
    assert e.NOW[p.S_CUT] == 5000
    e.HOLD[p.S_CUT] = 0
    e.run(1.9)
    assert q.to_norm(e.NOW[p.S_CUT]) == pytest.approx(0.5, abs=0.01)
    e.play(False)
    e.run(0.1)
    assert e.NOW[p.S_CUT] == 5000


def test_song_position_is_steady_with_swing(player):
    e = player(Song([0] * 3))
    e.P[p.G_SWING] = 0.4
    e.play(True)
    seen = []
    while e.playing:
        e.run(0.02)
        seen.append(e.position)
    seen = np.array(seen[1:-1])
    assert (np.diff(seen) > 0).all() and seen[-1] > 2.97
