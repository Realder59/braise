"""La vue Live, à la souris et au clavier."""

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, UP, click, key, run, step, tap, to_bar
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise.ui.keymap import KEY_GESTURES, KEY_MODES, KEY_SIXTEEN, KEY_STAGE
from braise.ui.live_grid import MUTE
from braise.ui.live_view import MUTES
from braise.ui.panels import LIVE, MOTIF, SONG

MUTE_CODE = {MUTES[k]: code for code, k in KEY_SIXTEEN.items() if k < len(MUTES)}  # en mode Couper
STAGE_CODE = {i: code for code, i in KEY_STAGE.items()}


def test_the_view_replaces_the_others(on_stage):
    assert on_stage.live.isVisible() and on_stage.live_clock.isVisible()
    for w in (on_stage.top_deck, on_stage.low_deck, on_stage.song_panel, on_stage.step_bar, on_stage.patterns):
        assert not w.isVisible()
    on_stage.set_view(MOTIF)
    assert (
        not on_stage.live.isVisible()
        and on_stage.top_deck.isVisible()
        and on_stage.step_bar.isVisible()
        and on_stage.patterns.isVisible()
    )
    on_stage.set_view(SONG)
    assert on_stage.engine.song_mode and on_stage.song_panel.isVisible() and not on_stage.step_bar.isVisible()


def test_nothing_is_cut_in_the_live_view(on_stage):
    on_stage.resize(on_stage.minimumSize())
    QApplication.processEvents()
    root = on_stage.centralWidget()
    for w in root.findChildren(object):
        if hasattr(w, "mapTo") and w.isVisible():
            assert root.rect().contains(w.rect().translated(w.mapTo(root, QPoint(0, 0)))), type(w).__name__
            assert w.parentWidget().rect().contains(w.geometry()), (type(w).__name__, w.geometry())


def test_patterns_launch_on_the_bar_or_when_the_other_ends(on_stage):
    e, m = on_stage.engine, on_stage.model

    def playing():
        return int(e.X[p.X_PATTERN])

    on_stage.toggle_play()
    run(on_stage, 3 * step(on_stage))
    click(on_stage.live.tiles, on_stage.live.tiles.rect_of(1).center())
    run(on_stage, step(on_stage))
    assert m.pattern == 1 and playing() == 0
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert playing() == 1
    on_stage.live.set_patient(1)
    tap(on_stage, 18, "&")  # la touche 1
    assert m.pattern == 0
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert playing() == 1  # il reste une mesure au motif 2
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert playing() == 0
    on_stage.set_view(MOTIF)
    assert not e.patient  # hors de la vue Live, un motif se lance à la barre
    on_stage.set_view(LIVE)
    assert e.patient


def test_mutes_now_or_on_the_bar(on_stage):
    m = on_stage.model
    on_stage.live.sixteen.set_mode(MUTE)
    tap(on_stage, MUTE_CODE[0])
    assert m.P[p.MUTE0] == 1
    m.undo()
    assert m.P[p.MUTE0] == 0
    on_stage.live.set_later(1)
    click(on_stage.live.mutes, on_stage.live.mutes.rect_of(0).center())
    assert m.P[p.MUTE0] == 1  # à l'arrêt, pas de mesure à attendre
    tap(on_stage, MUTE_CODE[0])
    on_stage.toggle_play()
    run(on_stage, 3 * step(on_stage))
    tap(on_stage, MUTE_CODE[0])
    tap(on_stage, MUTE_CODE[p.T_BASS])
    assert m.pending(0) is True and m.P[p.MUTE0] == 0
    tap(on_stage, MUTE_CODE[p.T_BASS])  # changer d'avis annule
    assert m.pending(p.T_BASS) is None
    to_bar(on_stage)
    run(on_stage, step(on_stage))
    assert m.P[p.MUTE0] == 1 and m.pending(0) is None and m.P[p.MUTE0 + p.T_BASS] == 0
    tap(on_stage, MUTE_CODE[0])
    assert m.pending(0) is False
    on_stage.toggle_play()
    run(on_stage, 0.1)
    assert m.P[p.MUTE0] == 0 and not on_stage.engine.waiting  # à l'arrêt, ce qui attendait s'applique


def test_right_click_is_solo(on_stage):
    m = on_stage.model
    at = on_stage.live.mutes.rect_of(9).center().toPoint()
    QTest.mouseClick(on_stage.live.mutes, RIGHT, NONE, at)

    def mutes():
        return [t for t in range(p.N_TRACKS) if m.P[p.MUTE0 + t]]

    assert mutes() == [t for t in range(p.N_TRACKS) if t != MUTES[9]]
    QTest.mouseClick(on_stage.live.mutes, RIGHT, NONE, at)
    assert mutes() == []


def test_effects_last_as_long_as_the_key(on_stage):
    e = on_stage.engine
    key(on_stage, STAGE_CODE[1], "i")
    key(on_stage, STAGE_CODE[6], "l")
    assert e.stage == (1 << 1) | (1 << 6)
    key(on_stage, STAGE_CODE[1], "i", UP)
    assert e.stage == 1 << 6
    key(on_stage, STAGE_CODE[6], "l", UP)
    assert e.stage == 0
    s = on_stage.live.stage
    QTest.mousePress(s, LEFT, NONE, s.rect_of(0).center().toPoint())
    assert e.stage == 1
    QTest.mouseMove(s, s.rect_of(3).center().toPoint())
    assert e.stage == 1 << 3
    QTest.mouseRelease(s, LEFT, NONE, s.rect_of(3).center().toPoint())
    assert e.stage == 0
    QTest.mouseClick(s, RIGHT, NONE, s.rect_of(5).center().toPoint())
    assert e.stage == 1 << 5  # clic droit : il reste tenu
    key(on_stage, STAGE_CODE[2], "o")
    assert e.stage == (1 << 5) | (1 << 2)
    key(on_stage, 53, "\x1b", qt=Qt.Key.Key_Escape)
    assert e.stage == 0


def test_the_filter_comes_back_unless_kept(on_stage):
    e, f = on_stage.engine, on_stage.live.filter
    a, b = QPoint(f.width() // 4, f.height() // 4), QPoint(f.width() * 3 // 4, f.height() // 2)
    QTest.mousePress(f, LEFT, NONE, a)
    assert e.sweep == pytest.approx((-0.5, 0.75), abs=0.02)
    QTest.mouseMove(f, b)
    assert e.sweep == pytest.approx((0.5, 0.5), abs=0.02)
    QTest.mouseRelease(f, LEFT, NONE, b)
    assert e.sweep == (0, 0)
    f.toggle_keep()
    click(f, a)
    assert e.sweep[0] == pytest.approx(-0.5, abs=0.02)
    f.toggle_keep()
    assert e.sweep == (0, 0)


def test_leaving_lets_everything_go(on_stage):
    e = on_stage.engine
    on_stage.live.filter.toggle_keep()
    click(on_stage.live.filter, QPoint(10, 10))
    QTest.mouseClick(on_stage.live.stage, RIGHT, NONE, on_stage.live.stage.rect_of(7).center().toPoint())
    key(on_stage, STAGE_CODE[4], "j")
    on_stage.live.set_patient(1)
    assert e.stage and e.sweep[0] < 0
    on_stage.set_view(MOTIF)
    assert e.stage == 0 and e.sweep == (0, 0) and not e.patient
    key(on_stage, STAGE_CODE[4], "j", UP)
    assert e.stage == 0


def test_single_letters_are_played_not_shortcuts(on_stage):
    def keys(a):
        return [s.toString() for s in a.shortcuts()]

    assert "R" not in keys(on_stage.menus.record) and "B" not in keys(on_stage.menus.loop)
    on_stage.set_view(MOTIF)
    assert "R" in keys(on_stage.menus.record) and "B" in keys(on_stage.menus.loop)


def test_coming_from_the_song_goes_on_with_what_is_heard(on_stage):
    m = on_stage.model
    on_stage.set_view(SONG)
    for bar in range(3):
        m.song.put(bar, 2)
    m.song_changed()
    run(on_stage, 0.1)
    on_stage.choose_pattern(0)
    on_stage.toggle_play()
    run(on_stage, 6 * step(on_stage))
    assert int(on_stage.engine.X[p.X_PATTERN]) == 2
    on_stage.set_view(LIVE)
    assert m.pattern == 2 and not on_stage.engine.song_mode and on_stage.engine.playing


def test_nothing_stays_held_after_a_wild_set(on_stage):
    """Mille gestes au hasard, dans tous les modes : tout lâché, plus rien n'est tenu ni transposé."""
    m, rng = on_stage.model, np.random.default_rng(2)
    on_stage.toggle_play()
    codes = [*KEY_STAGE, *KEY_SIXTEEN, *KEY_MODES, 18, 19, 20]
    knobs = [w for w in on_stage.live.sculptor.currentWidget().controls if hasattr(w, "size_")]
    for i in range(1000):
        code = int(rng.choice(codes))
        key(on_stage, code, "x", UP if code in on_stage.keyboard.held else QEvent.Type.KeyPress)
        if i % 40 == 0:
            on_stage.live.set_later(int(rng.integers(2)))
            on_stage.focusNextPrevChild(True)
            on_stage.live.filter.set(float(rng.uniform(-1, 1)), float(rng.random()))
        if i % 100 == 0:
            key(on_stage, KEY_GESTURES, ":")
            key(on_stage, KEY_GESTURES, ":", UP)
        if i % 10 == 0:
            q = rng.choice(knobs).q.index
            m.touch(q)
            m.set_param(q, p.PARAMS[q].from_norm(float(rng.random())))
        elif i % 10 == 5:
            m.set_param(q, p.PARAMS[q].from_norm(float(rng.random())))
            m.let_go(q)
        on_stage.engine.run(0.01)
        on_stage.tick()
    on_stage.release_all()
    on_stage.set_view(MOTIF)
    e = on_stage.engine
    assert e.stage == 0 and e.sweep == (0, 0) and e.turn == -1 and not e.waiting and not on_stage.live.sixteen.held
    assert all(e.transposed(k) == (0, None) for k in range(4)) and not m.looping
    out = e.run(0.5)
    on_stage.tick()
    assert np.isfinite(out).all() and np.abs(out).max() <= 1.0 and not e.HOLD[:].any()
