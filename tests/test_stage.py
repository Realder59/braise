"""Les effets de scène, tenus à la main sur tout le mélange, et les coupures préparées."""

import numpy as np
import pytest
from rig import SR, Rig, db

from braise import params as p
from braise import project
from braise.song import Song

BEAT = SR // 2  # 120 BPM


def groove(**values):
    rig = Rig(tempo=120, **values)
    rig.CTL[p.C_PLAY] = 1
    rng = np.random.default_rng(2)
    for row in range(p.N_DRUMS):
        rig.PAT[0, row, :16, p.P_VEL] = rng.integers(0, 3, 16)
    for row, note in ((p.T_BASS, 33), (p.T_SYNTH, 57)):
        for s in range(16):
            rig.PAT[0, row, s, :2] = (s % 3 > 0, note + int(rng.integers(0, 12)))
    return rig


def bands(x, *edges):
    spec = np.abs(np.fft.rfft(x[:, 0] * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return [10 * np.log10(spec[(f >= a) & (f < b)].sum() + 1e-12) for a, b in edges]


def test_at_rest_the_stage_is_transparent():
    a, b = groove(), groove()
    x = [a.run(1.0), a.run(3.0)]
    b.run(1.0)
    b.CTL[p.C_HOLD], b.CTL[p.C_SWEEP], b.CTL[p.C_RES] = 255, -700, 500
    b.run(0.0)
    b.CTL[p.C_HOLD] = b.CTL[p.C_SWEEP] = b.CTL[p.C_RES] = 0
    assert np.array_equal(b.run(3.0), x[1])


def test_the_sound_comes_back_exactly_after_an_effect():
    """Un effet lâché ne laisse aucune trace, hors écho et réverbération."""
    a, b = groove(), groove()
    for hold in (p.H_HALF, p.H_BRAKE, p.H_THIN, p.H_EIGHTH):
        b.CTL[p.C_HOLD] = hold
        a.run(0.4), b.run(0.4)
        b.CTL[p.C_HOLD] = 0
        a.run(0.1), b.run(0.1)
    x, y = a.run(1.0)[SR // 2 :], b.run(1.0)[SR // 2 :]
    assert np.abs(x - y).max() < 1e-6
    assert a.X[p.X_AT] == b.X[p.X_AT]  # le séquenceur n'a rien su


@pytest.mark.parametrize("hold, split", [(p.H_BEAT, 1), (p.H_HALF, 2), (p.H_QUARTER, 4), (p.H_EIGHTH, 8)])
def test_stutter_repeats_the_slice_it_caught(hold, split):
    size = BEAT // split
    rig, dry = groove(), groove()
    late = size // 3  # la main arrive après le début de la case
    rig.run((2 * BEAT + late) / SR)
    dry.run((2 * BEAT + late) / SR)
    rig.CTL[p.C_HOLD] = hold
    x, y = rig.run(4 * BEAT / SR), dry.run(4 * BEAT / SR)
    n = size - late
    assert np.abs(x[: n - 40] - y[: n - 40]).max() < 2e-3  # la case se joue d'abord jusqu'au bout
    for k in range(1, 4 * split - 1):  # puis elle revient, pile sur la grille
        again = x[k * size : k * size + n]
        assert np.abs(again[300:] - y[300:n]).max() < 0.03
    assert db(y[:n]) > -60


def test_stutter_neither_clicks_in_nor_out():
    rig = Rig(tempo=120, synth__as=1, synth__cutoff=400, synth__env=0, synth__reso=0, synth__lev2=0, synth__sub=0)
    rig.note(p.T_SYNTH, 45)
    rig.run(1.0)
    assert np.abs(rig.run(1.0)).max() > 0.08  # une coupe franche dépasserait 0,05
    for hold in (p.H_QUARTER, p.H_EIGHTH, p.H_BEAT, 0, p.H_BRAKE, 0, p.H_HUSH, 0, p.H_THIN, 0, p.H_THROW, 0):
        rig.CTL[p.C_HOLD] = hold
        loudest = np.abs(np.diff(rig.run(0.33)[:, 0], 2)).max()
        assert loudest < 0.004, hold


def test_brake_slows_down_to_silence():
    rig = Rig(synth__as=1, synth__cutoff=9000, synth__env=0, synth__lev2=0, synth__sub=0, synth__wave1=2)
    rig.note(p.T_SYNTH, 81)
    rig.run(1.0)
    rig.CTL[p.C_HOLD] = p.H_BRAKE
    x = rig.run(1.5)[:, 0]

    def count(a, b):
        return int((np.diff(np.sign(x[int(a * SR) : int(b * SR)])) != 0).sum())

    first, later = count(0.0, 0.1), count(0.6, 0.7)
    assert 0.2 < later / first < 0.45
    assert db(x[int(1.1 * SR) :]) < -70


def test_hush_leaves_the_echo_ringing():
    levels = []
    for sends in (0.0, 0.6):
        rig = groove(synth__delay=sends, synth__reverb=sends, fx__rtime=4)
        rig.run(2.0)
        rig.CTL[p.C_HOLD] = p.H_HUSH
        rig.run(0.1)
        levels.append(db(rig.run(0.4)))
    assert levels[0] < -90 < -45 < levels[1]


def test_throw_feeds_the_echo():
    out = []
    for hold in (0, p.H_THROW):
        rig = groove()
        rig.run(1.0)
        rig.CTL[p.C_HOLD] = hold
        rig.run(1.0)
        rig.CTL[p.C_HOLD] = p.H_HUSH
        rig.run(0.1)
        out.append(db(rig.run(0.5)))
    assert out[0] < -80 and out[1] > -40
    assert np.abs(rig.run(1.0)).max() < 1


def test_thin_and_sweep_take_away_one_side():
    low, high = (30, 110), (3000, 12000)

    def after(**ctl):
        rig = groove()
        rig.run(1.0)
        for name, value in ctl.items():
            rig.CTL[getattr(p, name)] = value
        rig.run(0.5)
        return bands(rig.run(2.0), low, high)

    dry, thin, left, right = after(), after(C_HOLD=p.H_THIN), after(C_SWEEP=-700), after(C_SWEEP=600)
    assert thin[0] < dry[0] - 20 and abs(thin[1] - dry[1]) < 1.5
    assert left[1] < dry[1] - 40 and abs(left[0] - dry[0]) < 3
    assert right[0] < dry[0] - 40 and right[1] > dry[1] - 6


@pytest.mark.parametrize("rate", [44100, 96000])
def test_everything_at_once_stays_in_bounds(rate):
    rng = np.random.default_rng(4)
    rig = Rig(rate, tempo=40, fx__drive=1, fx__master=1)
    rig.CTL[p.C_PLAY] = 1
    rig.PAT[0, : p.T_PADS, :16, p.P_VEL] = 2
    for _ in range(40):
        rig.CTL[p.C_HOLD] = rng.integers(0, 256)
        rig.CTL[p.C_SWEEP], rig.CTL[p.C_RES] = rng.integers(-1000, 1001), rng.integers(0, 1001)
        rig.P[p.G_TEMPO] = rng.integers(40, 221)
        x = rig.run(0.15)
        assert np.isfinite(x).all() and np.abs(x).max() < 1
    assert rig.X[p.X_FAULTS] == 0


def test_prepared_mutes_fall_on_the_bar():
    rig = Rig(tempo=120)
    rig.CTL[p.C_PLAY] = 1
    rig.PAT[0, :2, :16, p.P_VEL] = 1
    rig.P[p.MUTE0 + 1] = 1
    rig.run(0.5)
    rig.CTL[p.C_MUTES], rig.CTL[p.C_MUTES + 1] = 2, 1

    def seen():
        return (rig.X[p.X_TRIG0], rig.X[p.X_TRIG0 + 1])

    rig.run(1.49)
    assert seen() == (16, 0) and rig.P[p.MUTE0] == 0
    rig.run(1.0)
    assert seen()[0] == 16 and seen()[1] > 6
    assert rig.P[p.MUTE0] == 1 and rig.P[p.MUTE0 + 1] == 0 and not rig.CTL[p.C_MUTES :].any()


def test_nothing_from_the_stage_reaches_an_export():
    """Ce que la main tient n'est pas dans le projet. Un morceau a ses propres réglages de scène, au repos au départ."""
    params, pat, _song, pads = project.demo()
    assert not params[p.ST_STUTTER : p.ST_END].any()
    assert "scene" not in project.to_dict(params, pat, Song([0]), pads)
