"""Les accords, à la souris et au clavier de l'ordinateur."""

import numpy as np
import pytest
from hands import LEFT, NONE, events, key
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu

from braise import params as p
from braise.project import notes_of
from braise.ui.grids import CHORDS
from braise.ui.keymap import KEY_NOTES
from braise.ui.knobs import Choice

SHIFT = Qt.KeyboardModifier.ShiftModifier


@pytest.fixture
def win(mute_win):
    return mute_win


class Hand:
    """La souris sur la grille du synthé, dans un motif vide."""

    def __init__(self, win, poly=True):
        self.win, self.g = win, win.lines[p.T_SYNTH].notes
        win.choose_pattern(6)
        win.model.clear_pattern()
        if poly:
            win.model.set_param(p.S_VOICES, 1)
        self.g.frame()
        self.low = self.g.bottom + 2

    def at(self, s, note):
        g = self.g
        return QPointF(g.KEYS + (s + 0.5) * g._w(), g._y(note) + g.row_h / 2).toPoint()

    def lane(self, s, i):
        g = self.g
        return QPointF(g.KEYS + (s + 0.5) * g._w(), g.rows * g.row_h + 4 + (i + 0.5) * g.LANE).toPoint()

    def click(self, s, note):
        QTest.mouseClick(self.g, LEFT, NONE, self.at(s, note))

    def drag(self, a, b, mods=NONE):
        QTest.mousePress(self.g, LEFT, mods, a)
        QTest.mouseMove(self.g, b)
        QTest.mouseRelease(self.g, LEFT, mods, b)

    def notes(self, s):
        return notes_of(self.win.model.steps(p.T_SYNTH)[s])


def test_clicks_build_and_take_apart_a_chord(win):
    h = Hand(win)
    n = h.low
    for d in (7, 0, 3):
        h.click(2, n + d)
    assert h.notes(2) == [n, n + 3, n + 7]
    h.click(2, n + 10)
    h.click(2, n + 12)  # une cinquième note : refusée
    assert h.notes(2) == [n, n + 3, n + 7, n + 10]
    h.click(2, n)
    h.click(2, n + 10)
    assert h.notes(2) == [n + 3, n + 7]
    h.click(2, n + 3)
    h.click(2, n + 7)
    assert h.notes(2) == []
    win.model.undo()
    assert h.notes(2) == [n + 7]


def test_everything_heard_is_released(win):
    h = Hand(win)
    for d in (0, 3, 7):
        h.click(1, h.low + d)
    h.drag(h.at(1, h.low), h.at(1, h.low + 5))
    h.drag(h.at(1, h.low + 5), h.at(1, h.low + 6), SHIFT)
    down = set()
    for track, note, vel in events(win):
        (down.add if vel else down.discard)((track, note))
    assert not down and not h.g.heard


def test_drag_one_note_or_the_whole_chord(win):
    h = Hand(win)
    n = h.low
    for d in (0, 3, 7):
        h.click(4, n + d)
    h.drag(h.at(4, n + 3), h.at(4, n + 4))
    assert h.notes(4) == [n, n + 4, n + 7]
    h.drag(h.at(4, n), h.at(4, n + 4))  # sur une note déjà prise : rien ne se perd
    assert len(h.notes(4)) == 3
    before = h.notes(4)
    h.drag(h.at(4, before[0]), h.at(4, before[0] + 2), SHIFT)
    assert h.notes(4) == [k + 2 for k in before]
    win.model.undo()
    assert h.notes(4) == before
    top = h.g.bottom + h.g.rows - 1
    h.drag(h.at(4, before[0]), h.at(4, top), SHIFT)  # l'accord s'arrête au bord, sans se déformer
    assert np.diff(h.notes(4)).tolist() == np.diff(before).tolist() and h.notes(4)[-1] <= h.g.hi


def test_menu_places_a_chord(win):
    h = Hand(win)
    for name, shape in CHORDS.items():
        h.g.place_chord(3, 57, name)
        assert h.notes(3) == sorted(57 + d for d in shape)
    h.g.place_chord(5, h.g.hi, "Mineur 7")
    assert len(h.notes(5)) == 4 and h.notes(5)[-1] <= h.g.hi
    QTest.mouseClick(h.g, Qt.MouseButton.RightButton, NONE, h.at(8, h.low))
    menu = h.g.findChild(QMenu)
    assert menu and [a.text() for a in menu.actions() if not a.isSeparator()] == list(CHORDS)
    menu.actions()[1].trigger()
    menu.close()
    assert h.notes(8) == [h.low, h.low + 3, h.low + 7]


def test_right_click_in_mono_changes_nothing(win):
    h = Hand(win, poly=False)
    hints = []
    win.model.hint.connect(hints.append)
    QTest.mouseClick(h.g, Qt.MouseButton.RightButton, NONE, h.at(8, h.low))
    assert h.notes(8) == [] and "Poly" in hints[-1]
    h.click(2, h.low)
    h.click(2, h.low + 5)
    assert h.notes(2) == [h.low + 5]  # en Mono, une note remplace l'autre


def test_dragging_the_tie_lane_holds_the_chord(win):
    h = Hand(win)
    h.g.place_chord(0, 57, "Mineur")
    h.drag(h.lane(0, 1), h.lane(9, 1))  # d'un seul geste vif
    cells = win.model.steps(p.T_SYNTH)
    assert all(h.notes(s) == [57, 60, 64] for s in range(10)) and cells[:10, p.P_TIE].all()
    assert h.notes(10) == []
    h.g.place_chord(12, 60, "Majeur")
    h.drag(h.lane(9, 1), h.lane(12, 1))  # déjà liée : ce geste délie, sans rien ajouter
    assert h.notes(10) == [] and not cells[9, p.P_TIE] and not cells[12, p.P_TIE]


def test_computer_keyboard_plays_chords(win):
    Hand(win)
    win.model.set_keyboard_track(p.T_SYNTH)
    codes, before = list(KEY_NOTES)[:3], len(events(win))
    for c in codes:
        key(win, c, "x")
    for c in codes:
        key(win, c, "x", QEvent.Type.KeyRelease)
    sent = events(win)[before:]
    assert [v for _, _, v in sent] == [1, 1, 1, 0, 0, 0] and {t for t, _, _ in sent} == {p.T_SYNTH}
    assert [n for _, n, _ in sent[:3]] == [n for _, n, _ in sent[3:]]


def test_random_makes_chords_in_poly_only(win):
    h = Hand(win)
    win.model.random_tracks((p.T_SYNTH,))
    assert max(len(h.notes(s)) for s in range(16)) >= 3
    win.model.set_param(p.S_VOICES, 0)
    win.model.random_tracks((p.T_SYNTH,))
    assert max(len(h.notes(s)) for s in range(16)) == 1


def test_grid_follows_the_voice_choice(win):
    h = Hand(win)
    h.g.place_chord(3, 57, "Mineur 7")
    chord = h.g.grab().toImage()
    choice = next(c for c in win.findChildren(Choice) if c.q.index == p.S_VOICES)
    QTest.mouseClick(choice, LEFT, NONE, choice._cells()[0].center().toPoint())
    assert not win.model.poly(p.T_SYNTH) and h.g.grab().toImage() != chord
    assert h.notes(3) == [57, 60, 64, 67]  # muettes, mais gardées
