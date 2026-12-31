"""Les décors communs des tests. Les outils sont dans `rig.py` (le son) et `hands.py` (l'interface)."""

import os
import sys
import tempfile
from pathlib import Path

from braise import places

# avant tout le reste : aucun test ne doit pouvoir écrire dans le vrai dossier de Braise, même s'il oublie d'en donner
# un autre
REAL = places.DATA
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # et aucun n'ouvre de fenêtre à l'écran
_folder = tempfile.TemporaryDirectory(prefix="braise-essais-")
places.DATA = Path(_folder.name)

from braise.engine import use_cache

use_cache()

import pytest
from hands import leave, run
from PySide6.QtWidgets import QApplication
from rig import Player

from braise import pads, shelf, sounds
from braise import params as p
from braise.engine import Engine
from braise.ui.main import Window
from braise.ui.panels import LIVE


@pytest.fixture(autouse=True)
def no_silent_error(monkeypatch):
    """Qt affiche les erreurs des clics et des minuteries, puis continue : sans ceci, le test passerait quand même."""
    seen = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: seen.append(error))
    yield
    if seen:
        raise seen[0]


@pytest.fixture(autouse=True)
def library(tmp_path, monkeypatch):
    """Les tests n'écrivent jamais dans la vraie bibliothèque de sons."""
    monkeypatch.setattr(pads, "LIBRARY", tmp_path / "Sons")
    monkeypatch.setattr(sounds, "FOLDER", tmp_path / "Instruments")
    monkeypatch.setattr(shelf, "home", lambda: tmp_path / "Projets")  # ni dans le vrai dossier de projets
    pads._loaded.clear()


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app, tmp_path):
    """La fenêtre entière, dont le temps n'avance que par `hands.run`."""
    w = Window(Player(), session=tmp_path / "s" / "session.braise")
    w.timer.stop()
    w.show()
    w.choose_pattern(7)
    app.processEvents()
    run(w, 0.05)
    yield w
    leave(w)


@pytest.fixture
def mute_win(app, tmp_path):
    """La fenêtre entière, sans aucun son derrière."""
    w = Window(Engine(), session=tmp_path / "s" / "session.braise")
    w.show()
    app.processEvents()
    yield w
    leave(w)


@pytest.fixture
def on_stage(win):
    """La vue Live, avec un kick à tous les temps dans les motifs 1 et 2 ; le second dure deux mesures."""
    m = win.model
    m.PAT[:] = 0
    for n in (0, 1):
        m.PAT[n, 0, :32:4, p.P_VEL] = 1
    win.choose_pattern(1)
    m.set_pages(2)
    win.choose_pattern(0)
    win.set_view(LIVE)
    QApplication.processEvents()
    return win
