"""« Mes morceaux » : le dossier, le menu qui le relit, et où s'enregistrent les projets."""

import shutil

import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox

from braise import project, shelf
from braise.places import DEMOS
from braise.ui import menus


@pytest.fixture
def mine(tmp_path):
    """Un dossier avec deux morceaux, un sous-dossier, et de quoi se tromper."""
    folder = tmp_path / "Ailleurs"
    (folder / "Variantes").mkdir(parents=True)
    (folder / "Vide").mkdir()
    for name in ("b & b", "Été", "._b & b", "Variantes/ancien"):
        shutil.copy(DEMOS / "Premières braises.braise", folder / f"{name}.braise")
    (folder / "notes.txt").write_text("rien")
    (folder / "faux.braise").mkdir()
    return folder


def lines(menu):
    """Ce que montre un menu, de haut en bas ; un sous-menu devient une liste."""
    return [lines(a.menu()) if a.menu() else a.text() for a in menu.actions() if not a.isSeparator()]


def fill(win):
    win.menuBar().actions()[0].menu().aboutToShow.emit()
    return win.menus.mine


def test_only_projects_are_found_and_one_level_deep(mine, tmp_path):
    found = shelf.songs(mine)
    assert {group: [f.stem for f in paths] for group, paths in found.items()} == {
        "": ["b & b", "Été"],
        "Variantes": ["ancien"],
    }
    assert shelf.songs(tmp_path / "absent") == {"": []}
    for name in ("Mistral", "Mécanique"):
        shutil.copy(mine / "Été.braise", mine / f"{name}.braise")
    assert [f.stem for f in shelf.songs(mine)[""]] == ["b & b", "Été", "Mécanique", "Mistral"]


def test_the_folder_is_remembered_and_a_damaged_note_is_not_a_problem(tmp_path):
    note = tmp_path / "s" / "projets.txt"
    assert shelf.chosen(note) == shelf.chosen(None) == shelf.home()
    shelf.choose(note, tmp_path / "Été")
    assert shelf.chosen(note) == tmp_path / "Été"
    for text in (b"", b"relatif/ici", b"\xff\xfe\x00"):
        note.write_bytes(text)
        assert shelf.chosen(note) == shelf.home()


def test_an_unreachable_folder_gives_way_to_the_first_one(tmp_path):
    (tmp_path / "fichier").write_text("pas un dossier")
    assert shelf.ready(tmp_path / "fichier" / "dedans") == shelf.home() and shelf.home().is_dir()


def test_the_menu_reads_the_folder_again_each_time(mute_win, mine):
    end = ["Choisir le dossier de mes morceaux...", "Montrer dans le Finder"]
    assert lines(fill(mute_win)) == ["Aucun morceau dans Projets", *end]
    shelf.choose(mute_win.shelf, mine)
    assert lines(fill(mute_win)) == ["b && b", "Été", ["ancien"], *end]
    (mine / "Été.braise").unlink()
    assert lines(fill(mute_win)) == ["b && b", ["ancien"], *end]


def test_a_song_of_mine_opens_ready_to_play_and_saves_in_place(mute_win, mine):
    shelf.choose(mute_win.shelf, mine)
    fill(mute_win).actions()[0].trigger()
    path = mine / "b & b.braise"
    assert mute_win.path == path and mute_win.engine.song_mode and not mute_win.isWindowModified()
    mute_win.model.checkpoint()
    mute_win.model.set_param(menus.p.G_TEMPO, 151)
    assert mute_win.save() and project.load(path)[0][menus.p.G_TEMPO] == 151


def test_a_damaged_song_changes_nothing(mute_win, mine, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    (mine / "b & b.braise").write_text("abîmé")
    before = mute_win.model.owner
    mute_win.open_mine(mine / "b & b.braise")
    assert len(said) == 1 and mute_win.model.owner is before and not mute_win.engine.song_mode


def test_choosing_a_folder_moves_the_next_saves_and_nothing_else(mute_win, mine, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: asked.append(a[2]) or ("", ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: asked.append(a[2]) or ("", ""))
    mute_win.save_as()
    mute_win.open()
    assert asked[0].startswith(str(shelf.home())) and asked[1] == str(shelf.home()) and shelf.home().is_dir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: "")
    mute_win.choose_songs_folder()
    assert mute_win.songs_folder == shelf.home()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(mine))
    before = sorted(mine.rglob("*"))
    mute_win.choose_songs_folder()
    assert mute_win.songs_folder == mine and str(mine) in mute_win.status.text() and sorted(mine.rglob("*")) == before
    asked.clear()
    mute_win.save_as()
    assert asked[0].startswith(str(mine))
    mute_win.export()  # un export, lui, ne va pas se mêler aux projets
    assert not asked[1].startswith(str(mine))


def test_the_folder_can_be_shown(mute_win, monkeypatch):
    seen = []
    monkeypatch.setattr(menus, "show_folder", seen.append)
    fill(mute_win).actions()[-1].trigger()
    assert seen == [shelf.home()] and seen[0].is_dir()
