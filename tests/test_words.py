"""Les langues : fichiers complets, traductions ajoutées à la main, et changement en marche."""

import ast
import json
import os
import re
import string
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QWidget
from rig import Player

from braise import params as p
from braise import sounds, words
from braise.ui.app import App
from braise.ui.main import Window
from braise.ui.panels import LIVE, SONG

HERE = Path(words.__file__).parent
GIVEN = {code: json.loads((words.GIVEN / f"{code}.json").read_text("utf-8")) for code in ("en", "de")}


@pytest.fixture(autouse=True)
def french(monkeypatch, tmp_path):
    """Chaque essai a son dossier de réglages, et rend la parole au français."""
    monkeypatch.setattr(words.places, "DATA", tmp_path / "Braise")
    yield
    monkeypatch.undo()
    os.environ.pop(words.SPOKEN, None)
    words._load()


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def mine(code, texts, **more):
    words.mine().mkdir(parents=True, exist_ok=True)
    (words.mine() / f"{code}.json").write_text(json.dumps({"textes": texts, **more}), "utf-8")


def written():
    """Tous les textes que le code fait traduire."""
    out = set(words.KNOWN)
    for f in HERE.rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text("utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr" and node.args:
                said = node.args[0]
                for part in (said.body, said.orelse) if isinstance(said, ast.IfExp) else (said,):
                    if isinstance(part, ast.Constant):
                        out.add(part.value)
                    else:
                        assert not isinstance(part, ast.JoinedStr), (
                            f"{f.name}:{node.lineno} : un texte composé ne se traduit pas"
                        )
    return out


def fields(text):
    return sorted((name, form) for _, name, form, _ in string.Formatter().parse(text) if name is not None)


@pytest.mark.parametrize("code", GIVEN)
def test_each_language_has_every_text(code):
    texts, need = GIVEN[code]["textes"], written()
    assert len(need) > 900
    assert not need - set(texts), "sans traduction"
    assert not set(texts) - need, "ne servent plus"
    for french, said in texts.items():
        assert said.strip() and fields(french) == fields(said), french
        # ces blancs séparent deux morceaux de phrase
        assert re.match(r"\s*", french)[0] == re.match(r"\s*", said)[0], french
        assert words.ASIDE not in said


def test_a_text_goes_through_each_language():
    assert words.tr("Morceau") == "Morceau" and words.comma("1.5") == "1,5"
    assert words.tr("Enregistrer§jouer") == "Enregistrer"  # la précision ne se montre pas
    words.speak("en")
    assert (words.tr("Enregistrer§jouer"), words.tr("Enregistrer")) == ("Record", "Save") and words.comma(
        "1.5"
    ) == "1.5"
    assert words.tr("un mot que personne n'a traduit") == "un mot que personne n'a traduit"
    words.speak("de")
    assert words.tr("Pad {n}, vide   (clic : importer un son, ou dépose un fichier dessus)", n=3).startswith(
        "Pad 3, leer"
    )
    assert words.comma("1.5") == "1,5"


def test_what_is_saved_stays_french():
    """Un projet écrit en allemand se rouvre en français : seul l'affichage change."""
    before = (
        [(q.key, q.french, q.choices.raw) for q in p.PARAMS],
        [list(s) for s in sounds.FACTORY.values()],
        p.TRACK_LABELS.raw,
    )
    words.speak("de")
    assert before == (
        [(q.key, q.french, q.choices.raw) for q in p.PARAMS],
        [list(s) for s in sounds.FACTORY.values()],
        p.TRACK_LABELS.raw,
    )
    assert p.TRACK_LABELS[p.T_BASS] == "Bass" and p.TRACK_LABELS.index("Basse") == p.T_BASS
    assert p.full_name(p.S_LCUT) == "Synth LFO Filter"
    name = next(iter(sounds.FACTORY["synthe"]))
    assert sounds.shown("synthe", name) == words.tr(name) and sounds.shown("synthe", "Mon Synthé") == "Mon Synthé"


def test_a_file_adds_a_language_or_corrects_one():
    assert list(words.languages()) == ["fr", "de", "en"]
    mine("es", {"Morceau": "Canción"}, langue="Español", virgule=",")
    mine("en", {"Morceau": "Tune"})
    assert words.languages() == {"fr": "Français", "de": "Deutsch", "en": "English", "es": "Español"}
    words.speak("es")
    assert words.tr("Morceau") == "Canción" and words.tr("Motif") == "Motif"
    words.speak("en")
    assert words.tr("Morceau") == "Tune" and words.tr("Motif") == "Pattern"


@pytest.mark.parametrize(
    "content", ("", "{", "[]", '{"textes": 3}', '{"textes": {"Morceau": 4}}', '{"textes": {"Morceau": ""}}')
)
def test_a_damaged_file_breaks_nothing(content):
    words.mine().mkdir(parents=True)
    (words.mine() / "it.json").write_text(content, "utf-8")
    assert "it" not in words.languages()
    words.speak("it")
    assert words.tr("Morceau") == "Morceau"


@pytest.mark.parametrize("said", ("Pad {n", "Pad {m}", "Pad {}", "Pad {n:z}", "Pad {n.x}"))
def test_a_damaged_text_falls_back(said):
    mine("it", {"Pad {n}": said})
    words.speak("it")
    assert words.tr("Pad {n}", n=4) == "Pad 4"


def test_the_first_launch_follows_the_computer():
    for system, heard in (("de-AT", "de"), ("en_US", "en"), ("fr-FR", "fr"), ("ja-JP", "en"), ("", "en")):
        words.start(system)
        assert words.current() == heard
    words.choose("de")
    words.start("fr-FR")
    assert words.current() == "de"
    (words.places.DATA / "langue.txt").write_text("xx", "utf-8")  # une langue qu'on a retirée depuis
    words.start("fr-FR")
    assert words.current() == "fr"


def test_the_model_to_translate_keeps_what_was_begun():
    model = words.prepare()
    data = json.loads(model.read_text("utf-8"))
    assert set(data["textes"]) == set(GIVEN["en"]["textes"]) and not any(data["textes"].values())
    assert list(words.languages()) == ["fr", "de", "en"]  # un modèle vide n'est pas une langue
    data["textes"]["Morceau"] = "Canzone"
    model.write_text(json.dumps(data), "utf-8")
    words.prepare()
    assert json.loads(model.read_text("utf-8"))["textes"]["Morceau"] == "Canzone"


def test_nothing_shown_is_left_untranslated(app):
    """Une langue où chaque texte est encadré : ce qui ne l'est pas a échappé à la traduction."""
    mine(
        "xx",
        {
            k: re.match(r"\s*", k)[0] + "⟦" + k.partition("§")[0].strip() + "⟧" + re.search(r"\s*$", k)[0]
            for k in GIVEN["en"]["textes"]
        },
    )
    words.speak("xx")
    win = Window(Player(), session=None)
    win.set_view(LIVE)
    win.set_view(SONG)
    shown = {x.text() for kind in (QLabel, QPushButton) for x in win.findChildren(kind)} | {
        a.text() for a in win.findChildren(QAction)
    }
    shown |= {getattr(x, "hint_text", "") or "" for x in win.findChildren(QWidget)} | {
        k.describe() for k in win.knobs if hasattr(k, "describe")
    }

    def bare(text):
        while (less := re.sub("⟦[^⟦⟧]*⟧", "", text)) != text:
            text = less
        return re.sub("kHz|LUFS|MIDI|BPM", "", text)

    assert {t for t in shown if re.search(r"[A-Za-zÀ-ÿ]{3}", bare(t))} <= {
        "Braise",
        "Français",
        "English",
        "Deutsch",
        "xx",
    }
    win.close()


def test_the_window_comes_back_in_another_language(app, tmp_path, monkeypatch):
    session = tmp_path / "session.braise"
    path = tmp_path / "Essai.braise"
    first = Window(Player(), session)
    first.path = path
    first.model.set_param(p.G_TEMPO, 133)
    first.set_view(SONG)
    first._edited()
    monkeypatch.setattr(QMessageBox, "exec", lambda *_: pytest.fail("rien à demander : le projet suit"))
    fake = SimpleNamespace(window=first, setQuitOnLastWindowClosed=lambda on: None)

    def begin():
        fake.window = Window(Player(), session)
        return fake.window

    fake.begin = begin
    first.language_changed.connect(lambda: App.move(fake))
    first.choose_language("de")
    second = fake.window
    assert second is not first and second.isVisible() and not first.isVisible()
    assert (
        second.model.P[p.G_TEMPO] == 133 and second.path == path and second.isWindowModified() and second.view == SONG
    )
    assert second.menuBar().actions()[0].text() == "Datei" and words.chosen() == "de"
    second.exports = 1  # un export en cours n'est jamais interrompu
    second.choose_language("en")
    assert words.current() == "de"
    second.exports = 0
    second.setWindowModified(False)
    second.close()
