"""Publier : la fiche, le dossier, la pochette et la fenêtre. Aucun test n'ouvre de page ni de dossier."""

import json
import shutil
import time

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices, QDrag, QGuiApplication, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from rig import Player

from braise import pads, publish
from braise.places import DEMOS
from braise.publish import Sheet
from braise.ui import publish_view as view
from braise.ui.main import Window

REAL_FILE, REAL_PAGE = view.show_file, view.open_page


@pytest.fixture(autouse=True)
def opened(monkeypatch, tmp_path):
    """Ce que Braise aurait ouvert."""
    seen = []
    monkeypatch.setattr(view, "show_file", lambda path: seen.append(path))
    monkeypatch.setattr(view, "open_page", lambda: seen.append("page") or True)
    monkeypatch.setattr(view, "home", lambda: tmp_path / "Musique" / "Braise")
    return seen


@pytest.fixture
def renders(monkeypatch):
    """Un rendu instantané, qui note ce qu'on lui a demandé."""
    asked = []

    def fake(params, patterns, song, pads, tail, whole=False):
        asked.append((song.size, tail))
        return np.full((4800, 2), 0.25, np.float32)

    monkeypatch.setattr("braise.engine.render_offline", fake)
    return asked


@pytest.fixture
def win(app, tmp_path):
    w = Window(Player(), session=tmp_path / "s" / "session.braise")
    w.timer.stop()
    w.show()
    yield w
    w.setWindowModified(False)
    w.close()


def panel(win, name="Premières braises"):
    """La fenêtre de publication, sur la démo ; sous un autre nom, sur sa copie."""
    song = win.session.parent / f"{name}.braise"
    song.parent.mkdir(exist_ok=True)
    shutil.copy(DEMOS / "Premières braises.braise", song)
    win.load_example(song)
    win.publish()
    return win.publish_panel


def finish(app, q):
    end = time.time() + 10
    while q.busy and time.time() < end:
        app.processEvents()
        time.sleep(0.005)
    assert not q.busy


def picture(path, w, h, noise=False):
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(QColor(200, 80, 20, 120))
    if noise:
        dots = np.random.default_rng(1).integers(0, 256, (h, w, 4), np.uint8)
        dots[..., 3] = 255
        image = QImage(dots.tobytes(), w, h, 4 * w, QImage.Format.Format_ARGB32).copy()
    assert image.save(str(path))
    return path


# --- sans fenêtre -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed, kept",
    [
        ("#techno, Acid ,,acid", "techno, Acid"),
        ('"acid techno"; 145  bpm\nnoir', "acid techno, 145 bpm, noir"),
        (" , #", ""),
    ],
)
def test_tags_are_tidied(typed, kept):
    assert publish.tidy_tags(typed) == kept


@pytest.mark.parametrize(
    "title, name",
    [
        ("Premières braises", "Premières braises"),
        ("Acide / Nuit : 2", "Acide - Nuit - 2"),
        ("Marée haute", "Marée haute"),
        ("../..", "Morceau"),
        ("???", "Morceau"),
        ("Con", "Con_"),
        ("fin.", "fin"),
        ("a" * 300, "a" * 100),
    ],
)
def test_a_title_becomes_a_file_name(title, name):
    assert publish.file_name(title) == name


def test_what_was_typed_comes_back_and_starts_the_next_sheet(tmp_path):
    path = tmp_path / "d" / "publication.json"
    kept = publish.recall(path)
    first = publish.first_sheet(kept, "Premières braises", 145.0)
    assert (first.title, first.artist, first.tags, first.cover) == (
        "Premières braises",
        "",
        "techno, 145 bpm",
        str(publish.COVER),
    ) and "145 BPM" in first.description
    sheet = Sheet("Premières braises (live)", "Quelqu'un", "Trance", "acid", "Noir.", "/images/a.png")
    publish.remember(path, kept, "Premières braises", sheet, tmp_path)
    again = publish.recall(path)
    assert publish.first_sheet(again, "Premières braises", 145.0) == sheet
    other = publish.first_sheet(again, "Autre titre", 124.0)
    assert (other.title, other.artist, other.genre, other.cover, other.tags) == (
        "Autre titre",
        "Quelqu'un",
        "Trance",
        "/images/a.png",
        "trance, 124 bpm",
    )


@pytest.mark.parametrize(
    "text", ["", "{", "[1]", '{"songs": 3}', '{"songs": {"Premières braises": {"title": 4}}, "artist": 5}']
)
def test_a_damaged_memory_is_not_a_problem(tmp_path, text):
    path = tmp_path / "publication.json"
    path.write_text(text, "utf-8")
    assert publish.first_sheet(publish.recall(path), "Premières braises", 145.0).title in ("Premières braises", "")


def test_an_interrupted_write_leaves_the_old_sound(tmp_path, monkeypatch):
    sheet = Sheet("Premières braises")
    path = publish.write(tmp_path, sheet, b"complet")
    before = path.read_bytes()

    def full(self, data):
        self.touch()
        raise OSError("disque plein")

    monkeypatch.setattr("pathlib.Path.write_bytes", full)
    with pytest.raises(OSError):
        publish.write(tmp_path, sheet, b"nouveau")
    assert path.read_bytes() == before
    assert sorted(f.name for f in path.parent.iterdir()) == ["Premières braises.flac", "fiche.txt"]


def test_the_sound_to_send_is_lossless_and_lighter_than_a_wav(tmp_path):
    """Une seconde de musique : le FLAC rend les mêmes 24 bits, et pèse nettement moins."""
    t = np.arange(48000) / 48000
    sound = np.stack([0.4 * np.sin(2 * np.pi * f * t) * np.exp(-3 * t) for f in (110, 165)], 1)
    made = publish.packed(sound)
    assert made[:4] == b"fLaC" and len(made) < 0.8 * 48000 * 6
    (tmp_path / "x.flac").write_bytes(made)
    assert np.array_equal(np.round(pads.decode(tmp_path / "x.flac") * 8388608.0), np.round(sound * 8388608.0))


@pytest.mark.parametrize(
    "w, h, noise, side", [(1600, 900, False, 900), (300, 300, False, 800), (2600, 2600, True, 2000)]
)
def test_a_cover_is_made_to_fit(app, tmp_path, w, h, noise, side):
    source = picture(tmp_path / "image.png", w, h, noise)
    original = source.read_bytes()
    made = view.write_cover(source, tmp_path)
    image = QImage(str(made))
    assert (image.width(), image.height(), made.suffix) == (side, side, ".jpg")
    assert made.stat().st_size <= publish.COVER_BYTES and source.read_bytes() == original


def test_a_cover_that_fits_is_copied_as_it_is(app, tmp_path):
    source = picture(tmp_path / "image.png", 1000, 1000)
    (tmp_path / "d").mkdir()
    made = view.write_cover(source, tmp_path / "d")
    assert made.name == "pochette.png" and made.read_bytes() == source.read_bytes()
    assert view.write_cover(made, tmp_path / "d") == made  # choisie dans le dossier d'un envoi précédent
    (tmp_path / "faux.png").write_text("pas une image")
    assert view.write_cover(tmp_path / "faux.png", tmp_path) is None


def test_an_artist_and_a_cover_removed_stay_removed(tmp_path):
    kept = publish.recall(None)
    publish.remember(None, kept, "Premières braises", Sheet("Premières braises"), tmp_path)
    other = publish.first_sheet(kept, "Autre titre", 124.0)
    assert (other.artist, other.cover) == ("", "")


def test_the_cover_is_found_after_the_app_moved(tmp_path):
    assert publish.COVER.is_file() and publish.COVER.stat().st_size <= publish.COVER_BYTES
    assert publish.find_cover("/ailleurs/Braise.app/images/pochette.png") == str(publish.COVER)
    assert publish.find_cover("/ailleurs/autre.png") == "" and publish.find_cover("") == ""


@pytest.mark.parametrize("windows, asked", [(False, ["open", "-R", "{}"]), (True, 'explorer /select,"{}"')])
def test_the_folder_is_opened_on_the_file(tmp_path, monkeypatch, windows, asked):
    ran, path = [], tmp_path / "Acide - Nuit.wav"
    monkeypatch.setattr(view, "WINDOWS", windows)
    monkeypatch.setattr(view.subprocess, "Popen", ran.append)
    REAL_FILE(path)
    assert ran == [asked.format(path) if windows else [a.format(path) for a in asked]]


def test_the_page_is_asked_to_the_browser(app):
    """Un guichet à la place du navigateur : la bonne adresse, et rien d'autre dedans."""

    class Desk(QObject):
        @Slot(QUrl)
        def take(self, url):
            seen.append(url.toString())

    seen, desk = [], Desk()
    QDesktopServices.setUrlHandler("https", desk, "take")
    try:
        assert REAL_PAGE()
    finally:
        QDesktopServices.unsetUrlHandler("https")
    assert seen == ["https://soundcloud.com/upload"]


# --- la fenêtre ---------------------------------------------------------------------------------------


def test_the_menu_prepares_everything_and_opens_the_page(win, app, tmp_path, opened, renders):
    action = next(a for a in win.menuBar().actions()[0].menu().actions() if a.text().startswith("Publier"))
    win.load_example(DEMOS / "Premières braises.braise")
    win.set_song_mode(False)  # même quand c'est un motif qui tourne, c'est le morceau qui se publie
    action.trigger()
    q = win.publish_panel
    assert q.isVisible() and q.title.text() == "Premières braises" and "126 bpm" in q.tags.text() and not opened
    q.artist.setText("Quelqu'un")
    q.tags.setText("#acid, techno, acid")
    q._set_cover(str(picture(tmp_path / "image.png", 1000, 1000)))
    QTest.mouseClick(q.go, Qt.MouseButton.LeftButton)
    assert q.busy and not any(w.isEnabled() for w in (q.go, q.card, q.change))
    finish(app, q)
    folder = tmp_path / "Musique" / "Braise" / "Premières braises"
    assert sorted(f.name for f in folder.iterdir()) == ["Premières braises.flac", "fiche.txt", "pochette.png"]
    assert renders == [(80, 6.0)] and opened == [folder / "Premières braises.flac", "page"]
    assert "Quelqu'un" in (folder / "fiche.txt").read_text("utf-8")
    assert q.pages.currentIndex() == 1 and q.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
    for name, text in (("Titre", "Premières braises"), ("Tags", "acid, techno")):
        q.copies[name].click()
        assert QGuiApplication.clipboard().text() == text and q.copies[name].text() == "Copié"
    q._back()
    assert q.pages.currentIndex() == 0 and not q.windowFlags() & Qt.WindowType.WindowStaysOnTopHint and q.isVisible()
    kept = json.loads((tmp_path / "s" / "publication.json").read_text("utf-8"))
    assert kept["artist"] == "Quelqu'un" and kept["songs"]["Premières braises"]["tags"] == "acid, techno"
    q.close()
    again = panel(win, "Autre titre")
    assert (
        again is not q
        and again.artist.text() == "Quelqu'un"
        and again.title.text() == "Autre titre"
        and "126 bpm" in again.tags.text()
    )


def test_the_file_can_be_dragged_out(win, app, opened, renders, monkeypatch):
    q = panel(win)
    q.prepare()
    finish(app, q)
    held = []
    monkeypatch.setattr(QDrag, "exec", lambda self, *a: held.append([u.toLocalFile() for u in self.mimeData().urls()]))
    chip = q.findChild(view.FileChip)
    QTest.mousePress(chip, Qt.MouseButton.LeftButton, pos=chip.rect().center())
    far = QPointF(chip.rect().center()) + QPointF(40, 0)
    app.sendEvent(
        chip,
        QMouseEvent(
            QEvent.Type.MouseMove,
            far,
            chip.mapToGlobal(far),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    assert [[str(q.sound).replace("\\", "/")]] == held


def test_closing_during_the_render_leaves_nothing_behind(win, app, tmp_path, opened, renders):
    q = panel(win)
    q.prepare()
    q.close()
    finish(app, q)
    assert not opened and not (tmp_path / "Musique").exists() and not (tmp_path / "s" / "publication.json").exists()


def test_an_older_file_is_only_replaced_on_request(win, app, tmp_path, opened, renders, monkeypatch):
    q = panel(win)
    path = publish.sound_path(q.folder, Sheet("Premières braises"))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"ancien")
    b = QMessageBox.StandardButton
    monkeypatch.setattr(QMessageBox, "exec", lambda self: b.Cancel)
    q.prepare()
    assert not q.busy and not renders and path.read_bytes() == b"ancien"
    monkeypatch.setattr(QMessageBox, "exec", lambda self: b.Ok)
    q.prepare()
    finish(app, q)
    assert path.read_bytes()[:4] == b"fLaC" and opened


def test_a_failed_render_says_so(win, app, opened, monkeypatch):
    said = []
    monkeypatch.setattr("braise.engine.render_offline", lambda *a, **k: 1 / 0)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    q = panel(win)
    q.prepare()
    finish(app, q)
    assert "division" in said[0] and q.isVisible() and q.pages.currentIndex() == 0 and q.go.isEnabled() and not opened


def test_a_song_needs_a_title_and_some_music(win, app):
    q = panel(win)
    q.title.setText("  ")
    assert not q.go.isEnabled()
    q.prepare()
    assert not q.busy
    q.close()
    win.new()
    win.publish()
    assert win.publish_panel is q and not q.isVisible() and "vide" in win.status.text()


def test_the_published_sound_is_the_song(win, app, tmp_path, opened, monkeypatch):
    """Sans doublure : le fichier contient bien ce que donne l'export."""
    from braise.engine import render_offline

    win.load_example(DEMOS / "Premières braises.braise")
    song = win.model.song
    song.remove(4, song.size)
    win.publish()
    q = win.publish_panel
    expected = render_offline(*win.model.snapshot(), tail=6.0)
    q.finish.setCurrentIndex(q.finish.findData("brut"))
    q.prepare()
    finish(app, q)
    heard = pads.decode(q.sound, most=2 * len(expected))
    assert q.sound.suffix == ".flac" and heard.shape == expected.shape and np.abs(expected).max() > 0.05
    assert np.abs(heard - expected).max() <= 1 / 8388608  # au dernier des 24 bits près


def test_the_upload_is_finished_for_soundcloud_unless_told_otherwise(win, app, tmp_path, opened, monkeypatch):
    win.load_example(DEMOS / "Premières braises.braise")
    win.model.song.remove(4, win.model.song.size)
    win.publish()
    q = win.publish_panel
    assert q.finish.currentData() == "soundcloud" and "SoundCloud" in q.finish_help.text()
    win.finish_actions["brut"].trigger()  # la fenêtre principale garde son propre choix
    q.prepare()
    finish(app, q)
    assert (
        abs(q.report.level + 14) < 0.3
        and q.report.peak <= -1
        and any("LUFS" in w.text() for w in q.pages.widget(1).findChildren(view.QLabel))
    )
    q._back()
    q.finish.setCurrentIndex(q.finish.findData("club"))
    monkeypatch.setattr(view, "may_replace", lambda *a: True)
    q.prepare()
    finish(app, q)
    assert q.report.target.key == "club" and q.report.peak <= -1
    assert json.loads((tmp_path / "s" / "publication.json").read_text("utf-8"))["finitions"] == {
        "export": "brut",
        "envoi": "club",
    }
    q.close()
    assert panel(win, "Autre titre").finish.currentData() == "club"
