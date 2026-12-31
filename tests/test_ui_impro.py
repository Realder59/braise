"""Garder l'impro depuis la fenêtre : le bouton, les menus, et le morceau qui se range sans rien déranger."""

import pytest
from hands import LEFT, NONE, RIGHT, click, run, until
from PySide6.QtCore import QPoint
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from braise import params as p
from braise import project, shelf
from braise.ui import impro_view
from braise.ui.panels import LIVE, SONG

BAR = 240 / 124


@pytest.fixture
def jam(on_stage):
    """Deux mesures jouées en vue Live, la seconde sans kick."""
    win = on_stage
    win.model.P[p.G_TEMPO] = 124
    win.toggle_play()
    run(win, BAR - 0.05)
    win.model.cut({0: True}, later=False)
    run(win, BAR + 0.15)
    return win


def kept(win):
    until(lambda: not win.impros.busy)
    return sorted(f.name for f in (shelf.home() / "Impros").glob("*"))


def test_the_button_writes_a_song_and_disturbs_nothing(jam):
    before, owner = jam.model.snapshot(), jam.model.owner
    assert jam.keep_button.said == "2 mes., 0:04"
    click(jam.keep_button, jam.keep_button.rect().center())
    (name,) = kept(jam)
    assert name.startswith("Impro 20") and name.endswith(".braise")
    assert jam.engine.playing and jam.view == LIVE and jam.model.owner is owner and jam.path is None
    assert (before[0] == jam.model.P).all() and "2 mesures, 0:04" in jam.status.text()
    _, _, song, _ = project.load(shelf.home() / "Impros" / name)
    assert song.size == 2 and song.mute[:2, 0].tolist() == [False, True]
    jam.impros.keep()
    assert len(kept(jam)) == 2  # la même minute : rien n'est écrasé


def test_the_kept_song_opens_and_plays(jam):
    jam.impros.open_last()
    assert "Aucune impro" in jam.status.text() and jam.path is None
    jam.impros.keep()
    kept(jam)
    jam.toggle_play()
    jam.impros.open_last()
    assert jam.view == SONG and jam.path == jam.impros.last and jam.model.song.size == 2
    assert jam.keep_button.isHidden()
    jam.menuBar().actions()[0].menu().aboutToShow.emit()
    groups = [a.text() for a in jam.menus.mine.actions() if a.menu()]
    assert groups == ["Impros"]


def test_earlier_passages_stay_within_reach(jam):
    jam.toggle_play()
    run(jam, 0.1)
    jam.toggle_play()
    run(jam, 3 * BAR + 0.1)
    menu = QMenu()
    jam.impros.fill(menu)
    names = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert len(names) == 2 and names[0] == "Tout le passage   (3 mesures, 0:06)" and "(2 mesures, 0:04)" in names[1]
    menu.actions()[-1].trigger()
    (name,) = kept(jam)
    assert project.load(shelf.home() / "Impros" / name)[2].size == 2


def test_the_right_button_only_opens_the_choices(jam):
    QTest.mouseClick(jam.keep_button, RIGHT, NONE, QPoint(5, 5))
    assert not jam.impros.busy and not (shelf.home() / "Impros").exists()


def test_the_choices_open_under_the_button(jam):
    at = QPoint(5, 5)
    ask = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, at, jam.keep_button.mapToGlobal(at))
    QApplication.sendEvent(jam.keep_button, ask)
    menu = QApplication.activePopupWidget()
    assert [a.text() for a in menu.actions()] == ["Tout le passage   (2 mesures, 0:04)"]
    menu.close()


def test_nothing_played_nothing_kept(win):
    win.set_view(LIVE)
    QTest.mouseClick(win.keep_button, LEFT, NONE, QPoint(5, 5))
    assert "joue au moins une mesure" in win.status.text() and not win.impros.busy
    menu = QMenu()
    win.impros.fill(menu)
    assert [a.isEnabled() for a in menu.actions()] == [False]


def test_a_full_disk_says_so(jam, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: asked.append(a[2]))
    with monkeypatch.context() as full:
        full.setattr(project, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disque plein")))
        jam.impros.keep()
        until(lambda: not jam.impros.busy)
    assert len(asked) == 1 and jam.impros.last is None and not jam.exports


def test_the_last_minutes_start_a_phrase(jam):
    passage = jam.impros.memory.latest()
    passage.steps *= 100  # plus de deux cents mesures
    bars = impro_view.last_minutes(passage, 2)
    assert (passage.bars - bars) % 4 == 0 and 62 <= bars < 66
    assert impro_view.last_minutes(passage, 60) == passage.bars


# --- les motifs d'au-delà ---
def test_the_last_groups_only_show_when_they_are_used(win):
    m = win.model
    m.show_group(-1)
    assert m.group == 3 and m.groups() == 4 and list(win.groups.shown()) == [0, 1, 2, 3]
    m.PAT[40, 0, 0, p.P_VEL] = 1
    m.show_group(m.group + 1)
    assert m.group == 4 and m.groups() == 8 and list(win.groups.shown()) == [4, 5, 6, 7]
    click(win.groups, win.groups.rect_of(5).center())
    assert m.group == 5
    click(win.groups, QPoint(win.groups.width() - 4, 20))
    assert m.group == 1
    win.groups.grab()
