"""Étirer sans changer de hauteur : ce qui tient reste juste et régulier, ce qui frappe reste sec et à sa place."""

import numpy as np
import pytest
from rig import SR, cents, db, sine

from braise import stretch
from braise.stretch import attacks


def clicks(every, seconds=2.0, hz=1800.0, fall=400.0):
    """Des coups secs, tous les tant d'échantillons."""
    n = int(seconds * SR)
    t = np.arange(n) % every / SR
    x = 0.6 * np.sin(2 * np.pi * hz * t) * np.exp(-t * fall)
    return np.repeat(x[:, None], 2, axis=1).astype(np.float32)


@pytest.mark.parametrize("ratio", [0.6, 0.8, 0.954, 1.05, 1.27, 1.9])
@pytest.mark.parametrize("hz", [55.0, 440.0, 3000.0])
def test_a_held_note_keeps_its_pitch_and_its_level(ratio, hz):
    x = sine(hz, 0.5, 2.0)
    y = stretch.stretch(x, round(len(x) * ratio))
    assert len(y) == round(len(x) * ratio) and y.dtype == np.float32
    middle = y[SR // 8 : -SR // 8, 0]
    top = np.argmax(np.abs(np.fft.rfft(middle * np.hanning(len(middle)), 64 * SR))) / 64
    assert abs(cents(top, hz)) < 3
    levels = [db(middle[a : a + 2400]) for a in range(0, len(middle) - 2400, 1200)]
    assert max(levels) - min(levels) < 1.0 and abs(db(middle) - db(x)) < 0.5


@pytest.mark.parametrize("ratio", [0.7, 0.93, 1.08, 1.5])
def test_hits_stay_sharp_and_land_in_time(ratio):
    x = clicks(12000)
    y = stretch.stretch(x, round(len(x) * ratio))
    found = attacks(y)
    assert np.abs(found - np.arange(8) * 12000 * ratio).max() < 100
    for a in np.round(np.arange(1, 8) * 12000 * ratio).astype(int):
        before, hit = y[a - 2400 : a - 120, 0], y[a : a + 480, 0]
        assert np.abs(hit).max() > 0.5  # il frappe aussi fort
        assert np.abs(before).max() < 0.02  # et rien ne l'annonce


def test_a_note_held_under_the_hits_does_not_waver():
    """Recopier une attaque ne doit pas couper la nappe qui tenait dessous."""
    x = sine(220.0, 0.3, 2.0) + clicks(12000, hz=4000.0)
    y = stretch.stretch(x, round(len(x) * 1.13))
    spectrum = np.fft.rfft(y[:, 0])
    spectrum[np.fft.rfftfreq(len(y), 1 / SR) > 800] = 0
    low = np.fft.irfft(spectrum, len(y))[SR // 8 : -SR // 8]
    levels = [db(low[a : a + 1200]) for a in range(0, len(low) - 1200, 600)]
    assert max(levels) - min(levels) < 3.0


def test_a_loop_still_turns_without_a_seam():
    x = sine(110.0, 0.5, 2.0)  # 220 périodes juste : il boucle
    y = stretch.stretch(x, 90001)[:, 0]
    twice = np.concatenate((y, y))
    bend = np.abs(np.diff(twice, 2))
    assert bend[len(y) - 40 : len(y) + 40].max() < 2 * bend[20000:40000].max()


def test_both_sides_stay_together():
    """Une image stéréo étirée côté par côté se mettrait à flotter."""
    x = sine(330.0, 0.5, 1.5)
    x[:, 1] = -0.5 * x[:, 0]
    y = stretch.stretch(x, 90000)
    assert np.allclose(y[:, 1], -0.5 * y[:, 0], atol=1e-4)


def test_nothing_to_do_changes_nothing():
    x = sine(330.0, 0.5, 0.5)
    assert np.array_equal(stretch.stretch(x, len(x)), x)
    assert len(stretch.stretch(x[:0], 100)) == 0
    assert np.isfinite(stretch.stretch(x[:300], 500)).all()  # plus court qu'une seule tranche
    assert not np.abs(stretch.stretch(np.zeros((9000, 2), np.float32), 12000)).any()


def test_attacks_are_found_where_they_start():
    x = clicks(9000, 1.5) + 0.002 * np.random.default_rng(1).normal(size=(72000, 2)).astype(np.float32)
    assert np.abs(attacks(x) - np.arange(8) * 9000).max() < 60
    assert not len(attacks(np.zeros((48000, 2), np.float32)))
    assert not len(attacks(x[:500]))
    held = attacks(sine(110.0, 0.5, 2.0))
    assert len(held) <= 1  # une note tenue ne commence qu'une fois
