"""Les gestes interrompus : rien ne reste enfoncé, rien ne change sous la main, tout s'annule."""

import time

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, UP, key, knob, run, wheel
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from braise import midi
from braise import params as p
from braise.ui import live_grid
from braise.ui.grids import DrumGrid
from braise.ui.knobs import Number
from braise.ui.panels import LIVE, MIX, MOTIF

SCROLL = Qt.ScrollPhase


@pytest.fixture
def two_bars(win):
    """Un motif de deux mesures, dont la page suit la lecture."""
    m = win.model
    m.PAT[7] = 0
    m.set_pages(2)
    m.PAT[7, 0, :32:4, p.P_VEL] = 1
    m.follow = True
    win.toggle_play()
    run(win, 0.1)
    assert m.page == 0
    return win


BAR = 4 * 60 / 126


def test_the_page_waits_for_the_end_of_a_stroke(two_bars):
    win = two_bars
    grid = next(g for g in win.findChildren(DrumGrid) if g.isVisible())
    QTest.mousePress(grid, LEFT, NONE, QPoint(grid.width() - 8, grid.height() // 2))
    run(win, BAR)
    assert win.model.page == 0
    QTest.mouseRelease(grid, LEFT, NONE, QPoint(grid.width() - 8, grid.height() // 2))
    run(win, 0.1)
    assert win.model.page == 1


def test_the_page_waits_for_an_open_menu(two_bars):
    win = two_bars
    menu = QMenu(win)
    menu.addAction("x")
    menu.popup(win.mapToGlobal(QPoint(50, 50)))
    run(win, BAR)
    assert win.model.page == 0
    menu.close()
    run(win, 0.1)
    assert win.model.page == 1


def test_a_note_stops_even_if_its_key_is_released_over_a_menu(win):
    win.set_view(MOTIF)
    win.model.set_keyboard_track(p.T_SYNTH)
    key(win, 0, "q")
    assert win.keyboard.held and win.model._down
    menu = QMenu(win)
    menu.addAction("x")
    menu.popup(win.mapToGlobal(QPoint(50, 50)))
    run(win, 0.05)
    QApplication.sendEvent(menu, QKeyEvent(UP, 0, NONE, 0, 0, 0, "q"))
    assert not win.keyboard.held and not win.model._down
    menu.close()


# --- annuler ---
def test_a_whole_scroll_is_undone_at_once(win):
    """Un trackpad annonce le début du geste par un message vide : c'est le premier vrai cran qui compte."""
    m, k = win.model, knob(win, "synth.cutoff")
    before, depth = float(m.P[p.S_CUT]), len(m._undo)
    wheel(k, 0, SCROLL.ScrollBegin)
    for _ in range(5):
        wheel(k, 60, SCROLL.ScrollUpdate)
    wheel(k, 0, SCROLL.ScrollEnd)
    assert m.P[p.S_CUT] != before and len(m._undo) == depth + 1
    m.undo()
    assert m.P[p.S_CUT] == before


def test_the_tempo_is_undone_too(win):
    m, n = win.model, next(w for w in win.findChildren(Number) if w.q.index == p.G_TEMPO)
    before, depth = float(m.P[p.G_TEMPO]), len(m._undo)
    for _ in range(4):
        wheel(n, 120)
    assert m.P[p.G_TEMPO] == before + 4 and len(m._undo) == depth + 1
    m.undo()
    assert m.P[p.G_TEMPO] == before


def test_a_second_right_click_does_not_reset_a_knob(win):
    m, k = win.model, knob(win, "synth.cutoff")
    m.set_param(p.S_CUT, 777)
    QTest.mouseDClick(k, RIGHT)
    assert m.P[p.S_CUT] == pytest.approx(777)
    QTest.mouseDClick(k, LEFT)
    assert m.P[p.S_CUT] == p.PARAMS[p.S_CUT].default


def test_the_end_of_the_song_can_come_and_go(win):
    """Raccourcir trop loin puis revenir, sans lâcher la souris, rend les mesures traversées."""
    win.set_song_mode(True)
    QApplication.processEvents()
    m, view = win.model, win.song_panel.view
    m.song.chain[: m.song.size] = np.arange(m.song.size) % 5 + 1
    size, chain = m.song.size, m.song.chain[: m.song.size].copy()
    y = view.RULER // 2
    at = [QPointF(view.x_of(b), y).toPoint() for b in (size, 2, size)]
    QTest.mousePress(view, LEFT, NONE, at[0])
    QTest.mouseMove(view, at[1])
    assert m.song.size == 2
    QTest.mouseMove(view, at[2])
    QTest.mouseRelease(view, LEFT, NONE, at[2])
    assert m.song.size == size and np.array_equal(m.song.chain[:size], chain)


def test_undo_never_leaves_the_start_after_the_end(win):
    m = win.model
    m.checkpoint()
    m.song.resize(4)
    m.song_changed()
    m.undo()
    win.engine.seek(12)
    m.redo()
    assert m.song.size == 4 and win.engine.cue < 4


# --- d'une vue à l'autre ---
def test_the_mixer_does_not_feed_a_macro(on_stage):
    on_stage.model.link(0)
    on_stage.set_view(MIX)
    assert on_stage.model.linking is None


def test_looking_at_the_modulations_changes_nothing(on_stage):
    on_stage.model.owner.modified = False
    panel = on_stage.wires_of(p.T_SYNTH)
    panel.show()
    panel.hide()
    assert not on_stage.model.owner.modified


def test_the_hint_names_the_real_key(on_stage):
    said = []
    on_stage.model.hint.connect(said.append)
    on_stage.live.sixteen.set_mode(live_grid.SHIFT)
    assert "{" not in said[-1] and "La séquence" in said[-1]


# --- un contrôleur ---
@pytest.fixture
def pedal(on_stage):
    """Un contrôleur dont le bouton 20 tient un effet, le 21 une des seize touches."""
    desk = on_stage.desk
    ears = midi.Ears(on_stage.engine.shared)
    desk._ports({"inputs": {"Launchkey": 0}, "outputs": [], "refused": []})
    desk.ear.stop()
    for number, to in ((20, "do:stage:0"), (21, "do:key:0")):
        desk.settings["links"].append(
            {
                "device": "Launchkey",
                "channel": 0,
                "kind": "cc",
                "number": number,
                "to": to,
                "line": False,
                "endless": False,
            }
        )
    desk.save()

    def send(number, value):
        ears.hear(0, [0xB0, number, value], time.perf_counter())
        desk.tick()

    return send


def test_unplugging_releases_the_effects(on_stage, pedal):
    pedal(20, 127)
    assert on_stage.engine.stage
    on_stage.desk._ports({"inputs": {}, "outputs": [], "refused": []})
    assert not on_stage.engine.stage and not on_stage.desk.pressed


def test_a_key_held_on_the_way_to_the_mixer_is_released(on_stage, pedal):
    on_stage.live.sixteen.set_mode(live_grid.PLAY)
    pedal(21, 127)
    assert on_stage.live.sixteen.held
    on_stage.set_view(MIX)
    pedal(21, 0)
    assert not on_stage.live.sixteen.held and not on_stage.desk.pressed
    on_stage.set_view(LIVE)


def test_learning_releases_everything(on_stage, pedal):
    pedal(20, 127)
    on_stage.desk.set_learning(True)
    assert not on_stage.engine.stage
    pedal(20, 0)
    on_stage.desk.set_learning(False)
