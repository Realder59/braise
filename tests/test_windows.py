"""Ce qui ne sert que sous Windows, essayé ici autant qu'il se peut : touches, sorties, ports, seconde ouverture."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from braise import engine, midi, places
from braise.ui import app as ui_app
from braise.ui import keymap, keys, windows

SOURCES = Path(engine.__file__).parent


def test_windows_keys_reach_every_mac_key():
    used = {
        *keymap.KEY_NOTES,
        *keymap.KEY_PATTERNS,
        *keymap.KEY_GROUPS,
        keymap.KEY_DOWN,
        keymap.KEY_UP,
        *keymap.KEY_PADS,
        *keymap.KEY_SIXTEEN,
        *keymap.KEY_MODES,
        *keymap.KEY_STAGE,
        keymap.KEY_GESTURES,
        keymap.KEY_ERASE,
    }
    assert used <= set(keys.FROM_WINDOWS.values()) and len(set(keys.FROM_WINDOWS.values())) == len(keys.FROM_WINDOWS)
    # A et Q d'un clavier AZERTY, 1, W, « : » et « ! » : les numéros imprimés dans la documentation des claviers
    for scan, mac in ((0x10, 12), (0x1E, 0), (0x02, 18), (0x2C, 6), (0x34, 47), (0x35, 44), (0x28, 39)):
        assert keys.FROM_WINDOWS[scan] == mac
    event = SimpleNamespace(nativeScanCode=lambda: 0x11, nativeVirtualKey=lambda: 90)
    assert keys.physical(event, windows=True) == 13 and keys.physical(event, windows=False) == 90
    assert keys.physical(SimpleNamespace(nativeScanCode=lambda: 0x4F), windows=True) == -1


def test_texts_name_the_right_key():
    for f in SOURCES.rglob("*.py"):
        if f.name != "places.py":
            assert not re.search(
                r'"[^"\n]*(?<!\{)Cmd', re.sub(r"#.*|\"\"\".*?\"\"\"", "", f.read_text("utf-8"), flags=re.DOTALL)
            ), f
            assert '"Library"' not in f.read_text("utf-8"), f
    assert ("Ctrl" if places.WINDOWS else "Cmd") == places.CMD


class Card:
    """Un sounddevice où chaque carte apparaît une fois par pilote, comme sous Windows."""

    def __init__(self, wasapi=True, default=3):
        self.apis = [{"name": "MME", "default_output_device": 0}] + [
            {"name": "Windows WASAPI", "default_output_device": default}
        ] * wasapi
        self.devices = [
            {"name": n, "hostapi": a, "max_output_channels": c}
            for n, a, c in (
                ("Haut-parleurs (Realtek(R) Audi", 0, 2),
                ("Micro", 0, 0),
                ("Casque (USB Audio)", 1, 2),
                ("Haut-parleurs (Realtek(R) Audio)", 1, 2),
                ("Micro (Realtek(R) Audio)", 1, 0),
            )
            if a < len(self.apis)
        ]

    def query_hostapis(self, i=None):
        return self.apis if i is None else self.apis[i]

    def query_devices(self):
        return self.devices


def test_windows_outputs_are_the_fast_ones():
    found, default, wasapi = engine._outputs(Card())
    assert (
        [n for _, n in found] == ["Casque (USB Audio)", "Haut-parleurs (Realtek(R) Audio)"] and default == 3 and wasapi
    )
    assert engine._outputs(Card(default=-1))[1] == 2
    assert engine._outputs(Card(wasapi=False)) == ([(0, "Haut-parleurs (Realtek(R) Audi")], None, False)


def test_windows_port_names_do_not_depend_on_their_rank():
    assert midi._labels(["Launchkey MK3 0", "TR-8 1", "TR-8 2"], windows=True) == ["Launchkey MK3", "TR-8", "TR-8 (2)"]
    assert midi._labels(["TR-8 0"], windows=True) == ["TR-8"]
    assert midi._labels(["Synth 5"], windows=True) == ["Synth 5"] and midi._labels(["TR-8 0"], windows=False) == [
        "TR-8 0"
    ]


def test_the_synth_built_into_windows_is_not_a_device():
    hub = midi.Hub.__new__(midi.Hub)
    hub.names, hub.inputs, hub.refused = (["Clavier"], [midi.BUILT_IN, "TR-8"]), {}, set()
    assert hub.report() == {"inputs": {"Clavier": None}, "outputs": ["TR-8"], "refused": []}


@pytest.mark.parametrize(
    "pixels, zoom, fits",
    (
        ((1920, 1032), 1.0, True),
        ((1920, 1020), 1.25, False),
        ((1920, 1008), 1.5, False),
        ((2560, 1380), 1.25, True),
        ((1366, 728), 1.0, False),
    ),
)
def test_the_window_fits_small_screens(pixels, zoom, fits):
    w, h = pixels[0] / zoom, pixels[1] / zoom
    scale = windows.fit(w, h)
    assert (scale == 1.0) == fits
    assert windows.NEEDED[0] * scale <= w + 1e-6 and windows.NEEDED[1] * scale <= h + 1e-6


def test_a_second_launch_hands_its_project_over(app, tmp_path):
    seen, door = [], f"essai-{tmp_path.name}"
    assert not windows.knock([], door)
    d = windows.Door(seen.append, door)
    assert d.isListening()
    song = tmp_path / "Été à Orléans.braise"
    for paths in ([str(song)], []):
        assert windows.knock(paths, door)
        for _ in range(50):
            app.processEvents()
    assert seen == [song.resolve(), None]
    d.close()


def test_the_open_window_takes_the_project(app, tmp_path):
    calls = []
    w = SimpleNamespace(
        windowState=lambda: Qt.WindowState.WindowMinimized,
        setWindowState=calls.append,
        raise_=lambda: None,
        activateWindow=lambda: None,
        _keep_changes=lambda what: True,
        open_path=calls.append,
    )
    who = SimpleNamespace(window=None, waiting=None)
    ui_app.App.visit(who, tmp_path)
    assert who.waiting == tmp_path
    who.window = w
    ui_app.App.visit(who, tmp_path)
    assert calls == [Qt.WindowState.WindowNoState, tmp_path]
