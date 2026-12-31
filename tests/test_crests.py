"""Les crêtes des vu-mètres : aucune ne se perd, elles tiennent, et la lecture les remet à zéro."""

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication
from rig import Player

from braise import params as p
from braise.crests import OUT, WAIT, Crests, before_rounding, decibels
from braise.ui.knobs import Crest, crest_text
from braise.ui.main import Window
from braise.ui.panels import MIX


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def engine():
    e = Player()
    yield e
    e.stop()


def ring(e, tops):
    """Des blocs dont la sortie monte à ces crêtes, comme les laisse le moteur."""
    for top in tops:
        e.X[p.X_PEAKL] = max(top, e.X[p.X_PEAKL] * 0.93)
        e.shared.note_peaks()


def test_no_peak_escapes_the_screen(engine):
    """Un coup d'un seul bloc, entre deux passages de l'écran, garde sa vraie hauteur."""
    c = Crests(engine)
    for at in range(5):
        ring(engine, [0.6 if k == at else 0.0 for k in range(5)])
        c.tick()
        c.tick()
        assert c.top[OUT[0]] == pytest.approx(0.6)
        engine.X[:] = 0
        c.clear()
        c.tick()
        c.tick()
        c.clear()


def test_the_mark_waits_then_falls(engine):
    c = Crests(engine)
    ring(engine, [0.5])
    engine.X[:] = 0
    c.tick()
    c.tick()
    for _ in range(WAIT - 2):
        c.tick()
    assert c.mark[OUT[0]] == pytest.approx(0.5) and c.now[OUT[0]] < 0.01
    for _ in range(80):
        c.tick()
    assert c.mark[OUT[0]] < 0.01 and c.top[OUT[0]] == pytest.approx(0.5)


def test_the_output_says_what_came_before_the_rounding():
    came = np.array([0.0, 0.3, 0.7, 0.9, 1.0, 1.6, 2.2])
    heard = np.where(came > 0.7, 0.7 + 0.28 * np.tanh((came - 0.7) / 0.28), came).astype(np.float32)
    assert before_rounding(heard) == pytest.approx(came, rel=1e-2)
    assert np.isfinite(before_rounding(np.array([0.98, 1.0]))).all()


def test_the_rounding_is_still_the_one_of_the_engine(engine):
    """Si le moteur changeait son arrondi, le chiffre de sortie deviendrait faux : on le compare à un son plus faible."""

    def loudest(volume):
        e = Player()
        e.P[:] = engine.P
        e.P[p.F_MASTER], e.P[p.F_DRIVE], e.P[p.F_COMP] = volume, 0.0, 0.0
        e.mem.sm[:] = e.P
        e.PAT[0, 0, 0, :2] = 1
        c = Crests(e)
        e.play(True)
        for _ in range(12):
            e.run(0.025)
            c.tick()
        c.tick()
        top = float(c.top[list(OUT)].max())
        e.stop()
        return top

    from braise.project import default_params

    engine.P[:] = default_params()
    engine.P[p.level_of(0)] = p.PARAMS[p.level_of(0)].hi
    low, high = loudest(0.3), loudest(1.0)
    assert low < 0.7 < high
    assert high / low == pytest.approx((1.0 / 0.3) ** 2, rel=0.03)  # le volume agit au carré


def test_playing_again_starts_from_zero(engine):
    c = Crests(engine)
    ring(engine, [0.9])
    engine.X[:] = 0
    c.tick()
    c.tick()
    assert c.highest(OUT) == round(decibels(float(before_rounding(np.array([0.9]))[0])), 1)
    engine.play(True)
    c.tick()
    assert c.highest(OUT) is None
    ring(engine, [0.4])
    c.tick()
    c.tick()
    engine.play(False)
    c.tick()
    assert c.highest(OUT) == round(decibels(0.4), 1)  # à l'arrêt, on lit encore ce qui a joué


def test_a_crest_is_written_with_its_sign():
    assert [crest_text(v) for v in (None, -4.2, 0.0, 6.9)] == ["", "−4,2", "0,0", "+6,9"]


def test_every_strip_shows_its_crest_and_a_click_clears_them(app):
    win = Window(Player(), session=None)
    win.show()
    win.set_view(MIX)
    shown = {c.which: c for c in win.mix_panel.findChildren(Crest)}
    assert set(shown) == {OUT} | {(t,) for t in range(p.N_TRACKS)}
    win.engine.X[p.X_LEVEL0 + p.T_BASS] = 10 ** (5 / 20)
    win.engine.X[p.X_PEAKR] = 0.5
    win.engine.shared.note_peaks()
    win.engine.X[p.X_LEVEL0 : p.X_LEVEL0 + p.N_TRACKS] = 0
    win.engine.X[p.X_PEAKR] = 0
    for _ in range(3):
        win.tick()
    assert shown[(p.T_BASS,)].said == 5.0 and shown[(0,)].said is None and shown[OUT].said == win.meter.said == -6.0
    said = []
    win.model.hint.connect(said.append)
    shown[(p.T_BASS,)].enterEvent(None)
    assert "+5,0 dB" in said[-1]
    win.grab()
    click = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        QPointF(5, 5),
        QPointF(5, 5),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.meter.mousePressEvent(click)
    win.tick()
    assert win.meter.said is None and all(c.said is None for c in shown.values())
    win.setWindowModified(False)
    win.close()
