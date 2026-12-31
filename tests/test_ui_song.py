"""La vue Morceau, à la souris, avec le vrai moteur avancé à la main."""

import wave

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, knob, pixels
from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from rig import Player

from braise import params as p
from braise import project
from braise.pads import Pads
from braise.places import DEMOS
from braise.song import value_at
from braise.ui.knobs import Choice
from braise.ui.main import Window


@pytest.fixture
def win(app, tmp_path):
    w = Window(Player(), session=tmp_path / "s" / "session.braise")
    w.timer.stop()  # le temps n'avance que par pump()
    w.show()
    w.set_song_mode(True)
    app.processEvents()
    pump(w, 0.05)
    yield w
    w.setWindowModified(False)
    w.close()


def pump(win, seconds):
    """Fait avancer le son et l'interface ensemble."""
    for _ in range(max(1, round(seconds / 0.025))):
        win.engine.run(0.025)
        win.tick()


def bars(win, count):
    """La durée de `count` mesures, arrondie aux blocs près."""
    return count * 240 / float(win.model.P[p.G_TEMPO])


def spot(win, bar, y):
    return QPointF(win.song_panel.view.x_of(bar), y).toPoint()


def chain_y(win):
    return win.song_panel.view.RULER + 14


def drag(widget, a, b, button=LEFT, mods=NONE, steps=8):
    QTest.mousePress(widget, button, mods, a)
    for k in range(1, steps + 1):
        QTest.mouseMove(widget, QPoint(a.x() + (b.x() - a.x()) * k // steps, a.y() + (b.y() - a.y()) * k // steps))
    QTest.mouseRelease(widget, button, mods, b)


def test_paint_patterns_along_the_song(win):
    s = win.model.song
    win.choose_pattern(6)
    drag(win.song_panel.view, spot(win, 2.5, chain_y(win)), spot(win, 5.5, chain_y(win)))
    assert list(s.chain[:8]) == [0, 0, 6, 6, 6, 6, 1, 1]
    QTest.mouseClick(win.song_panel.view, LEFT, NONE, spot(win, 38.5, chain_y(win)))
    assert s.size == 39 and list(s.chain[36:39]) == [6, 6, 6]
    QTest.mouseClick(win.song_panel.view, RIGHT, NONE, spot(win, 21.5, chain_y(win)))
    assert win.model.pattern == 3 and s.chain[21] == 3
    win.choose_pattern(7)
    size = win.model.song.size  # la vue ne doit pas s'emballer quand on peint au-delà de la fin
    drag(win.song_panel.view, spot(win, size + 0.5, chain_y(win)), spot(win, size + 2.5, chain_y(win)))
    assert win.model.song.size == size + 3
    for _ in range(3):
        win.model.undo()
    assert win.model.song.size == 36 and list(win.model.song.chain[:8]) == [0] * 4 + [1] * 4


def test_start_from_empty(win):
    win._replace(project.default_params(), project.empty_patterns(), project.Song(), Pads(), None)
    win.toggle_play()
    assert not win.engine.playing and "vide" in win.status.text()
    drag(win.song_panel.view, spot(win, 0.5, chain_y(win)), spot(win, 3.5, chain_y(win)))
    assert win.model.song.size == 4
    pump(win, 0.05)
    win.toggle_play()
    pump(win, 0.2)
    assert win.engine.playing


def test_mute_a_stretch_of_a_track(win):
    y = win.song_panel.view.TRACKS_Y + win.song_panel.view.ROW * p.T_BASS + 7
    drag(win.song_panel.view, spot(win, 10.5, y), spot(win, 13.5, y))
    assert [bool(v) for v in win.model.song.mute[9:15, p.T_BASS]] == [False, True, True, True, True, False]
    drag(win.song_panel.view, spot(win, 13.5, y), spot(win, 12.5, y))
    assert [bool(v) for v in win.model.song.mute[9:15, p.T_BASS]] == [False, True, True, False, False, False]
    QTest.mouseClick(win.song_panel.view, LEFT, NONE, QPoint(20, y))
    assert win.model.P[p.MUTE0 + p.T_BASS] == 1


def test_ruler_sets_the_start_and_selects(win):
    QTest.mouseClick(win.song_panel.view, LEFT, NONE, spot(win, 12.3, 8))
    assert win.engine.cue == 12 and win.song_panel.view.selection is None
    drag(win.song_panel.view, spot(win, 4.5, 8), spot(win, 7.5, 8))
    assert win.song_panel.view.selection == (4, 8) and win.engine.cue == 12
    win.song_panel.toggle_loop()
    assert list(win.engine.CTL[[p.C_LOOP, p.C_LOOPA, p.C_LOOPB]]) == [1, 4, 8]
    win.song_panel.duplicate_bars()
    assert win.model.song.size == 40 and win.song_panel.view.selection == (8, 12)
    assert list(win.engine.CTL[[p.C_LOOPA, p.C_LOOPB]]) == [8, 12]
    win.copy()
    win.song_panel.delete_bars()
    assert win.model.song.size == 36 and win.song_panel.view.selection is None
    assert list(win.engine.CTL[[p.C_LOOP, p.C_LOOPA, p.C_LOOPB]]) == [1, 0, p.MAX_BARS]
    win.engine.seek(0)
    win.paste()
    assert win.model.song.size == 40 and list(win.model.song.chain[:5]) == [1, 1, 1, 1, 0]


def test_drag_the_end(win):
    drag(win.song_panel.view, spot(win, 36, 8), spot(win, 30, 8))
    assert win.model.song.size == 30
    size = win.model.song.size
    assert all(x <= size for x, _ in win.model.song.lanes[p.S_CUT])


def test_draw_a_movement(win):
    m, v = win.model, win.song_panel.view
    m.pick_lane(p.F_DUCK)
    QTest.mouseClick(v, LEFT, NONE, spot(win, 8.02, v.lane_y(0.25)))
    QTest.mouseClick(v, LEFT, NONE, spot(win, 16.02, v.lane_y(0.75)))
    pts = m.song.lanes[p.F_DUCK]
    assert [x for x, _ in pts] == [8.0, 16.0] and [y for _, y in pts] == pytest.approx([0.25, 0.75], abs=0.02)
    drag(v, spot(win, 16, v.lane_y(pts[1][1])), spot(win, 20, v.lane_y(1.0)))
    assert m.song.lanes[p.F_DUCK][1] == (20.0, 1.0)
    drag(v, spot(win, 20, v.lane_y(1.0)), spot(win, 2, v.lane_y(1.0)))
    assert m.song.lanes[p.F_DUCK][1][0] == 8.0  # ne double pas son voisin
    QTest.mouseClick(v, RIGHT, NONE, spot(win, 8, v.lane_y(1.0)))
    assert len(m.song.lanes[p.F_DUCK]) == 1
    m.clear_lane()
    assert p.F_DUCK not in m.song.lanes


def test_a_choice_moves_by_whole_steps(win):
    m, v = win.model, win.song_panel.view
    m.pick_lane(p.F_DDIV)
    QTest.mouseClick(v, LEFT, NONE, spot(win, 4, v.lane_y(0.55)))
    assert m.song.lanes[p.F_DDIV] == [(4.0, 0.5)]


def turn(win, k, pixels_up, seconds):
    """Tourne un bouton en tirant vers le haut pendant que le son avance."""
    c = k.rect().center()
    QTest.mousePress(k, LEFT, NONE, c)
    for i in range(1, 21):
        QTest.mouseMove(k, c - QPoint(0, pixels_up * i // 20))
        pump(win, seconds / 20)
    QTest.mouseRelease(k, LEFT, NONE, c - QPoint(0, pixels_up))


def test_record_a_gesture_then_hear_it_back(win):
    m, k = win.model, knob(win, "synth.reso")
    base = m.rest(p.S_RES)
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 1.5))
    turn(win, k, 60, bars(win, 2))
    after = m.rest(p.S_RES)
    assert after > base + 0.3
    pump(win, 0.1)
    assert not win.engine.HOLD.any()
    pts = m.song.lanes[p.S_RES]
    assert len(pts) < 8 and win.model.lane == p.S_RES
    assert value_at(pts, 1.3) == pytest.approx(base) and value_at(pts, 9) == pytest.approx(after, abs=0.01)
    assert base + 0.1 < value_at(pts, 2.5) < after - 0.1
    # à la relecture, le moteur refait le geste et le bouton bouge à l'écran
    win.toggle_play()
    pump(win, 0.05)
    win.toggle_recording()
    m.set_param(p.S_RES, 0.0)
    win.toggle_play()
    pump(win, bars(win, 2.5))
    now = win.engine.NOW[p.S_RES]
    assert now == pytest.approx(value_at(pts, win.engine.position), abs=0.02) and k.value == now
    assert m.P[p.S_RES] == 0.0
    win.toggle_play()
    pump(win, 0.05)
    assert k.value == 0.0


def test_undo_forgets_a_whole_gesture(win):
    m, k = win.model, knob(win, "synth.reso")
    before = m.P[p.S_RES]
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 0.5))
    turn(win, k, 60, bars(win, 1))
    assert p.S_RES in m.song.lanes
    m.undo()
    assert p.S_RES not in m.song.lanes and m.P[p.S_RES] == before


def test_without_recording_the_hand_keeps_the_knob_until_stop(win):
    m, k = win.model, knob(win, "synth.cutoff")
    lane = list(m.song.lanes[p.S_CUT])
    win.toggle_play()
    pump(win, bars(win, 1))
    turn(win, k, 80, 0.3)
    held = float(m.P[p.S_CUT])
    pump(win, bars(win, 1))
    assert win.engine.NOW[p.S_CUT] == held == k.value and m.song.lanes[p.S_CUT] == lane
    win.toggle_play()
    pump(win, 0.05)
    assert not win.engine.HOLD.any()


def test_a_pause_in_a_gesture_stays_a_pause(win):
    m, k = win.model, knob(win, "synth.reso")
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 1))
    c = k.rect().center()
    QTest.mousePress(k, LEFT, NONE, c)
    QTest.mouseMove(k, c - QPoint(0, 30))
    pump(win, bars(win, 1))
    QTest.mouseMove(k, c - QPoint(0, 60))
    QTest.mouseRelease(k, LEFT, NONE, c - QPoint(0, 60))
    pts, start = m.song.lanes[p.S_RES], pts_start(m)
    low, high = value_at(pts, start + 0.05), value_at(pts, start + 1.05)
    assert high > low + 0.15 and value_at(pts, start + 0.95) == pytest.approx(low)


def pts_start(m):
    """L'instant où le geste a commencé : le premier point après celui du départ du morceau."""
    return m.song.lanes[p.S_RES][1][0]


def test_wheel_gesture_is_one_curve(win):
    m, k = win.model, knob(win, "synth.reso")
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 1))
    for _ in range(20):
        at = QPointF(k.rect().center())
        QApplication.sendEvent(
            k,
            QWheelEvent(
                at,
                k.mapToGlobal(at),
                QPoint(),
                QPoint(0, 60),
                Qt.MouseButton.NoButton,
                NONE,
                Qt.ScrollPhase.ScrollUpdate,
                False,
            ),
        )
        pump(win, 0.05)
    assert m.take(p.S_RES)
    QTest.qWait(300)
    assert not m.take(p.S_RES) and len(m.song.lanes[p.S_RES]) < 8


def test_a_gesture_across_the_loop_point_is_cut_in_two(win):
    m, k = win.model, knob(win, "synth.reso")
    win.song_panel.view.show_selection(0, 2)
    win.song_panel.toggle_loop()
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 1.5))
    turn(win, k, 60, bars(win, 1))
    pts = m.song.lanes[p.S_RES]
    x = [a for a, _ in pts]
    assert x == sorted(x) and value_at(pts, 0.3) > value_at(pts, 1.9) > value_at(pts, 1.6)


def test_recording_a_choice(win):
    m = win.model
    choice = next(c for c in win.findChildren(Choice) if c.q.index == p.S_WAVE1)
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 1.5))
    QTest.mouseClick(choice, LEFT, NONE, choice._cells()[2].center().toPoint())

    def at(b):
        return value_at(m.song.lanes[p.S_WAVE1], b, steps=True)

    assert at(1.2) == 0.0 and at(1.7) == 1.0


def test_play_button_follows_the_end_of_the_song(win):
    win.engine.seek(35)
    win.toggle_play()
    pump(win, bars(win, 0.5))
    assert win.engine.playing and win.song_panel.time.text().startswith("Mesure 36 sur 36")
    pump(win, bars(win, 0.7))
    assert not win.engine.playing and not win.was_playing


def settle(win):
    win.song_panel.skipped = (0.0, 0)  # comme si le dernier saut datait


def test_fast_forward_and_rewind_while_playing(win):
    back, on = win.song_panel.skips
    win.toggle_play()
    pump(win, bars(win, 0.5))
    QTest.mouseClick(on, LEFT)
    pump(win, bars(win, 0.1))
    assert 4.5 < win.engine.position < 4.7 and not win.song_panel.skipper.isActive()
    QTest.mouseClick(on, LEFT)
    QTest.mouseClick(on, LEFT)  # deux clics coup sur coup comptent tous les deux
    pump(win, bars(win, 0.1))
    assert 12.6 < win.engine.position < 12.8
    settle(win)
    QTest.mouseClick(back, LEFT)
    pump(win, bars(win, 0.1))
    assert 8.7 < win.engine.position < 8.9 and win.engine.playing


def test_holding_the_button_scrolls_through_the_song(win):
    back, on = win.song_panel.skips
    win.toggle_play()
    pump(win, 0.1)
    QTest.mousePress(on, LEFT)
    assert on.down and win.song_panel.skipper.isActive() and win.engine.cue == 4
    seen = []
    for _ in range(12):
        win.song_panel.skip_on()
        seen.append(win.engine.cue)
    assert seen == [6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32, 35]  # 36 mesures : la dernière est la 35
    win.song_panel.skip_on()
    assert not win.song_panel.skipper.isActive() and win.engine.cue == 35
    QTest.mouseRelease(on, LEFT)
    QTest.mousePress(back, LEFT)
    assert win.engine.cue == 31 and win.song_panel.skipper.isActive()
    QTest.mouseRelease(back, LEFT)
    assert not win.song_panel.skipper.isActive() and not back.down


def test_fast_moves_by_the_arrows_and_at_rest(win):
    QTest.keyClick(win, Qt.Key.Key_Right)
    assert win.engine.cue == 4 and not win.song_panel.skipper.isActive() and not win.engine.playing
    settle(win)
    QTest.keyPress(win, Qt.Key.Key_Right)
    assert win.engine.cue == 8 and win.song_panel.skipper.isActive()
    win.release_all()  # la fenêtre passe derrière : plus rien ne défile
    assert not win.song_panel.skipper.isActive()
    settle(win)
    QTest.keyClick(win, Qt.Key.Key_Left)
    settle(win)
    QTest.keyClick(win, Qt.Key.Key_Left)
    settle(win)
    QTest.keyClick(win, Qt.Key.Key_Left)
    assert win.engine.cue == 0
    win.toggle_play()
    pump(win, 0.1)
    assert int(win.engine.position) == 0
    win.set_song_mode(False)
    settle(win)
    QTest.keyClick(win, Qt.Key.Key_Right)  # un motif seul ne s'avance pas
    assert win.engine.cue == 0 and not win.song_panel.skipper.isActive()


def test_fast_forward_while_recording_leaves_the_skipped_bars_alone(win):
    m = win.model
    m.song.lanes[p.F_DUCK] = [(0.0, 0.2), (1.5, 0.2), (4.0, 0.2), (20.0, 0.2)]
    m.song_changed()
    win.toggle_recording()
    win.toggle_play()
    pump(win, bars(win, 0.5))
    m.touch(p.F_DUCK)
    m.set_param(p.F_DUCK, p.PARAMS[p.F_DUCK].from_norm(0.9))
    pump(win, bars(win, 0.3))
    win.song_panel.skip(1)
    win.song_panel.skipper.stop()
    pump(win, bars(win, 0.3))
    m.let_go(p.F_DUCK)

    def at(b):
        return value_at(m.song.lanes[p.F_DUCK], b, steps=False)

    assert at(0.7) == pytest.approx(0.9, abs=0.02) and at(5.0) == pytest.approx(0.9, abs=0.02)
    assert at(2.5) == pytest.approx(0.2, abs=0.02)


def test_playhead_leaves_no_trace(win):
    win.toggle_play()
    v = win.song_panel.view
    for _ in range(6):
        pump(win, bars(win, 0.7))
        for _ in range(50):
            QTest.qWait(10)
            at = v.mapTo(win, QPoint(0, 0))
            seen = pixels(win.screen().grabWindow(win.winId(), at.x(), at.y(), v.width(), v.height()))
            error = np.abs(seen - pixels(v.grab())).max()
            if error <= 2:
                break
        assert error <= 2


def test_two_fingers_apart_zoom_where_they_are(win):
    view = win.song_panel.view
    x = view.x_of(8)
    wide, at = view.x_of(9) - view.x_of(8), QPointF(x, 60)
    pinch = QNativeGestureEvent(
        Qt.NativeGestureType.ZoomNativeGesture, QPointingDevice.primaryPointingDevice(), 2, at, at, at, 0.5, QPointF()
    )
    QApplication.sendEvent(view, pinch)
    assert view.x_of(9) - view.x_of(8) == pytest.approx(1.5 * wide)
    assert view.x_of(8) == pytest.approx(x, abs=1)


def test_view_follows_the_playhead_when_zoomed(win):
    win.song_panel.view._zoom_by(6, win.song_panel.view.GUTTER)
    assert win.song_panel.view.visible_bars() < 10
    win.engine.seek(20)
    win.toggle_play()
    pump(win, 0.2)
    assert (
        win.song_panel.view.first
        <= win.engine.position
        < win.song_panel.view.first + win.song_panel.view.visible_bars()
    )


def test_song_survives_a_restart_and_a_save(win, app, tmp_path):
    win.model.pick_lane(p.F_DUCK)
    win.model.song.add_point(p.F_DUCK, 3, 0.4)
    win.model.song.put(40, 2)
    win.model.song_changed()
    win._autosave()
    again = Window(Player(), session=win.session)
    assert again.model.song.size == 41 and again.model.song.lanes[p.F_DUCK] == [(3.0, 0.4)]
    again.close()


def test_export_the_whole_song(win, tmp_path):
    win.model.song.resize(3)
    win.model.song_changed()
    done, loop = [], QEventLoop()
    win.exported.connect(lambda _path, error: (done.append(error), loop.quit()))
    win.export_to(tmp_path / "x.wav")
    QTimer.singleShot(20000, loop.quit)
    loop.exec()
    assert done == [""]
    with wave.open(str(tmp_path / "x.wav")) as f:
        assert abs(f.getnframes() / 48000 - (3 * 240 / 126 + 6)) < 0.01


def test_loading_the_example(win):
    win.set_song_mode(False)
    win.load_example(DEMOS / "Premières braises.braise")
    assert win.engine.song_mode and win.path is None and win.model.song.size == 80
    assert win.model.P[p.G_TEMPO] == 126 and len(win.model.song.lanes) > 8


def test_picked_knob_is_listed_even_in_a_small_window(win):
    win.load_example(DEMOS / "Premières braises.braise")
    win.resize(win.minimumSize())
    QApplication.processEvents()
    v = win.song_panel.view
    assert win.song_panel.height() > win.low_deck.height()
    for index in (max(win.model.song.lanes), min(win.model.song.lanes), p.F_DRIVE, p.S_CUT):
        win.model.pick_lane(index)
        assert 0 <= v._names().index(index) - v.list_top < v._rows()
