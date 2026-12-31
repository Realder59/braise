"""Les motifs longs, les réglages d'un pas et les sons des instruments, à la souris et au clavier."""

import pytest
from hands import LEFT, NONE, click, hold, key, knob, record, row, run, step
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from braise import params as p
from braise import sounds

CMD, ALT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
ESC = Qt.Key.Key_Escape


def cell(win, d, s):
    return win.model.PAT[win.model.pattern, d, s]


def tab(win, page):
    """Clique sur une mesure, sur « + » (-1) ou sur « - » (-2)."""
    t = win.step_bar.tabs
    k = [q for _, q in t.cells()].index(page)
    click(t, QPoint(k * t.CELL + 8, 12))


# --- motifs longs ---


def test_a_longer_pattern_repeats_what_was_there(win):
    m, g = win.model, win.drums_panel.grid
    click(g, g.cell(0, 0).center())
    click(g, g.cell(0, 9).center())
    tab(win, -1)
    assert m.pages == 2 and m.page == 1  # on arrive sur la mesure ajoutée
    assert row(win, 0) == "x........x......" * 2 and row(win, 1) == "." * 32
    click(g, g.cell(0, 4).center())  # la colonne 5 de la seconde mesure
    assert row(win, 0) == "x........x......x...x....x......"
    tab(win, 0)
    assert m.page == 0
    click(g, g.cell(0, 4).center())
    assert row(win, 0)[4] == "x" and row(win, 0)[20] == "x"
    tab(win, -1)
    assert m.pages == 3 and m.page == 2 and row(win, 0)[32:] == "x...x....x......"
    tab(win, -2)
    tab(win, -2)
    assert m.pages == 1 and m.page == 0 and row(win, 0) == "x...x....x......"
    m.set_pages(3)
    assert row(win, 0)[16:32] == "x...x....x......" and row(win, 0)[20] == "x"  # rien n'était perdu
    for _ in range(9):
        m.undo()
    assert m.pages == 1 and row(win, 0) == "." * 16


def test_one_row_can_loop_on_its_own(win):
    m, g = win.model, win.drums_panel.grid
    click(g, g.cell(3, 0).center())
    click(g, g.cell(3, 11).center(), ALT)
    assert m.length(3) == 12 and m.pages == 1 and m.length(0) == 16
    click(g, g.cell(3, 14).center())  # après la fin : rien ne se pose
    assert row(win, 3) == "x" + "." * 11 and "recommence avant" in win.status.text()
    n = win.lines[p.T_BASS].notes
    click(n, QPointF(n.KEYS + 6.5 * n._w(), 40), ALT)
    assert m.length(p.T_BASS) == 7
    win.toggle_play()
    seen = set()
    for _ in range(60):
        run(win, step(win))
        seen.add((win.drums_panel.grid.steps[0], win.drums_panel.grid.steps[3], m.cursor(p.T_BASS)))
    assert {a for a, _, _ in seen} == set(range(16)) and {b for _, b, _ in seen} == set(range(12))
    assert {c for _, _, c in seen} == set(range(7)) and len({(a - b) % 16 for a, b, _ in seen}) > 1


def test_the_page_follows_unless_asked_not_to(win):
    m = win.model
    m.set_pages(2)
    m.set_page(0)
    win.toggle_play()
    pages = []
    for _ in range(40):
        run(win, step(win))
        pages.append(m.page)
    assert 0 in pages and 1 in pages
    tab(win, 0)  # choisir une page à la main pendant la lecture arrête de suivre
    assert not m.follow
    for _ in range(40):
        run(win, step(win))
        assert m.page == 0
        assert (m.cursor(0) >= 0) == (int(m.X[p.X_AT]) % 32 < 16)  # la tête n'est montrée que sur sa page


def test_changing_pattern_keeps_the_page_in_range(win):
    m = win.model
    m.set_pages(4)
    m.set_page(3)
    win.choose_pattern(5)
    assert m.page == 0 and m.pages == 1
    m.copy_pattern()
    win.choose_pattern(7)
    m.set_page(3)
    m.paste_pattern()
    assert m.pages == 1 and m.page == 0


# --- régler un pas ---


def test_a_step_gets_its_own_settings(win):
    m, g, bar = win.model, win.drums_panel.grid, win.step_bar
    for s in (0, 4, 8):
        click(g, g.cell(0, s).center())
    assert not bar.fields["chance"].isVisible()
    click(g, g.cell(0, 4).center(), CMD)
    assert m.picked == (0, (4,)) and bar.fields["chance"].isVisible() and row(win, 0) == "x...x...x......."
    bar.fields["chance"].choose(50)
    bar.fields["rolls"].choose(3)
    bar.fields["shift"].choose(-15)
    c = cell(win, 0, 4)
    assert (c[p.P_ODDS], c[p.P_ROLL], c[p.P_SHIFT]) == (50, 3, -15)
    assert not cell(win, 0, 0)[p.P_ODDS :].any() and not cell(win, 0, 8)[p.P_ODDS :].any()
    bar.fields["rolls"].choose(1)
    assert c[p.P_ROLL] == 0  # un seul coup, c'est un pas ordinaire
    m.undo()
    m.undo()
    assert (c[p.P_ODDS], c[p.P_ROLL], c[p.P_SHIFT]) == (50, 3, 0)
    m.plain()
    assert not cell(win, 0, 4)[p.P_ODDS :].any() and cell(win, 0, 4)[p.P_VEL] == 1
    key(win, 53, "\x1b", qt=ESC)
    assert m.picked is None and not bar.fields["chance"].isVisible()


def test_an_empty_step_has_nothing_to_set(win):
    g = win.drums_panel.grid
    click(g, g.cell(0, 4).center(), CMD)
    assert win.model.picked is None and row(win, 0) == "." * 16


def test_dragging_picks_a_run_of_steps(win):
    m, g = win.model, win.drums_panel.grid
    for s in (2, 3, 6):
        click(g, g.cell(5, s).center())
    click(win.step_bar.mode, QPoint(5, 5))
    assert m.picking
    QTest.mousePress(g, LEFT, NONE, g.cell(5, 7).center().toPoint())
    QTest.mouseMove(g, g.cell(5, 1).center().toPoint())
    QTest.mouseRelease(g, LEFT, NONE, g.cell(5, 1).center().toPoint())
    assert m.picked == (5, (2, 3, 6)) and row(win, 5) == "..xx..x........."
    win.step_bar.fields["chance"].choose(102)
    assert [int(cell(win, 5, s)[p.P_ODDS]) for s in (2, 3, 6)] == [102] * 3
    click(win.step_bar.done, QPoint(5, 5))
    assert not m.picking and m.picked is None


def test_a_field_can_be_dragged(win):
    m, g, f = win.model, win.drums_panel.grid, win.step_bar.fields["chance"]
    click(g, g.cell(0, 0).center())
    click(g, g.cell(0, 0).center(), CMD)
    c = f.rect().center()
    QTest.mousePress(f, LEFT, NONE, c)
    QTest.mouseMove(f, c + QPoint(0, 30))
    QTest.mouseRelease(f, LEFT, NONE, c + QPoint(0, 30))
    assert m.extra(p.P_ODDS) == 70  # six crans de 5 % sous « toujours »
    m.undo()
    assert m.extra(p.P_ODDS) == 0


def test_knobs_set_the_picked_step_only(win):
    m, g = win.model, win.lines[p.T_SYNTH].notes
    QApplication.processEvents()

    def at(s):
        return QPointF(g.KEYS + (s + 0.5) * g._w(), g._y(g.bottom + 6) + g.row_h / 2)

    click(g, at(0))
    click(g, at(4))
    before = m.P.copy()
    click(g, at(4), CMD)
    k = knob(win, "synth.cutoff")
    c = k.rect().center()
    QTest.mousePress(k, LEFT, NONE, c)
    QTest.mouseMove(k, c - QPoint(0, 60))
    QTest.mouseRelease(k, LEFT, NONE, c - QPoint(0, 60))
    assert (before == m.P).all() and list(m.locks()) == [p.S_CUT]
    assert k.value > before[p.S_CUT] and not m.engine.HOLD.any()
    other = knob(win, "bass.cutoff")  # un autre instrument se règle comme d'habitude
    other._set(0.9)
    assert m.P[p.B_CUT] != before[p.B_CUT] and list(m.locks()) == [p.S_CUT]
    for i in range(p.S_RES, p.S_RES + 4):
        m.set_param(i, p.PARAMS[i].hi)
    assert len(m.locks()) == p.MAX_LOCKS and f"{p.MAX_LOCKS} réglages au plus" in win.status.text()
    QTest.mouseDClick(k, LEFT, NONE, c)
    assert p.S_CUT not in m.locks() and m.P[p.S_CUT] == before[p.S_CUT]
    m.unpick()
    assert k.value == before[p.S_CUT]
    k._set(0.2)
    assert m.P[p.S_CUT] != before[p.S_CUT]


def test_a_chip_removes_one_setting(win):
    m, g, chips = win.model, win.drums_panel.grid, win.step_bar.locks
    click(g, g.cell(0, 0).center())
    click(g, g.cell(0, 0).center(), CMD)
    m.set_param(p.DRUM0 + p.D_TUNE, 5)
    m.set_param(p.DRUM0 + p.D_DECAY, 0.9)
    QApplication.processEvents()
    first, second = chips.chips()
    assert first[2].startswith("Accord +5") and second[0].right() <= chips.width()
    click(chips, first[0].center())
    assert list(m.locks()) == [p.DRUM0 + p.D_DECAY]
    m.undo()
    assert len(m.locks()) == 2 and m.picked == (0, (0,))


def test_removing_a_step_forgets_its_settings(win):
    m, g = win.model, win.drums_panel.grid
    click(g, g.cell(0, 3).center())
    click(g, g.cell(0, 3).center(), CMD)
    win.step_bar.fields["rolls"].choose(4)
    m.unpick()
    click(g, g.cell(0, 3).center())
    assert not cell(win, 0, 3).any()
    click(g, g.cell(0, 3).center())
    assert cell(win, 0, 3)[p.P_ROLL] == 0


def test_undo_restores_a_picked_step_that_vanished(win):
    m, g = win.model, win.drums_panel.grid
    click(g, g.cell(0, 3).center())
    click(g, g.cell(0, 3).center(), CMD)
    m.undo()
    assert m.picked is None and row(win, 0) == "." * 16
    m.redo()
    assert row(win, 0) == "...x............"


def test_pad_steps_can_be_set_too(win):
    m, g = win.model, win.pads_panel.grid
    win.choose_top(1)
    QApplication.processEvents()
    click(g, g.cell(5, 2).center())
    r = m.pads.live[5][0]
    click(g, g.cell(5, 2).center(), CMD)
    assert m.picked == (r, (2,))
    win.step_bar.fields["rolls"].choose(2)
    assert m.PAT[7, r, 2, p.P_ROLL] == 2
    click(g, g.cell(5, 7).center(), ALT)
    assert m.length(r) == 8


# --- enregistrer dans un motif long ---


def test_recording_fills_every_bar(win):
    m = win.model
    m.set_pages(2)
    m.set_param(p.G_SWING, 0)
    m.set_keyboard_track(p.T_BASS2)
    record(win)
    hold(win, 0, 19.1, 20.2, 24)
    assert row(win, p.T_BASS2).index("x") == 19
    assert m.PAT[7, p.T_BASS2, 3, p.P_VEL] == 0


def test_recording_can_keep_the_exact_timing(win):
    m = win.model
    m.set_param(p.G_SWING, 0)
    m.set_keyboard_track(p.T_BASS2)
    m.loose = True
    record(win)
    hold(win, 0, 4.3, 5.0, 8)
    assert m.PAT[7, p.T_BASS2, 4, p.P_VEL] and 20 <= m.PAT[7, p.T_BASS2, 4, p.P_SHIFT] <= 45
    m.loose = False
    hold(win, 0, win.engine.clock + 4.3, win.engine.clock + 5, 8)
    assert (m.PAT[7, p.T_BASS2, :16, p.P_SHIFT] != 0).sum() == 1


def test_undo_stays_light(win):
    m = win.model
    for _ in range(30):
        m.checkpoint()
    assert max(len(s[1]) for s in m._undo) < 30_000 < m.PAT.nbytes


# --- sons ---


def test_choosing_a_sound(win):
    m = win.model
    from braise.ui.sounds_view import SoundButton

    b = win.lines[p.T_BASS2].findChild(SoundButton)
    before = m.P.copy()
    menu = b.menu()
    names = [a.data() for a in menu.actions() if a.data()]
    assert names == list(sounds.FACTORY["basse"])
    b.listen("Râpeuse")
    assert (before != m.P).any()
    b.listen(None)
    assert (before == m.P).all()  # survoler ne change rien pour de bon
    b.listen("Ronde")
    b.choose("Gronde")
    assert sounds.plays(m.P, p.T_BASS2, sounds.factory("basse", "Gronde")) and b.said == ("Gronde", True)
    assert (m.P[p.B_WAVE : p.B_LEVEL + 1] == before[p.B_WAVE : p.B_LEVEL + 1]).all()  # l'autre basse n'a pas bougé
    knob(win, "bass2.cutoff")._set(0.99)
    assert b.said == ("Gronde", False)
    m.undo()
    assert (before == m.P).all()
    menu.close()


def test_keeping_replacing_and_throwing_away_a_sound(win, monkeypatch):
    from braise.ui import sounds_view

    m, b = win.model, win.lines[p.T_SYNTH].findChild(sounds_view.SoundButton)
    m.set_param(p.S_CUT, 1234)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("  Ma/nappe ", True))
    b.keep()
    (name,) = sounds.saved("synthe")
    assert "/" not in name and b.said == (name, True)
    m.set_param(p.S_CUT, 400)
    sure = []
    monkeypatch.setattr(sounds_view, "sure", lambda *a: sure.append(a) or False)
    b.keep()  # on refuse de remplacer
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (name.upper(), True))
    b.keep()  # pour le disque, c'est le même nom
    assert len(sure) == 2 and all(name in question for _, question, _ in sure)
    other = win.lines[p.T_SYNTH2].findChild(sounds_view.SoundButton)
    other.choose(name)
    assert m.P[p.S_CUT + p.OFF2] == pytest.approx(1234, rel=1e-3) and m.P[p.S_CUT] == pytest.approx(400)
    monkeypatch.setattr(sounds_view, "sure", lambda *a: True)
    thrown = []
    monkeypatch.setattr(sounds_view.QFile, "moveToTrash", lambda path: thrown.append(path) or True)
    b.throw_away(name)
    assert thrown == [str(sounds.path_of("synthe", name))]


def test_an_unreadable_sound_changes_nothing(win, monkeypatch):
    from braise.ui.sounds_view import SoundButton

    b, m = win.drums_panel.findChild(SoundButton), win.model
    m.save_sound(0, "Abîmé")
    sounds.path_of("batterie", "Abîmé").write_text("{")
    before, said = m.P.copy(), []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[-1]))
    b.listen("Abîmé")
    b.stop_listening()
    b.choose("Abîmé")
    assert len(said) == 1 and (before == m.P).all()


def test_a_kit_of_pads_travels_between_projects(win, tmp_path):
    from test_parts import tone

    from braise.engine import write_wav

    m = win.model
    write_wav(tmp_path / "grave.wav", tone(100, 0.3))
    win.choose_top(1)
    win.pads_panel.import_sounds([tmp_path / "grave.wav"], 2)
    m.set_param(p.PAD0 + 2 * p.PAD_STRIDE + p.A_TUNE, 7)
    m.save_sound(p.T_PADS, "Coffre")
    m.remove_sound(2)
    m.set_param(p.PAD0 + 2 * p.PAD_STRIDE + p.A_TUNE, 0)
    assert m.pads.sounds[2] is None
    m.use_sound(p.T_PADS, "Coffre")
    assert m.pads.sounds[2] is not None and m.P[p.PAD0 + 2 * p.PAD_STRIDE + p.A_TUNE] == 7


def test_long_patterns_are_exported_whole(win, tmp_path):
    m = win.model
    m.set_pages(3)
    assert win._loop_bars() == 6
    m.set_pages(1)
    assert win._loop_bars() == 4


def test_project_file_keeps_everything(win, tmp_path):
    m, g = win.model, win.drums_panel.grid
    m.set_pages(2)
    m.set_page(1)
    click(g, g.cell(0, 3).center())
    click(g, g.cell(0, 3).center(), CMD)
    win.step_bar.fields["chance"].choose(25)
    m.set_param(p.DRUM0 + p.D_TUNE, 5)
    saved = m.PAT.copy()
    path = tmp_path / "long.braise"
    win.path = path
    assert win.save()
    m.PAT[:] = 0
    win.open_path(path)
    assert (saved == m.PAT).all() and m.page == 0 and m.picked is None
