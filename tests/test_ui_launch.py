"""Les pistes lancées séparément, à la main : le tableau, les touches, le MIDI, et la grille qui suit."""

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, UP, click, key, run, step, tap, to_bar
from PySide6.QtCore import QEvent, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise import project
from braise.ui.keymap import KEY_MODES, KEY_SIXTEEN
from braise.ui.launch import DRUMS
from braise.ui.launch import LINES as MELODIC
from braise.ui.launch_board import CELLS, ROWS
from braise.ui.live_grid import GATHER, LAUNCH, NOTES, TEAMS, TRACKS, WRITE
from braise.ui.midi_desk import exists, label
from braise.ui.panels import LIVE, MIX, MOTIF

BA, SY = p.T_BASS, p.T_SYNTH
CODE = {k: code for code, k in KEY_SIXTEEN.items()}
MODE = {k: code for code, k in KEY_MODES.items()}
DIGIT = (18, 19, 20, 21)  # les touches 1 à 4
KEY_OF = {TEAMS[k][0]: CODE[k] for k in range(13)}


@pytest.fixture
def board(on_stage):
    """Quatre motifs, chacun avec sa note de basse et de synthé ; la basse du troisième dure quatre mesures."""
    m = on_stage.model
    for n in range(4):
        for t in (BA, SY):
            m.PAT[n, t, 0, p.P_VEL] = 1
            project.set_notes(m.PAT[n, t, 0], [40 + n + (24 if t == SY else 0)])
    project.set_length(m.PAT[2, BA], 64)
    m.reloaded.emit()
    on_stage.live.sixteen.set_mode(LAUNCH)
    QApplication.processEvents()
    return on_stage.live.clips


def cell(track, pattern):
    """La case d'une piste et d'un motif du premier groupe."""
    return ROWS.index((track,) if isinstance(track, int) else track) * p.N_GROUP + pattern


def press(board, track, pattern, button=LEFT):
    QTest.mouseClick(board, button, NONE, board.rect_of(cell(track, pattern)).center().toPoint())


def heard(win, *tracks):
    return [win.engine.plays(t)[0] for t in tracks]


def test_the_board_takes_the_place_of_the_grid(on_stage, board):
    live = on_stage.live
    assert board.isVisible() and not live.sixteen.isVisible() and live.gather.isVisible()
    click(live.faces, QPointF(live.faces.width() / 2, 10))
    assert live.sixteen.isVisible() and not board.isVisible() and not live.gather.isVisible()
    assert (live.sixteen.mode, live.sixteen.face) == (WRITE, TRACKS)
    tap(on_stage, MODE[LAUNCH], ")")
    assert board.isVisible()
    on_stage.keyboard.next_instrument()  # Tab
    assert live.sixteen.isVisible()


def test_a_click_launches_one_track_on_the_bar(on_stage, board):
    on_stage.toggle_play()
    run(on_stage, 3 * step(on_stage))
    press(board, BA, 2)
    m = on_stage.model
    assert m.launch.waits(BA) and not m.launch.waits(SY) and heard(on_stage, BA, SY) == [0, 0]
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert heard(on_stage, BA, SY, 0) == [2, 0, 0] and not m.launch.waits(BA)
    click(on_stage.live.tiles, on_stage.live.tiles.rect_of(1).center())  # les autres s'en vont sans elle
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert heard(on_stage, BA, SY, 0) == [2, 1, 1]


@pytest.mark.parametrize("how", ["encore", "chez les autres", "clic droit", "échap", "tous", "la touche"])
def test_every_way_back(on_stage, board, how):
    e = on_stage.engine
    press(board, BA, 2)
    press(board, SY, 1)
    assert e.apart == {BA: 2, SY: 1}
    if how == "encore":
        press(board, BA, 2)
    elif how == "chez les autres":
        press(board, BA, 0)
    elif how == "clic droit":
        press(board, BA, 5, RIGHT)
    elif how == "échap":
        key(on_stage, 53, "\x1b", qt=0x01000000)
    elif how == "tous":
        click(on_stage.live.gather, on_stage.live.gather.rect().center())
    else:
        tap(on_stage, CODE[GATHER], "k")
    assert BA not in e.apart
    assert (SY in e.apart) == (how in ("encore", "chez les autres", "clic droit"))


def test_a_track_can_be_kept_where_it_is(on_stage, board):
    press(board, BA, 0)
    assert on_stage.engine.apart == {BA: 0}
    on_stage.choose_pattern(3)
    assert on_stage.model.of(BA) == 0 and on_stage.model.of(SY) == 3


def test_the_whole_kit_at_once(on_stage, board):
    press(board, DRUMS, 1)
    assert on_stage.engine.apart == dict.fromkeys(DRUMS, 1)
    press(board, 0, 3)  # le kick, à part de l'ensemble
    press(board, DRUMS, 1)  # tout le monde y retourne
    assert on_stage.engine.apart == dict.fromkeys(DRUMS, 1)
    press(board, DRUMS, 1)
    assert not on_stage.engine.apart


def test_the_numbers_on_top_launch_everyone(on_stage, board):
    top = QPointF(board.rect_of(3).center().x(), 8)
    QTest.mouseClick(board, LEFT, NONE, top.toPoint())
    assert on_stage.model.pattern == 3 and not on_stage.engine.apart


# --- au clavier ---
def test_choose_tracks_then_a_pattern(on_stage, board):
    tap(on_stage, KEY_OF[BA], "q")
    tap(on_stage, KEY_OF[SY], "d")
    assert on_stage.model.launch.armed == {BA, SY}
    tap(on_stage, DIGIT[1], "é")
    assert on_stage.engine.apart == {BA: 1, SY: 1} and on_stage.model.pattern == 0
    tap(on_stage, DIGIT[2], '"')  # elles restent choisies
    assert on_stage.engine.apart == {BA: 2, SY: 2}
    tap(on_stage, KEY_OF[BA], "q")
    tap(on_stage, KEY_OF[SY], "d")
    tap(on_stage, DIGIT[3], "'")
    assert on_stage.model.pattern == 3 and on_stage.engine.apart == {BA: 2, SY: 2}


def test_a_held_key_is_forgotten_once_it_has_served(on_stage, board):
    """La basse tenue d'une main, le motif de l'autre : en la lâchant, tout redevient pour tout le monde."""
    key(on_stage, KEY_OF[BA], "q")
    tap(on_stage, DIGIT[2], '"')
    assert on_stage.engine.apart == {BA: 2}
    key(on_stage, KEY_OF[BA], "q", UP)
    assert not on_stage.model.launch.armed
    tap(on_stage, DIGIT[1], "é")
    assert on_stage.model.pattern == 1


def test_two_keys_for_the_families(on_stage, board):
    tap(on_stage, CODE[13], "h")
    assert on_stage.model.launch.armed == set(DRUMS)
    tap(on_stage, CODE[14], "j")
    assert on_stage.model.launch.armed == {*DRUMS, *MELODIC}
    tap(on_stage, CODE[13], "h")
    assert on_stage.model.launch.armed == set(MELODIC)
    names = [on_stage.live.keys16.face(k)[0] for k in range(16)]
    assert all(names) and len(set(names)) == 16


def test_leaving_the_mode_forgets_the_chosen_tracks_not_their_pattern(on_stage, board):
    tap(on_stage, KEY_OF[BA], "q")
    tap(on_stage, DIGIT[2], '"')
    on_stage.live.sixteen.set_mode(WRITE)
    assert not on_stage.model.launch.armed and on_stage.engine.apart == {BA: 2}


def test_what_stays_when_the_view_changes(on_stage, board):
    press(board, BA, 2)
    on_stage.set_view(MIX)
    assert on_stage.engine.apart == {BA: 2}
    on_stage.set_view(LIVE)
    assert on_stage.engine.apart == {BA: 2}
    on_stage.set_view(MOTIF)
    assert not on_stage.engine.apart
    on_stage.set_view(LIVE)
    press(on_stage.live.clips, BA, 2)
    on_stage.model.load(*project.demo())
    assert not on_stage.engine.apart


# --- la grille montre ce qu'on entend ---
def test_the_grid_shows_and_writes_the_pattern_of_the_track(on_stage, board):
    m, q = on_stage.model, on_stage.live.sixteen
    press(board, BA, 2)
    on_stage.live.show_face(NOTES)
    q.set_track(BA)
    assert m.steps(BA)[0, p.P_NOTE] == 42 and m.pages == 4 and m.length(BA) == 64
    m.set_page(2)
    q.write(q.row, 5, 1)
    assert m.PAT[2, BA, 37, p.P_VEL] == 1 and not m.PAT[0, BA, 1:, p.P_VEL].any()
    q.set_track(SY)  # elle suit les autres : une mesure ou deux, pas quatre
    assert m.steps(SY)[0, p.P_NOTE] == 64 and m.pages == 1 and m.page == 0
    m.set_pages(3)
    assert m.length(SY) == 48 and project.length(m.PAT[0, BA]) == 16 and m.length(BA) == 64
    q.set_track(BA)
    m.set_pages(2)
    assert project.length(m.PAT[2, BA]) == 32 and project.length(m.PAT[2, SY]) == 16


def test_the_playhead_follows_each_track(on_stage, board):
    m, q = on_stage.model, on_stage.live.sixteen
    on_stage.live.show_face(NOTES)
    q.set_track(BA)
    on_stage.toggle_play()
    run(on_stage, 0.05)
    m.launch.go([BA], 2)
    assert m.cursor(BA) == -1 and m.cursor(SY) == 0  # on voit déjà son prochain motif, qui ne joue pas encore
    to_bar(on_stage)
    to_bar(on_stage)
    run(on_stage, 3 * step(on_stage))
    assert m.page == 1 and m.cursor(BA) == int(on_stage.engine.clock) % 16
    q.set_track(SY)
    assert m.page == 0 and m.cursor(SY) == int(on_stage.engine.clock) % 16


def test_a_note_played_live_lands_in_the_pattern_it_was_heard_with(on_stage, board):
    m = on_stage.model
    m.launch.go([BA], 2)
    on_stage.toggle_recording()
    on_stage.toggle_play()
    run(on_stage, 0.05)
    to_bar(on_stage)
    for t in (BA, SY):
        m.press(t, (50,), 1)
    run(on_stage, step(on_stage))
    for t in (BA, SY):
        m.release(t, (50,))
    on_stage.toggle_play()
    assert 50 in m.PAT[2, BA, 14:19, p.P_NOTE] and 50 not in m.PAT[0, BA, :, p.P_NOTE]
    assert 50 in m.PAT[0, SY, :, p.P_NOTE] and 50 not in m.PAT[2, SY, :, p.P_NOTE]


def test_gestures_live_with_the_pattern_of_their_track(on_stage, board):
    m = on_stage.model
    y = np.full(16 * p.MOVE_RES, 0.1)
    m.song.moves = {0: {p.B_CUT: y, p.S_CUT: y}, 2: {p.B_CUT: -y, p.S_CUT: -y, p.F_DFB: y}}
    m.launch.go([BA], 2)
    shown = m.gestures()
    assert shown[p.B_CUT] is m.song.moves[2][p.B_CUT] and shown[p.S_CUT] is y and p.F_DFB not in shown
    m.drop_gestures([p.B_CUT])
    assert p.B_CUT not in m.song.moves[2] and p.B_CUT in m.song.moves[0]
    m.drop_gestures()
    assert p.S_CUT not in m.song.moves[0] and p.S_CUT in m.song.moves[2]


def test_a_gesture_is_recorded_in_the_pattern_of_its_track(on_stage, board):
    m = on_stage.model
    m.launch.go([BA], 1)
    m.looping = True
    on_stage.toggle_play()
    run(on_stage, 0.1)
    for i in (p.B_CUT, p.S_CUT):
        m.touch(i)
        for x in np.linspace(300, 900, 12):
            m.set_param(i, float(x))
            run(on_stage, 0.02)
        m.let_go(i)
    assert p.B_CUT in m.song.moves[1] and p.S_CUT in m.song.moves[0]
    assert p.B_CUT not in m.song.moves[0] and p.S_CUT not in m.song.moves[1]


def test_copying_takes_what_is_heard(on_stage, board):
    """Une bonne combinaison trouvée en jouant se colle telle quelle dans un motif vide."""
    m = on_stage.model
    m.launch.go([BA], 2)
    on_stage.copy()
    m.launch.gather()
    on_stage.choose_pattern(6)
    on_stage.paste()
    assert np.array_equal(m.PAT[6, BA], m.PAT[2, BA]) and np.array_equal(m.PAT[6, SY], m.PAT[0, SY])


# --- le reste de l'écran ---
def test_the_other_boards_say_who_plays_apart(on_stage, board):
    live = on_stage.live
    on_stage.tick()
    before = live.mutes.grab().toImage(), live.tiles.grab().toImage()
    press(board, BA, 2)
    on_stage.tick()
    assert live.mutes.grab().toImage() != before[0] and live.tiles.grab().toImage() != before[1]


def test_midi_can_launch_a_cell_and_choose_a_track(on_stage, board):
    desk = on_stage.desk
    names = [spot[0] for spot in desk.spots()]
    assert [n for n in names if n.startswith("do:clip")] == [f"do:clip:{k}" for k in range(CELLS)]
    assert exists(f"do:clip:{CELLS - 1}") and not exists(f"do:clip:{CELLS}")
    k = cell(BA, 2)
    assert "3" in label(f"do:clip:{k}")
    for on in (True, False):
        desk._press(("note", 0, 48), {"to": f"do:clip:{k}", "line": None}, on, 100)
    assert on_stage.engine.apart == {BA: 2}
    desk._press(("note", 0, 50), {"to": "do:key:10", "line": None}, True, 100)
    desk._press(("note", 0, 51), {"to": "do:pattern:1", "line": None}, True, 100)
    assert on_stage.engine.apart == {BA: 2, TEAMS[10][0]: 1}


def test_every_place_of_the_board_has_its_help(on_stage, board):
    said = []
    on_stage.model.hint.connect(said.append)
    spots = [board.rect_of(k).center() for k in range(CELLS)]
    spots += [board.head_of(row).center() for row in range(len(ROWS))] + [QPointF(200, 8)]
    for spot in spots:
        QTest.mouseMove(board, spot.toPoint())
    assert len({t for t in said if t}) == len(spots)
    QApplication.sendEvent(board, QEvent(QEvent.Type.Leave))
    assert said[-1] == ""
