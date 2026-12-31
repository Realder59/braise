"""Les pistes lancées séparément : chacune change de motif à la barre, sans entraîner les autres."""

import numpy as np
import pytest
from rig import HAT, KICK, SY, Player
from test_ground import said
from test_impro import Stage, turn

from braise import impro, project
from braise import params as p
from braise.engine import render_offline
from braise.song import Song

BA = p.T_BASS
BAR = 2.0  # secondes, à 120 BPM
NOTES = (36, 48, 60, 72)  # la note de basse de chaque motif ; une mesure plus loin, un demi-ton plus haut


def player(**sizes):
    """Quatre motifs, une note de basse et une de synthé par temps. `sizes` : les pas de la basse, par motif."""
    e = Player()
    e.P[:] = project.default_params()
    e.P[p.G_TEMPO] = 120
    e.PAT[...] = project.empty_patterns()
    for n, note in enumerate(NOTES):
        size = sizes.get(f"m{n}", 16)
        project.set_length(e.PAT[n, BA], size)
        for row, steps in ((BA, size), (SY, 16)):
            for s in range(0, steps, 4):
                project.set_notes(e.PAT[n, row, s], [note + s // 16])
                e.PAT[n, row, s, p.P_VEL] = 1
    e.play(True)
    e.run(BAR - 0.01)  # la première mesure est jouée, la barre arrive
    return e


def bars(e, count, *rows):
    """La note que jouent ces rangées, mesure après mesure."""
    out = []
    for _ in range(count):
        first = len(said(e))
        e.run(BAR)
        heard = [{n for r, n, v in said(e)[first:] if r == row and v} for row in rows or (BA,)]
        assert all(len(h) == 1 for h in heard)
        out.append(tuple(h.pop() for h in heard) if rows else heard[0].pop())
    return out


def test_one_track_changes_and_the_others_stay():
    e = player()
    e.launch(BA, 2)
    assert e.alone(BA) == 2 and e.alone(SY) is None and e.plays(BA) == (0, 0)  # pas avant la barre
    assert bars(e, 2, BA, SY) == [(60, 36)] * 2
    assert e.plays(BA) == (2, 16) and e.plays(SY) == (0, 0)


def test_it_keeps_its_pattern_when_the_others_leave():
    e = player()
    e.launch(BA, 1)
    bars(e, 1)
    e.select(3)
    assert bars(e, 2, BA, SY) == [(48, 72)] * 2
    e.launch(BA, None)
    assert bars(e, 1, BA, SY) == [(72, 72)] and e.plays(BA) == e.plays(SY)


def test_a_track_kept_on_its_pattern_does_not_start_again():
    """« Garder la basse » pendant que le reste change : sa boucle de quatre mesures continue où elle en était."""
    e = player(m0=64)
    e.launch(BA, 0)
    e.select(1)
    assert bars(e, 5, BA, SY) == [(37, 48), (38, 48), (39, 48), (36, 48), (37, 48)]
    assert e.plays(BA) == (0, 0)


def test_a_track_that_comes_back_joins_the_others_where_they_are():
    e = player(m0=64)
    e.launch(BA, 1)
    assert bars(e, 1) == [48]
    e.launch(BA, None)
    assert bars(e, 3) == [38, 39, 36]


def test_it_can_wait_for_the_end_of_its_own_loop():
    e = player(m0=48, m1=32)
    e.patient = True
    e.launch(BA, 1)
    assert bars(e, 4) == [37, 38, 48, 49]
    e.launch(BA, 2)
    assert bars(e, 1) == [60]
    e.launch(BA, 1)
    bars(e, 1)
    e.launch(BA, None)  # revenir attend aussi
    assert bars(e, 2)[0] == 49


def test_the_others_do_not_wait_for_a_track_apart():
    """« À la fin » : la longue basse de ce motif joue ailleurs, le motif n'a plus qu'une mesure à finir."""
    e = player(m0=64)
    e.launch(BA, 1)
    bars(e, 1)
    e.patient = True
    e.select(2)
    assert bars(e, 1, BA, SY) == [(48, 60)]


def test_drums_and_pads_too():
    e = player()
    pad = p.T_PADS + 5
    for row in (KICK, HAT, pad):
        e.PAT[1, row, ::2, p.P_VEL] = 1
    e.launch(KICK, 1)
    e.launch(p.T_PADS, 1)
    before = e.X[p.X_TRIG0 : p.X_TRIG0 + p.N_ROWS].copy()
    e.run(BAR)
    played = e.X[p.X_TRIG0 : p.X_TRIG0 + p.N_ROWS] - before
    assert played[KICK] == 8 and played[HAT] == 0
    assert e.mem.pi[5].any() or e.plays(p.T_PADS)[0] == 1


def test_an_early_note_of_the_new_pattern_is_not_lost():
    """Son premier pas aurait dû partir avant la barre, mais on l'a lancé trop tard : il joue pile dessus."""
    e = player()
    e.PAT[2, BA, 0, p.P_SHIFT] = -40
    e.launch(BA, 2)
    first = len(said(e))
    e.run(BAR / 8)
    assert [n for r, n, v in said(e)[first:] if r == BA and v] == [60]


def test_an_early_note_leaves_before_the_bar():
    e = player()
    e.PAT[2, BA, 0, p.P_SHIFT] = -40
    e.run(BAR / 2)
    e.launch(BA, 2)
    e.run(BAR / 2 - 0.02)
    assert [n for r, n, v in said(e) if r == BA and v][-1] == 60
    first = len(said(e))
    e.run(BAR)
    assert [n for r, n, v in said(e)[first:] if r == BA and v].count(60) == 4  # les trois autres, et le tour suivant


def test_the_step_loop_reads_the_pattern_of_each_track():
    e = player()
    e.launch(BA, 2)
    e.run(BAR)
    e.hold_steps([4], (BA, SY))
    first = len(said(e))
    e.run(BAR / 2)
    assert {(r, n) for r, n, v in said(e)[first:] if v} == {(BA, 60), (SY, 36)}


def test_the_song_ignores_it():
    e = player()
    song = Song([1, 1, 1, 1])
    e.publish(song)
    e.launch(BA, 2)
    bars(e, 1)
    e.song_mode = True
    e.run(BAR)
    assert bars(e, 1, BA, SY) == [(48, 48)] and e.plays(BA) == e.plays(SY)
    assert not e.X[p.X_ALONE : p.X_ALONE + p.N_TRACKS].any()


def test_stopping_forgets_where_it_was_but_not_what_it_plays():
    e = player(m2=64)
    e.launch(BA, 2)
    bars(e, 2)
    e.play(False)
    e.run(0.1)
    assert e.plays(BA)[0] == 2
    e.play(True)
    first = len(said(e))
    e.run(BAR - 0.01)
    assert {n for r, n, v in said(e)[first:] if r == BA and v} == {60}


def test_each_track_keeps_the_gestures_of_its_pattern():
    """Le filtre du motif 2 va avec la basse du motif 2 ; celui du motif 1 reste avec les autres."""
    e = player()
    song, up = Song(), np.full(16 * p.MOVE_RES, 0.2)
    song.moves[0] = {p.B_CUT: -up, p.S_CUT: up, p.F_DFB: up}
    song.moves[1] = {p.B_CUT: up, p.S_CUT: -up, p.F_DFB: -up}
    e.publish(song)

    def moved(i):
        q = p.PARAMS[i]
        return round(q.to_norm(float(e.NOW[i])) - q.to_norm(float(e.P[i])), 2)

    e.run(BAR)
    assert [moved(i) for i in (p.B_CUT, p.S_CUT, p.F_DFB)] == [-0.2, 0.2, 0.2]
    e.launch(BA, 1)
    e.run(BAR)
    assert [moved(i) for i in (p.B_CUT, p.S_CUT, p.F_DFB)] == [0.2, 0.2, 0.2]
    e.select(1)
    e.launch(BA, 0)
    e.run(BAR)
    assert [moved(i) for i in (p.B_CUT, p.S_CUT, p.F_DFB)] == [-0.2, -0.2, -0.2]
    e.select(2)  # sans gestes : seule la piste à part garde les siens
    e.run(BAR)
    assert [moved(i) for i in (p.B_CUT, p.S_CUT, p.F_DFB)] == [-0.2, 0, 0]


def test_a_track_apart_on_the_same_pattern_changes_nothing():
    """Le même son au bit près : tenir une piste sur le motif que jouent les autres ne coûte rien."""
    params, patterns, song, _ = project.demo()
    one, two = (Player() for _ in range(2))
    for e in (one, two):
        e.P[:], e.PAT[...] = params, patterns
        e.publish(song)
        e.play(True)
        e.run(0.5)
    for t in range(p.N_TRACKS):
        two.launch(t, 0)
    assert np.array_equal(one.run(4.0), two.run(4.0))
    assert all(two.plays(t) == one.plays(t) for t in range(p.N_TRACKS))


# --- dans une impro gardée ---
@pytest.fixture
def stage():
    s = Stage()
    e = s.engine
    for n in range(2):  # le second motif dure trois mesures à la basse, et a des pas qui ne jouent qu'un tour sur deux
        project.set_length(e.PAT[n, BA], 16 + 32 * n)
        e.PAT[n, KICK, 2, p.P_VEL], e.PAT[n, KICK, 2, p.P_ODDS] = 1, 102
    yield s
    s.engine.stop()


def launch(track, pattern):
    return lambda e: e.launch(track, pattern)


def test_a_kept_jam_replays_each_track(stage):
    stage.play(
        160,
        (10.0, launch(BA, 1)),
        (40.0, launch(KICK, 1)),
        (60.0, lambda e: e.select(1)),
        (70.0, launch(BA, 0)),
        (100.0, launch(KICK, None)),
        (130.0, launch(BA, None)),
    )
    _, gaps = stage.replay(stage.stop())
    assert max(gaps) < -90


@pytest.mark.parametrize("tempo", [97, 137])
def test_a_kept_jam_replays_its_gestures(stage, tempo):
    """Chaque piste a tourné avec les gestes de son motif, là où elle en était : le morceau les retrouve."""
    wave = 0.2 * np.sin(np.arange(64 * p.MOVE_RES) / 21)
    stage.song.moves[0] = {p.B_CUT: wave[: 16 * p.MOVE_RES], p.F_DFB: wave}
    stage.song.moves[1] = {p.B_CUT: wave[: 48 * p.MOVE_RES], p.S_CUT: wave}
    stage.publish()
    stage.engine.P[p.G_TEMPO] = tempo
    acts = ((20.0, launch(BA, 1)), (90.0, lambda e: e.select(1)), (100.0, turn(p.B_CUT, 900.0)), (120.0, launch(BA, 0)))
    stage.play(192, *acts)
    out = render_offline(*impro.compose(stage.stop(), p.MAX_BARS))
    first = np.concatenate(stage.heard)
    n = min(len(out), len(first))
    gap = 10 * np.log10(((first[:n] - out[:n]) ** 2).mean() / (first[:n] ** 2).mean() + 1e-18)
    assert gap < -40
