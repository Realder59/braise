"""Les appareils MIDI et l'interface : jouer, régler, associer. Les appareils sont simulés, pas la file qui les relie."""

import time

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox
from rig import Player

from braise import midi
from braise import params as p
from braise.ui.main import Window
from braise.ui.midi_desk import label
from braise.ui.panels import LIVE, MIX, MOTIF

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


@pytest.fixture
def win(app, tmp_path):
    w = Window(Player(), session=tmp_path / "s" / "session.braise")
    w.timer.stop()
    w.show()
    app.processEvents()
    yield w
    w.setWindowModified(False)
    w.close()


class Keyboard:
    """Un contrôleur branché, avec ses touches, ses pads et ses boutons."""

    def __init__(self, win, name="Launchkey", slot=0):
        self.win, self.name, self.slot = win, name, slot
        self.ears = midi.Ears(win.engine.shared)
        win.desk._ports({"inputs": {**win.desk.inputs, name: slot}, "outputs": ["Minitaur"], "refused": []})
        win.desk.ear.stop()
        win.desk.tick()

    def send(self, *msg):
        self.ears.hear(self.slot, list(msg), time.perf_counter())
        self.win.desk.tick()

    def knob(self, number, *values):
        for v in values:
            self.send(0xB0, number, v)


@pytest.fixture
def keys(win):
    return Keyboard(win)


def played(win):
    e = win.engine
    return [tuple(int(v) for v in e.EV[p.N_EVENTS + i]) for i in range(int(e.CTL[p.C_MIDI]))]


def norm(win, key):
    q = p.BY_KEY[key]
    return q.to_norm(float(win.model.P[q.index]))


def test_keys_play_the_instrument_on_screen(win, keys):
    win.set_view(MOTIF)
    win.model.set_keyboard_track(p.T_SYNTH2)
    win.desk.tick()
    keys.send(0x90, 60, 90)
    keys.send(0x80, 60, 0)
    win.model.set_keyboard_track(p.T_BASS)
    win.desk.tick()
    keys.send(0x90, 60, 120)
    assert played(win) == [(p.T_SYNTH2, 60, 1), (p.T_SYNTH2, 60, 0), (p.T_BASS, 48, 2)]  # la basse, une octave plus bas
    win.set_view(LIVE)
    win.live.sixteen.set_track(p.T_BASS2)
    win.desk.tick()
    keys.send(0x90, 100, 90)
    assert played(win)[-1] == (p.T_BASS2, 52, 1)  # ramenée dans l'étendue de l'instrument


def test_pads_and_choices_of_what_a_device_plays(win, keys):
    keys.send(0x99, 36, 90)
    row, chord = win.model.pads.live[0]
    assert played(win)[0][:2] == (row, chord[0])
    win.desk.settings["devices"]["Launchkey"] = {"on": True, "plays": "0"}
    win.desk.save()
    win.desk.tick()
    keys.send(0x90, 42, 90)
    assert played(win)[-1] == (3, 0, 1)
    win.desk.settings["devices"]["Launchkey"]["plays"] = "channels"
    win.desk.save()
    win.desk.tick()
    keys.send(0x90, 40, 90)
    keys.send(0x91, 60, 90)
    keys.send(0x99, 38, 90)
    assert [n[:2] for n in played(win)[-3:]] == [(p.T_BASS, 40), (p.T_SYNTH, 60), (1, 0)]


def test_what_is_played_is_recorded_where_it_was_heard(win, keys):
    m, e = win.model, win.engine
    win.set_view(MOTIF)
    m.set_keyboard_track(p.T_BASS)
    m.PAT[...] = 0
    e.P[p.G_TEMPO] = 120
    m.recording = True
    e.play(True)
    e.run(0.125 * 4 + 0.05)
    win.desk.tick()
    m.tick()
    keys.ears.hear(0, [0x90, 52, 90], time.perf_counter() - 0.03)
    win.desk.tick()
    m.tick()
    keys.send(0x80, 52, 0)
    assert np.flatnonzero(m.PAT[m.pattern, p.T_BASS, :, p.P_VEL]).tolist() == [4]
    assert m.PAT[m.pattern, p.T_BASS, 4, p.P_NOTE] == 40
    assert not m._down


def test_a_knob_takes_over_only_where_the_screen_is(win, keys):
    win.set_view(LIVE)
    win.live.sixteen.set_track(p.T_SYNTH)
    win.desk.tick()
    q = p.BY_KEY["synth.cutoff"]
    win.model.set_param(q.index, q.from_norm(0.5))
    keys.knob(74, 10, 20)
    assert norm(win, "synth.cutoff") == pytest.approx(0.5)  # trop loin : rien ne saute
    assert "tourne encore vers la droite" in win.status.text()
    keys.knob(74, 60, 70, 90)
    assert norm(win, "synth.cutoff") == pytest.approx(90 / 127)
    win.model.set_param(q.index, q.from_norm(0.2))  # la souris passe derrière
    keys.knob(74, 95)
    assert norm(win, "synth.cutoff") == pytest.approx(0.2)
    win.live.sixteen.set_track(p.T_BASS)
    before = norm(win, "bass.cutoff")
    keys.knob(74, 0, 127)
    assert norm(win, "bass.cutoff") == 1.0 != before


def test_a_whole_turn_is_a_single_undo(win, keys):
    win.set_view(LIVE)
    win.live.sixteen.set_track(p.T_SYNTH)
    win.desk.tick()
    before, depth = norm(win, "synth.reso"), len(win.model._undo)
    keys.knob(71, 0, *range(1, 128, 6))
    assert len(win.model._undo) == depth + 1
    win.model.undo()
    assert norm(win, "synth.reso") == pytest.approx(before)


def test_the_mod_wheel_leads_to_the_second_sound(win, keys):
    win.set_view(LIVE)
    win.live.sixteen.set_track(p.T_SYNTH)
    win.model.song.goals.clear()
    keys.knob(1, 0, 127)
    assert norm(win, "synth.cutoff") == 1.0
    win.model.song.goals[p.T_SYNTH] = ("X", {p.S_CUT: 0.1})
    keys.knob(1, 0, 64)
    assert norm(win, "synth.morph") == pytest.approx(64 / 127)


def click(win, to, line=None):
    """Clique, sur le calque, la cible demandée."""
    win.layer.refresh()
    r = next(r for t, follows, r in win.layer.spots if t == to and line in (None, follows))
    QTest.mousePress(win.layer, LEFT, NONE, r.center())


def test_linking_a_knob_that_follows_the_line(win, keys):
    win.set_view(LIVE)
    win.live.sixteen.set_track(p.T_SYNTH)
    win.desk.set_learning(True)
    assert win.layer.isVisible()
    keys.send(0x90, 60, 90)
    assert played(win) == []  # les touches servent à choisir
    click(win, "synth.env")
    keys.knob(21, 64)
    assert win.desk.settings["links"][0] == {
        "device": "Launchkey",
        "channel": 0,
        "kind": "cc",
        "number": 21,
        "to": "synth.env",
        "line": True,
        "endless": False,
    }
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.desk.learning and not win.layer.isVisible()
    keys.knob(21, 0, 127)
    assert norm(win, "synth.env") == 1.0
    win.live.sixteen.set_track(p.T_BASS2)
    keys.knob(21, 0, 127)
    assert norm(win, "bass2.env") == 1.0
    assert midi.load_settings(win.desk.path)["links"] == win.desk.settings["links"]


def test_a_knob_outside_live_keeps_its_own_setting(win, keys):
    win.set_view(MIX)
    win.desk.set_learning(True)
    click(win, "kick.level")
    keys.knob(22, 1)
    win.desk.set_learning(False)
    keys.knob(22, 0, 127)
    assert norm(win, "kick.level") == 1.0
    assert label("kick.level") == "Kick, Niveau"


def test_buttons_and_keys_trigger_actions(win, keys):
    win.set_view(LIVE)
    win.desk.set_learning(True)
    for to, msg in (
        ("do:play", (0xB0, 40, 127)),
        ("do:stage:5", (0x90, 48, 100)),
        ("do:pattern:2", (0x90, 49, 100)),
        (f"do:mute:{p.T_BASS}", (0x90, 50, 100)),
        ("do:record", (0xB0, 41, 127)),
    ):
        click(win, to)
        keys.send(*msg)
    win.desk.set_learning(False)
    keys.knob(40, 0, 127, 0)
    assert win.engine.playing
    keys.send(0x90, 48, 100)
    assert win.engine.stage == 1 << 5
    keys.send(0x80, 48, 0)
    assert win.engine.stage == 0
    keys.send(0x90, 49, 100)
    assert win.model.pattern == 2
    muted = win.model.will_be_cut(p.T_BASS)
    keys.send(0x90, 50, 100)
    assert win.model.will_be_cut(p.T_BASS) != muted
    keys.knob(41, 127)
    assert win.model.recording
    assert played(win) == []  # une touche qui commande ne sonne pas


def test_a_linked_pad_plays_without_waiting_for_the_screen(win, keys):
    win.set_view(MOTIF)
    win.show_top(1)
    win.desk.set_learning(True)
    click(win, "do:pad:3")
    keys.send(0x90, 70, 100)
    win.desk.set_learning(False)
    win.desk.tick()
    keys.send(0x90, 70, 100)
    row, chord = win.model.pads.live[3]
    assert [n[:2] for n in played(win)] == [(row, n) for n in win.model._voiced(row, chord)]


def test_a_key_cannot_turn_a_knob_but_can_step_through_choices(win, keys):
    win.set_view(LIVE)
    win.live.sixteen.set_track(p.T_SYNTH)
    win.desk.set_learning(True)
    click(win, "synth.cutoff")
    keys.send(0x90, 60, 90)
    assert win.desk.settings["links"] == [] and "se tourne" in win.status.text()
    click(win, "synth.wave1")
    keys.send(0x90, 61, 90)
    win.desk.set_learning(False)
    before = int(win.model.P[p.S_WAVE1])
    keys.send(0x90, 61, 90)
    keys.send(0x80, 61, 0)
    assert int(win.model.P[p.S_WAVE1]) == (before + 1) % 3


def test_an_endless_knob_and_the_stage_filter(win, keys):
    win.set_view(LIVE)
    link = {
        "device": "Launchkey",
        "channel": 0,
        "kind": "cc",
        "number": 30,
        "to": "bass.reso",
        "line": False,
        "endless": True,
    }
    win.desk.settings["links"] += [link, {**link, "number": 31, "to": "do:sweep", "endless": False}]
    win.desk.save()
    win.model.set_param(p.B_RES, 0.5)
    keys.knob(30, 1, 1, 127, 1)
    assert norm(win, "bass.reso") == pytest.approx(0.5 + 2 / 128)
    keys.knob(31, 64, 0)
    assert win.engine.sweep[0] == -1.0
    keys.knob(31, 64)
    assert win.engine.sweep[0] == 0.0


def test_a_device_that_leaves_and_comes_back(win, keys):
    assert win.midi_button.isVisible()
    win.desk._ports({"inputs": {}, "outputs": [], "refused": []})
    assert not win.midi_button.isVisible() and "débranché" in win.status.text()
    Keyboard(win, slot=4).send(0x90, 60, 90)
    assert played(win)


def test_the_panel_shows_and_changes_everything(win, keys, app):
    win.show_midi()
    panel = win.midi_panel
    app.processEvents()
    keys.send(0x90, 60, 90)
    panel._live()
    assert "touche Do3" in panel.lights["Launchkey"].text()
    port, channel = panel.outs[p.T_BASS]
    port.setCurrentIndex(port.findData("Minitaur"))
    channel.setValue(7)
    assert win.desk.settings["outs"][str(p.T_BASS)] == {"port": "Minitaur", "channel": 7}
    panel.follow.setCurrentIndex(panel.follow.findData("Launchkey"))
    assert win.desk.settings["follow"] == "Launchkey" and "attente" in panel.beat.text()
    app.processEvents()
    clock = next(b for b in panel.findChildren(QCheckBox) if "Envoyer" in b.text() and b.isVisibleTo(panel))
    clock.setChecked(True)
    assert win.desk.settings["clock_to"] == ["Minitaur"]
    win.desk._ports({"inputs": {}, "outputs": [], "refused": []})
    assert port.currentText() == "Minitaur (débranché)" and port.currentData() == "Minitaur"
    assert midi.load_settings(win.desk.path)["outs"][str(p.T_BASS)]["port"] == "Minitaur"


def test_the_panel_steps_aside_while_linking(win, keys):
    win.show_midi()
    win.midi_panel.learn.click()
    assert win.desk.learning and not win.midi_panel.isVisible()
    QTest.keyClick(win, Qt.Key.Key_Escape)
    assert not win.desk.learning and win.midi_panel.isVisible()
    assert "Associer" not in win.message


def test_every_target_on_screen_has_a_name_and_a_place(win, keys):
    for view in (LIVE, MOTIF, MIX):
        win.set_view(view)
        win.desk.set_learning(True)
        win.layer.refresh()
        assert len(win.layer.spots) > 40
        area = win.centralWidget().rect()
        for to, line, r in win.layer.spots:
            assert label(to, line) and not label(to, line).startswith("do:")
            assert area.contains(r) and r.width() > 8 and r.height() > 8
        win.desk.set_learning(False)


def test_the_tempo_follows_another_machine(win, keys):
    win.desk.settings["follow"] = "Launchkey"
    keys.ears.follow(0)
    t = time.perf_counter() - 1.0
    for k in range(48):
        keys.ears.hear(0, [midi.CLOCK], t + k * 2.5 / 121.0)
    win.desk.tick()
    assert float(win.model.P[p.G_TEMPO]) == pytest.approx(121.0, abs=0.1) and win.tempo.caption == "Tempo suivi"
    assert not win.isWindowModified()


def test_a_fall_is_told_and_repaired(win, keys, app, monkeypatch):
    from PySide6.QtWidgets import QLabel, QPushButton

    d, news = win.desk, []
    monkeypatch.setattr(d.midi, "poll", lambda: news.pop(0) if news else None)
    win.show_midi()
    panel = win.midi_panel

    def shown(kind):
        panel.fill()
        app.processEvents()
        return [w.text() for w in panel.findChildren(kind) if w.isVisibleTo(panel)]

    news.append(("fell", "le processus MIDI s'est arrêté"))
    d.tick()
    assert (
        "redémarre" in win.status.text()
        and any("redémarre" in t for t in shown(QLabel))
        and "Réessayer" not in shown(QPushButton)
    )
    assert "Launchkey" in shown(QCheckBox)  # l'appareil n'est pas parti
    news.append(("ports", {"inputs": {"Launchkey": 0}, "outputs": ["Minitaur"], "refused": []}))
    d.tick()
    assert "reparti" in win.status.text() and not d.error and not any("redémarre" in t for t in shown(QLabel))
    news.append(("error", "bibliothèque absente"))
    d.tick()
    assert any("bibliothèque absente" in t for t in shown(QLabel))
    asked = []
    monkeypatch.setattr(d.midi, "revive", lambda: asked.append(1))
    next(b for b in panel.findChildren(QPushButton) if b.text() == "Réessayer").click()
    assert asked and not d.stuck and "Réessayer" not in shown(QPushButton)
