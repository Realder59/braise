"""Le MIDI sans appareil : ce que le moteur dit aux machines, ce qu'il entend des claviers, et l'horloge suivie."""

import json
import os
import time

import numpy as np
import pytest
from rig import SR, Player

from braise import dsp, midi, project
from braise import params as p
from braise.engine import BLOCK, Watch


@pytest.fixture
def player():
    e = Player()
    e.P[:] = project.default_params()
    yield e
    e.stop()


def said(e, what=None):
    """Ce que le moteur a dit : (seconde, quoi, rangée, note, force, coup)."""
    lines = [tuple(float(v) for v in e.mem.say[i]) for i in range(int(e.mem.iseq[dsp.I_SAID]))]
    return [
        (round(a / SR, 4), int(b), int(c), d, int(v), int(h)) for a, b, c, d, v, h in lines if what is None or b == what
    ]


def notes(e):
    return [(t, row, int(n), vel) for t, _, row, n, vel, _ in said(e, p.SAY_NOTE)]


def write(e, row, steps):
    """steps : pas -> (note, force, liaison)."""
    for s, (note, vel, tie) in steps.items():
        cell = e.PAT[0, row, s]
        cell[p.P_VEL], cell[p.P_NOTE], cell[p.P_TIE] = vel, note, tie


# --- ce que dit le moteur ---


def test_a_bass_line_comes_out_as_notes(player):
    e = player
    e.P[p.G_TEMPO] = 120  # un pas : 125 ms
    write(e, p.T_BASS, {0: (36, 1, 0), 2: (38, 2, 1), 3: (43, 1, 0)})
    e.play(True)
    e.run(1.0)
    got = notes(e)
    # liée : l'ancienne lâche après
    assert [(n, v) for _, _, n, v in got] == [(36, 1), (36, 0), (38, 2), (43, 1), (38, 0), (43, 0)]
    assert [t for t, _, _, v in got if v] == pytest.approx([0.0, 0.25, 0.375], abs=1e-3)
    assert 0.0 < got[1][0] < 0.125


def test_chords_drums_and_stop(player):
    e = player
    e.P[p.G_TEMPO] = 120
    e.P[p.S_VOICES] = 1
    write(e, p.T_SYNTH, {0: (60, 1, 1), 1: (60, 1, 1)})
    project.set_notes(e.PAT[0, p.T_SYNTH, 0], (60, 64, 67))
    write(e, 0, {0: (0, 2, 0)})
    e.play(True)
    e.run(0.2)
    assert sorted(n for _, row, n, v in notes(e) if row == p.T_SYNTH and v) == [60, 64, 67]
    assert sorted(n for _, row, n, v in notes(e) if row == p.T_SYNTH and not v) == [64, 67]  # la note commune tient
    assert [x[2:] for x in said(e, p.SAY_NOTE) if x[2] == 0] == [(0, 0.0, 2, 1)]
    e.play(False)
    e.run(0.05)
    assert [n for _, row, n, v in notes(e) if row == p.T_SYNTH and not v][-1] == 60  # rien ne reste tenu
    assert len(said(e, p.SAY_START)) == len(said(e, p.SAY_STOP)) == 1


def test_a_stolen_voice_releases_its_note(player):
    e = player
    e.P[p.S_VOICES] = 1
    e.run(0.02)
    for n in range(48, 48 + dsp.N_VOICES + 2):
        e.note(p.T_SYNTH, n, 1)
        e.run(0.01)
    for n in range(48, 48 + dsp.N_VOICES + 2):
        e.note(p.T_SYNTH, n, 0)
        e.run(0.01)
    count = {}
    for _, _, n, v in notes(e):
        count[n] = count.get(n, 0) + (1 if v else -1)
    assert set(count.values()) == {0}


def test_a_muted_track_is_silent_outside_too(player):
    e = player
    e.P[p.G_TEMPO] = 120
    write(e, p.T_BASS, dict.fromkeys(range(16), (36, 1, 1)))
    e.play(True)
    e.run(0.3)
    before = len(notes(e))
    e.P[p.MUTE0 + p.T_BASS] = 1
    e.run(0.4)
    assert [x[2] for x in said(e, p.SAY_HUSH)] == [p.T_BASS]
    assert not [n for n in notes(e)[before:] if n[3]]


def test_the_clock_ignores_swing(player):
    e = player
    e.P[p.G_TEMPO], e.P[p.G_SWING] = 120, 0.4
    e.play(True)
    e.run(2.0)
    ticks = said(e, p.SAY_CLOCK)
    assert [t[0] for t in ticks] == pytest.approx([0.25 * k for k in range(len(ticks))], abs=1e-3)
    assert [t[3] / SR for t in ticks] == pytest.approx([0.125] * len(ticks), abs=1e-4)


def test_the_pitch_wheel_bends_and_comes_back(player):
    e = player
    e.P[p.BY_KEY["bass.wave"].index] = 1

    def pitch():
        x = e.run(0.4)[SR // 5 :, 0]
        spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 18))
        low = spectrum[: int(200 * (1 << 18) / SR)]
        return float(np.argmax(low)) * SR / (1 << 18)

    e.note(p.T_BASS, 45, 1)
    straight = pitch()
    e.CTL[p.C_BEND] = 200
    assert pitch() / straight == pytest.approx(2 ** (2 / 12), rel=0.006)
    e.CTL[p.C_BEND] = 0
    assert pitch() == pytest.approx(straight, rel=0.003)


# --- ce qu'entend le moteur ---


@pytest.fixture
def ears(player):
    player.shared.KEYS[0, 0, :, 0] = p.T_SYNTH
    player.shared.KEYS[0, 0, :, 1] = np.arange(128)
    return midi.Ears(player.shared)


def queue(e):
    return [tuple(int(v) for v in e.EV[p.N_EVENTS + i]) for i in range(int(e.CTL[p.C_MIDI]))]


def test_a_keyboard_plays_the_engine(player, ears):
    ears.hear(0, [0x90, 60, 80], 0.0)
    ears.hear(0, [0x90, 64, 110], 0.0)
    out = player.run(0.2)
    assert queue(player) == [(p.T_SYNTH, 60, 1), (p.T_SYNTH, 64, 2)]  # la seconde est accentuée
    assert np.abs(out).max() > 0.01
    ears.hear(0, [0x80, 60, 0], 0.1)
    ears.hear(0, [0x90, 64, 0], 0.1)  # une force nulle relâche aussi
    assert queue(player)[2:] == [(p.T_SYNTH, 60, 0), (p.T_SYNTH, 64, 0)]
    assert not ears.down


def test_the_pedal_holds_released_keys(player, ears):
    ears.hear(0, [0xB0, 64, 127], 0.0)
    ears.hear(0, [0x90, 60, 80], 0.0)
    ears.hear(0, [0x80, 60, 0], 0.1)
    assert queue(player) == [(p.T_SYNTH, 60, 1)]
    ears.hear(0, [0x90, 60, 80], 0.2)  # rejouée sous la pédale : elle repart
    ears.hear(0, [0x80, 60, 0], 0.3)
    ears.hear(0, [0xB0, 64, 0], 0.4)
    assert [v for _, _, v in queue(player)] == [1, 0, 1, 0]


def test_a_key_releases_what_it_started(player, ears):
    ears.hear(0, [0x90, 60, 80], 0.0)
    player.shared.KEYS[0, 0, :, 0] = p.T_BASS  # l'instrument affiché change pendant que la touche est tenue
    ears.hear(0, [0x80, 60, 0], 0.1)
    assert queue(player) == [(p.T_SYNTH, 60, 1), (p.T_SYNTH, 60, 0)]


def test_unplugging_releases_everything(player, ears):
    ears.hear(0, [0x90, 60, 80], 0.0)
    ears.hear(0, [0xE0, 0, 127], 0.0)
    assert player.CTL[p.C_BEND + 1] > 190
    ears.gone(0, 0.1)
    assert queue(player)[-1] == (p.T_SYNTH, 60, 0) and player.CTL[p.C_BEND + 1] == 0


def test_unplugging_a_bent_keyboard_straightens_the_machine_it_played(player):
    sent = []
    ears = midi.Ears(player.shared, lambda row, cents: sent.append((row, cents)))
    player.shared.KEYS[0, 0, :, 0] = p.T_SYNTH
    ears.hear(0, [0xE0, 0, 127], 0.0)
    ears.gone(0, 0.1)
    assert sent[0][1] > 190 and sent[-1] == (p.T_SYNTH, 0)


def test_silent_keys_and_odd_messages_are_harmless(player, ears):
    ears.hear(3, [0x90, 60, 80], 0.0)
    ears.hear(3, [0x80, 60, 0], 0.0)
    for msg in ([], [0x90], [0xC0, 3], [0xF7], [0xD0, 12]):
        ears.hear(0, msg, 0.0)
    assert queue(player) == []


# --- l'horloge d'une autre machine ---


class World:
    """Le moteur, sa sortie audio et une machine extérieure, sur une même horloge simulée."""

    def __init__(self, e, tempo, jitter=0.0005, late=0.012, seed=1):
        self.e, self.now, self.late, self.jitter = e, 100.0, late, jitter
        self.watch = Watch(e.shared, e.mem, dsp, float(SR), clock=lambda: self.now)
        self.ears = midi.Ears(e.shared)
        self.ears.follow(0)
        self.rng = np.random.default_rng(seed)
        self.gap = 2.5 / tempo
        self.next = 100.02
        self.sent = []  # l'heure exacte de chaque top depuis le départ
        self.on = False

    def run(self, seconds):
        end = self.now + seconds
        while self.now < end:
            while self.next <= self.now:
                self.ears.hear(0, [midi.CLOCK], self.next + abs(self.rng.normal(0, self.jitter)))
                if self.on:
                    self.sent.append(self.next)
                self.next += self.gap
            self.watch.before(self.now + self.late + self.rng.normal(0, 0.0003))
            self.e.owed = 1.0
            self.e.run(0.0)
            self.watch.after(BLOCK)
            self.now += BLOCK / SR

    def start(self):
        self.on = True
        self.ears.hear(0, [midi.START], self.now)

    def steps(self):
        """L'heure à laquelle s'entend chaque paire de pas."""
        shared = self.e.shared
        lines = [shared.SAY[i] for i in range(int(shared.MARK[p.K_SAID]))]
        return [float(x[0]) for x in lines if x[1] == p.SAY_CLOCK]


@pytest.mark.parametrize("tempo, swing", [(124.3, 0.0), (90.0, 0.35), (171.0, 0.2)])
def test_braise_stays_with_another_machine(player, tempo, swing):
    player.P[p.G_TEMPO], player.P[p.G_SWING] = 126, swing
    w = World(player, tempo)
    w.run(1.0)
    assert not player.playing
    w.start()
    w.run(8.0)
    assert player.playing
    ours, theirs = w.steps(), w.sent[::12]
    n = min(len(ours), len(theirs))
    assert n > 20
    off = np.array(ours[:n]) - np.array(theirs[:n])
    # le tout premier coup ne peut pas rattraper le retard de la sortie audio ; les suivants tombent ensemble
    assert abs(off[0]) < w.late + 2 * BLOCK / SR and np.abs(off[2:]).max() < 0.002
    assert w.ears.follower.gap == pytest.approx(w.gap, rel=0.002)


def test_a_change_of_tempo_a_stop_and_a_new_start(player):
    w = World(player, 120)
    w.run(0.5)
    w.start()
    w.run(3.0)
    w.gap = 2.5 / 128
    w.run(4.0)
    ours, theirs = w.steps(), w.sent[::12]
    n = min(len(ours), len(theirs))
    assert abs(np.array(ours[:n]) - np.array(theirs[:n]))[-6:].max() < 0.002
    w.ears.hear(0, [midi.STOP], w.now)
    w.on = False
    w.run(0.3)
    assert not player.playing
    w.sent.clear()
    before = len(w.steps())
    w.start()
    w.run(2.0)
    assert (
        player.X[p.X_ORIGIN] % 16 == 0
        and np.abs(np.array(w.steps()[before + 2 :][:4]) - np.array(w.sent[24::12][:4])).max() < 0.002
    )


def test_a_new_start_while_playing_restarts_the_pattern(player):
    w = World(player, 120)
    w.run(0.5)
    w.start()
    w.run(1.3)
    assert player.clock > 8
    w.sent.clear()
    w.start()
    w.run(0.3)
    assert 0 <= player.clock < 3


def test_a_machine_that_goes_silent_leaves_braise_playing(player):
    player.P[p.G_TEMPO] = 120
    w = World(player, 120)
    w.run(0.5)
    w.start()
    w.run(1.0)
    w.next = 1e9  # câble arraché
    w.run(1.5)
    assert player.playing
    assert np.diff(w.steps())[-3:] == pytest.approx([0.25] * 3, abs=0.001)


def test_braise_alone_joins_a_machine_that_only_ticks(player):
    w = World(player, 124)
    w.run(1.0)
    player.play(True)
    w.run(4.0)
    ticks = np.array([w.next - k * w.gap for k in range(400)])
    off = [np.abs(ticks - t).min() for t in w.steps()[2:]]
    assert max(off) < 0.002


# --- ce qui part vers les machines ---


@pytest.fixture
def mouth(player):
    sent = []
    m = midi.Mouth(player.shared, lambda port, *data: sent.append((port, *data)))
    m.sent = sent
    return m


def test_notes_leave_on_time_on_their_channel(mouth):
    mouth.setup({p.T_BASS: ("Minitaur", 0), 0: ("TR-08", 9)}, [], 0.0)
    mouth.take(10.0, p.SAY_NOTE, p.T_BASS, 40, 2, 0)
    mouth.take(10.1, p.SAY_NOTE, p.T_BASS, 40, 0, 0)
    mouth.take(10.0, p.SAY_NOTE, 3, 0, 1, 1)
    mouth.take(10.0, p.SAY_NOTE, p.T_SYNTH, 60, 1, 0)  # personne ne la joue
    mouth.pump(9.99)
    assert mouth.sent == []
    assert mouth.pump(10.0) <= 0.001
    assert mouth.sent == [("Minitaur", 0x90, 40, 120), ("TR-08", 0x99, 42, 88)]
    mouth.pump(10.06)
    assert mouth.sent[2:] == [("TR-08", 0x89, 42, 0)]
    mouth.pump(10.2)
    assert mouth.sent[3:] == [("Minitaur", 0x80, 40, 0)]


def test_two_voices_on_one_note_release_it_once(mouth):
    mouth.setup({p.T_SYNTH: ("A", 0)}, [], 0.0)
    for t, vel in ((1.0, 1), (1.1, 1), (1.2, 0), (1.3, 0), (1.4, 0)):
        mouth.take(t, p.SAY_NOTE, p.T_SYNTH, 60, vel, 0)
    mouth.pump(2.0)
    assert [m[1] for m in mouth.sent] == [0x90, 0x80, 0x90, 0x80]


def test_hush_and_a_changed_setup_release_everything(mouth):
    mouth.setup({p.T_SYNTH: ("A", 0), p.T_BASS: ("B", 1)}, [], 0.0)
    for row in (p.T_SYNTH, p.T_BASS):
        mouth.take(1.0, p.SAY_NOTE, row, 50, 1, 0)
    mouth.take(1.1, p.SAY_HUSH, p.T_SYNTH, 0, 0, 0)
    mouth.pump(1.2)
    assert mouth.sent[2:] == [("A", 0x80, 50, 0)]
    mouth.setup({p.T_SYNTH: ("A", 0)}, [], 0.0)
    assert mouth.sent[3:] == [("B", 0x81, 50, 0)]


def test_a_changed_channel_drops_the_notes_still_waiting(mouth):
    """Partie sur l'ancien canal, une note en attente n'aurait plus personne pour la relâcher."""
    mouth.setup({p.T_SYNTH: ("A", 0)}, [], 0.0)
    mouth.take(1.0, p.SAY_NOTE, p.T_SYNTH, 50, 1, 0)
    mouth.setup({p.T_SYNTH: ("A", 4)}, [], 0.0)
    mouth.take(1.1, p.SAY_NOTE, p.T_SYNTH, 50, 0, 0)
    mouth.pump(2.0)
    assert mouth.sent == []


@pytest.mark.parametrize("running", [True, False])
def test_leaving_stops_the_machines_that_follow(mouth, running):
    mouth.setup({p.T_SYNTH: ("A", 0)}, ["A"], 0.0)
    mouth.take(1.0, p.SAY_NOTE, p.T_SYNTH, 50, 1, 0)
    mouth.pump(1.0)
    mouth.sent.clear()
    mouth.running = running
    mouth.leave()
    assert mouth.sent == [("A", 0x80, 50, 0)] + [("A", midi.STOP)] * running


def test_the_clock_starts_stops_and_idles(player, mouth):
    player.P[p.G_TEMPO] = 125  # un top toutes les 20 ms
    mouth.setup({}, ["TR-08"], 0.0)
    now, got = 5.0, []
    mouth.idle = now
    while now < 5.2:
        mouth.pump(now)
        now += 0.001
    assert 9 <= len(mouth.sent) <= 11 and {m[1] for m in mouth.sent} == {midi.CLOCK}
    mouth.sent.clear()
    mouth.take(6.0, p.SAY_START, -1, 0, 0, 0)
    mouth.take(6.0, p.SAY_CLOCK, -1, 0.12, 0, 0)
    now = 5.99
    while now < 6.0995:
        n = len(mouth.sent)
        mouth.pump(now)
        got += [(round(now, 3), m[1]) for m in mouth.sent[n:]]
        now += 0.001
    assert got[0][1] == midi.START and [t for t, m in got[1:]] == pytest.approx(
        [6.0, 6.02, 6.04, 6.06, 6.08], abs=0.0015
    )
    mouth.sent.clear()
    mouth.take(6.1, p.SAY_STOP, -1, 0, 0, 0)
    mouth.pump(6.1)
    assert [m[1] for m in mouth.sent].count(midi.STOP) == 1


def test_a_whole_performance_leaves_nothing_hanging(player, mouth):
    """La démo entière jouée vers des machines : chaque note a sa fin, et l'horloge compte juste."""
    params, patterns, _song, _ = project.demo()
    player.P[:], player.PAT[...] = params, patterns
    w = World(player, 120)
    w.ears.follow(None)
    mouth.setup({t: ("X", midi.CHANNELS[t] - 1) for t in midi.OUTS}, ["X"], 0.0)
    player.play(True)
    began = w.now
    for _ in range(80):
        w.run(0.1)
        mouth.pump(w.now)
    lasted = w.now - began
    player.play(False)
    w.run(0.3)
    mouth.pump(w.now + 1)
    down = {}
    for _, status, *data in mouth.sent:
        if status & 0xF0 == 0x90:
            assert not down.get((status & 15, data[0]))
            down[status & 15, data[0]] = True
        elif status & 0xF0 == 0x80 and status < 0xF0:
            down[status & 15, data[0]] = False
    assert len(down) > 5 and not any(down.values())
    start = next(i for i, m in enumerate(mouth.sent) if m[1] == midi.START)
    stop = next(i for i, m in enumerate(mouth.sent) if m[1] == midi.STOP)
    ticks = sum(m[1] == midi.CLOCK for m in mouth.sent[start:stop])
    assert ticks == pytest.approx(lasted * float(params[p.G_TEMPO]) / 2.5, abs=2)


# --- les réglages ---


def test_settings_survive_a_damaged_file(tmp_path):
    path = tmp_path / "d" / "midi.json"
    s = midi.default_settings()
    s["accent"], s["follow"] = 90, "TR-08"
    s["links"].append(
        {"device": "K", "channel": 0, "kind": "cc", "number": 21, "to": "synth.cutoff", "line": True, "endless": False}
    )
    midi.save_settings(path, s)
    assert midi.load_settings(path) == s
    path.write_text("{")
    assert midi.load_settings(path) == midi.default_settings()
    path.write_text(
        json.dumps(
            {"accent": "fort", "outs": {"0": {"port": 3, "channel": 99}}, "links": [1, {"device": "K"}], "devices": []}
        )
    )
    odd = midi.load_settings(path)
    assert odd["accent"] == 100 and odd["outs"]["0"] == {"port": None, "channel": 16} and odd["links"] == []


# --- un processus qui tombe ---


def falls(name, pipe, again=False):
    """Comme la bibliothèque quand le système refuse le MIDI : plus rien, sans un mot."""
    os._exit(1)


def explains(name, pipe, again=False):
    pipe.send(("error", "bibliothèque absente"))
    os._exit(0)


def told(m, until, seconds=20.0):
    out, end = [], time.perf_counter() + seconds
    while time.perf_counter() < end:
        if (msg := m.poll()) is not None:
            out.append(msg)
            if msg[0] == until:
                return out
        time.sleep(0.002)
    raise AssertionError(out)


@pytest.mark.parametrize("how, reason", [(falls, "le processus MIDI s'est arrêté"), (explains, "bibliothèque absente")])
def test_it_gives_up_after_a_few_tries_and_starts_again_on_request(player, monkeypatch, how, reason):
    monkeypatch.setattr(midi, "midi_process", how)
    monkeypatch.setattr(midi, "WAITS", (0.01, 0.02))
    m = midi.Midi(player.shared)
    m.start()
    assert told(m, "error") == [("fell", reason), ("fell", reason), ("error", reason)]
    time.sleep(0.05)
    assert m.poll() is None and m.pipe is None and not m.again  # il n'insiste pas
    m.order("settings", {})  # sans processus, un ordre ne fait pas de bruit
    m.revive()
    assert [k for k, _ in told(m, "error")] == ["fell", "fell", "error"]
    m.stop()


def test_a_process_that_held_long_enough_gives_all_its_tries_back(player, monkeypatch):
    monkeypatch.setattr(midi, "midi_process", falls)
    m = midi.Midi(player.shared)
    m.start()
    m.tries = len(midi.WAITS)
    m.born -= 2 * midi.CALM
    assert told(m, "fell") and m.tries == 1
    m.stop()  # quitter pendant l'attente n'en relance pas un
    assert not m.again


def test_a_replacement_does_not_double_the_clock(player):
    """Relancé pendant la lecture, il n'ajoute pas l'horloge de repos à celle du morceau."""
    player.play(True)
    player.run(0.1)
    sent = []
    mouth = midi.Mouth(player.shared, lambda *m: sent.append(m))
    mouth.setup({}, ["TR-08"], 0.0)
    for k in range(100):
        mouth.pump(5.0 + k / 1000)
    assert not sent


def test_more_events_than_the_ring_holds(player, ears):
    m = midi.Midi(player.shared)
    for k in range(p.N_HEAR + 40):
        ears.hear(0, [0xB0, 20, k % 128], 1.0)
    got = m.events()
    assert len(got) == p.N_HEAR and got[-1][5] == (p.N_HEAR + 39) % 128 and m.events() == []
