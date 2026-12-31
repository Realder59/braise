"""Le morceau fourni : il s'ouvre, il fait entendre ce qu'il annonce, et son script reste juste."""

import ast
import importlib.util
import inspect

import numpy as np
import pytest

from braise import params as p
from braise import project
from braise.places import DEMOS, EXAMPLES
from braise.song import Song, value_at

SONGS = sorted(DEMOS.glob("*.braise"))


@pytest.fixture
def win(mute_win):
    return mute_win


def test_the_menu_offers_the_song(win):
    menu = win.menuBar().actions()[0].menu()
    offered = [a.text() for a in menu.actions() if a.text().startswith("Charger «")]
    assert offered == ["Charger « Premières braises »"]
    assert all((DEMOS / f"{name}.braise").is_file() for name in EXAMPLES)


@pytest.mark.parametrize("path", SONGS, ids=lambda f: f.stem)
def test_a_song_opens_ready_to_play(win, path):
    win.load_example(path)
    song = win.model.song
    assert win.engine.song_mode and song.size > 60 and win.model.PAT[song.chain[: song.size]][..., p.P_VEL].any()


def test_the_song_goes_through_everything_it_shows():
    """La 303 mène dès son entrée, la pause se passe de grosse caisse, et le synthé fond vers un second son."""
    _params, patterns, song, kit = project.load(DEMOS / "Premières braises.braise")
    heard = patterns[song.chain[: song.size], : p.T_PADS, :, p.P_VEL].any(2) & ~song.mute[: song.size, : p.T_PADS]
    assert heard[8:40, p.T_BASS].all() and heard[44:80, p.T_BASS].all()
    assert not heard[40:48, 0].any() and heard[48:80, 0].all()
    assert all(heard[:, t].any() for t in (p.T_BASS2, p.T_SYNTH, p.T_SYNTH2))
    assert song.goals[p.T_SYNTH][0] == "Corde de fer"
    fade = [value_at(song.lanes[p.morph_of(p.T_SYNTH)], b) for b in np.arange(song.size)]
    assert min(fade) == 0 and max(fade) == 1
    assert [s.name for s in kit.sounds if s] == ["Bois", "Murmure", "Montée", "Impact"]


@pytest.mark.parametrize("script", sorted(DEMOS.rglob("*.py")), ids=lambda f: f.stem)
def test_a_script_only_calls_what_braise_still_has(script):
    """Les partitions échappent à ruff et à mypy : ranger une fonction ailleurs les avait cassées sans bruit."""
    tree, modules, lost = ast.parse(script.read_text("utf-8")), {}, []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "braise":
            for name in node.names:
                here = importlib.import_module(node.module)
                if not hasattr(here, name.name) and importlib.util.find_spec(f"{node.module}.{name.name}"):
                    importlib.import_module(f"{node.module}.{name.name}")  # un module : il devient un attribut
                if not hasattr(here, name.name):
                    lost.append(f"{node.module}.{name.name}")
                elif inspect.ismodule(getattr(here, name.name)):
                    modules[name.asname or name.name] = getattr(here, name.name)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            called = modules.get(node.value.id)
            if called and not hasattr(called, node.attr):
                lost.append(f"{node.value.id}.{node.attr}, ligne {node.lineno}")
    assert not lost


def test_second_sounds_survive_cutting_and_copying_bars():
    song = project.load(DEMOS / "Premières braises.braise")[2]
    goals = dict(song.goals)
    clip = song.part(8, 16)
    song.insert(20, clip, rest=lambda i: 0.5)
    song.remove(0, 4)
    assert song.goals == goals and song.copy().goals == goals


@pytest.fixture
def write(monkeypatch, tmp_path):
    """Ce que fait un script de morceau à la fin, dans un dossier à part."""
    monkeypatch.syspath_prepend(str(DEMOS))
    monkeypatch.setattr("sys.argv", ["morceau.py"])
    import exporter

    def compose():
        params, patterns = project.default_params(), project.empty_patterns()
        patterns[0, 0, ::4, p.P_VEL] = 1
        return params, patterns, Song([0])

    return lambda: exporter.publish("Essai", compose, tmp_path)


def test_a_script_never_rewrites_a_song_unasked(write, tmp_path, monkeypatch, capsys):
    song, audio = tmp_path / "Essai.braise", tmp_path / "Essai.m4a"
    write()
    assert project.load(song)[2].size == 1 and audio.stat().st_size > 1000
    song.write_text("retravaillé dans Braise", "utf-8")
    write()
    assert song.read_text("utf-8") == "retravaillé dans Braise" and "existe déjà" in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", ["morceau.py", "--remplacer"])
    write()
    assert project.load(song)[2].size == 1 and {f.name for f in tmp_path.iterdir()} >= {song.name, audio.name}
