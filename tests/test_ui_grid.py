"""Le cœur de la vue Live : la grille de seize sur seize, ses touches, et l'instrument à sculpter."""

import itertools

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, UP, click, key, run, sent, step, tap, to_bar, until
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise import project
from braise.scales import SCALES, guess, ladder
from braise.song import can_loop
from braise.ui.keymap import KEY_ERASE, KEY_GESTURES, KEY_MODES, KEY_SIXTEEN
from braise.ui.live_grid import LINES, LOOP, MUTE, NOTES, PADS, PLAY, ROWS, SHIFT, TRACKS, WRITE
from braise.ui.panels import LIVE, MOTIF

CODE = {k: code for code, k in KEY_SIXTEEN.items()}  # dans l'ordre de lecture : A Z E R T Y U I, Q S D F G H J K
RISE = {k: CODE[(k + 8) % 16] for k in range(16)}  # du grave à l'aigu : Q S D F G H J K, A Z E R T Y U I
MODE = {k: code for code, k in KEY_MODES.items()}
SHIFT_KEY = Qt.KeyboardModifier.ShiftModifier  # `SHIFT` est ici un mode de la grille


@pytest.fixture
def grid(on_stage):
    """La mineur, une ligne de synthé et une de basse."""
    m = on_stage.model
    for t, notes in ((p.T_SYNTH, (57, 60, 64, 69)), (p.T_BASS, (33, 33, 40, 36))):
        for k, n in enumerate(notes):
            m.PAT[0, t, 4 * k, p.P_VEL] = 1
            project.set_notes(m.PAT[0, t, 4 * k], [n])
    m.key = (9, "mineur")
    m.reloaded.emit()
    QApplication.processEvents()
    return on_stage.live.sixteen


def at(grid, k, s):
    return grid.spot(k, s).center().toPoint()


def turn(win, index, shape, steps):
    """Tourne un bouton pendant tant de pas, comme une main : shape(0 à 1) donne sa position."""
    m, tick = win.model, 0.025
    m.touch(index)
    n = max(1, round(steps * step(win) / tick))
    for k in range(n + 1):
        m.set_param(index, p.PARAMS[index].from_norm(shape(k / n)))
        run(win, tick)
    m.let_go(index)
    run(win, tick)


# --- gammes ---
def test_the_key_is_guessed_from_the_notes():
    def line(tonic, name):
        return [(48 + tonic + d, 1) for d in SCALES[name]] + [(36 + tonic, 6)]

    for name in ("mineur", "dorien", "phrygien", "mineur harmonique", "majeur"):
        for tonic in range(12):
            found = guess(line(tonic, name))
            assert found[0] == tonic
            assert {(found[0] + d) % 12 for d in SCALES[found[1]]} == {(tonic + d) % 12 for d in SCALES[name]}
    assert guess([]) == (9, "mineur")


def test_a_ladder_only_climbs_through_its_scale():
    for name, steps in SCALES.items():
        for low in (28, 45, 59):
            rows = ladder(4, name, low)
            assert len(rows) == 16 and rows[0] <= low < rows[0] + 12 and rows[0] % 12 == 4
            assert all(b > a for a, b in itertools.pairwise(rows)) and all((n - 4) % 12 in steps for n in rows)


# --- écrire à la souris ---
def test_clicks_write_notes_of_the_scale(on_stage, grid):
    m, cells = on_stage.model, on_stage.model.PAT[0, p.T_SYNTH]
    assert grid.face == NOTES and grid.track == p.T_SYNTH and 57 in grid.scale
    k = grid.scale.index(60)
    click(grid, at(grid, k, 1))
    assert cells[1, p.P_VEL] == 1 and project.notes_of(cells[1]) == [60]
    click(grid, at(grid, k + 1, 1))
    assert project.notes_of(cells[1]) == [grid.scale[k + 1]]  # en Mono, une note remplace l'autre
    QTest.mouseClick(grid, LEFT, SHIFT_KEY, at(grid, k + 1, 1))
    assert cells[1, p.P_VEL] == 2
    click(grid, at(grid, k + 1, 1))
    assert cells[1, p.P_VEL] == 0
    m.undo()
    assert m.PAT[0, p.T_SYNTH, 1, p.P_VEL] == 2


def test_poly_stacks_notes_and_takes_them_off_one_by_one(on_stage, grid):
    m, cell = on_stage.model, on_stage.model.PAT[0, p.T_SYNTH, 1]
    m.set_param(p.S_VOICES, 1)
    for k in (0, 2, 4):
        click(grid, at(grid, k, 1))
    assert project.notes_of(cell) == [grid.scale[k] for k in (0, 2, 4)]
    click(grid, at(grid, 2, 1))
    assert project.notes_of(cell) == [grid.scale[0], grid.scale[4]] and cell[p.P_VEL] == 1


def test_a_stroke_draws_a_melody(on_stage, grid):
    cells = on_stage.model.PAT[0, p.T_SYNTH]
    QTest.mousePress(grid, LEFT, NONE, at(grid, 2, 8 - 7))
    QTest.mouseMove(grid, at(grid, 6, 5))  # d'un coup, quatre colonnes plus loin
    QTest.mouseRelease(grid, LEFT, NONE, at(grid, 6, 5))
    assert [project.notes_of(cells[s]) for s in range(1, 6)] == [[grid.scale[k]] for k in (2, 3, 4, 5, 6)]


def test_strangers_to_the_scale_stay_and_show(on_stage, grid):
    m = on_stage.model
    project.set_notes(m.PAT[0, p.T_SYNTH, 0], [58])  # si bémol n'est pas en la mineur
    m.reloaded.emit()
    on_stage.tick()

    def empty():
        return grid.grab().toImage()

    a = empty()
    m.PAT[0, p.T_SYNTH, 0, p.P_VEL] = 0
    grid.update()
    assert empty() != a and 58 not in grid.scale


def test_the_tracks_face_holds_the_whole_pattern(on_stage, grid):
    m = on_stage.model
    grid.set_face(TRACKS)
    assert [k for k in range(16) if grid.cell(k, 0)] == [0, ROWS.index(p.T_BASS), ROWS.index(p.T_SYNTH)]
    click(grid, at(grid, 3, 5))
    assert m.PAT[0, 3, 5, p.P_VEL] == 1
    k = ROWS.index(p.T_BASS)
    click(grid, at(grid, k, 9))
    assert project.notes_of(m.PAT[0, p.T_BASS, 9]) == [40]  # la note du pas écrit juste avant
    click(grid, at(grid, k, 8))
    assert m.PAT[0, p.T_BASS, 8, p.P_VEL] == 0
    k = ROWS.index(p.T_PADS)
    click(grid, at(grid, k, 2))
    assert m.PAT[0, p.T_PADS, 2, p.P_VEL] == 1


def test_the_pads_face_writes_like_the_pad_grid(on_stage, grid):
    m = on_stage.model
    grid.set_face(PADS)
    click(grid, at(grid, 0, 7))
    row, _notes = m.pads.live[0]
    assert m.PAT[0, row, 7, p.P_VEL] and m.pad_step(0, 7)[0] == grid.cell(0, 7) > 0


def test_pages_reach_the_second_bar(on_stage, grid):
    m = on_stage.model
    on_stage.choose_pattern(1)
    m.set_page(1)
    grid.set_face(TRACKS)
    click(grid, at(grid, 2, 3))
    assert m.PAT[1, 2, 19, p.P_VEL] == 1 and m.PAT[1, 2, 3, p.P_VEL] == 0
    project.set_length(m.PAT[1, 2], 20)
    click(grid, at(grid, 2, 9))  # au-delà de la longueur de la rangée : rien
    assert m.PAT[1, 2, 25, p.P_VEL] == 0


# --- les seize touches ---
def test_write_mode_fills_the_chosen_row(on_stage, grid):
    cells = on_stage.model.PAT[0, p.T_SYNTH]
    assert grid.mode == WRITE
    grid.cursor_row[NOTES] = grid.scale.index(60)
    tap(on_stage, CODE[1], "z")
    tap(on_stage, CODE[9], "s")
    assert project.notes_of(cells[1]) == [60] and project.notes_of(cells[9]) == [60]
    key(on_stage, 126, "\uf700", qt=Qt.Key.Key_Up)
    key(on_stage, CODE[2], "E", mods=SHIFT_KEY)
    key(on_stage, CODE[2], "E", UP)
    assert project.notes_of(cells[2]) == [62] and cells[2, p.P_VEL] == 2
    tap(on_stage, CODE[2], "e")
    assert cells[2, p.P_VEL] == 0


def test_arrows_choose_the_line_and_the_panel_follows(on_stage, grid):
    names = [grid.track]
    for _ in range(4):
        key(on_stage, 124, "\uf703", qt=Qt.Key.Key_Right)
        names.append(grid.track)
        assert on_stage.live.sculptor.currentWidget() is on_stage.live.sculptor.pages[grid.track]
        assert [t for t, w in on_stage.live.sculptor.pages.items() if w.sound.isVisible()] == [grid.track]
    assert set(names) == set(LINES) and names[0] == names[-1]


def test_the_view_opens_on_a_line_that_plays(on_stage, grid):
    m = on_stage.model
    on_stage.set_view(MOTIF)
    m.clear_tracks([p.T_SYNTH])
    on_stage.set_view(LIVE)
    assert grid.track == p.T_BASS and on_stage.live.sculptor.currentWidget() is on_stage.live.sculptor.pages[p.T_BASS]
    on_stage.set_view(MOTIF)
    on_stage.choose_pattern(3)
    m.clear_pattern()
    on_stage.set_view(LIVE)
    assert grid.track == p.T_BASS  # rien ne joue : on reste où on était


def test_play_mode_climbs_from_low_to_high(on_stage, grid):
    tap(on_stage, MODE[PLAY], "l")
    n = len(sent(on_stage))
    for k in range(16):
        tap(on_stage, RISE[k])
    on = [x for x in sent(on_stage, n) if x[2]]
    assert [x[1] for x in on] == list(grid.scale) and {x[0] for x in on} == {p.T_SYNTH}
    assert len(sent(on_stage, n)) == 32  # chaque note s'arrête


def test_a_held_key_repeats_in_time(on_stage, grid):
    tap(on_stage, MODE[PLAY], "l")
    on_stage.set_repeat(3)
    assert on_stage.engine.repeat == 1
    on_stage.toggle_play()
    to_bar(on_stage)
    on_stage.model.clear_tracks([p.T_SYNTH])
    run(on_stage, 0.05)
    before = on_stage.engine.X[p.X_TRIG0 + p.T_SYNTH]
    key(on_stage, RISE[2], "d")
    run(on_stage, 4.5 * step(on_stage))
    key(on_stage, RISE[2], "d", UP)
    assert on_stage.engine.X[p.X_TRIG0 + p.T_SYNTH] - before >= 4
    on_stage.set_view(MOTIF)
    assert on_stage.engine.repeat == 0


def test_what_is_played_is_recorded_when_armed(on_stage, grid):
    m = on_stage.model
    m.clear_tracks([p.T_SYNTH])
    tap(on_stage, MODE[PLAY], "l")
    on_stage.toggle_recording()
    on_stage.toggle_play()
    run(on_stage, 4.05 * step(on_stage))
    while on_stage.engine.clock < 0:
        run(on_stage, step(on_stage) / 4)
    run(on_stage, max(0.0, (16 - on_stage.engine.clock % 16)) * step(on_stage) + 4 * step(on_stage))
    key(on_stage, RISE[2], "d")
    run(on_stage, step(on_stage))
    key(on_stage, RISE[2], "d", UP)
    run(on_stage, step(on_stage))
    written = np.flatnonzero(m.PAT[m.pattern, p.T_SYNTH, :, p.P_VEL])
    assert len(written) and project.notes_of(m.PAT[m.pattern, p.T_SYNTH, written[0]]) == [grid.scale[2]]


def test_held_steps_loop_and_let_go(on_stage, grid):
    m, e = on_stage.model, on_stage.engine
    tap(on_stage, MODE[LOOP], "p")
    on_stage.toggle_play()
    run(on_stage, 2 * step(on_stage))
    key(on_stage, CODE[4], "t")
    key(on_stage, CODE[5], "y")
    seen = set()
    for _ in range(24):
        run(on_stage, step(on_stage) / 2)
        seen.add(grid.steps[0])
    assert seen - {2, 3} <= {4, 5} and {4, 5} <= seen
    kick = m.cursor(0)
    assert e.turns(p.T_SYNTH) and not e.turns(0) and kick != -1
    grid.set_face(TRACKS)  # changer de face lâche tout
    assert e.turn == -1 or not grid.held
    key(on_stage, CODE[4], "t", UP)
    key(on_stage, CODE[5], "y", UP)
    key(on_stage, CODE[8], "q")
    run(on_stage, 2 * step(on_stage))
    assert e.turns(0) and m.cursor(0) == 8  # face Pistes : tout le motif boucle
    key(on_stage, CODE[8], "q", UP)
    run(on_stage, 2 * step(on_stage))
    assert e.turn == -1 and m.cursor(0) == int(e.X[p.X_AT]) % 16


def test_transposition_moves_the_line_not_the_notes(on_stage, grid):
    m, before = on_stage.model, on_stage.model.PAT.copy()
    tap(on_stage, MODE[SHIFT], "m")
    tap(on_stage, RISE[10], "e")
    assert m.transposed(p.T_SYNTH) == 3 and m.transposed(p.T_BASS) == 0  # do, une tierce au-dessus de la
    grid.set_face(TRACKS)
    tap(on_stage, RISE[7], "k")
    assert {m.transposed(t) for t in LINES} == {-2}
    tap(on_stage, RISE[8], "a")
    assert {m.transposed(t) for t in LINES} == {0}
    on_stage.live.set_later(1)
    on_stage.toggle_play()
    run(on_stage, 3 * step(on_stage))
    tap(on_stage, RISE[11], "r")
    assert on_stage.engine.transposed(0) == (0, 5) and m.transposed(p.T_BASS) == 5
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert on_stage.engine.transposed(0) == (5, None) and (before == m.PAT).all()
    key(on_stage, 53, "\x1b", qt=Qt.Key.Key_Escape)
    assert on_stage.engine.transposed(0) == (0, None)


def test_mute_mode_and_the_strip_agree(on_stage, grid):
    m = on_stage.model
    tap(on_stage, MODE[MUTE], "ù")
    tap(on_stage, CODE[1], "z")
    assert m.P[p.MUTE0 + 1] == 1 and not on_stage.live.keys16.face(1)[2] and on_stage.live.keys16.face(0)[2]
    QTest.mouseClick(on_stage.live.keys16, LEFT, NONE, on_stage.live.keys16.rect_of(1).center().toPoint())
    assert m.P[p.MUTE0 + 1] == 0
    tap(on_stage, CODE[15], "k")  # au-delà des treize pistes : rien


def test_tab_turns_the_faces(on_stage, grid):
    for face in (TRACKS, PADS, NOTES):
        on_stage.focusNextPrevChild(True)
        assert grid.face == face and on_stage.live.bank.isVisible() == (face == PADS) == (
            not on_stage.live.key_tag.isVisible()
        )


def test_every_face_and_mode_paints(on_stage, grid):
    on_stage.toggle_play()
    for face in (NOTES, TRACKS, PADS):
        for mode in (WRITE, LOOP, PLAY, SHIFT, MUTE):
            grid.set_face(face)
            grid.set_mode(mode)
            grid.press(3, by="x")
            for _ in range(4):
                run(on_stage, 0.03)
            assert not on_stage.grab().isNull()
            grid.release("x")
    menu = on_stage.live.key_tag.menu()
    assert sum(a.isChecked() for a in menu.actions()) == 2
    next(a for a in menu.actions() if a.text() == "Dorien").trigger()
    assert on_stage.model.key == (9, "dorien")


def test_a_partial_redraw_equals_a_full_one(on_stage, grid):
    grid.set_face(TRACKS)
    on_stage.toggle_play()

    def pixels(im):
        return (
            np.frombuffer(im.constBits(), np.uint8)
            .reshape(im.height(), im.bytesPerLine())[:, : im.width() * 4]
            .astype(int)
        )

    for _ in range(12):
        run(on_stage, 0.03)
        QApplication.processEvents()
    a = pixels(on_stage.grab().toImage())
    on_stage.live.sixteen.update()
    QApplication.processEvents()
    assert np.abs(a - pixels(on_stage.grab().toImage())).max() <= 3


# --- sculpter ---
def test_a_turned_knob_comes_round_again(on_stage, grid):
    m, i = on_stage.model, p.S_CUT
    m.set_param(i, p.PARAMS[i].from_norm(0.5))
    on_stage.toggle_play()
    to_bar(on_stage)
    turn(on_stage, i, lambda t: 0.5 + 0.3 * t, 4)
    assert not m.gestures()  # pas armé : un bouton n'est qu'un bouton
    m.undo()
    tap(on_stage, KEY_GESTURES, ":")
    assert m.looping
    to_bar(on_stage)
    turn(on_stage, i, lambda t: 0.5 + 0.3 * np.sin(2 * np.pi * t), 15.5)
    assert list(m.gestures()) == [i]
    to_bar(on_stage)
    seen = []
    for _ in range(int(16 * step(on_stage) / 0.025)):
        run(on_stage, 0.025)
        seen.append(p.PARAMS[i].to_norm(m.sounding(i)))
    assert max(seen) == pytest.approx(0.8, abs=0.03) and min(seen) == pytest.approx(0.2, abs=0.03)
    assert np.argmax(seen) < np.argmin(seen)
    assert m.rest(i) == pytest.approx(0.5, abs=0.02) and not on_stage.engine.HOLD[i]


def test_moving_the_centre_carries_the_gesture(on_stage, grid):
    m, i = on_stage.model, p.S_CUT
    m.set_param(i, p.PARAMS[i].from_norm(0.4))
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    turn(on_stage, i, lambda t: 0.4 + 0.1 * np.sin(2 * np.pi * t), 15.5)
    on_stage.live.toggle_gestures()
    shape = m.trace(i) - m.rest(i)
    turn(on_stage, i, lambda t: 0.4 + 0.3 * t, 2)
    assert m.rest(i) == pytest.approx(0.7, abs=0.01)
    assert np.allclose(m.trace(i) - m.rest(i), shape, atol=1e-6)


def test_a_simple_touch_records_nothing(on_stage, grid):
    m, i = on_stage.model, p.S_RES
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    rest = m.rest(i)
    turn(on_stage, i, lambda t: rest, 3)
    run(on_stage, 0.05)
    assert not m.gestures() and m.rest(i) == pytest.approx(rest) and not on_stage.engine.HOLD[i]


def test_gestures_belong_to_their_pattern_and_follow_it(on_stage, grid):
    m, i = on_stage.model, p.S_RES
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    turn(on_stage, i, lambda t: 0.2 + 0.5 * t, 6)
    made = m.gestures()[i].copy()
    m.copy_pattern()
    on_stage.choose_pattern(2)
    assert not m.gestures()
    m.paste_pattern()
    assert np.array_equal(m.gestures()[i], made)
    m.clear_pattern()
    assert not m.gestures()
    m.undo()
    assert np.array_equal(m.gestures()[i], made)
    on_stage.choose_pattern(0)
    tap(on_stage, KEY_ERASE, "=")
    assert not m.gestures()
    m.undo()
    assert np.array_equal(m.gestures()[i], made)


def test_exporting_the_pattern_keeps_its_gestures(on_stage, grid, tmp_path, monkeypatch):
    """L'export d'un motif rejoue ses gestes : le fichier change quand on les efface."""
    m = on_stage.model
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    turn(on_stage, p.S_CUT, lambda t: 0.2 + 0.7 * t, 12)
    on_stage.toggle_play()
    songs = []
    monkeypatch.setattr(
        "braise.ui.project_window.render_offline", lambda *a, **k: songs.append(a[2]) or np.zeros((8, 2), np.float32)
    )
    on_stage.export_to(tmp_path / "a.wav")
    until(lambda: songs)
    assert np.array_equal(songs[0].moves[m.pattern][p.S_CUT], m.gestures()[p.S_CUT])


def test_a_right_click_frees_one_knob(on_stage, grid):
    m = on_stage.model
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    for i in (p.S_CUT, p.S_RES):
        turn(on_stage, i, lambda t: 0.3 + 0.4 * t, 3)
    assert set(m.gestures()) == {p.S_CUT, p.S_RES}
    w = next(w for w in on_stage.live.sculptor.pages[p.T_SYNTH].controls if w.q.index == p.S_CUT)
    assert "geste" in w.describe()
    QTest.mouseClick(w, RIGHT, NONE, w.rect().center())
    assert set(m.gestures()) == {p.S_RES}


def test_back_to_the_starting_sound(on_stage, grid):
    m = on_stage.model
    start = m.P.copy()
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    turn(on_stage, p.S_CUT, lambda t: 0.3 + 0.4 * t, 3)
    m.set_param(p.S_FD, 3.0)
    m.set_param(p.S_CUT + p.OFF2, 5000)
    m.go_back(p.T_SYNTH)
    own = list(range(p.S_WAVE1, p.S_VOICES + 1))
    # l'autre synthé reste
    assert np.allclose(m.P[own], start[own]) and not m.gestures() and m.P[p.S_CUT + p.OFF2] == 5000
    m.undo()
    assert m.P[p.S_FD] == 3.0 and m.gestures()


def test_changing_pattern_mid_gesture_is_safe(on_stage, grid):
    m, i = on_stage.model, p.S_CUT
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    run(on_stage, 10 * step(on_stage))
    m.touch(i)
    on_stage.choose_pattern(1)
    for k in range(30):
        m.set_param(i, p.PARAMS[i].from_norm(0.3 + 0.01 * k))
        run(on_stage, step(on_stage) / 2)
    m.let_go(i)
    run(on_stage, 0.1)
    assert not m.is_making(i) and not on_stage.engine.HOLD[i]
    assert set(m.song.moves.get(0, {})) <= {i} and np.isfinite(on_stage.engine.run(0.2)).all()


def test_sixteen_gestures_at_most(on_stage, grid):
    m = on_stage.model
    on_stage.toggle_play()
    on_stage.live.toggle_gestures()
    to_bar(on_stage)
    knobs = list(
        dict.fromkeys(
            w.q.index
            for w in on_stage.live.sculptor.pages[p.T_SYNTH].controls
            if hasattr(w, "size_") and can_loop(w.q.index)
        )
    )
    assert len(knobs) > p.N_MOVES
    for i in knobs[: p.N_MOVES + 1]:
        turn(on_stage, i, lambda t: 0.3 + 0.4 * t, 0.5)
    run(on_stage, 0.05)
    last = knobs[p.N_MOVES]
    assert len(m.gestures()) == p.N_MOVES and last not in m.gestures() and m.rest(last) == pytest.approx(0.7, abs=1e-4)
    assert not on_stage.engine.HOLD[:].any()


def test_the_knobs_light_up_and_go_out(on_stage, grid):
    w = next(w for w in on_stage.live.sculptor.pages[p.T_SYNTH].controls if w.q.index == p.S_CUT)
    c = w.rect().center()
    QTest.mousePress(w, LEFT, NONE, c)
    QTest.mouseMove(w, c - QPoint(0, 20))
    assert w.glow == 1.0
    QTest.mouseRelease(w, LEFT, NONE, c)
    for _ in range(60):
        on_stage.tick()
    assert w.glow == 0.0


def test_live_covers_every_setting_of_the_four_lines(on_stage, grid):
    for t in LINES:
        shown = {w.q.index for w in on_stage.live.sculptor.pages[t].controls}
        off = p.offset(t)
        machine = set(range(p.S_MACHINE + off, p.S_END + 1 + off)) if t in p.SYNTHS else set()  # voir test_ui_machines
        assert shown - machine == on_stage.model._line(t) - machine and (not machine or p.S_MACHINE + off in shown), t
