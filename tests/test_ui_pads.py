"""Les seconds instruments, les pads et l'enregistrement en direct, à la souris et au clavier."""

import numpy as np
import pytest
from hands import LEFT, NONE, SHIFT, UP, click, hold, key, knob, pixels, record, row, run, sent, step
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from rig import tone

from braise import params as p
from braise.engine import write_wav
from braise.places import DEMOS
from braise.project import notes_of
from braise.ui.keymap import KEY_PADS

CODES = {i: code for code, i in KEY_PADS.items()}


def tab(switch, i):
    click(switch, QPoint(switch.cell * i + 10, 11))


def tabs_of(panel):
    return panel.head.itemAt(0).widget()


@pytest.fixture
def sounds(win, tmp_path):
    """Trois sons posés sur les pads 1 à 3 du second jeu."""
    paths = []
    for name, hz, sec in (("grave", 100, 0.3), ("moyen", 400, 2.0), ("aigu", 1500, 0.1)):
        write_wav(tmp_path / f"{name}.wav", tone(hz, sec))
        paths.append(tmp_path / f"{name}.wav")
    win.choose_top(1)
    win.pads_panel.import_sounds(paths, 0)
    run(win, 0.05)
    return paths


# --- seconds instruments ---


def test_second_synth_has_its_own_notes_and_knobs(win):
    m = win.model
    tab(tabs_of(win.lines[p.T_SYNTH]), 1)
    assert win.lines[p.T_SYNTH2].isVisible() and not win.lines[p.T_SYNTH].isVisible() and m.keyboard_track == p.T_SYNTH2
    g = win.lines[p.T_SYNTH2].notes
    QApplication.processEvents()
    click(g, QPointF(g.KEYS + 2.5 * g._w(), g._y(g.bottom + 6) + g.row_h / 2))
    assert row(win, p.T_SYNTH2) == "..x............." and row(win, p.T_SYNTH) == "." * 16
    first = float(m.P[p.S_CUT])
    k = knob(win, "synth2.cutoff")
    k._set(0.9)
    assert m.P[p.S_CUT] == first and m.P[p.S_CUT + p.OFF2] > 5000
    key(win, 0, "q")
    key(win, 0, "q", UP)
    assert sent(win)[-2:] == [(p.T_SYNTH2, 60, 1), (p.T_SYNTH2, 60, 0)]
    tab(tabs_of(win.lines[p.T_BASS]), 1)
    key(win, 0, "q")
    assert sent(win)[-1] == (p.T_BASS2, 36, 1)
    tab(tabs_of(win.lines[p.T_SYNTH2]), 0)
    assert win.lines[p.T_SYNTH].isVisible() and win.lines[p.T_BASS2].isVisible()
    assert sent(win)[-1] == (p.T_BASS2, 36, 0)  # changer d'instrument relâche la note


def test_song_view_lists_and_mutes_the_new_tracks(win):
    from braise.ui.song_view import ORDER

    win.set_song_mode(True)
    QApplication.processEvents()
    s = win.song_panel.view
    assert sorted(ORDER) == list(range(p.N_TRACKS))
    for track in (p.T_SYNTH2, p.T_PADS, p.T_SYNTH):
        y = s.TRACKS_Y + ORDER.index(track) * s.ROW + 7
        click(s, QPointF(s.x_of(3.5), y))
        assert win.model.song.mute[3, track]
        click(s, QPointF(40, y))
        assert win.model.P[p.MUTE0 + track] == 1


# --- jouer les pads ---


def test_sixteen_keys_play_sixteen_pads(win):
    win.choose_top(1)
    for i in range(16):
        n = len(sent(win))
        key(win, CODES[i], "a", mods=SHIFT if i == 2 else NONE)
        key(win, CODES[i], "a", UP)
        r, notes = win.model.pads.live[i]
        vel = 2 if i == 2 else 1
        assert sorted(sent(win, n)) == sorted([(r, x, v) for x in notes for v in (vel, 0)])
        assert win.model.pad == i
    assert [CODES[i] for i in (0, 4, 8, 12)] == [6, 0, 12, 18]  # W, Q, A, 1 : la colonne de gauche
    assert not win.model.recording and win.model.pattern == 7
    key(win, 19, "2", mods=Qt.KeyboardModifier.ControlModifier)
    assert win.model.pattern == 1


def test_r_records_except_on_the_pads(win):
    def plain():
        return "R" in [s.toString() for s in win.menus.record.shortcuts()]

    assert plain()
    win.model.set_keyboard_track(p.T_PADS)
    assert not plain() and len(win.menus.record.shortcuts()) == 1
    tab(tabs_of(win.pads_panel), 0)
    assert plain() and win.model.keyboard_track == p.T_SYNTH and win.drums_panel.isVisible()


def test_board_is_laid_out_like_an_mpc(win):
    win.choose_top(1)
    QApplication.processEvents()
    b = win.pads_panel.board
    assert b.rect_of(0).center().x() < b.width() / 4 and b.rect_of(0).center().y() > 0.75 * b.height()
    assert b.rect_of(15).center().x() > 0.75 * b.width() and b.rect_of(15).center().y() < b.height() / 4
    QTest.mousePress(b, LEFT, NONE, b.rect_of(12).center().toPoint())
    assert [e[0] for e in sent(win)] == [p.T_SYNTH2] * 3 and win.model.is_down(0, 12)
    win.model.set_live_pad(12, 0, (0,))  # réassigné pendant qu'il est tenu : l'accord est quand même relâché
    QTest.mouseRelease(b, LEFT, NONE, b.rect_of(12).center().toPoint())
    assert sorted(sent(win)[3:]) == [(p.T_SYNTH2, n, 0) for n in (57, 60, 64)]


def test_assign_a_pad(win):
    m = win.model
    win.choose_top(1)
    QApplication.processEvents()

    def pick(name):
        return click(win.pads_panel.setup, next(r for r, n, *_ in win.pads_panel.setup.chips() if n == name).center())

    m.pick_pad(0)
    pick("Tom")
    assert m.pads.live[0] == (5, (0,))
    pick("Batterie")
    assert m.pads.live[0] == (5, (0,))  # déjà une batterie
    pick("Synthé 2")
    pick("Mineur 7")
    assert m.pads.live[0] == (p.T_SYNTH2, (57, 60, 64, 67))
    white = {n: r for r, n in win.pads_panel.setup._keys()}
    click(win.pads_panel.setup, QPointF(white[62].center().x(), white[62].bottom() - 4))
    assert m.pads.live[0] == (p.T_SYNTH2, (62, 65, 69, 72))
    pick("Basse")
    assert m.pads.live[0] == (p.T_BASS, (50,))
    assert all(v == 0 for v in {(r, n): v for r, n, v in sent(win)}.values())  # tout ce qui a sonné est relâché
    for _ in range(6):
        m.undo()
    assert m.pads.live[0] == (0, (0,))


def test_chord_names():
    from braise.ui.pads_view import chord_name

    assert chord_name((57, 60, 64)) == (9, "Mineur") and chord_name((57, 60, 65)) == (5, "Majeur")
    assert chord_name((55, 59, 62)) == (7, "Majeur") and chord_name((60, 61, 62)) is None


# --- pas des pads ---


def test_pad_steps_share_the_pattern_of_the_instruments(win):
    m, g = win.model, win.pads_panel.grid
    win.choose_top(1)
    QApplication.processEvents()
    click(g, g.cell(0, 4).center())
    assert row(win, 0) == "....x..........."
    click(g, g.cell(0, 4).center(), SHIFT)
    assert row(win, 0) == "....X..........."
    click(g, g.cell(12, 0).center())
    assert notes_of(m.PAT[7, p.T_SYNTH2, 0]) == [57, 60, 64] and m.pad_step(12, 0)[0] == 1 and m.pad_step(13, 0)[0] == 0
    click(g, g.cell(13, 0).center())  # un second accord s'ajoute au premier
    assert notes_of(m.PAT[7, p.T_SYNTH2, 0]) == [57, 60, 64, 65] and m.pad_step(13, 0)[0]
    click(g, g.cell(8, 2).center())
    click(g, g.cell(9, 2).center())  # la basse ne joue qu'une note : la seconde remplace
    assert notes_of(m.PAT[7, p.T_BASS, 2]) == [36] and not m.pad_step(8, 2)[0]
    click(g, g.cell(9, 2).center())
    assert row(win, p.T_BASS) == "." * 16


def test_drag_paints_hits_and_stretches_held_sounds(win, sounds):
    m, g = win.model, win.pads_panel.grid
    QApplication.processEvents()

    def drag(i, a, b):
        QTest.mousePress(g, LEFT, NONE, g.cell(i, a).center().toPoint())
        QTest.mouseMove(g, g.cell(i, b).center().toPoint())
        QTest.mouseRelease(g, LEFT, NONE, g.cell(i, b).center().toPoint())

    drag(0, 2, 5)
    assert row(win, p.T_PADS) == "..xxxx.........." and not m.PAT[7, p.T_PADS, :, p.P_TIE].any()
    m.set_param(p.PAD0 + p.PAD_STRIDE + p.A_MODE, p.LOOPED)
    drag(1, 2, 5)
    assert (
        row(win, p.T_PADS + 1) == "..xxxx.........."
        and list(m.PAT[7, p.T_PADS + 1, :16, p.P_TIE]) == [0, 0, 1, 1, 1] + [0] * 11
    )
    click(g, g.cell(1, 4).center())
    assert list(m.PAT[7, p.T_PADS + 1, :6, p.P_TIE]) == [0, 0, 1, 0, 0, 0]
    m.clear_pad(1)
    assert row(win, p.T_PADS + 1) == "." * 16 and row(win, p.T_PADS) == "..xxxx.........."


# --- sons importés ---


def test_import_play_undo(win, sounds):
    m = win.model
    assert [s.name if s else None for s in m.pads.sounds[:4]] == ["grave", "moyen", "aigu", None] and m.bank == 1
    key(win, CODES[1], "x")
    x = win.engine.run(0.3)
    key(win, CODES[1], "x", UP)
    assert np.abs(x).max() > 0.1
    m.remove_sound(1)
    run(win, 0.1)
    n = len(sent(win))
    key(win, CODES[1], "x")
    key(win, CODES[1], "x", UP)
    assert len(sent(win)) == n  # un pad vide ne joue rien
    m.undo()
    run(win, 0.1)
    key(win, CODES[1], "x")
    assert np.abs(win.engine.run(0.2)).max() > 0.1
    win.new()
    assert m.pads.sounds == [None] * 16
    m.undo()
    assert m.pads.sounds[2].name == "aigu"


def test_drop_files_on_a_pad(win, sounds, tmp_path):
    (tmp_path / "lot").mkdir()
    for n in ("b", "a"):
        write_wav(tmp_path / "lot" / f"{n}.wav", tone(300, 0.1))
    (tmp_path / "lot" / "lisez-moi.txt").write_text("rien")
    QApplication.processEvents()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "lot"))])
    at = win.pads_panel.board.rect_of(2).center()
    copy = Qt.DropAction.CopyAction
    enter = QDragEnterEvent(at, copy, mime, LEFT, NONE)
    QApplication.sendEvent(win.pads_panel.board, enter)
    assert enter.isAccepted()
    QApplication.sendEvent(win.pads_panel.board, QDropEvent(at, copy, mime, LEFT, NONE))
    assert [s.name if s else None for s in win.model.pads.sounds[:5]] == ["grave", "moyen", "a", "b", None]
    assert win.model.pad == 2
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "lot" / "lisez-moi.txt"))])
    enter = QDragEnterEvent(at, copy, mime, LEFT, NONE)
    QApplication.sendEvent(win.pads_panel.board, enter)
    assert not enter.isAccepted()


def test_waveform_handles_and_knobs_follow_the_pad(win, sounds):
    m, w = win.model, win.pads_panel.wave
    m.pick_pad(1)
    QApplication.processEvents()

    def at(t):
        return QPoint(round(t * (w.width() - 1)), w.height() // 2)

    QTest.mousePress(w, LEFT, NONE, at(0.1))
    QTest.mouseMove(w, at(0.25))
    m.pick_pad(2)  # un autre pad est joué au clavier pendant qu'on tire : le geste reste au premier
    QTest.mouseMove(w, at(0.3))
    QTest.mouseRelease(w, LEFT, NONE, at(0.3))

    def get(i, k):
        return float(m.P[p.PAD0 + i * p.PAD_STRIDE + k])

    assert get(1, p.A_START) == pytest.approx(0.3, abs=0.01) and get(2, p.A_START) == 0 and get(1, p.A_END) == 1
    tune = next(k for k, which in win.pads_panel.knobs if which == p.A_TUNE)
    c = tune.rect().center()
    QTest.mousePress(tune, LEFT, NONE, c)
    m.pick_pad(0)
    QTest.mouseMove(tune, c - QPoint(0, 30))
    assert get(2, p.A_TUNE) > 3 and get(0, p.A_TUNE) == 0
    QTest.mouseRelease(tune, LEFT, NONE, c - QPoint(0, 30))
    assert tune.q.index == p.PAD0 + p.A_TUNE and not win.engine.HOLD.any()


def test_fit_a_loop_to_the_tempo(win, tmp_path):
    m = win.model
    m.set_param(p.G_TEMPO, 120)
    write_wav(tmp_path / "boucle.wav", tone(300, 2.1))  # quatre temps à 114 BPM
    win.pads_panel.import_sounds([tmp_path / "boucle.wav"], 0)
    assert "4 temps" in m.fit_to_tempo(0)
    assert 2.1 / 2 ** (m.P[p.PAD0 + p.A_TUNE] / 12) == pytest.approx(2.0, abs=1e-3)


def test_the_example_brings_its_sounds(win):
    win.load_example(DEMOS / "Premières braises.braise")
    m = win.model
    assert [s.name for s in m.pads.sounds if s] == ["Bois", "Murmure", "Montée", "Impact"]
    assert m.song.size == 80 and win.engine.song_mode
    win.engine.seek(47)
    run(win, 0.05)  # le temps que le morceau arrive au moteur
    win.toggle_play()
    run(win, 2.5)
    fired = win.engine.X[p.X_TRIG0 : p.X_TRIG0 + p.N_ROWS]
    assert [r for r in (p.T_BASS, p.T_BASS2, p.T_SYNTH, p.T_SYNTH2, p.T_PADS, p.T_PADS + 3) if not fired[r]] == []


# --- enregistrer ---


def test_hits_land_on_the_nearest_step(win):
    """Un jeu un peu en avance ou en retard tombe sur le bon pas, et ne sonne jamais deux fois."""
    m, rng = win.model, np.random.default_rng(3)
    win.choose_top(1)
    m.set_param(p.G_SWING, 0)
    record(win)
    played = [2, 5, 6, 9, 12, 15]
    plan = [(s + e, s) for s, e in zip(played, rng.uniform(-0.45, 0.45, len(played)), strict=True)]

    def hits():
        return int(win.engine.X[p.X_TRIG0 + 1])

    todo = list(plan)

    def act(now):
        while todo and now >= todo[0][0]:
            key(win, CODES[1], "x")
            key(win, CODES[1], "x", UP)
            todo.pop(0)

    run(win, 16.2 * step(win), act)
    assert row(win, 1) == "".join("x" if s in played else "." for s in range(16))
    assert hits() == len(played)  # à ce passage, seulement les coups de la main
    run(win, 15.6 * step(win))
    assert hits() == 2 * len(played)  # au suivant, le motif les rejoue
    m.undo()
    assert row(win, 1) == "." * 16


def test_recording_makes_up_for_the_sound_card_delay(win):
    win.choose_top(1)
    win.model.set_param(p.G_SWING, 0)
    win.model.latency = 0.06  # un demi-pas : ce qu'on entend est en retard sur ce qui est calculé
    record(win)
    todo = [4.4, 8.4]

    def act(now):
        if todo and now >= todo[0]:
            todo.pop(0)
            key(win, CODES[0], "w")
            key(win, CODES[0], "w", UP)

    run(win, 12 * step(win), act)
    assert row(win, 0) == "....x...x......."


def test_undo_goes_back_one_pass_at_a_time(win):
    win.choose_top(1)
    record(win)
    todo = [1, 3, 16 + 5, 16 + 7]

    def act(now):
        while todo and now >= todo[0]:
            todo.pop(0)
            key(win, CODES[4], "q")
            key(win, CODES[4], "q", UP)

    run(win, 26 * step(win), act)
    assert row(win, 2) == ".x.x.x.x........"
    win.model.undo()
    assert row(win, 2) == ".x.x............"
    win.model.undo()
    assert row(win, 2) == "." * 16


@pytest.mark.parametrize("kind", ["note", "accord", "boucle", "coup"])
def test_long_notes_are_recorded_with_their_length(win, sounds, kind):
    m = win.model
    m.set_param(p.G_SWING, 0)
    if kind == "note":
        m.set_keyboard_track(p.T_BASS2)
        r, code, notes = p.T_BASS2, 0, [36]
    elif kind == "accord":
        m.show_bank(0)
        r, code, notes = p.T_SYNTH2, CODES[12], [57, 60, 64]
    else:
        m.set_param(p.PAD0 + p.PAD_STRIDE + p.A_MODE, p.LOOPED if kind == "boucle" else p.HIT)
        r, code, notes = p.T_PADS + 1, CODES[1], None
    record(win)
    hold(win, code, 3.1, 7.2, 14)
    ties = "".join("o" if v else "." for v in m.PAT[7, r, :16, p.P_TIE])
    if kind == "coup":
        assert row(win, r) == "...x............" and ties == "." * 16
        return
    assert row(win, r) == "...xxxx........." and ties == "...ooo.........."
    if notes:
        assert all(notes_of(m.PAT[7, r, s]) == notes for s in range(3, 7))


def test_repeat_is_heard_and_recorded(win):
    win.choose_top(1)
    tab_repeat = next(
        w for w in win.pads_panel.findChildren(object) if getattr(w, "names", None) == ("Non", "1/4", "1/8", "1/16")
    )
    click(tab_repeat, QPoint(36 * 2 + 10, 11))
    assert win.engine.repeat == 2
    record(win)
    hold(win, CODES[3], 2.5, 10.5, 15)
    r = win.model.pads.live[3][0]
    assert row(win, r) == "....x.x.x.x....."
    assert win.engine.X[p.X_TRIG0 + r] == 4
    win.show_top(0)
    assert win.engine.repeat == 0  # ses boutons sont cachés
    win.show_top(1)
    assert win.engine.repeat == 2


def test_recording_follows_the_pattern_change(win):
    win.choose_top(1)
    record(win)
    todo = [(10, lambda: key(win, 22, "6", mods=Qt.KeyboardModifier.ControlModifier)), (13, "hit"), (18, "hit")]
    win.model.PAT[5] = 0

    def act(now):
        while todo and now >= todo[0][0]:
            _, what = todo.pop(0)
            if what == "hit":
                key(win, CODES[0], "w")
                key(win, CODES[0], "w", UP)
            else:
                what()

    run(win, 22 * step(win), act)
    assert row(win, 0, 7) == ".............x.." and row(win, 0, 5) == "..x............."


def test_nothing_is_recorded_unless_armed_and_playing(win):
    before = win.model.PAT.copy()
    win.choose_top(1)

    def hit():
        return (key(win, CODES[0], "w"), key(win, CODES[0], "w", UP))

    win.toggle_recording()
    hit()  # armé, à l'arrêt
    win.toggle_recording()
    win.toggle_play()
    run(win, 0.5)
    hit()  # en lecture, pas armé
    run(win, 0.5)
    win.set_song_mode(True)
    win.toggle_recording()
    hit()  # le morceau n'enregistre que les boutons
    run(win, 0.5)
    assert np.array_equal(before, win.model.PAT)
    win.set_song_mode(False)
    assert not win.model.recording


def test_mouse_clicks_do_not_leave_drums_repeating(win):
    """Le nom d'une batterie, cliqué pendant que la répétition est armée, ne tourne pas sans fin."""
    win.choose_top(1)
    win.set_repeat(3)
    win.engine.repeat = 1
    win.toggle_play()
    run(win, 0.1)
    win.drums_panel.grid.show()
    win.show_top(0)
    win.engine.repeat = 1
    QApplication.processEvents()
    click(win.drums_panel.grid, QPoint(20, 5 * win.drums_panel.grid.ROW + 15))
    n = win.engine.X[p.X_TRIG0 + 5]
    run(win, 1.0)
    assert win.engine.X[p.X_TRIG0 + 5] == n


def test_a_slow_output_is_announced(win, monkeypatch):
    for latency, warned in ((0.03, False), (0.26, True)):
        said = [("ok", {"device": "Enceinte", "rate": 44100, "latency": latency})]
        monkeypatch.setattr(win.engine, "poll", lambda said=said: said.pop() if said else None)
        win.tick()
        assert ("trop pour jouer sur les pads" in win.message) == warned and win.model.latency == latency


# --- dessin et robustesse ---


@pytest.mark.parametrize("bank", [0, 1])
def test_pad_views_redraw_cleanly(win, sounds, bank):
    m = win.model
    m.show_bank(bank)
    for i, s in ((0, 0), (1, 3), (2, 7), (0, 15)):
        m.set_pad_step(i, s, 1 + i % 2)

    def error(w):
        at = w.mapTo(win, QPoint(0, 0))
        seen = win.screen().grabWindow(win.winId(), at.x(), at.y(), w.width(), w.height())
        whole = win.grab(w.rect().translated(at))  # avec le fond du cadre, que ces vues laissent voir
        return np.abs(pixels(seen) - pixels(whole)).max()

    for s in (0, 1, 7, 8, 15, 0, -1):
        m.X[p.X_AT], m.X[p.X_PATTERN] = s, m.pattern
        win.pads_panel.grid.tick()
        for i in range(2):
            m.X[p.X_TRIG0 + (p.T_PADS if bank else 0) + i] += 1
        win.pads_panel.board.tick()
        for w in (win.pads_panel.grid, win.pads_panel.board):
            for _ in range(50):
                QTest.qWait(10)
                if error(w) <= 3:
                    break
            assert error(w) <= 3, (type(w).__name__, s)


def test_frantic_playing_leaves_nothing_stuck(win, sounds):
    """Des milliers de gestes au hasard : rien ne casse, et tout s'arrête quand on lâche."""
    m, rng = win.model, np.random.default_rng(5)
    for k in range(3):
        m.set_param(p.PAD0 + k * p.PAD_STRIDE + p.A_MODE, k)
    record(win)
    codes = [*KEY_PADS, 17, 5, 16, 4]
    acts = [
        lambda: win.focusNextPrevChild(True),
        lambda: m.show_bank(int(rng.integers(2))),
        lambda: win.show_top(int(rng.integers(2))),
        lambda: win.set_repeat(int(rng.integers(4))),
        m.undo,
        m.redo,
        win.toggle_play,
        win.toggle_recording,
        lambda: win.choose_pattern(int(rng.integers(8))),
        lambda: win.set_song_mode(bool(rng.integers(2))),
        lambda: m.set_param(p.S_VOICES + p.OFF2, int(rng.integers(2))),
        lambda: m.remove_sound(int(rng.integers(3))),
    ]
    for _ in range(1500):
        code = int(rng.choice(codes))
        key(win, code, "x", UP if code in win.keyboard.held else QEvent.Type.KeyPress)
        if rng.random() < 0.15:
            acts[int(rng.integers(len(acts)))]()
        win.engine.run(0.012)
        win.tick()
    win.release_all()
    win.set_repeat(0)
    win.engine.play(False)
    run(win, 0.1)
    assert not (win.engine.mem.held[:, 0] > 0).any() and not m._down and not m._pads_down
    assert np.isfinite(win.engine.run(0.5)).all()
    win.engine.run(8.0)
    assert np.abs(win.engine.run(0.5)).max() < 1e-3
