"""La mémoire du jeu : ce que le moteur note, et le morceau qu'on en tire. Il doit rejouer ce qu'on a entendu."""

import numpy as np
import pytest
from rig import HAT, KICK, SR, SY, Player

from braise import diary, impro, project
from braise import params as p
from braise.engine import BLOCK, render_offline
from braise.pads import Pads
from braise.song import Song

STEP = 6000  # échantillons par pas à 120 BPM
BA = p.T_BASS


class Stage:
    """Un musicien : il joue sur un vrai moteur, geste après geste, et Braise écoute."""

    def __init__(self):
        self.engine = e = Player()
        e.P[:] = project.default_params()
        e.P[p.G_TEMPO] = 120
        e.PAT[...] = project.empty_patterns()
        for n, row in enumerate((KICK, HAT)):
            e.PAT[n, row, ::4, p.P_VEL] = 1
            for s in range(0, 16, 2 + n):
                project.set_notes(e.PAT[n, BA, s], [36 + s % 5])
                e.PAT[n, BA, s, p.P_VEL] = 1
        self.song, self.pads, self.owner = Song(), Pads(), object()
        self.publish()
        self.memory = diary.Memory(e)
        self.heard = []

    def publish(self):
        """Donne le morceau au moteur, une fois qu'il a lu le précédent."""
        self.engine.run(0.02)
        assert self.engine.publish(self.song)

    def play(self, steps, *acts):
        """Joue autant de pas. `acts` : (à quel pas, ce que fait la main)."""
        e, todo = self.engine, sorted(acts, key=lambda a: a[0])
        e.play(True)
        for n in range(0, int(steps * STEP), BLOCK):
            while todo and todo[0][0] * STEP <= n:
                todo.pop(0)[1](e)
            self.heard.append(e.run(BLOCK / SR))
            if n // BLOCK % 5 == 0:
                self.listen()
        self.listen()

    def listen(self):
        self.memory.tick(self.song, self.pads, self.owner)

    def stop(self):
        self.engine.play(False)
        self.engine.run(0.02)
        self.listen()
        return self.memory.past[-1] if self.memory.past else None

    def replay(self, passage, **how):
        """Le morceau tiré de ce passage, et de combien il s'écarte de ce qu'on a entendu, mesure par mesure, en dB."""
        out = impro.compose(passage, p.MAX_BARS, **how)
        again, first = render_offline(*out), np.concatenate(self.heard)
        n = min(len(again), len(first))
        gap = (first[:n] - again[:n])[: n // (16 * STEP) * 16 * STEP].reshape(-1, 16 * STEP * 2)
        return out, 10 * np.log10((gap**2).mean(axis=1) + 1e-18)


@pytest.fixture
def stage():
    s = Stage()
    yield s
    s.engine.stop()


def turn(index, value):
    return lambda e: e.P.__setitem__(index, value)


def press(row, note, vel=1):
    return lambda e: e.note(row, note, vel)


def written(patterns, song, row, field=p.P_VEL):
    """Ce que joue une rangée d'un bout à l'autre du morceau, pas par pas."""
    out, first = [], 0
    for b, n in enumerate(song.chain[: song.size]):
        first = b if b and song.chain[b - 1] != n else first
        size = project.length(patterns[n, row])
        out += [int(patterns[n, row, ((b - first) * 16 + s) % size, field]) for s in range(16)]
    return out


# --- ce qu'on retient ---
def test_a_passage_goes_from_start_to_stop(stage):
    stage.play(40)
    assert stage.memory.now.bars == 2  # la troisième mesure n'est pas finie
    passage = stage.stop()
    assert stage.memory.now is None and passage.bars == 3 and 39.5 < passage.end < 40.5
    stage.play(10)
    stage.stop()
    assert stage.memory.past == [passage]  # un départ manqué ne compte pas
    stage.play(33)
    assert stage.memory.latest() is stage.memory.now and stage.stop() is not passage
    assert passage.seconds(2) == pytest.approx(4)


def test_only_the_hand_is_remembered(stage):
    stage.song = Song([0, 1, 0, 1])
    stage.publish()
    stage.engine.song_mode = True
    stage.play(40)
    assert stage.stop() is None
    stage.engine.song_mode = False
    stage.play(18)
    stage.owner = object()  # un autre projet s'ouvre pendant que ça joue
    stage.play(30)
    assert not stage.memory.past and stage.memory.now.first == 32


def test_a_long_passage_forgets_its_beginning(stage, monkeypatch):
    monkeypatch.setattr(diary, "MAX_BARS", 4)
    monkeypatch.setattr(diary, "SPARE", 2)
    stage.play(16 * 9 + 4, (3.0, turn(p.S_CUT, 700.0)), (100.0, turn(p.S_CUT, 900.0)))
    q = stage.memory.now
    assert q.first == 64 and len(q.steps) // 16 == 5 and q.bars == 4
    assert q.knobs[p.S_CUT] == 700 and [(i, v) for _, i, v in q.turns] == [(p.S_CUT, 900.0)]


def test_what_is_being_kept_stays_as_it_was(stage, monkeypatch):
    """Le morceau s'écrit dans un fil à part pendant que ça joue, et que le début s'oublie."""
    monkeypatch.setattr(diary, "MAX_BARS", 4)
    monkeypatch.setattr(diary, "SPARE", 2)
    stage.play(16 * 4 + 4, (3.0, turn(p.S_CUT, 700.0)))
    kept = stage.memory.now.frozen()
    before = kept.knobs.copy(), list(kept.steps), list(kept.turns)
    stage.play(16 * 5)
    assert stage.memory.now.first > 0 and stage.memory.now.knobs[p.S_CUT] == 700
    assert np.array_equal(kept.knobs, before[0]) and (kept.steps, kept.turns) == before[1:] and kept.first == 0


def test_a_frozen_screen_loses_nothing_but_the_join(stage, monkeypatch):
    stage.play(40)
    monkeypatch.setattr(diary, "N_LOG", 4)
    stage.engine.run(2.5)
    stage.listen()
    assert stage.memory.now is None and stage.memory.past[0].bars == 3


# --- le morceau rejoue l'impro ---
def test_the_song_plays_the_same_sound(stage):
    m = p.MUTE0
    stage.play(
        16 * 9,
        (20.0, lambda e: e.select(1)),
        (36.5, turn(m + BA, 1.0)),
        (43.2, turn(m + BA, 0.0)),
        (50.0, lambda e: e.CTL.__setitem__(p.C_MUTES + KICK, 2)),
        (90.0, lambda e: e.CTL.__setitem__(p.C_MUTES + KICK, 1)),
        (70.0, lambda e: e.transpose(0, 5)),
        (85.0, lambda e: e.transpose(0, 0)),
        (98.0, lambda e: e.select(0)),
        (105.0, lambda e: setattr(e, "sweep", (0.7, 0.4))),
        (107.0, lambda e: setattr(e, "sweep", (0.0, 0.0))),
        (118.0, lambda e: setattr(e, "stage", p.H_QUARTER)),
        (122.0, lambda e: setattr(e, "stage", p.H_HUSH | p.H_THROW)),
        (125.0, lambda e: setattr(e, "stage", 0)),
    )
    (_, patterns, song, _), gap = stage.replay(stage.stop())
    assert song.chain[: song.size].tolist() == [0, 0, 1, 1, 1, 1, 1, 0, 0]
    assert np.array_equal(patterns[:2], stage.engine.PAT[:2])  # les motifs lancés sont repris tels quels
    assert song.mute[:, KICK].nonzero()[0].tolist() == [4, 5]
    assert {p.PARAMS[i].key for i in song.lanes} == {
        "bass.mute",
        "bass.shift",
        "stage.sweep",
        "stage.res",
        "stage.stutter",
        "stage.throw",
        "stage.hush",
    }
    assert gap.max() < -45, gap.round()


def test_a_turned_knob_becomes_a_movement(stage):
    sweep = [(20 + k / 4, turn(p.B_CUT, 200.0 + 40 * k)) for k in range(48)]
    stage.play(16 * 5, *sweep, (60.0, turn(p.B_CUT, 300.0)), (70.0, turn(p.B_LEVEL, 0.2)))
    (params, _, song, _), gap = stage.replay(stage.stop())
    assert set(song.lanes) == {p.B_CUT, p.B_LEVEL} and params[p.B_CUT] == project.default_params()[p.B_CUT]
    points = song.lanes[p.B_CUT]
    assert len(points) < 16  # assez peu pour se retoucher à la main
    low, high = (p.PARAMS[p.B_CUT].to_norm(v) for v in (300.0, 200.0 + 40 * 47))
    assert points[-2:] == [(pytest.approx(3.75, abs=4e-3), pytest.approx(high)), (points[-2][0], pytest.approx(low))]
    assert gap.max() < -35, gap.round()


def test_a_loop_of_steps_becomes_a_pattern(stage):
    stage.play(64, (20.0, lambda e: e.hold_steps([0, 1], [BA])), (29.0, lambda e: e.hold_steps([], [])))
    (_, patterns, song, _), gap = stage.replay(stage.stop())
    chain = song.chain[: song.size].tolist()
    assert chain[0] == 0 and chain[1] == 8 and chain[2:] == [0, 0]
    assert written(patterns, song, BA)[20:29] == [1] + [1, 0] * 4
    assert gap.max() < -60, gap.round()


def test_looped_gestures_and_uneven_rows_follow(stage):
    e = stage.engine
    project.set_length(e.PAT[0, BA], 6)
    e.PAT[0, KICK, 4, p.P_ODDS] = 103  # une fois sur trois
    stage.song.moves[0] = {p.B_CUT: np.sin(np.arange(24 * p.MOVE_RES) / 9) * 0.2}
    stage.publish()
    stage.play(16 * 7, (40.0, lambda e: e.select(1)), (72.0, lambda e: e.select(0)))
    (_, patterns, song, _), gap = stage.replay(stage.stop())
    assert song.chain[: song.size].tolist() == [0, 0, 0, 1, 1, 0, 0]
    assert song.moves[0][p.B_CUT] is stage.song.moves[0][p.B_CUT] and gap.max() < -60, gap.round()
    assert project.length(patterns[0, BA]) == 6


def test_an_edited_pattern_keeps_both_states(stage):
    def drop(e):
        e.PAT[0, KICK] = 0

    stage.play(16 * 6, (62.0, drop))
    (_, patterns, song, _), gap = stage.replay(stage.stop())
    assert np.array_equal(np.array(written(patterns, song, KICK)).reshape(6, 16).sum(axis=1), [4, 4, 4, 4, 0, 0])
    assert gap.max() < -60, gap.round()


# --- les notes de la main ---
def test_a_played_line_is_written_on_the_grid(stage):
    stage.play(
        48,
        (17.1, press(SY, 60)),
        (19.9, press(SY, 60, 0)),
        (21.8, press(SY, 63, 2)),
        (22.4, press(SY, 63, 0)),
        (24.0, press(SY, 65)),
        (26.1, press(SY, 67)),  # avant d'avoir lâché l'autre : la note glisse
        (26.3, press(SY, 65, 0)),
        (28.0, press(SY, 67, 0)),
    )
    _, patterns, song, _ = impro.compose(stage.stop(), 99)
    vel, note, tie = (written(patterns, song, SY, f)[16:32] for f in (p.P_VEL, p.P_NOTE, p.P_TIE))
    assert vel == [0, 1, 1, 1, 0, 0, 2, 0, 1, 1, 1, 1, 0, 0, 0, 0]
    assert [n for n, v in zip(note, vel, strict=True) if v] == [60, 60, 60, 63, 65, 65, 67, 67]
    assert [s for s, t in enumerate(tie) if t] == [1, 2, 8, 9, 10]
    assert written(patterns, song, BA)[:16] == [1, 0] * 8  # le reste du motif n'a pas bougé


def test_latency_and_a_loose_hand(stage):
    stage.play(32, (18.7, press(SY, 60)), (19.2, press(SY, 60, 0)))
    passage = stage.stop()
    late = 0.5 * 15 / 120  # on jouait sur un son en retard d'un demi-pas
    for how, step, off in (({}, 19, 0), ({"late": late}, 18, 0), ({"late": late, "loose": True}, 18, 20)):
        _, patterns, song, _ = impro.compose(passage, 99, **how)
        assert np.flatnonzero(written(patterns, song, SY)).tolist() == [step]
        assert written(patterns, song, SY, p.P_SHIFT)[step] == pytest.approx(off, abs=5)


def test_chords_join_those_of_the_pattern(stage):
    e = stage.engine
    e.P[p.S_VOICES] = 1
    project.set_notes(e.PAT[0, SY, 4], [48])
    e.PAT[0, SY, 4, p.P_VEL] = 1
    stage.play(
        32,
        *((20.0, press(SY, n)) for n in (60, 64)),
        *((22.2, press(SY, n, 0)) for n in (60, 64)),
        (30.0, press(SY, 72)),
    )
    _, patterns, song, _ = impro.compose(stage.stop(), 99)
    cells = patterns[song.chain[1], SY]
    assert sorted(project.notes_of(cells[4])) == [48, 60, 64] and sorted(project.notes_of(cells[5])) == [60, 64]
    assert [int(cells[s, p.P_TIE]) for s in (4, 5)] == [1, 0]
    assert project.notes_of(cells[14]) == [72] and cells[15, p.P_VEL] == 1


def test_a_transposed_hand_keeps_its_note(stage):
    stage.play(32, (10.0, lambda e: e.transpose(SY - BA, 7)), (20.0, press(SY, 60)), (20.6, press(SY, 60, 0)))
    _, patterns, song, _ = impro.compose(stage.stop(), 99)
    assert written(patterns, song, SY, p.P_NOTE)[20] == 53  # le mouvement ajoutera sept demi-tons
    assert p.BY_KEY["synth.shift"].index in song.lanes


def test_a_silenced_drum_still_plays_by_hand(stage):
    """Couper le kick, puis le jouer soi-même : le morceau garde les coups de la main, pas ceux du motif."""
    hits = [press(KICK, 0), press(KICK, 0, 0)]
    stage.play(
        64, (16.0, turn(p.MUTE0 + KICK, 1.0)), (35.0, hits[0]), (35.2, hits[1]), (62.0, turn(p.MUTE0 + KICK, 0.0))
    )
    _, patterns, song, _ = impro.compose(stage.stop(), 99)
    assert song.mute[:4, KICK].tolist() == [False, True, False, False]
    assert np.flatnonzero(written(patterns, song, KICK)[32:48]).tolist() == [3]
    assert song.lanes[p.MUTE0 + KICK] == [(0.0, 0.0), (3.0, 1.0), (pytest.approx(3.875, abs=4e-3), 0.0)]


# --- les limites ---
def bar_of(n):
    cells = np.zeros((16, p.N_ROWS, p.N_FIELDS), np.int16)
    cells[:, 0, p.P_VEL] = [1 + (n >> k & 1) for k in range(16)]
    return impro.Bar(cells, {})


def test_the_longest_set_always_fits():
    bars = [bar_of(n) for n in range(p.MAX_BARS)]
    chain, sheets = impro.arrange(bars, {}) or impro.packed(bars)
    assert len(chain) == p.MAX_BARS and len(sheets) == p.N_PATTERNS
    mixed = [bar_of(n if n % 2 else 0) for n in range(p.MAX_BARS)]  # une mesure sur deux déjà connue : trop de motifs
    assert impro.arrange(mixed, {}) is None
    chain, sheets = impro.packed(mixed)
    first = {n: chain.index(n) for n in sheets}
    assert all(sheets[n].bar((b - first[n]) * 16).key == mixed[b].key for b, n in enumerate(chain))


def test_a_file_only_asks_for_the_new_version_when_it_must():
    params, patterns = project.default_params(), project.empty_patterns()
    patterns[31, 0, 0, p.P_VEL] = 1
    assert project.to_dict(params, patterns)["braise"] == 3
    patterns[63, 0, 0, p.P_VEL] = 1
    data = project.to_dict(params, patterns, Song([63]))
    _, again, song, _ = project.from_dict(data)
    assert data["braise"] == 4 and np.array_equal(again, patterns) and song.chain[0] == 63


def test_a_cut_is_whole_bars_and_what_is_left():
    whole, points = impro.cuts(0.0, [8.0, 60.0], [1.0, 0.0], 0, 5)
    assert whole.tolist() == [False, True, True, False, False]
    assert points == [(0.0, 0.0), (0.5, 1.0), (1.0, 0.0), (3.0, 1.0), (3.75, 0.0)]
    whole, points = impro.cuts(1.0, [], [], 0, 3, {1})
    assert whole.tolist() == [True, False, True] and points == []
