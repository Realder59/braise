"""Le sol qui bouge : les lignes qui le suivent changent de degré sans sortir de la gamme, les autres tiennent."""

import numpy as np
import pytest
from rig import SR, SY, Player
from test_impro import Stage, press, turn, written

from braise import impro, project, scales
from braise import params as p
from braise.dsp import F_GATE, I_SAID, J_TIE, M_AENV, M_GATE, M_TARGET
from braise.song import Song

STEP = 6000  # échantillons par pas à 120 BPM
BA, FOLLOW = p.T_BASS, p.G_FOLLOW


def key(e, tonic=9, name="mineur"):
    e.P[p.KEY_TONIC], e.P[p.KEY_SCALE] = tonic, scales.NAMES.index(name)


def player(row=BA, notes=(45,), every=4, tie=False):
    """Une ligne qui répète ces notes, seule."""
    e = Player()
    e.P[:] = project.default_params()
    e.P[p.G_TEMPO] = 120
    e.PAT[...] = project.empty_patterns()
    for s in range(0, 16, 1 if tie else every):
        project.set_notes(e.PAT[0, row, s], list(notes))
        e.PAT[0, row, s, p.P_VEL], e.PAT[0, row, s, p.P_TIE] = 1, tie
    key(e)
    return e


def said(e):
    """Les notes que le moteur a annoncées, dans l'ordre : (rangée, note, force)."""
    return [(int(q[2]), int(q[3]), int(q[4])) for q in e.mem.say[: e.mem.iseq[I_SAID]] if q[1] == p.SAY_NOTE]


# --- la gamme ---
@pytest.mark.parametrize("name", [n for n, s in zip(scales.NAMES, p.SEVENS, strict=True) if scales.SCALES[n] == s])
def test_a_note_of_the_scale_stays_in_it(name):
    steps = scales.SCALES[name]
    for tonic in range(12):
        for by in range(-7, 8):
            for note in range(24, 85):
                if (note - tonic) % 12 not in steps:
                    continue
                moved = scales.grounded(note, by, tonic, name)
                assert (moved - tonic) % 12 in steps
                assert scales.grounded(scales.ungrounded(note, by, tonic, name), by, tonic, name) == note


def test_scales_and_engine_agree():
    assert len(p.SEVENS) == len(scales.NAMES)
    natural = scales.SCALES["mineur"]
    for name, seven in zip(scales.NAMES, p.SEVENS, strict=True):
        assert seven == (
            natural if name in ("mineur harmonique", "pentatonique mineur", "chromatique") else scales.SCALES[name]
        )


def test_a_harmonic_minor_walks_on_the_natural_one():
    """En si mineur harmonique, le sol VII est la, pas la dièse : une basse n'y sonnerait pas juste."""
    assert [scales.grounded(59, by, 11, "mineur harmonique") for by in (-2, -1, 0, 2)] == [55, 57, 59, 62]


# --- dans le moteur ---
@pytest.mark.parametrize(("tonic", "name"), [(9, "mineur"), (6, "phrygien"), (2, "majeur"), (0, "pentatonique mineur")])
def test_the_engine_moves_the_bass_as_the_scale_says(tonic, name):
    written = (45, 46, 48, 52)
    for by in (-7, -4, -1, 0, 3, 7):
        e = player()
        for s, n in zip(range(0, 16, 4), written, strict=True):
            project.set_notes(e.PAT[0, BA, s], [n])
        key(e, tonic, name)
        e.hold_ground(by)
        e.play(True)
        e.run(16 * STEP / SR - 0.01)
        assert [n for _, n, v in said(e) if v] == [scales.grounded(n, by, tonic, name) for n in written]


def test_who_follows_and_who_holds():
    e = player()
    for s in range(0, 16, 4):
        project.set_notes(e.PAT[0, SY, s], [69])
        e.PAT[0, SY, s, p.P_VEL] = 1
    e.hold_ground(-2)
    e.play(True)
    e.run(0.4)
    assert {(r, n) for r, n, v in said(e) if v} == {(BA, 41), (SY, 69)}
    assert e.X[p.X_GROUND] == -2
    e.P[FOLLOW], e.P[FOLLOW + SY - BA] = 0, 1
    e.run(0.4)
    assert {(r, n) for r, n, v in said(e)[4:] if v} == {(BA, 45), (SY, 65)}


def test_a_held_bass_slides_without_starting_again():
    """Une note qui dure des mesures, et qui descend sans être rejouée."""
    e = player(tie=True)
    e.play(True)
    e.run(1.0)
    hits = e.X[p.X_TRIG0 + BA]
    voice = e.mem.B[0]
    env = voice[M_AENV]
    e.PAT[0, BA, :, p.P_VEL] = 0  # plus rien d'écrit : seule la note tenue sonne encore
    e.mem.ti[0, J_TIE], e.mem.tf[0, F_GATE] = 0, 1e18
    e.hold_ground(-2)
    e.run(0.3)
    assert voice[M_TARGET] == 41 and voice[M_GATE] == 1
    assert e.X[p.X_TRIG0 + BA] == hits and voice[M_AENV] <= env + 1e-6
    # un synthé branché glisse aussi : la nouvelle note part avant que l'ancienne s'arrête
    assert [(n, v > 0) for _, n, v in said(e)[-2:]] == [(41, True), (45, False)]


def test_a_chord_becomes_the_chord_of_the_scale():
    """Un accord de la mineur posé sur fa devient fa majeur : la, do, mi mènent à fa, la, do."""
    e = player(SY, (57, 60, 64))
    e.P[p.S_VOICES], e.P[FOLLOW + SY - BA] = 1, 1
    e.hold_ground(-2)
    e.play(True)
    e.run(0.2)
    assert sorted(n for _, n, v in said(e) if v) == [53, 57, 60]


def test_a_tied_chord_moves_all_its_voices():
    e = player(SY, (57, 60, 64), tie=True)
    e.P[p.S_VOICES], e.P[FOLLOW + SY - BA] = 1, 1
    e.play(True)
    e.run(0.4)
    before = e.X[p.X_TRIG0 + SY]
    e.hold_ground(3)
    e.run(STEP / SR)
    sounding = sorted(z[M_TARGET] for z in e.mem.S[0] if z[M_GATE] > 0)
    assert sounding == [62, 65, 69] and e.X[p.X_TRIG0 + SY] > before


def test_the_arpeggio_takes_the_new_ground():
    e = player(SY, (57, 60, 64), tie=True)
    e.P[p.S_ARP], e.P[FOLLOW + SY - BA] = 1, 1
    e.play(True)
    e.run(0.5)
    n = len(said(e))
    e.hold_ground(-2)
    e.run(1.0)
    assert {q[1] for q in said(e)[n + 4 :] if q[2]} == {53, 57, 60}


def test_the_hand_is_not_moved():
    e = player()
    e.P[FOLLOW + SY - BA] = 1
    e.hold_ground(-2)
    e.play(True)
    e.run(0.1)
    press(SY, 69)(e)
    e.run(0.1)
    e.hold_ground(3)
    e.run(0.3)
    assert [n for r, n, v in said(e) if r == SY and v] == [69]
    assert e.mem.S[0, 0, M_TARGET] == 69


def test_it_waits_for_the_bar():
    e = player()
    e.play(True)
    e.run(4 * STEP / SR)
    e.hold_ground(-3, later=True)
    assert e.ground == -3 and e.ground_waits and e.waiting
    e.run(11 * STEP / SR)
    assert e.X[p.X_GROUND] == 0
    e.run(2 * STEP / SR)
    assert e.X[p.X_GROUND] == -3 and not e.ground_waits
    e.hold_ground(None, later=True)
    assert e.ground is None and e.ground_waits
    e.run(16 * STEP / SR)
    assert e.X[p.X_GROUND] == 0 and not e.waiting


def loop_of(*bars):
    """Une boucle de sol, une valeur par mesure."""
    return np.repeat(np.array(bars, float), 16 * p.MOVE_RES) / 14


def test_a_loop_longer_than_its_pattern():
    """Une mesure de basse, quatre sols : la boucle dure quatre fois le motif."""
    e = player(every=16)
    song = Song()
    song.moves[0] = {p.ST_GROUND: loop_of(0, -2, 2, -1)}
    e.publish(song)
    e.play(True)
    e.run(8 * 16 * STEP / SR - 0.01)
    assert [n for _, n, v in said(e) if v] == [45, 41, 48, 43] * 2


def test_nothing_changes_while_the_ground_stays():
    """Sans sol, le calcul reste celui d'avant, au bit près, quelle que soit la tonalité choisie."""
    params, patterns, _, _ = project.demo()
    one, two = (Player() for _ in range(2))
    for e in (one, two):
        e.P[:], e.PAT[...] = params, patterns
        e.play(True)
    key(two, 3, "phrygien")
    two.P[FOLLOW : FOLLOW + 4] = 1
    assert np.array_equal(one.run(2.0), two.run(2.0))


# --- dans un morceau, et dans une impro gardée ---
@pytest.fixture
def stage():
    s = Stage()
    key(s.engine)
    yield s
    s.engine.stop()


def test_a_kept_jam_replays_the_ground(stage):
    stage.play(
        64,
        (15.5, lambda e: e.hold_ground(-2)),
        (31.5, lambda e: e.hold_ground(2)),
        (40.0, turn(FOLLOW + SY - BA, 1.0)),
        (47.5, lambda e: e.hold_ground(None)),
    )
    (params, _, song, _), gaps = stage.replay(stage.stop())
    assert [round(y * 14) - 7 for _, y in song.lanes[p.ST_GROUND]] == [0, -2, 2, 0]
    assert params[p.KEY_TONIC] == 9 and max(gaps) < -90


def test_a_kept_jam_changes_ground_on_the_very_step(stage):
    """À 137 BPM, un pas ne dure pas un nombre entier d'échantillons : le sol change quand même sur lui, pas après."""
    stage.engine.P[p.G_TEMPO] = 137
    stage.play(80, *((7.0 + 9 * k, lambda e, by=by: e.hold_ground(by)) for k, by in enumerate((-2, 2, 3, -4, 1, 0))))
    song = impro.compose(stage.stop(), 99)[2]
    assert len(song.lanes[p.ST_GROUND]) >= 5
    assert all(bar * 16 == round(bar * 16) for bar, _ in song.lanes[p.ST_GROUND])


def test_a_kept_jam_replays_its_loop(stage):
    """La boucle du sol devient un mouvement du morceau : la main a pu la remplacer un moment."""
    stage.song.moves[0] = {p.ST_GROUND: loop_of(0, -2, 2, -1)}
    stage.publish()
    stage.play(96, (40.5, lambda e: e.hold_ground(3)), (52.5, lambda e: e.hold_ground(None)))
    (_, _, song, _), gaps = stage.replay(stage.stop())
    assert not any(p.ST_GROUND in moves for moves in song.moves.values())
    assert max(gaps) < -90


def test_a_hand_played_bass_keeps_its_note(stage):
    stage.play(
        32,
        (2.5, lambda e: e.hold_ground(-2)),
        (20.0, press(BA, 43)),
        (21.0, press(BA, 43, 0)),
    )
    _, patterns, song, _ = impro.compose(stage.stop(), 99)
    note = written(patterns, song, BA, p.P_NOTE)[20]
    assert note != 43 and scales.grounded(note, -2, 9, "mineur") == 43
