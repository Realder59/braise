"""Les mains du musicien : clics, touches et temps qui passe, pour les tests de l'interface."""

import time

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from rig import SR

from braise import params as p
from braise.engine import BLOCK
from braise.ui.knobs import Knob

LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
SHIFT, NONE = Qt.KeyboardModifier.ShiftModifier, Qt.KeyboardModifier.NoModifier
UP = QEvent.Type.KeyRelease


def knob(win, key):
    return next(k for k in win.findChildren(Knob) if k.q.key == key)


def key(win, code, text, kind=QEvent.Type.KeyPress, mods=NONE, qt=0):
    QApplication.sendEvent(win, QKeyEvent(kind, qt, mods, 0, code, 0, text))


def events(win):
    n = int(win.engine.CTL[p.C_EVENTS])
    return [tuple(int(v) for v in win.engine.EV[i]) for i in range(n)]


def pixels(pixmap):
    img = pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)
    return np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.width(), 4)[:, :, :3].astype(int)


def click(widget, pos, mods=NONE):
    QTest.mouseClick(widget, LEFT, mods, QPointF(pos).toPoint())


def run(win, seconds, act=None):
    """Avance bloc par bloc, l'interface toutes les 25 ms. `act(pas)` agit à la main entre deux blocs."""
    for i in range(max(1, round(seconds * SR / BLOCK))):
        if act:
            act(win.engine.clock)
        win.engine.run(BLOCK / SR)
        if i % 5 == 4:
            win.tick()


def step(win):
    return 15 / float(win.model.P[p.G_TEMPO])


def sent(win, start=0):
    return events(win)[start:]


def row(win, r, pattern=7):
    m = win.model
    return "".join(".xX"[int(v)] for v in m.PAT[pattern, r, : m.length_of(pattern, r), p.P_VEL])


def record(win):
    win.toggle_recording()
    win.toggle_play()
    run(win, 0.03)


def hold(win, code, start, end, total):
    """Tient une touche de `start` à `end`, en pas."""
    state = [0]

    def act(now):
        if state[0] == 0 and now >= start:
            state[0] = 1
            key(win, code, "x")
        elif state[0] == 1 and now >= end:
            state[0] = 2
            key(win, code, "x", UP)

    run(win, total * step(win), act)


def tap(win, code, text="a"):
    key(win, code, text)
    key(win, code, text, UP)


def to_bar(win):
    """Avance jusqu'au début de la mesure suivante."""
    goal = win.engine.clock // 16 * 16 + 16
    while win.engine.clock < goal:
        run(win, step(win) / 4)


def until(done, seconds=20.0):
    """Laisse vivre la fenêtre jusqu'à ce que `done()` soit vrai. Dormir rend la main aux calculs qui tournent à côté."""
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "rien n'est venu"
        QApplication.processEvents()
        time.sleep(0.005)
    QApplication.processEvents()


def leave(win):
    """Ferme la fenêtre comme si tout était enregistré, une fois ses exports finis."""
    until(lambda: not win.busy_exporting())
    win.setWindowModified(False)
    win.close()


def wheel(widget, by, phase=Qt.ScrollPhase.NoScrollPhase):
    """Un cran de molette, ou un morceau de défilement du trackpad."""
    at = QPointF(widget.rect().center())
    e = QWheelEvent(at, widget.mapToGlobal(at), QPoint(), QPoint(0, by), Qt.MouseButton.NoButton, NONE, phase, False)
    QApplication.sendEvent(widget, e)
