"""La bande : ce que Braise vient de jouer, repris à l'échantillon près ; et ce qui entre, recalé sur ce qu'on écoutait."""

import time
from types import SimpleNamespace

import numpy as np
import pytest
from rig import SR, Player, db, sine

from braise import dsp, pads, project, tape
from braise import params as p
from braise.ear import LAZY, Ear, inputs
from braise.engine import BLOCK, Shared
from braise.tape import ALL, DRUM_KIT, SIZE, TAPE_OF, Reel, Tape, both_sides, resample, spans, trimmed

BAR = 96000  # échantillons, à 120 BPM
BA, SY = p.T_BASS, p.T_SYNTH


@pytest.fixture
def player():
    """Un kick à tous les temps et une note de basse par mesure, à 120 BPM, sans effets."""
    e = Player()
    e.P[:] = project.default_params()
    e.P[p.G_TEMPO] = 120
    for q in p.PARAMS:
        if q.key.endswith((".reverb", ".delay")):
            e.P[q.index] = 0.0
    e.PAT[0, 0, ::4, p.P_VEL] = 1
    e.PAT[0, BA, 2, p.P_VEL] = 1
    project.set_notes(e.PAT[0, BA, 2], [36])
    e.run(0.2)
    yield e
    e.stop()


def offset(hit, x):
    """De combien d'échantillons ce coup est en retard ici. Son clic est du bruit : seul le corps se compare."""
    lags = range(-20, 21)
    body = np.convolve(hit, np.hanning(64), "same")
    other = np.convolve(x[: len(hit) + 40], np.hanning(64), "same")
    return max(lags, key=lambda d: float(np.dot(body[400:4000], other[400 + d : 4000 + d])))


def test_nothing_played_nothing_to_take(player):
    t = Tape(player.shared)
    assert t.bars() == [] and t.last(1) is None and t.rate == SR
    player.play(True)
    player.run(1.9)
    assert t.last(1) is None  # la première mesure n'est pas finie


def test_bars_are_cut_at_the_very_sample(player):
    t = Tape(player.shared)
    player.play(True)
    player.run(7.0)  # trois mesures, et une bonne moitié de la quatrième
    found = t.bars()
    assert [b - a for a, b in found] == [BAR] * 3 and t.last(3) == (found[0][0], found[2][1])
    assert t.last(4) is None
    kick = t.read(DRUM_KIT, *found[0])[:, 0]
    assert np.abs(t.read(DRUM_KIT, found[0][0] - 300, found[0][0])).max() < 1e-6  # le tout premier part avec elle
    assert np.abs(kick[:3]).max() > 1e-6
    for beat in range(1, 4):  # et les autres, pile sur leur temps
        assert offset(kick[: BAR // 8], t.read(DRUM_KIT, *found[beat % 3])[beat * BAR // 4 :, 0]) in (-1, 0)


def test_each_line_has_its_own_tape(player):
    t = Tape(player.shared)
    player.play(True)
    player.run(6.5)
    a, b = t.last(2)
    parts = [t.read(k, a, b) for k in (DRUM_KIT, *TAPE_OF.values())]
    assert np.abs(parts[0]).max() > 0.1 and np.abs(parts[1]).max() > 0.05
    assert not any(np.abs(x).max() > 1e-4 for x in parts[2:])  # les autres ne jouent pas
    mixed, slow = t.read(ALL, 0, b)[:, 0].astype(float), 0.0
    for i, v in enumerate(mixed):  # le mélange garde encore son continu, que la sortie coupera
        slow += (1.0 - np.exp(-2 * np.pi * 12.0 / SR)) * (v - slow)
        mixed[i] = v - slow
    assert db(sum(parts)[:, 0] - mixed[a:]) < db(parts[0]) - 40  # à elles toutes, elles refont le mélange


def test_what_is_taken_sounds_the_same_from_a_pad(player):
    """Le volume, la chaleur et la colle s'ajoutent en rejouant : la reprise ne doit pas les avoir déjà."""
    e, t = player, Tape(player.shared)
    e.P[p.F_MASTER], e.P[p.F_DRIVE] = 0.6, 0.4
    e.play(True)
    e.run(4.0)
    heard = e.run(4.0)
    x = t.read(ALL, *t.last(1))
    top = np.abs(x).max()
    e.shared.put_sound(0, x / top)
    e.P[p.PAD0 + p.A_LEVEL] = np.sqrt(top / 0.858)
    e.PAT[0] = 0
    e.PAT[0, p.T_PADS, 0, p.P_VEL] = 1
    e.run(2.0)
    e.run(2.0)
    again = e.run(2.0)
    here = heard[-BAR:]
    shift = min(range(2 * BLOCK), key=lambda d: np.abs(np.roll(again, -d, 0)[:3000] - here[:3000]).sum())
    assert shift <= 1 and db(np.roll(again, -shift, 0) - here) < db(here) - 30


def test_a_stop_ends_the_run(player):
    t = Tape(player.shared)
    player.play(True)
    player.run(5.0)
    player.play(False)
    player.run(1.0)
    assert len(t.bars()) == 2  # celle où l'on s'est arrêté n'est pas entière
    first = t.last(2)
    player.run(3.0)
    assert t.last(2) == first  # l'arrêt n'efface rien
    player.play(True)
    player.run(2.5)
    assert len(t.bars()) == 1  # une autre lecture : ses mesures ne suivent pas celles d'avant


def test_the_tape_goes_round(player):
    t = Tape(player.shared)
    player.play(True)
    for _ in range(9):
        player.run(5.0)
    assert t.now > SIZE
    a, b = t.last(8)
    assert b - a == 8 * BAR and t.now - a < SIZE
    x = t.read(DRUM_KIT, a, b)
    for bar in range(1, 8):  # rien n'a encore été réécrit
        assert offset(x[: BAR // 8, 0], x[bar * BAR :, 0]) in (-1, 0)
    player.P[p.G_TEMPO] = 60
    for _ in range(9):
        player.run(5.0)
    assert t.last(7) and t.last(8) is None  # huit mesures dépasseraient ce que tient un pad


def test_another_rate_starts_a_new_tape():
    shared = Shared()
    shared.P[:] = project.default_params()
    shared.PAT[0, 0, ::4, p.P_VEL] = 1
    shared.CTL[p.C_PLAY] = 1
    rate = 44100.0
    mem = dsp.make_mem(rate)._replace(**Reel.taps(BLOCK))
    reel, out = Reel(shared, dsp, rate), np.zeros((BLOCK, 2), np.float32)
    score, kit = shared.score(dsp), shared.kit(dsp)
    for k in range(int(6 * rate / BLOCK)):
        dsp.render(mem, shared.P, shared.PAT, shared.CTL, shared.EV, shared.X, score, kit, out, rate)
        reel.write(mem, BLOCK, (k + 1) * BLOCK / rate)
    t = Tape(shared)
    a, b = t.last(2)
    x = t.read(ALL, a, b)
    assert abs((b - a) / rate - len(x) / SR) < 1e-4
    Reel(shared, dsp, 48000.0)
    assert t.now == 0 and t.bars() == []
    score = kit = None
    shared.close()


# --- l'entrée ---
class Room:
    """Un sounddevice avec un micro de papier, qui rejoue ce qu'on lui donne."""

    class PortAudioError(Exception):
        pass

    def __init__(self, own=48000.0, channels=1, refused=()):
        self.own, self.channels, self.refused, self.open = own, channels, set(refused), 0

    def query_hostapis(self, _i=None):
        return [{"name": "Core Audio"}]

    def query_devices(self, i=None, _kind=None):
        found = [
            {"name": "Micro", "max_input_channels": self.channels, "default_samplerate": self.own, "hostapi": 0},
            {"name": "Haut-parleurs", "max_input_channels": 0, "default_samplerate": self.own, "hostapi": 0},
        ]
        return found if _kind is None else found[i or 0]

    def InputStream(self, samplerate, callback, channels, **_):  # le nom qu'il a chez sounddevice
        if samplerate in self.refused:
            raise self.PortAudioError("fréquence refusée")
        self.rate, self.callback, self.asked = samplerate, callback, channels
        self.open += 1
        room = self

        class Stream:
            def start(self):
                pass

            def close(self):
                room.open -= 1

        return Stream()

    def feed(self, x, late=0.004):
        for a in range(0, len(x) - LAZY + 1, LAZY):
            at = SimpleNamespace(currentTime=5.0, inputBufferAdcTime=5.0 - late)
            self.callback(x[a : a + LAZY, : self.asked], LAZY, at, None)


@pytest.fixture
def shared():
    s = Shared()
    yield s
    s.close()


def test_the_microphone_is_off_until_asked(shared):
    room, said = Room(), []
    ear = Ear(room, shared, lambda *line: said.append(line))
    ear.resume()
    assert not room.open and not said and not Tape(shared).listening
    ear.listen("")
    assert said == [("listening", {"device": "Micro", "rate": 48000.0})] and Tape(shared).listening
    room.feed(sine(440, 0.3, 0.2))
    t = Tape(shared)
    assert abs(t.loudest() - 0.3) < 0.01 and t.loudest() == 0.0
    ear.close()  # la sortie change : l'entrée suit
    assert not t.listening
    ear.resume()
    assert t.listening and room.open == 1
    ear.listen(None)
    assert not room.open and not t.listening
    ear.resume()
    assert not room.open


def test_an_input_that_refuses_says_so(shared):
    said = []
    ear = Ear(Room(refused={48000.0}), shared, lambda *line: said.append(line))
    ear.listen("")
    assert said[0][0] == "deaf" and not Tape(shared).listening
    ear = Ear(Room(own=96000.0, refused={48000.0}), shared, lambda *line: said.append(line))
    ear.listen("Micro")
    assert said[-1] == ("listening", {"device": "Micro", "rate": 96000.0})


def test_only_what_listens_is_offered():
    assert inputs(Room()) == [(0, "Micro")]


@pytest.mark.parametrize("rate", [48000.0, 44100.0])
def test_what_comes_in_falls_back_on_the_bar(shared, monkeypatch, rate):
    """Un coup joué pile sur la barre, tel qu'on l'entend, doit tomber au début de la boucle."""
    hour = [100.0]
    monkeypatch.setattr(time, "perf_counter", lambda: hour[0])
    room = Room(own=rate, channels=2)
    ear = Ear(room, shared, lambda *_: None)
    ear.listen("")
    x = np.zeros((int(6 * rate) // LAZY * LAZY, 2), np.float32)
    at = int(2.0 * rate)  # le coup est frappé à l'heure 100 + 2
    x[at : at + 50, 0] = 0.8  # une seule prise branchée
    for a in range(0, len(x), LAZY):
        hour[0] = 100.0 + (a + LAZY) / rate + 0.003  # le bloc arrive une fois plein, un peu en retard
        room.feed(x[a : a + LAZY], late=LAZY / rate + 0.003)
    r = shared.REEL  # la bande a commencé une demi-seconde plus tôt : la barre s'entend à l'heure 102
    r[tape.R_COUNT], r[tape.R_RATE], r[tape.R_ZERO] = 48000 * 8, 48000.0, 99.5
    y = Tape(shared).read_input(int(2.5 * SR), int(4.5 * SR))
    first = int(np.argmax(np.abs(y[:, 0]) > 0.3))
    assert len(y) == 2 * SR and first < 40
    assert np.array_equal(y[:, 0], y[:, 1])  # et il joue des deux côtés


# --- les outils ---
def test_spans_wrap():
    assert [(s.start, s.stop, d.start, d.stop) for s, d in spans(8, 5, 10)] == [(8, 10, 0, 2), (0, 3, 2, 5)]


def test_resampling_keeps_the_sound():
    t = np.arange(44100) / 44100
    x = np.column_stack([0.5 * np.sin(2 * np.pi * 1000 * t)] * 2).astype(np.float32)
    y = resample(x, 44100.0)
    want = 0.5 * np.sin(2 * np.pi * 1000 * np.arange(48000) / 48000)
    assert len(y) == 48000 and np.abs(y[100:-100, 0] - want[100:-100]).max() < 1e-3
    assert resample(x, 48000.0) is x


def test_silence_is_trimmed():
    x = np.zeros((SR, 2), np.float32)
    x[20000:30000] = 0.5
    y = trimmed(x)
    assert 10000 <= len(y) < 13000 and not len(trimmed(x * 0.0))
    assert np.array_equal(both_sides(x), x)


def test_the_biggest_take_fits_a_pad():
    assert pads.MAX_FRAMES == tape.LONGEST and SIZE % BLOCK == 0
