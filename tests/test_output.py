"""La sortie audio, de son ouverture à sa fermeture, avec une carte son de papier."""

import gc
import time
import weakref
from types import SimpleNamespace

import numpy as np
import pytest

from braise import dsp, engine, project
from braise import params as p
from braise.engine import BLOCK, Engine, Shared, Speaker
from braise.song import Song
from braise.tape import E_OPEN


class Card:
    """Un sounddevice dont on choisit les appareils et les refus."""

    class PortAudioError(Exception):
        pass

    def __init__(self, shared):
        self.shared, self.plugged, self.seen = shared, {"Haut-parleurs": 48000.0}, None
        self.refused, self.opened, self.log = set(), [], []

    def _initialize(self):
        self.seen = dict(self.plugged)
        self.log.append("vu")

    def _terminate(self):
        assert not any(s.alive for s in self.opened), "PortAudio relancé sous un flux ouvert"

    def query_hostapis(self, _i=None):
        return [{"name": "Core Audio"}]

    def query_devices(self, i=None, _kind=None):
        if self.seen is None:
            self._initialize()
        found = [
            {"name": n, "max_output_channels": 2, "max_input_channels": 1, "default_samplerate": r, "hostapi": 0}
            for n, r in self.seen.items()
        ]
        return found if _kind is None else found[i or 0]

    def InputStream(self, samplerate, callback, **_):
        self.opened.append(s := Stream(self, samplerate, callback))
        return s

    def OutputStream(self, samplerate, callback, **_):  # le nom qu'il a chez sounddevice
        if samplerate in self.refused:
            raise self.PortAudioError("fréquence refusée")
        self.opened.append(s := Stream(self, samplerate, callback))
        return s


class Stream:
    latency = 0.01

    def __init__(self, card, rate, callback):
        self.card, self.rate, self.callback, self.alive = card, rate, callback, True
        self.ready_at_start = None

    def start(self):
        self.ready_at_start = self.card.shared.X[p.X_READY]

    def close(self):
        self.alive = False

    def play(self, blocks=4):
        now, out = SimpleNamespace(outputBufferDacTime=0.01, currentTime=0.0), np.zeros((BLOCK, 2), np.float32)
        for _ in range(blocks):
            self.callback(out, BLOCK, now, SimpleNamespace(output_underflow=False))
        return out


@pytest.fixture
def speaker():
    shared, said = Shared(), []
    shared.P[:] = project.default_params()
    s = Speaker(Card(shared), dsp, shared, lambda *line: said.append(line))
    s.said = said
    yield s
    s.close()
    gc.enable()
    gc.unfreeze()
    shared.close()


def test_a_reader_is_announced_before_the_first_block(speaker):
    """Sinon l'interface pourrait réécrire le morceau pendant que le premier bloc le lit."""
    speaker.play_on(None)
    assert speaker.stream.ready_at_start == 1 and speaker.said == [
        ("ok", {"device": "Haut-parleurs", "rate": 48000.0, "latency": 0.01})
    ]
    speaker.stream.play()
    assert speaker.sh.X[p.X_BEAT] == 4
    speaker.close()
    assert speaker.sh.X[p.X_READY] == 0


def test_a_card_plugged_in_after_a_refusal_is_seen(speaker):
    speaker.sd.refused.add(48000.0)
    speaker.play_on(None)
    assert speaker.said[-1][0] == "error" and speaker.sh.X[p.X_READY] == 0 and speaker.stream is None
    speaker.sd.plugged["Casque"] = 44100.0
    speaker.play_on("Casque")
    assert speaker.said[-1][1]["device"] == "Casque" and speaker.names() == ["Haut-parleurs", "Casque"]


def test_a_studio_card_plays_at_the_rate_of_the_exports(speaker):
    speaker.sd.plugged = {"Studio": 96000.0}
    speaker.play_on(None)
    assert speaker.said[-1][1]["rate"] == speaker.sh.X[p.X_RATE] == 48000.0
    speaker.sd.refused.add(48000.0)  # une carte qui n'accepte que la sienne
    speaker.play_on(None)
    assert speaker.said[-1][1]["rate"] == speaker.sh.X[p.X_RATE] == 96000.0
    speaker.stream.play()


def test_an_old_engine_gives_its_memory_back(speaker, monkeypatch):
    """Le ramasse-miettes dort pendant le jeu : sans soin, chaque changement de sortie garderait tout l'ancien moteur."""
    made, make = [], dsp.make_mem

    def watched(rate):
        mem = make(rate)
        made.append(weakref.ref(mem.q.base if mem.q.base is not None else mem.q))
        return mem

    monkeypatch.setattr(dsp, "make_mem", watched)
    gc.disable()
    for _ in range(4):
        speaker.play_on(None)
        speaker.stream.play(1)
        speaker.stream.itself = speaker.stream  # une boucle de références, comme en font les vrais flux
    speaker.sd.opened.clear()
    speaker.play_on(None)
    assert sum(ref() is not None for ref in made) <= 1


def test_the_microphone_survives_another_output(speaker):
    """Changer de sortie relance PortAudio : l'entrée se ferme avant, et se rouvre après."""
    speaker.play_on(None)
    assert len(speaker.sd.opened) == 1  # au départ, rien n'écoute
    speaker.ear.listen("")
    listening = speaker.sd.opened[-1]
    assert listening.alive and speaker.sh.LINE_IN[E_OPEN] == 1
    speaker.sd.plugged["Casque"] = 44100.0
    speaker.play_on("Casque")
    assert not listening.alive and speaker.sd.opened[-1].alive
    assert [kind for kind, _ in speaker.said] == ["ok", "listening", "ok", "listening"]
    speaker.ear.listen(None)
    speaker.play_on(None)
    assert sum(s.alive for s in speaker.sd.opened) == 1


# --- le processus ---
def dies(_name, _pipe, _wanted=None):
    """Un processus du son qui tombe aussitôt."""


def answers(_name, pipe, wanted=None):
    pipe.send(("ok", {"device": wanted, "rate": 48000.0, "latency": 0.01}))
    pipe.recv()


def heard(e, seconds=20.0):
    end = time.monotonic() + seconds
    while (said := e.poll()) is None:
        assert time.monotonic() < end
        time.sleep(0.01)
    return said


def test_a_fallen_process_starts_again_when_an_output_is_chosen(monkeypatch):
    e = Engine()
    monkeypatch.setattr(engine, "audio_process", dies)
    e.start()
    e.X[p.X_READY] = 1
    e.CTL[p.C_BANK] = 1 - int(e.X[p.X_BANK])
    assert not e.publish(Song([1]))
    assert heard(e)[0] == "error"
    assert e.publish(Song([1]))  # plus personne ne lit : le morceau peut changer
    monkeypatch.setattr(engine, "audio_process", answers)
    e.order("devices")
    assert e.pipe is None  # demander la liste ne relance rien
    e.order("device", "Casque")
    assert heard(e) == ("ok", {"device": "Casque", "rate": 48000.0, "latency": 0.01})
    e.stop()


def test_an_engine_without_sound_stays_silent():
    e = Engine()
    e.order("device", None)
    assert e.process is None and e.poll() is None
    e.stop()


def test_an_export_with_a_hole_is_refused(monkeypatch):
    params, patterns, _, _ = project.demo()
    render = dsp.render

    def broken(mem, *rest):
        render(mem, *rest)
        rest[4][p.X_FAULTS] += 1

    monkeypatch.setattr(dsp, "render", broken)
    with pytest.raises(ArithmeticError):
        engine.render_offline(params, patterns, [0], tail=0)
