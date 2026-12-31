"""Ouvrir, enregistrer, quitter : le travail en cours ne disparaît jamais sans qu'on l'ait demandé."""

import numpy as np
import pytest
from hands import until
from PySide6.QtWidgets import QFileDialog, QMessageBox
from rig import Player

from braise import params as p
from braise import project
from braise.ui.main import Window

B = QMessageBox.StandardButton


@pytest.fixture
def answers(monkeypatch):
    """Répond aux questions dans l'ordre donné, et garde ce qui a été demandé."""
    asked, given = [], []

    def exec_(box):
        asked.append(box.text())
        assert given, f"question inattendue : {box.text()}"
        return given.pop(0)

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: asked.append(a[2]))

    def answer(*more):
        given.extend(more)
        return asked

    return answer


@pytest.fixture
def where(monkeypatch):
    """Ce que rend la boîte « Enregistrer sous », et ce qu'elle proposait."""
    seen, chosen = [], []
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda _w, _title, start, _kinds: (seen.append(start), (chosen[0], ""))[1]
    )
    return seen, chosen


def tempo(win, value):
    win.model.checkpoint()
    win.model.set_param(p.G_TEMPO, value)


def saved_tempo(path):
    return project.load(path)[0][p.G_TEMPO]


def reopened(win):
    """Quitte, puis relance Braise."""
    session = win.session
    win.close()
    again = Window(Player(), session)
    again.timer.stop()
    return again


# --- enregistrer sous ---
@pytest.mark.parametrize(
    "name, file", [("Essai", "Essai.braise"), ("Morceau v1.2", "Morceau v1.2.braise"), ("a.braise", "a.braise")]
)
def test_save_as(mute_win, tmp_path, where, answers, name, file):
    seen, chosen = where
    chosen.append(str(tmp_path / name))
    tempo(mute_win, 141)
    assert mute_win.save() and seen[0].endswith("Sans titre.braise")
    assert mute_win.path == tmp_path / file and saved_tempo(tmp_path / file) == 141
    assert not mute_win.isWindowModified() and mute_win.windowTitle().startswith(tmp_path.joinpath(file).stem)


def test_save_as_never_replaces_in_silence(mute_win, tmp_path, where, answers):
    where[1].append(str(tmp_path / "Morceau v1.2"))
    (tmp_path / "Morceau v1.2.braise").write_text("un autre")
    asked = answers(B.Cancel)
    assert not mute_win.save_as() and mute_win.path is None and "Morceau v1.2.braise" in asked[0]
    assert (tmp_path / "Morceau v1.2.braise").read_text() == "un autre"


def test_a_refused_save_keeps_the_project_where_it_was(mute_win, tmp_path, where, answers, monkeypatch):
    asked = answers()
    mute_win.path = tmp_path / "bon.braise"
    tempo(mute_win, 141)
    where[1].append(str(tmp_path / "absent" / "x.braise"))
    for error in (OSError("disque plein"), ValueError("son illisible")):
        with monkeypatch.context() as full:
            full.setattr(project, "save", lambda *a, _e=error, **k: (_ for _ in ()).throw(_e))
            assert not mute_win.save_as() and mute_win.path == tmp_path / "bon.braise" and mute_win.isWindowModified()
    assert len(asked) == 2 and "disque plein" in asked[0]


# --- changer de projet ---
@pytest.fixture
def two(tmp_path):
    out = []
    for name, value in (("a", 101), ("b", 102)):
        params, *rest = project.demo()
        params[p.G_TEMPO] = value
        project.save(tmp_path / f"{name}.braise", params, *rest)
        out.append(tmp_path / f"{name}.braise")
    return out


def test_undoing_a_load_brings_back_its_file(mute_win, two, answers):
    """Sinon Cmd+S écrirait le premier morceau par-dessus le second."""
    a, b = two
    mute_win.open_path(a)
    mute_win.open_path(b)
    mute_win.model.undo()
    assert mute_win.path == a and mute_win.windowTitle().startswith("a")
    tempo(mute_win, 111)
    assert mute_win.save() and saved_tempo(a) == 111 and saved_tempo(b) == 102
    mute_win.model.undo()
    assert mute_win.path == a and mute_win.isWindowModified()
    mute_win.setWindowModified(False)


def test_saving_elsewhere_survives_undo(mute_win, tmp_path, where, answers):
    tempo(mute_win, 120)
    where[1].append(str(tmp_path / "x.braise"))
    assert mute_win.save_as()
    mute_win.model.undo()
    assert mute_win.path == tmp_path / "x.braise"
    mute_win.setWindowModified(False)


@pytest.mark.parametrize(
    "answer, tempo_kept, opened", [(B.Save, 133, True), (B.Discard, 101, True), (B.Cancel, 101, False)]
)
def test_a_modified_project_is_asked_about(mute_win, two, answers, answer, tempo_kept, opened):
    a, b = two
    mute_win.open_path(a)
    tempo(mute_win, 133)
    asked = answers(answer)
    mute_win.load_example(b)
    assert len(asked) == 1 and saved_tempo(a) == tempo_kept and (mute_win.model.P[p.G_TEMPO] == 102) == opened
    mute_win.setWindowModified(False)


def test_what_was_never_saved_is_kept_aside(mute_win, two):
    tempo(mute_win, 147)
    mute_win.open_path(two[0])
    assert saved_tempo(mute_win.session.with_name("session.precedente.braise")) == 147


def test_a_damaged_file_leaves_everything_in_place(mute_win, tmp_path, answers):
    asked = answers()
    tempo(mute_win, 139)
    (tmp_path / "x.braise").write_text('{"braise": 1, "reglages": 3}')
    mute_win.open_path(tmp_path / "x.braise")
    mute_win.load_example(tmp_path / "x.braise")
    mute_win.open_path(tmp_path / "absent.braise")
    assert len(asked) == 3 and mute_win.model.P[p.G_TEMPO] == 139 and mute_win.path is None


# --- quitter et revenir ---
def test_the_file_and_its_changes_come_back(app, tmp_path, two, answers):
    w = Window(Player(), tmp_path / "s" / "session.braise")
    w.timer.stop()
    w.open_path(two[0])
    tempo(w, 155)
    asked = answers(B.Discard)
    w = reopened(w)
    assert w.path == two[0] and w.isWindowModified() and w.model.P[p.G_TEMPO] == 155 and len(asked) == 1
    asked = answers(B.Cancel)
    w.open()  # ouvrir autre chose demande encore quoi faire des changements
    assert len(asked) == 2
    assert w.save() and saved_tempo(two[0]) == 155
    w = reopened(w)
    assert w.path == two[0] and not w.isWindowModified()
    two[0].unlink()  # jeté entre-temps : le travail reste, sans fichier
    w = reopened(w)
    assert w.path is None and w.model.P[p.G_TEMPO] == 155
    w.close()


def test_a_song_of_the_menu_keeps_its_name(app, tmp_path, two):
    w = Window(Player(), tmp_path / "s" / "session.braise")
    w.timer.stop()
    w.load_example(two[1])
    w = reopened(w)
    assert w.known == "b" and w.path is None
    w.close()


def test_quitting_is_refused_when_nothing_could_be_kept(mute_win, answers, monkeypatch):
    asked = answers(B.Cancel)
    with monkeypatch.context() as full:
        full.setattr(project, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("disque plein")))
        assert not mute_win.close() and mute_win.isVisible() and "disque plein" in asked[0]
        assert mute_win.timer.isActive()  # la fenêtre vit toujours
        assert mute_win.engine.shared.P[p.G_TEMPO] > 0


def test_quitting_waits_for_an_export(mute_win, answers):
    mute_win.exports = 1
    asked = answers(B.Cancel)
    assert not mute_win.close() and len(asked) == 1
    mute_win.exports = 0


def test_the_autosave_tries_again(mute_win, monkeypatch):
    tempo(mute_win, 151)
    with monkeypatch.context() as full:
        full.setattr(project, "save", lambda *a, **k: (_ for _ in ()).throw(ValueError("son illisible")))
        assert not mute_win._autosave() and "son illisible" in mute_win.status.text() and mute_win.dirty
    assert mute_win._autosave() and saved_tempo(mute_win.session) == 151


# --- exporter ---
def test_a_failed_export_says_why_and_leaves_nothing(mute_win, tmp_path, answers, monkeypatch):
    asked = answers()
    monkeypatch.setattr("braise.ui.project_window.render_offline", lambda *a, **k: np.zeros((8, 2), np.float32))
    mute_win.export_to(tmp_path / "x.wav")
    until(lambda: not mute_win.exports)
    assert (tmp_path / "x.wav").exists() and not asked
    monkeypatch.setattr("braise.ui.project_window.render_offline", lambda *a, **k: 1 / 0)
    mute_win.export_to(tmp_path / "y.wav")
    until(lambda: not mute_win.exports)
    assert len(asked) == 1 and not (tmp_path / "y.wav").exists()


def test_an_export_takes_the_name_of_the_song(mute_win, two, where, tmp_path):
    mute_win.load_example(two[1])
    where[1].append("")
    mute_win.export()
    assert where[0][0].endswith("/b.wav")


def test_the_open_panels_follow_the_song(mute_win, two, monkeypatch):
    """La fiche du premier morceau ne doit pas partir avec le son du second."""
    monkeypatch.setattr("braise.ui.compare_view.ComparePanel.listen", lambda self: None)
    mute_win.load_example(two[0])
    mute_win.publish()
    mute_win.compare()
    first, mute_win.compare_panel.curves.mine = mute_win.publish_panel, None
    first.description.setPlainText("mes mots")
    mute_win.compare_panel.heard = mute_win.model.owner
    mute_win.load_example(two[1])
    assert not first.isVisible()
    mute_win.load_example(two[0])
    mute_win.publish()
    assert mute_win.publish_panel is not first and mute_win.publish_panel.description.toPlainText() == "mes mots"
    mute_win.publish_panel.close()
    mute_win.compare_panel.close()
