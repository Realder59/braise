"""Le sol qui bouge, à la main : les huit touches, celles du clavier, la boucle, et ce que le projet en garde."""

import numpy as np
import pytest
from hands import LEFT, NONE, click, run, step, tap, to_bar
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise import project
from braise.ui.ground import COUNT, LINES, LOWEST, follow_of
from braise.ui.keymap import KEY_ERASE, KEY_GESTURES, KEY_MODES, KEY_SIXTEEN
from braise.ui.live_grid import GROUND, MODES
from braise.ui.midi_desk import exists, label
from braise.ui.panels import MIX, MOTIF

CODE = {k: code for code, k in KEY_SIXTEEN.items()}
MODE = {k: code for code, k in KEY_MODES.items()}
HOME, SIXTH, THIRD = -LOWEST, -2 - LOWEST, 2 - LOWEST  # la place des touches I, VI et III
STEPS = p.MOVE_RES  # valeurs par pas dans une boucle


@pytest.fixture
def floor(on_stage):
    """La mineur : une basse sur le premier temps de chaque mesure, un synthé qui tient."""
    m = on_stage.model
    for t, n in ((p.T_BASS, 45), (p.T_SYNTH, 69)):
        m.PAT[0, t, 0, p.P_VEL] = 1
        project.set_notes(m.PAT[0, t, 0], [n])
    m.key = (9, "mineur")
    m.reloaded.emit()
    on_stage.live.stage_pages.setCurrentIndex(1)
    QApplication.processEvents()
    return on_stage.live.floor


def low(k):
    """La touche du clavier qui joue le sol `k` : la rangée du bas, de gauche à droite."""
    return CODE[k + 8]


def press(floor, k, button=LEFT):
    QTest.mouseClick(floor, button, NONE, floor.rect_of(k).center().toPoint())


def heard(win):
    return int(win.engine.X[p.X_GROUND])


def loop(win):
    y = win.model.song.moves.get(win.model.pattern, {}).get(p.ST_GROUND)
    return None if y is None else [round(v * 14) for v in y[::STEPS]]


def test_a_pad_moves_the_ground_and_brings_it_back(on_stage, floor):
    on_stage.toggle_play()
    press(floor, SIXTH)
    run(on_stage, 2 * step(on_stage))
    assert heard(on_stage) == -2 and on_stage.model.ground.held == -2
    press(floor, SIXTH)
    run(on_stage, 2 * step(on_stage))
    assert heard(on_stage) == 0 and on_stage.model.ground.held is None
    press(floor, THIRD)
    press(floor, HOME)  # la touche « chez soi » lâche aussi
    assert on_stage.model.ground.held is None


def test_it_waits_for_the_bar(on_stage, floor):
    on_stage.live.set_later(1)
    on_stage.toggle_play()
    run(on_stage, 3 * step(on_stage))
    press(floor, SIXTH)
    run(on_stage, step(on_stage))
    assert heard(on_stage) == 0 and on_stage.model.ground.held == -2
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert heard(on_stage) == -2
    press(floor, THIRD)
    on_stage.toggle_play()  # à l'arrêt, ce qui attendait est fait
    run(on_stage, 0.1)
    assert on_stage.engine.ground == 2 and not on_stage.engine.ground_waits


def test_the_keyboard_plays_it(on_stage, floor):
    m = on_stage.model
    on_stage.live.stage_pages.setCurrentIndex(0)
    tap(on_stage, MODE[GROUND], "$")
    assert on_stage.live.sixteen.mode == GROUND and floor.isVisible()
    tap(on_stage, low(0), "q")
    assert m.ground.held == LOWEST
    tap(on_stage, low(COUNT - 1), "k")
    assert m.ground.held == LOWEST + COUNT - 1
    assert m.ground.follows(p.T_BASS) and not m.ground.follows(p.T_SYNTH)
    for k, t in enumerate(LINES):
        before = m.ground.follows(t)
        tap(on_stage, CODE[k], "a")
        assert m.ground.follows(t) != before and m.P[follow_of(t)] == (not before)
    tap(on_stage, CODE[7], "i")  # rien n'est écrit sur les quatre dernières
    assert m.ground.held == LOWEST + COUNT - 1


def test_the_keys_say_what_they_do(on_stage, floor):
    tap(on_stage, MODE[GROUND], "$")
    keys, m = on_stage.live.keys16, on_stage.model
    assert [keys.face(k + 8 if not keys.rising else k)[0] for k in range(COUNT)] == [
        m.ground.name(LOWEST + k) for k in range(COUNT)
    ]
    assert m.ground.name(0) == "La" and m.ground.name(-2) == "Fa" and m.ground.name(2) == "Do"


def test_escape_brings_it_home(on_stage, floor):
    press(floor, SIXTH)
    on_stage.live.calm()
    assert on_stage.model.ground.held is None


def test_a_loop_of_four_bars_over_one(on_stage, floor):
    """« Boucler mes gestes » : quatre sols joués une fois, le reste tourne seul, et la main est libre."""
    m = on_stage.model
    tap(on_stage, KEY_GESTURES, ":")
    assert m.looping
    on_stage.toggle_play()
    run(on_stage, 0.5 * step(on_stage))
    for k in (SIXTH, THIRD):
        to_bar(on_stage)
        press(floor, k)
        run(on_stage, step(on_stage))
    assert loop(on_stage) == [0] * 16 + [-2] * 16 + [2] * 32
    assert m.ground.held is None and heard(on_stage) == 2
    seen = []
    for _ in range(6):
        to_bar(on_stage)
        run(on_stage, step(on_stage))
        seen.append(heard(on_stage))
    assert seen == [2, 0, -2, 2, 2, 0]
    m.undo()
    assert loop(on_stage) == [0] * 16 + [-2] * 48
    press(floor, 0, Qt.MouseButton.RightButton)
    assert loop(on_stage) is None


def test_the_hand_wins_over_the_loop(on_stage, floor):
    m = on_stage.model
    tap(on_stage, KEY_GESTURES, ":")
    on_stage.toggle_play()
    run(on_stage, 0.5 * step(on_stage))
    press(floor, SIXTH)
    run(on_stage, step(on_stage))
    assert heard(on_stage) == -2
    tap(on_stage, KEY_GESTURES, ":")
    press(floor, HOME)  # ici, « chez soi » se tient : la boucle, elle, est ailleurs
    run(on_stage, 2 * step(on_stage))
    assert heard(on_stage) == 0 and m.ground.held == 0
    press(floor, HOME)
    run(on_stage, 2 * step(on_stage))
    assert heard(on_stage) == -2
    tap(on_stage, KEY_ERASE, "=")
    run(on_stage, 2 * step(on_stage))
    assert heard(on_stage) == 0


def test_the_sixteenth_gesture_is_refused_kindly(on_stage, floor):
    m, said = on_stage.model, []
    m.song.moves[0] = {i: np.zeros(16 * STEPS) for i in range(p.S_CUT, p.S_CUT + p.N_MOVES)}
    m.hint.connect(said.append)
    tap(on_stage, KEY_GESTURES, ":")
    on_stage.toggle_play()
    run(on_stage, step(on_stage))
    press(floor, SIXTH)
    assert loop(on_stage) is None and any(str(p.N_MOVES) in t for t in said)


def test_it_stays_for_the_mixer_and_goes_with_the_view(on_stage, floor):
    m = on_stage.model
    press(floor, SIXTH)
    on_stage.set_view(MIX)
    assert m.ground.held == -2  # un aller-retour à la table de mixage : l'accord ne bouge pas
    on_stage.set_view(MOTIF)
    assert m.ground.held is None


# --- la tonalité ---
def test_the_key_is_kept_with_the_project(on_stage):
    m = on_stage.model
    m.forget_key()
    assert m.P[p.KEY_TONIC] == -1 and m.key == m.guess_key()
    on_stage.live.sixteen.set_key(6, "phrygien")
    kept = m.P.copy()
    assert m.key == (6, "phrygien") and on_stage.dirty
    m.load(kept, m.PAT.copy(), m.song.copy())
    assert m.key == (6, "phrygien")
    on_stage.live.sixteen.guess_key()
    assert m.P[p.KEY_TONIC] == -1


def test_the_engine_always_knows_the_key_of_a_moving_ground(on_stage, floor):
    """Le moteur ne la devine pas : dès que le sol sert, elle est écrite, même s'il est dessiné dans le morceau."""
    m = on_stage.model
    m.forget_key()
    guessed = m.key
    m.song.lanes[p.ST_GROUND] = [(0.0, 0.5), (2.0, 0.3)]
    m.song_changed()
    assert m.P[p.KEY_TONIC] == guessed[0]
    on_stage.live.sixteen.guess_key()
    assert m.P[p.KEY_TONIC] == guessed[0]
    del m.song.lanes[p.ST_GROUND]
    m.song_changed()
    on_stage.live.sixteen.guess_key()
    press(floor, SIXTH)
    assert m.P[p.KEY_TONIC] == guessed[0]


def test_loading_lets_the_ground_go(on_stage, floor):
    press(floor, SIXTH)
    on_stage.model.load(*project.demo())
    assert on_stage.model.ground.held is None


# --- le MIDI et l'aide ---
def test_midi_can_play_it(on_stage, floor):
    desk, m = on_stage.desk, on_stage.model
    names = [spot[0] for spot in desk.spots()]
    assert [f"do:ground:{k}" for k in range(COUNT)] == [n for n in names if n.startswith("do:ground")]
    assert {p.PARAMS[follow_of(t)].key for t in LINES} <= set(names)
    assert exists("do:ground:7") and not exists("do:ground:8")
    assert "VI" in label(f"do:ground:{SIXTH}")
    pad = ("note", 0, 48)
    desk._press(pad, {"to": f"do:ground:{SIXTH}", "line": None}, True, 100)
    desk._press(pad, {"to": f"do:ground:{SIXTH}", "line": None}, False, 0)
    assert m.ground.held == -2  # il tient, même la touche relâchée


def test_every_place_of_the_board_has_its_help(on_stage, floor):
    said = []
    on_stage.model.hint.connect(said.append)
    for k in range(COUNT + len(LINES)):
        QTest.mouseMove(floor, floor.rect_of(k).center().toPoint())
        QApplication.processEvents()
    assert len({t for t in said if t}) == COUNT + len(LINES)
    assert len(MODES) == len(KEY_MODES)


def test_the_faces_switch_with_the_mouse(on_stage):
    faces = on_stage.live.stage_faces
    click(faces, QPointF(1.5 * faces.cell, 10))
    assert on_stage.live.floor.isVisible() and not on_stage.live.stage.isVisible()
