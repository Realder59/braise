"""Les boucles : leur durée, leurs morceaux, et la place de chacun dans le motif."""

import numpy as np
import pytest
from rig import SR, db, sine

from braise import loops, pads
from braise.project import NOTE_RANGE
from braise.stretch import RATE


@pytest.mark.parametrize(
    ("beats", "goal"),
    [(4.2, 4), (8.05, 8), (12.1, 12), (11.0, 8), (6.1, 8), (0.9, 1), (0.52, 0.5), (0.01, 0.25), (3.0, 4), (31.9, 32)],
)
def test_the_length_a_loop_was_meant_to_have(beats, goal):
    assert loops.near(beats) == goal


def test_pieces_played_in_a_row_are_the_loop_again():
    """Chacun déborde sur le suivant juste le temps que le suivant s'ouvre : ni trou ni bosse à la couture."""
    x = sine(110.0, 0.5, 2.0)
    out = np.zeros((len(x) + 200, 2), np.float32)
    made = loops.pieces(x, loops.even(len(x), 7), loop=True)
    assert len(made) == 7
    for at, y in made:
        opens = np.minimum(1.0, np.arange(1, len(y) + 1) / loops.SEAM)[:, None] if at else 1.0
        out[at : at + len(y)] += (y * opens)[: len(out) - at]
    assert np.abs(out[: len(x)] - x).max() < 0.03


def test_silent_pieces_are_left_out():
    x = np.zeros((SR, 2), np.float32)
    x[: SR // 4] = x[SR // 2 : 3 * SR // 4] = 0.5
    assert [at for at, _ in loops.pieces(x, loops.even(SR, 4), loop=False)] == [0, SR // 2]


def test_a_loop_is_cut_where_it_strikes():
    x = np.zeros((SR, 2), np.float32)
    hits = [0, 9000, 21000, 40000]
    for k, at in enumerate(hits):
        t = np.arange(4000) / SR
        x[at : at + 4000] += ((0.3 + 0.2 * k) * np.sin(2 * np.pi * 900 * t) * np.exp(-60 * t))[:, None]
    edges = loops.at_attacks(x, 16)
    assert len(edges) == 5 and np.abs(np.array(edges[:-1]) - hits).max() < 100
    assert len(loops.at_attacks(x, 3)) <= 4  # pas plus de morceaux que de pads
    assert loops.at_attacks(x[:4000], 16) == [0, 4000]


def test_a_hit_finds_its_step_even_with_swing():
    assert loops.step_for(5.0, 0.0) == (5, 0) and loops.step_for(5.3, 0.0) == (5, 30)
    assert loops.step_for(4.8, 0.0) == (5, -20)
    swing = 0.2
    for at in (0.0, 1.0, 1.2, 2.5, 3.9, 6.05, 7.2):
        step, shift = loops.step_for(at, swing)
        assert loops.place_of(step, shift, swing) == pytest.approx(at, abs=0.01)


@pytest.mark.parametrize("swing", [0.0, 0.17])
def test_edges_move_to_where_a_pattern_can_replay_them(swing):
    edges = [0, 9001, 20300, 47111, 64023, 96000]
    moved = loops.on_the_grid(edges, 16, swing)
    assert moved[0] == 0 and moved[-1] == 96000
    for old, new in zip(edges[1:-1], moved[1:-1], strict=True):
        assert 0 <= old - new + 1 <= 6000 * 0.0125 + 2  # un peu avant l'attaque, jamais après
        assert abs(loops.place_of(*loops.step_for(new / 6000, swing), swing) * 6000 - new) <= 1


def test_a_sound_keeps_its_level_once_at_its_peak():
    x, peak = loops.full(sine(200.0, 0.3, 0.2))
    assert abs(np.abs(x).max() - 1.0) < 1e-3 and peak == pytest.approx(0.3, abs=1e-3)
    assert loops.level_for(peak) ** 2 * loops.SOFT == pytest.approx(peak)
    assert loops.full(np.zeros((10, 2), np.float32))[1] == 0.0


def test_a_made_sound_goes_through_the_library_untouched():
    x = 0.7 * np.random.default_rng(3).uniform(-1, 1, (6000, 2)).astype(np.float32)
    first = pads.make("Boucle", x, 8.0)
    pads.store([first])
    assert (pads.LIBRARY / f"{first.id}.flac").exists() and RATE == pads.RATE
    second = pads.make("Étirée", x[::-1], 4.0, first.id)
    kit = pads.Pads()
    kit.sounds[2], kit.sounds[3] = first, second
    said = pads.to_dict(kit, embed=True)
    pads._loaded.clear()
    back = pads.from_dict(said, NOTE_RANGE)
    assert back.sounds[2].beats == 8.0 and np.array_equal(back.sounds[2].data, first.data)
    assert back.sounds[3].source == first.id and pads.source_of(back.sounds[3]).id == first.id
    assert db(first.data - x) < -120


def test_a_project_may_lie_about_a_loop():
    kit = pads.Pads()
    kit.sounds[0] = pads.make("x", sine(300.0, 0.5, 0.2))
    said = pads.to_dict(kit, embed=False)
    for beats, source in (("huit", "../../x"), (-3, 5), (float("nan"), ""), (1e9, None)):
        said["jeu_b"][0] |= {"temps": beats, "source": source}
        assert (
            pads.from_dict(said, NOTE_RANGE).sounds[0].beats,
            pads.from_dict(said, NOTE_RANGE).sounds[0].source,
        ) == (0.0, "")
    kit.sounds[0] = pads.make("y", sine(300.0, 0.5, 0.2), 4.0, "a" * 40)  # la source n'est plus nulle part
    assert pads.source_of(kit.sounds[0]) is kit.sounds[0]
