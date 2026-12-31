"""La pression du doigt sur le trackpad : elle pousse le bouton tenu, qui revient ensuite où la main l'avait mis."""

import os
import subprocess
import sys

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication
from rig import Player

from braise import params as p
from braise.ui import theme as th
from braise.ui import trackpad
from braise.ui.knobs import Fader, Knob, can_push
from braise.ui.main import Window
from braise.ui.panels import LIVE, MIX, MOTIF, SONG
from braise.ui.trackpad import REACH as PUSH

CUTOFF = p.S_CUT


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app):
    w = Window(Player(), session=None)
    w.set_view(LIVE)
    yield w
    trackpad.held = None
    trackpad.remember(True, PUSH)
    w.setWindowModified(False)
    w.close()


def mouse(kind, y, button=Qt.MouseButton.LeftButton):
    at = QPointF(10, y)
    return QMouseEvent(kind, at, at, button, button, Qt.KeyboardModifier.NoModifier)


def hold(knob, y=100):
    knob.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, y))


def drop(knob, y=100):
    knob.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, y))


def where(knob):
    return knob.q.to_norm(float(knob.model.P[knob.q.index]))


def make(win, index, norm=0.3):
    knob = Knob(win.model, index, th.IRIS)
    win.model.P[index] = knob.q.from_norm(norm)
    return knob


def test_the_knob_rises_with_the_finger_and_comes_back(win):
    knob = make(win, CUTOFF)
    hold(knob)
    trackpad.feel(1, 0.9)  # un clic ordinaire, même appuyé, ne pousse rien
    assert where(knob) == pytest.approx(0.3)
    for force in (0.2, 0.8, 0.5):
        trackpad.feel(2, force)
        assert where(knob) == pytest.approx(0.3 + PUSH * force)
        assert "ton doigt" in knob.describe()
    trackpad.feel(1, 0.7)
    assert where(knob) == pytest.approx(0.3) and "ton doigt" not in knob.describe()
    trackpad.feel(2, 1.0)
    drop(knob)
    assert where(knob) == pytest.approx(0.3) and trackpad.held is None
    trackpad.feel(2, 1.0)  # plus rien n'est tenu
    assert where(knob) == pytest.approx(0.3)


def test_the_hand_can_slide_while_the_finger_pushes(win):
    knob = make(win, CUTOFF)
    hold(knob)
    trackpad.feel(2, 0.4)
    knob.mouseMoveEvent(mouse(QEvent.Type.MouseMove, 100 - 0.2 * knob.travel))
    assert where(knob) == pytest.approx(0.5 + PUSH * 0.4)
    drop(knob)
    assert where(knob) == pytest.approx(0.5)


def test_it_stops_at_the_top(win):
    knob = make(win, CUTOFF, 0.9)
    hold(knob)
    trackpad.feel(2, 1.0)
    assert where(knob) == pytest.approx(1.0)
    drop(knob)
    assert where(knob) == pytest.approx(0.9)


def test_levels_and_choices_ignore_the_finger(win):
    levels = [p.F_MASTER, p.level_of(0), p.level_of(p.T_BASS), p.level_of(p.SYNTHS[0]), p.PAD0 + p.A_LEVEL]
    assert not any(can_push(i) for i in [*levels, p.G_TEMPO, p.G_SWING, p.MUTE0])
    assert not any(can_push(q.index) for q in p.PARAMS if q.curve == "int")
    assert all(can_push(p.MACRO0 + k) for k in range(p.N_MACROS)) and can_push(p.morph_of(p.T_BASS))
    fader = Fader(win.model, p.F_MASTER, th.SAND, upright=True)
    before = float(win.model.P[p.F_MASTER])
    hold(fader)
    trackpad.feel(2, 1.0)
    drop(fader)
    assert win.model.P[p.F_MASTER] == pytest.approx(before)


def test_only_the_live_view_responds(win):
    knob = make(win, CUTOFF)
    for view, pushed in ((MOTIF, 0), (LIVE, PUSH), (SONG, 0), (MIX, 0), (LIVE, PUSH)):
        win.set_view(view)
        hold(knob)
        trackpad.feel(2, 1.0)
        assert where(knob) == pytest.approx(0.3 + pushed)
        drop(knob)
        assert where(knob) == pytest.approx(0.3)


def test_leaving_the_live_view_while_pushing_still_brings_it_back(win):
    knob = make(win, CUTOFF)
    hold(knob)
    trackpad.feel(2, 1.0)
    win.set_view(MIX)
    drop(knob)
    assert where(knob) == pytest.approx(0.3)


def click(tag):
    hold(tag)
    drop(tag)


def slide(tag, up):
    hold(tag)
    tag.mouseMoveEvent(mouse(QEvent.Type.MouseMove, 100 - up))
    drop(tag, 100 - up)


def pushed(knob):
    hold(knob)
    trackpad.feel(2, 1.0)
    way = where(knob) - 0.3
    drop(knob)
    assert where(knob) == pytest.approx(0.3)
    return way


@pytest.fixture
def next_launch():
    opened = []

    def launch():
        w = Window(Player(), session=None)
        w.set_view(LIVE)
        opened.append(w)
        return w

    yield launch
    for w in opened:
        w.setWindowModified(False)
        w.close()


def test_it_can_be_turned_off_and_stays_off(win, next_launch):
    knob = make(win, CUTOFF)
    assert win.live.press_tag.lit()
    click(win.live.press_tag)
    assert not win.live.press_tag.lit() and trackpad.settings() == (False, PUSH)
    win.set_view(MOTIF)
    win.set_view(LIVE)
    assert pushed(knob) == pytest.approx(0)
    again = next_launch()
    assert not again.live.press_tag.on and not again.model.pressing
    click(again.live.press_tag)
    assert again.model.pressing == PUSH and trackpad.settings() == (True, PUSH)


def test_its_strength_can_be_set_and_is_kept(win, next_launch):
    knob, tag = make(win, CUTOFF), win.live.press_tag
    assert "25 %" in tag.text
    slide(tag, 0.35 * Knob.TRAVEL)
    assert "60 %" in tag.text and pushed(knob) == pytest.approx(0.6)
    again = next_launch()
    assert again.live.press_tag.reach == pytest.approx(0.6) and pushed(make(again, CUTOFF)) == pytest.approx(0.6)
    slide(tag, 1000)
    assert pushed(knob) == pytest.approx(0.7)  # 100 % : le bouton s'arrête en haut de sa course
    slide(tag, -1000)
    assert pushed(knob) == pytest.approx(trackpad.LEAST)


def test_setting_its_strength_turns_it_on_and_a_trembling_click_does_not_set_it(win):
    tag = win.live.press_tag
    slide(tag, 2)
    assert not tag.on and tag.reach == PUSH
    slide(tag, 0.1 * Knob.TRAVEL)
    assert tag.on and tag.reach == pytest.approx(PUSH + 0.1)


def test_a_damaged_setting_is_ignored(win):
    file = trackpad.places.DATA / "pression.txt"
    for text, meant in (
        ("", (True, PUSH)),
        ("non", (False, PUSH)),
        ("oui beaucoup", (True, PUSH)),
        ("oui 900", (True, 1.0)),
        ("non 0", (False, trackpad.LEAST)),
    ):
        file.write_text(text, "utf-8")
        assert trackpad.settings() == meant


def test_a_knob_being_set_for_one_step_ignores_the_finger(win, monkeypatch):
    knob = make(win, CUTOFF)
    hold(knob)
    monkeypatch.setattr(win.model, "aims", lambda i: True)
    trackpad.feel(2, 1.0)
    assert where(knob) == pytest.approx(0.3) and knob.force == 0


def test_the_finger_is_looped_like_any_gesture(win):
    """« Boucler mes gestes » répète ce que fait la pression, et le bouton garde sa place."""
    m, knob = win.model, make(win, CUTOFF)
    m.looping = True
    win.engine.play(True)
    win.engine.run(0.1)
    m.tick()
    hold(knob)
    for force in (0.0, 0.3, 0.6, 1.0, 0.6, 0.3, 0.0):
        trackpad.feel(2, force)
        for _ in range(8):
            win.engine.run(0.025)
            m.tick()
    drop(knob)
    assert knob.q.index in m.gestures()
    assert where(knob) == pytest.approx(0.3, abs=0.02)
    heard = []
    for _ in range(100):
        win.engine.run(0.025)
        m.tick()
        heard.append(knob.q.to_norm(m.sounding(knob.q.index)))
    assert max(heard) > 0.3 + 0.7 * PUSH and min(heard) < 0.3 + 0.3 * PUSH


MAC = """
import ctypes, sys
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget
from braise.ui import trackpad
app = QApplication([])
w = QWidget()
assert trackpad.listen(w) and trackpad.listen(w)
o = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
P, S, L, F = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_float
for f, r, a in (("objc_getClass", P, (S,)), ("sel_registerName", P, (S,)), ("objc_allocateClassPair", P, (P, S, L)),
                ("objc_registerClassPair", None, (P,)), ("class_addMethod", ctypes.c_bool, (P, P, P, S)),
                ("class_getInstanceMethod", P, (P, P))):
    getattr(o, f).restype, getattr(o, f).argtypes = r, a
say = lambda r, *a: ctypes.CFUNCTYPE(r, P, P, *a)(("objc_msgSend", o))
sel = o.sel_registerName
for name in (b"stage", b"pressure"):  # les vrais événements du système savent répondre à cela
    assert o.class_getInstanceMethod(o.objc_getClass(b"NSEvent"), sel(name))
view = P(int(w.winId()))
assert say(L)(say(P)(view, sel(b"pressureConfiguration")), sel(b"pressureBehavior")) == trackpad.DEEP_DRAG
now = [0, 0.0]
stage, pressure = ctypes.CFUNCTYPE(L, P, P)(lambda *_: now[0]), ctypes.CFUNCTYPE(F, P, P)(lambda *_: now[1])
cls = o.objc_allocateClassPair(o.objc_getClass(b"NSObject"), b"FakeEvent", 0)
o.class_addMethod(cls, sel(b"stage"), ctypes.cast(stage, P), b"q@:")
o.class_addMethod(cls, sel(b"pressure"), ctypes.cast(pressure, P), b"f@:")
o.objc_registerClassPair(cls)
event = say(P)(cls, sel(b"new"))
class Held:
    got = []
    def push(self, force): self.got.append(round(force, 3))
trackpad.held = Held()
for now[:] in ([1, 0.5], [2, 0.25], [2, 1.0], [0, 0.0]):
    say(None, P)(view, sel(b"pressureChangeWithEvent:"), event)
assert Held.got == [0.0, 0.25, 1.0, 0.0], Held.got
print("bon")
"""


@pytest.mark.skipif(sys.platform != "darwin", reason="la pression n'existe que sur Mac")
def test_the_system_really_calls_us():
    """Avec la vraie vue de Qt et le vrai système, hors de l'écran : seul le doigt est imité."""
    env = {**os.environ, "QT_QPA_PLATFORM": "cocoa", "QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM": "1"}
    done = subprocess.run([sys.executable, "-B", "-c", MAC], capture_output=True, text=True, env=env, timeout=60)
    assert done.stdout.strip() == "bon", done.stderr[-2000:]


def test_nothing_to_listen_to_elsewhere(win):
    assert trackpad.listen(win) is False
