"""Le vrai processus MIDI, avec de vrais ports : des appareils virtuels jouent les claviers et les machines."""

import os
import signal
import sys
import time

import numpy as np
import pytest

rtmidi2 = pytest.importorskip("rtmidi2")
if sys.platform != "darwin":
    pytest.skip("les ports virtuels n'existent que sur un Mac", allow_module_level=True)

from braise import midi
from braise import params as p
from braise.engine import Shared

pytestmark = pytest.mark.materiel
NAME = "Essai Braise"


def wait(what, seconds=6.0):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if x := what():
            return x
        time.sleep(0.01)
    raise AssertionError("rien n'est venu")


@pytest.fixture
def rig():
    shared = Shared()
    shared.P[p.G_TEMPO] = 125
    m = midi.Midi(shared)
    m.settings = midi.default_settings()
    # les vrais appareils de cet ordinateur restent en dehors de l'essai
    m.settings["devices"] = {n: {"on": False, "plays": "shown"} for n in rtmidi2.MidiIn().ports}
    m.start()
    m.order("settings", m.settings)
    m.ports, m.told, m.allowed = {}, [], {"ports"}

    def ports(test):
        def look():
            while (msg := m.poll()) is not None:
                m.told.append(msg[0])
                assert msg[0] in m.allowed, msg
                if msg[0] == "ports":
                    m.ports = msg[1]
            return m.ports and test(m.ports)

        wait(look)

    m.until = ports
    m.until(lambda f: True)
    yield m
    m.stop()
    shared.close()


def test_plug_play_and_unplug(rig):
    keyboard = rtmidi2.MidiOut()
    keyboard.open_virtual_port(NAME)
    rig.until(lambda f: f["inputs"].get(NAME) is not None)  # branché après le lancement
    slot = rig.ports["inputs"][NAME]
    rig.shared.KEYS[slot, 0, :, 0] = p.T_SYNTH
    rig.shared.KEYS[slot, 0, :, 1] = np.arange(128)
    delays = []
    for k in range(20):
        t = time.perf_counter()
        keyboard.send_noteon(0, 40 + k, 100)
        while int(rig.shared.CTL[p.C_MIDI]) <= k:
            assert time.perf_counter() - t < 1
        delays.append(time.perf_counter() - t)
        time.sleep(0.005)
    assert tuple(rig.shared.EV[p.N_EVENTS]) == (p.T_SYNTH, 40, 2)
    assert np.median(delays) < 0.003
    got = rig.events()
    assert len(got) == 20 and got[0][1:] == (slot, p.HEAR_ON, 0, 40, 100, p.T_SYNTH, (40,))
    keyboard.close_port()
    del keyboard
    rig.until(lambda f: NAME not in f["inputs"])
    assert [tuple(rig.shared.EV[p.N_EVENTS + 20 + k])[2] for k in range(20)] == [0] * 20  # rien ne reste tenu


def test_notes_and_clock_reach_a_machine_on_time(rig):
    machine, got = rtmidi2.MidiIn(), []
    machine.ignore_types(midi_sysex=True, midi_time=False, midi_sense=True)
    machine.callback = lambda msg, _gap: got.append((time.perf_counter(), *msg))
    machine.open_virtual_port(NAME)
    rig.until(lambda f: NAME in f["outputs"])
    rig.settings["outs"][str(p.T_BASS)] = {"port": NAME, "channel": 3}
    rig.settings["clock_to"] = [NAME]
    rig.order("settings", rig.settings)
    wait(lambda: any(m[1] == midi.CLOCK for m in got))  # à l'arrêt, l'horloge bat déjà
    shared, start = rig.shared, time.perf_counter() + 0.1

    def say(*line):
        n = int(shared.MARK[p.K_SAID])
        shared.SAY[n % p.N_SAY] = line
        shared.MARK[p.K_SAID] = n + 1

    say(start, p.SAY_START, -1, 0, 0, 0)
    due = []
    for k in range(8):  # comme le moteur : chaque paire de pas annoncée un peu avant qu'on l'entende
        t = start + 0.24 * k
        time.sleep(max(0.0, t - 0.012 - time.perf_counter()))
        say(t, p.SAY_CLOCK, -1, 0.12, 0, 0)
        say(t, p.SAY_NOTE, p.T_BASS, 40 + k, 1, 0)
        say(t + 0.1, p.SAY_NOTE, p.T_BASS, 40 + k, 0, 0)
        due.append(t)
    time.sleep(max(0.0, start + 1.905 - time.perf_counter()))
    say(start + 1.92, p.SAY_STOP, -1, 0, 0, 0)
    time.sleep(0.1)
    ons = [m for m in got if m[1] == 0x92]
    assert [m[2] for m in ons] == list(range(40, 48)) and [m[2] for m in got if m[1] == 0x82] == list(range(40, 48))
    late = np.array([m[0] for m in ons]) - np.array(due)
    kinds = [m[1] for m in got]
    a, b = kinds.index(midi.START), kinds.index(midi.STOP)
    ticks = np.array([m[0] for m in got[a:b] if m[1] == midi.CLOCK])
    assert len(ticks) == 96
    off = ticks - (start + 0.02 * np.arange(96))
    print(
        f"notes : {1000 * late.mean():.2f} ms de retard ; horloge : {1000 * off.mean():.2f} ms, "
        f"gigue {1000 * off.std():.2f} ms, au pire {1000 * np.abs(off).max():.2f} ms"
    )
    assert np.median(np.abs(late)) < 0.003 and np.median(np.abs(off)) < 0.003


def test_a_machine_starts_braise(rig):
    leader = rtmidi2.MidiOut()
    leader.open_virtual_port(NAME)
    rig.until(lambda f: f["inputs"].get(NAME) is not None)
    rig.settings["follow"] = NAME
    rig.order("settings", rig.settings)
    wait(lambda: rig.shared.MARK[p.K_FOLLOW])
    sent = []
    for _ in range(60):
        leader.send_raw(midi.CLOCK)
        sent.append(time.perf_counter())
        time.sleep(0.02)
    tempo, playing = rig.beat()
    assert tempo == pytest.approx(2.5 / np.diff(sent[-30:]).mean(), rel=0.05) and not playing
    leader.send_raw(midi.START)
    wait(lambda: rig.shared.CTL[p.C_PLAY])
    leader.send_raw(midi.STOP)
    wait(lambda: not rig.shared.CTL[p.C_PLAY])


def test_a_fallen_process_lets_go_and_comes_back(rig):
    """Le processus est tué pour de bon, une touche enfoncée et la molette tournée, pendant qu'une machine joue."""
    keyboard, got, machine = rtmidi2.MidiOut(), [], rtmidi2.MidiIn()
    keyboard.open_virtual_port(NAME)
    machine.callback = lambda msg, _gap: got.append(tuple(msg))
    machine.open_virtual_port(NAME + " sortie")
    rig.until(lambda f: f["inputs"].get(NAME) is not None and NAME + " sortie" in f["outputs"])
    rig.settings["outs"][str(p.T_BASS)] = {"port": NAME + " sortie", "channel": 3}
    rig.settings["follow"] = NAME
    rig.order("settings", rig.settings)
    slot = rig.ports["inputs"][NAME]
    rig.shared.KEYS[slot, 0, :, 0] = p.T_SYNTH
    rig.shared.KEYS[slot, 0, :, 1] = np.arange(128)
    wait(lambda: rig.shared.MARK[p.K_FOLLOW])
    keyboard.send_noteon(0, 50, 90)
    keyboard.send_noteon(0, 53, 90)
    keyboard.send_noteoff(0, 53)
    keyboard.send_raw(midi.BEND, 0, 127)
    wait(lambda: rig.shared.CTL[p.C_BEND + p.T_SYNTH - p.N_DRUMS] > 0)
    assert [e[2] for e in rig.events()][:1] == [p.HEAR_ON]  # l'écran en a déjà lu une partie
    before = rig.process.pid
    rig.told.clear()
    got.clear()
    rig.allowed.add("fell")
    os.kill(before, signal.SIGKILL)
    wait(lambda: (rig.poll() or [""])[0] == "fell")
    count = int(rig.shared.CTL[p.C_MIDI])
    sent = [tuple(rig.shared.EV[p.N_EVENTS + k]) for k in range(count)]
    assert (
        sent[-1] == (p.T_SYNTH, 50, 0)
        and [e[1:] for e in sent].count((50, 0)) == 1
        and [e[1:] for e in sent].count((53, 0)) == 1
    )
    assert not rig.shared.CTL[p.C_BEND : p.C_BEND + 4].any() and not rig.shared.MARK[p.K_FOLLOW]
    assert any(e[2] == p.HEAR_OFF and e[4] == 50 for e in rig.events()) and not rig.held
    rig.ports = {}
    rig.until(lambda f: f["inputs"].get(NAME) is not None)
    assert rig.process.pid != before and rig.told == ["ports"]  # un seul compte rendu, déjà complet
    assert rig.shared.MARK[p.K_FOLLOW]  # les réglages l'ont suivi
    wait(lambda: len(got) >= 3)
    assert got[:3] == [(0xB2, 120, 0), (0xB2, 123, 0), (0xE2, 0, 64)]
    keyboard.send_noteon(0, 60, 90)
    wait(lambda: rig.shared.CTL[p.C_MIDI] > count)
    assert tuple(rig.shared.EV[p.N_EVENTS + count])[:2] == (p.T_SYNTH, 60)
