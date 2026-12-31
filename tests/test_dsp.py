"""Le son, mesuré : justesse, filtres, précision du séquenceur, stabilité."""

import numpy as np
import pytest
from rig import SR, Rig, cents, pitch

from braise import dsp, project
from braise import params as p
from braise.engine import render_offline


@pytest.mark.parametrize("rate", [44100, 48000, 96000])
@pytest.mark.parametrize("note", [33, 45, 57])
def test_bass_is_in_tune(rate, note):
    rig = Rig(rate, bass__cutoff=2000, bass__reso=0.1, bass__env=0)
    rig.note(p.T_BASS, note)
    x = rig.run(0.8)[int(0.2 * rate) :, 0]
    assert abs(cents(pitch(x, rate), 440 * 2 ** ((note - 69) / 12))) < 4


@pytest.mark.parametrize("wave", [0, 1, 2])
@pytest.mark.parametrize("note", [48, 69, 81])
def test_synth_is_in_tune(wave, note):
    rig = Rig(
        synth__wave1=wave, synth__lev2=0, synth__sub=0, synth__cutoff=12000, synth__reso=0, synth__env=0, synth__as=1
    )
    rig.note(p.T_SYNTH, note)
    x = rig.run(0.8)[SR // 5 :, 0]
    # la dérive analogique voulue reste sous quelques cents
    assert abs(cents(pitch(x), 440 * 2 ** ((note - 69) / 12))) < 6


def _response(ftype, cutoff, reso=0.0):
    """Le gain du filtre du synthé par bande, mesuré avec du bruit faible."""

    def level(cut, kind):
        rig = Rig(
            synth__lev1=0,
            synth__lev2=0,
            synth__sub=0,
            synth__noise=0.12,
            synth__ftype=kind,
            synth__cutoff=cut,
            synth__reso=reso,
            synth__env=0,
            synth__key=0,
            synth__as=1,
        )
        rig.note(p.T_SYNTH, 60)
        x = rig.run(6.0)[SR // 2 :, 0]
        seg = x[: len(x) // 4096 * 4096].reshape(-1, 4096) * np.hanning(4096)
        return (np.abs(np.fft.rfft(seg)) ** 2).mean(0)

    f = np.fft.rfftfreq(4096, 1 / SR)
    return f, 10 * np.log10(level(cutoff, ftype) / level(16000, 1))


def _band(f, db, lo, hi):
    return db[(f >= lo) & (f < hi)].mean()


@pytest.mark.parametrize("ftype,octave_drop", [(0, 24), (1, 12)])
def test_lowpass_slopes(ftype, octave_drop):
    f, db = _response(ftype, 500)
    drop = _band(f, db, 1900, 2100) - _band(f, db, 3800, 4200)
    assert abs(drop - octave_drop) < 3.5


def test_bandpass_and_highpass():
    f, db = _response(2, 1000)
    assert _band(f, db, 900, 1100) > _band(f, db, 100, 140) + 10
    assert _band(f, db, 900, 1100) > _band(f, db, 7000, 9000) + 10
    f, db = _response(3, 2000)
    assert _band(f, db, 6000, 9000) > _band(f, db, 220, 280) + 28


@pytest.mark.parametrize("ftype", [0, 1])
@pytest.mark.parametrize("cutoff", [300, 1000, 4000])
def test_resonance_sings_at_the_cutoff(ftype, cutoff):
    """À fond, le filtre siffle tout seul, à la fréquence affichée : il se joue comme une note."""
    rig = Rig(
        synth__lev1=0,
        synth__lev2=0,
        synth__sub=0,
        synth__noise=0.02,
        synth__ftype=ftype,
        synth__cutoff=cutoff,
        synth__reso=1,
        synth__env=0,
        synth__key=0,
        synth__as=1,
    )
    rig.note(p.T_SYNTH, 60)
    x = rig.run(1.5)[SR // 2 :, 0]
    assert np.abs(x).max() > 0.02
    peak = np.fft.rfftfreq(len(x), 1 / SR)[np.argmax(np.abs(np.fft.rfft(x * np.hanning(len(x)))))]
    assert abs(cents(peak, cutoff)) < 60


def test_high_notes_do_not_alias():
    """Un la aigu en dents de scie : rien d'audible entre les harmoniques."""
    rig = Rig(
        synth__lev2=0,
        synth__sub=0,
        synth__cutoff=16000,
        synth__reso=0,
        synth__env=0,
        synth__key=0,
        synth__as=1,
        synth__lev1=0.4,
    )
    rig.note(p.T_SYNTH, 93)  # 1760 Hz
    x = rig.run(1.4)[SR // 5 :, 0]
    spec = np.abs(np.fft.rfft(x * np.blackman(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    near = np.abs(f / 1760 - np.round(f / 1760)) * 1760 < 60
    audible = (f > 100) & (f < 15000)
    assert 10 * np.log10(spec[audible & ~near].sum() / spec[audible & near].sum()) < -45


@pytest.mark.parametrize("swing", [0.0, 0.3])
@pytest.mark.parametrize("block", [64, 256, 511])
def test_steps_land_on_the_sample(swing, block):
    """Les coups tombent à l'échantillon près, quelle que soit la taille des blocs."""
    rig = Rig(tempo=125, swing=swing, rim__level=1)
    rig.PAT[0, 6, :, p.P_VEL] = 1
    rig.CTL[p.C_PLAY] = 1
    hits, last = [], 0
    for i in range(SR * 4 // block):
        out = np.zeros((block, 2), np.float32)
        dsp.render(rig.mem, rig.P, rig.PAT, rig.CTL, rig.EV, rig.X, rig.score, rig.kit, out, rig.rate)
        n = int(rig.X[p.X_TRIG0 + 6])
        if n != last:
            hits.append(i * block)
            last = n
    step = 0.12 * SR
    for k, at in enumerate(hits):
        exact = 2 * step * (k // 2) + (step * (1 + 0.66 * swing) if k % 2 else 0)
        assert at <= exact + 1 and exact < at + block + 1
    assert len(hits) in (33, 34)


def test_pattern_changes_on_the_bar():
    rig = Rig(tempo=120)
    rig.CTL[p.C_PLAY] = 1
    rig.run(0.5)
    rig.CTL[p.C_PATTERN] = 3
    rig.run(1.4)
    assert rig.X[p.X_PATTERN] == 0
    rig.run(0.2)
    assert rig.X[p.X_PATTERN] == 3


def test_tie_glides_without_retrigger():
    rig = Rig(tempo=120, bass__env=0, bass__cutoff=1500, bass__reso=0)
    rig.PAT[0, p.T_BASS, 0, :3] = (1, 33, 1)
    rig.PAT[0, p.T_BASS, 1, :3] = (1, 45, 0)
    rig.CTL[p.C_PLAY] = 1
    x = np.abs(rig.run(0.25)[:, 0])
    env = np.array([x[i : i + 900].max() for i in range(2000, 9000, 450)])
    assert env.min() > 0.5 * env.max()  # aucun trou entre les deux notes


def test_closed_hat_chokes_the_open_one():
    rig = Rig(openhat__decay=1.5)
    rig.note(4, 0)
    before = np.abs(rig.run(0.1)[-2000:]).max()
    rig.P[p.BY_KEY["hat.level"].index] = rig.mem.sm[p.BY_KEY["hat.level"].index] = 0
    rig.note(3, 0)
    assert np.abs(rig.run(0.1)[-2000:]).max() < 0.02 * before


def test_mute_and_silence():
    params, pats, *_ = project.demo()
    params[p.MUTE0 :] = 1
    assert np.abs(render_offline(params, pats, [1, 2], tail=0.1)).max() < 1e-4


def test_stop_leads_to_silence():
    params, pats, *_ = project.demo()
    x = render_offline(params, pats, [1], tail=14)
    assert np.abs(x[-SR:]).max() < 1e-3


def test_extreme_settings_stay_sane():
    """Tous les réglages tirés au hasard, souvent aux butées, en jouant : jamais de valeur folle."""
    rng = np.random.default_rng(7)
    rig = Rig()
    for i in range(p.N_PADS):
        rig.sh.put_sound(i, rng.uniform(-1, 1, (int(rng.integers(1, 40000)), 2)).astype(np.float32))
    rig.CTL[p.C_PLAY] = 1
    for _trial in range(120):
        rig.CTL[p.C_REPEAT] = rng.choice([0, 1, 2, 4])
        for _ in range(6):
            rig.note(int(rng.integers(0, p.N_ROWS)), int(rng.integers(24, 85)), int(rng.integers(0, 3)))
        for q in p.PARAMS[: p.MUTE0]:
            u = rng.choice([0.0, 1.0, rng.random()])
            rig.P[q.index] = q.from_norm(u)
        rig.PAT[..., p.P_VEL] = rng.integers(0, 3, rig.PAT.shape[:3])
        rig.PAT[..., p.P_NOTE] = rng.integers(24, 85, rig.PAT.shape[:3])
        rig.PAT[..., p.P_TIE] = rng.integers(0, 2, rig.PAT.shape[:3])
        more = rig.PAT[..., p.P_MORE : p.P_ODDS]
        more[:] = rng.integers(36, 85, more.shape) * rng.integers(0, 2, more.shape)
        out = rig.run(0.5)
        assert np.isfinite(out).all() and np.abs(out).max() <= 0.98001
    assert rig.X[p.X_FAULTS] == 0


def test_render_is_repeatable_and_independent_of_blocks():
    a = render_offline(*project.demo()[:2], [2], tail=0.2)
    b = render_offline(*project.demo()[:2], [2], tail=0.2)
    assert np.array_equal(a, b)
