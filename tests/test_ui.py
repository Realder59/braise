"""L'interface, manipulée à la souris et au clavier sans écran ni sortie audio."""

import wave

import numpy as np
import pytest
from hands import LEFT, NONE, RIGHT, SHIFT, events, key, knob, pixels
from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from braise import params as p
from braise.engine import Engine
from braise.ui.knobs import Knob
from braise.ui.main import Window


@pytest.fixture
def win(mute_win):
    return mute_win


def value(win, key):
    return float(win.model.P[p.BY_KEY[key].index])


def test_every_setting_has_a_control(win):
    """Aucun réglage oublié : chacun est à l'écran, une seule fois hors de la vue Live et de la table de mixage."""
    from braise.ui.buttons import TrackMute
    from braise.ui.knobs import Choice, Number

    pads = {w for w, _ in win.pads_panel.knobs}
    seen = [
        k.q.index
        for t in (Knob, Choice, Number)
        for k in win.findChildren(t)
        if k not in pads and not win.live.isAncestorOf(k) and not win.mixer.isAncestorOf(k)
    ]
    seen += [
        k.q.index
        for k in win.mixer.findChildren(Knob)
        if p.MIX0 <= k.q.index < p.RACK0 or k.q.index in (p.F_COMP, p.F_PHRATE)
    ]
    for t in range(p.N_TRACKS):  # la suite de la tranche se montre une piste à la fois
        win.mixer.show_track(t)
        seen += [k.q.index for k in win.mixer.knobs.values()]
    for i in range(p.N_PADS):  # les mêmes boutons servent aux seize pads
        win.model.pick_pad(i)
        seen += [w.q.index for w in pads]
    assert len(win.menus.engines) == len(p.PARAMS[p.G_FINE].choices)
    seen.append(p.G_FINE)  # le moteur se choisit dans le menu Morceau
    seen += [p.MACRO0 + k for k in range(p.N_MACROS)]  # les macros n'existent qu'en vue Live
    seen += range(
        p.ST_STUTTER, p.ST_END
    )  # la scène se joue en vue Live, et ses mouvements se dessinent dans un morceau
    seen += [
        p.KEY_TONIC,
        p.KEY_SCALE,
        *range(p.G_FOLLOW, p.G_FOLLOW + 4),
    ]  # la tonalité et qui suit le sol : en vue Live
    seen = [i for i in seen if not any(p.S_MACHINE <= i - p.offset(t) <= p.S_END for t in p.SYNTHS)]
    # voir test_ui_machines
    seen += [i for t in p.SYNTHS for i in range(p.S_MACHINE + p.offset(t), p.S_END + 1 + p.offset(t))]
    seen += [t.index for t in win.findChildren(TrackMute) if not win.mixer.isAncestorOf(t)] + [
        p.MUTE0 + d for d in range(p.N_DRUMS)
    ]
    assert sorted(seen) == list(range(p.N_PARAMS))


def test_knob_drag_reset_and_undo(win):
    k, before = knob(win, "synth.cutoff"), value(win, "synth.cutoff")
    c = k.rect().center()
    QTest.mousePress(k, LEFT, NONE, c)
    QTest.mouseMove(k, c - QPoint(0, 40))
    QTest.mouseRelease(k, LEFT, NONE, c - QPoint(0, 40))
    assert value(win, "synth.cutoff") > before * 2
    win.model.undo()
    assert value(win, "synth.cutoff") == before
    win.model.redo()
    assert value(win, "synth.cutoff") > before
    QTest.mouseDClick(k, LEFT, NONE, c)
    assert value(win, "synth.cutoff") == pytest.approx(p.BY_KEY["synth.cutoff"].default)


def test_drum_steps(win):
    win.choose_pattern(5)
    at = win.drums_panel.grid.cell(2, 3).center().toPoint()

    def vel(s=3):
        return int(win.model.PAT[5, 2, s, p.P_VEL])

    QTest.mouseClick(win.drums_panel.grid, LEFT, NONE, at)
    assert vel() == 1
    QTest.mouseClick(win.drums_panel.grid, LEFT, SHIFT, at)
    assert vel() == 2
    QTest.mouseClick(win.drums_panel.grid, LEFT, NONE, at)
    assert vel() == 0
    QTest.mouseClick(win.drums_panel.grid, RIGHT, NONE, at)
    assert vel() == 2
    QTest.mousePress(win.drums_panel.grid, LEFT, NONE, win.drums_panel.grid.cell(2, 8).center().toPoint())
    for s in range(9, 13):
        QTest.mouseMove(win.drums_panel.grid, win.drums_panel.grid.cell(2, s).center().toPoint())
    QTest.mouseRelease(win.drums_panel.grid, LEFT, NONE, win.drums_panel.grid.cell(2, 12).center().toPoint())
    assert [vel(s) for s in range(7, 14)] == [0, 1, 1, 1, 1, 1, 0]


def test_notes_accent_and_tie(win):
    win.choose_pattern(6)
    g = win.lines[p.T_SYNTH].notes

    def x(s):
        return g.KEYS + (s + 0.5) * g._w()

    def at(s, note):
        return QPointF(x(s), g._y(note) + g.row_h / 2).toPoint()

    def lane(s, i):
        return QPointF(x(s), g.rows * g.row_h + 4 + (i + 0.5) * g.LANE).toPoint()

    def cell(s):
        return tuple(int(v) for v in win.model.PAT[6, p.T_SYNTH, s, :3])

    note = g.bottom + 6
    QTest.mouseClick(g, LEFT, NONE, at(4, note))
    assert cell(4) == (1, note, 0)
    assert events(win)[-2:] == [(p.T_SYNTH, note, 1), (p.T_SYNTH, note, 0)]  # entendue puis relâchée
    QTest.mouseClick(g, LEFT, NONE, lane(4, 0))
    QTest.mouseClick(g, LEFT, NONE, lane(4, 1))
    assert cell(4) == (2, note, 1)
    QTest.mousePress(g, LEFT, NONE, at(4, note))
    QTest.mouseMove(g, at(4, note + 3))
    QTest.mouseRelease(g, LEFT, NONE, at(4, note + 3))
    assert cell(4) == (2, note + 3, 1)
    QTest.mouseClick(g, LEFT, NONE, at(4, note + 3))
    assert cell(4)[0] == 0
    QTest.mouseClick(g, LEFT, NONE, lane(9, 0))
    assert cell(9)[0] == 0  # pas d'accent sur un silence


def test_all_demo_notes_are_in_view(win):
    for size in ((1180, 770), (1320, 840), (1700, 1000)):
        win.resize(*size)
        QApplication.processEvents()
        for i in range(4):
            win.choose_pattern(i)
            for g in (win.lines[p.T_BASS].notes, win.lines[p.T_SYNTH].notes):
                for vel, note, *_ in win.model.steps(g.track):
                    assert not vel or 0 <= g._y(int(note)) < g.rows * g.row_h


def test_partial_redraw_leaves_no_trace(win):
    """La tête de lecture ne redessine que ses colonnes : l'image doit rester celle d'un dessin complet."""
    win.timer.stop()  # sinon la fenêtre déplace elle aussi la tête de lecture
    win.choose_pattern(2)
    grids = (win.drums_panel.grid, win.lines[p.T_BASS].notes, win.lines[p.T_SYNTH].notes)

    def error(g):
        at = g.mapTo(win, QPoint(0, 0))
        seen = win.screen().grabWindow(win.winId(), at.x(), at.y(), g.width(), g.height())
        return np.abs(pixels(seen) - pixels(g.grab())).max()

    for step in (0, 1, 5, 6, 7, 15, 0, 3, -1):
        win.model.X[p.X_TRIG0 + step % p.N_DRUMS] += 1
        win.model.X[p.X_AT], win.model.X[p.X_PATTERN] = step, 2
        for g in grids:
            g.tick()
        for g in grids:
            # Qt repeint un peu plus tard, on l'attend ; une trace oubliée, elle, ne partirait jamais.
            # Deux ou trois niveaux d'écart sur 255 au bord d'une colonne : l'arrondi, invisible.
            for _ in range(50):
                QTest.qWait(10)
                if error(g) <= 3:
                    break
            assert error(g) <= 3, (type(g).__name__, step)


@pytest.mark.parametrize(
    "song, deck, top, bank",
    [
        (False, 0, 0, 0),
        (True, 0, 0, 0),
        (True, 1, 0, 0),
        (False, 0, 1, 0),
        (False, 0, 1, 1),
        (True, 1, 1, 0),
        (True, 1, 1, 1),
    ],
)
def test_nothing_is_cut_at_the_smallest_size(win, song, deck, top, bank):
    win.deck = deck
    win.show_top(top)
    win.model.show_bank(bank)
    win.model.set_live_pad(0, p.T_SYNTH2, (57, 60, 64))  # l'éditeur le plus rempli
    win.set_song_mode(song)
    win.resize(win.minimumSize())
    QApplication.processEvents()
    assert win.size() == win.minimumSize()
    root = win.centralWidget()
    for w in root.findChildren(object):
        if hasattr(w, "mapTo") and w.isVisible():
            r = w.rect().translated(w.mapTo(root, QPoint(0, 0)))
            assert root.rect().contains(r), (type(w).__name__, r)
            box = w.parentWidget().rect()
            assert box.contains(w.geometry()), (type(w).__name__, w.geometry(), box)


def test_keyboard(win):
    key(win, 0, " ", qt=Qt.Key.Key_Space)
    assert win.engine.playing
    key(win, 0, " ", qt=Qt.Key.Key_Space)
    assert not win.engine.playing
    key(win, 20, '"')
    assert win.model.pattern == 2
    key(win, 0, "q")
    key(win, 0, "q", QEvent.Type.KeyRelease)
    assert events(win) == [(p.T_SYNTH, 60, 1), (p.T_SYNTH, 60, 0)]
    win.focusNextPrevChild(True)
    assert win.model.keyboard_track == p.T_PADS and win.pads_panel.isVisible()
    win.focusNextPrevChild(True)
    key(win, 7, "x")
    key(win, 14, "e")
    assert events(win)[-1] == (p.T_BASS, 36 + 3 + 12, 1)
    win.release_all()
    assert events(win)[-1] == (p.T_BASS, 36 + 3 + 12, 0)


def test_copy_paste_random_clear(win):
    m = win.model
    win.choose_pattern(1)
    m.copy_pattern()
    win.choose_pattern(7)
    m.paste_pattern()
    assert np.array_equal(m.PAT[1], m.PAT[7])
    m.clear_tracks(range(p.N_DRUMS))
    assert not m.PAT[7, : p.N_DRUMS, :, p.P_VEL].any() and m.PAT[7, p.T_BASS, :, p.P_VEL].any()
    m.random_tracks((p.T_SYNTH,))
    m.undo()
    assert np.array_equal(m.PAT[1, p.T_SYNTH], m.PAT[7, p.T_SYNTH])


def test_session_comes_back(win, tmp_path):
    win.model.set_param(p.G_TEMPO, 97)
    win._autosave()
    again = Window(Engine(), session=win.session)
    assert again.model.P[p.G_TEMPO] == 97
    again.close()


def test_damaged_session_is_kept_aside(app, tmp_path):
    f = tmp_path / "session.braise"
    f.write_text("{abîmé")
    w = Window(Engine(), session=f)
    assert (tmp_path / "session.illisible").read_text() == "{abîmé"
    assert w.model.P[p.G_TEMPO] == 126
    w.close()


def test_save_open_and_export(win, tmp_path):
    win.path = tmp_path / "essai.braise"
    win.model.set_param(p.S_CUT, 1234)
    assert win.isWindowModified() and win.save() and not win.isWindowModified()
    win.load_demo()
    assert win.path is None
    win.open_path(tmp_path / "essai.braise")
    assert value(win, "synth.cutoff") == pytest.approx(1234)
    done = []
    win.exported.connect(lambda path, error: done.append(error))
    win.choose_pattern(1)
    win.export_to(tmp_path / "x.wav")
    loop = QEventLoop()  # QTest.qWait garderait Python pour lui et bloquerait le calcul
    win.exported.connect(loop.quit)
    QTimer.singleShot(20000, loop.quit)
    if not done:
        loop.exec()
    assert done == [""]
    with wave.open(str(tmp_path / "x.wav")) as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (2, 3, 48000)
        raw = np.frombuffer(f.readframes(f.getnframes()), np.uint8).reshape(-1, 3)
        assert abs(f.getnframes() / 48000 - (4 * 240 / 126 + 2.5)) < 0.01
        peak = np.abs(raw[:, 2].astype(np.int8)).max() / 128
        assert 0.4 < peak < 1.0
