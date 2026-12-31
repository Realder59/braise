"""La table de mixage, mesurée : côtés, égaliseur, phaser, colle, crêtes."""

import numpy as np
import pytest
from rig import SR, Rig, moves

from braise import dsp, project
from braise import params as p
from braise.engine import render_offline

BA, SY, PADS = p.T_BASS, p.T_SYNTH, p.T_PADS


def db(x, lo=20, hi=20000):
    x = np.asarray(x, float) * np.hanning(len(x))
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return 10 * np.log10((np.abs(np.fft.rfft(x))[(f >= lo) & (f < hi)] ** 2).sum() + 1e-15)


def played(track, seconds=0.8, **mix):
    """Une piste seule, avec sa tranche réglée."""
    rig = Rig(**{f"{p.TRACKS[track]}.{k}": v for k, v in mix.items()})
    if track == BA:
        rig.set(**{"bass.cutoff": 5000})
    if track == PADS:
        noise = np.random.default_rng(1).normal(0, 0.1, (SR, 2)).astype(np.float32)
        rig.sh.SOUND[0, :SR], rig.sh.LENGTH[0] = noise, SR
    rig.mem.sm[:] = rig.P
    rig.note(track, 45, 1)
    return rig, rig.run(seconds)


@pytest.mark.parametrize("track", [0, 3, BA, SY, p.T_BASS2, p.T_SYNTH2, PADS])
def test_a_strip_reaches_its_track(track):
    _, flat = played(track)
    _, left = played(track, pan=-1)
    # le charley part déjà un peu à droite : à fond, il ne va pas tout à fait au bout
    assert db(left[:, 0]) > db(left[:, 1]) + (10 if track == 3 else 60) and db(left[:, 0]) > db(flat[:, 0]) - 1
    lo, hi = (40, 90) if track == 0 else (7000, 15000)
    knob = "low" if track == 0 else "high"
    for gain in (-12, 12):
        change = db(played(track, **{knob: gain})[1][:, 0], lo, hi) - db(flat[:, 0], lo, hi)
        assert 6 < change * np.sign(gain) < 13


def test_each_band_leaves_the_others_alone():
    flat = played(BA)[1][:, 0]
    for knob, own, others in (
        ("low", (40, 100), ((1000, 2000), (6000, 12000))),
        ("mid", (700, 1100), ((40, 90), (9000, 15000))),
        ("high", (9000, 15000), ((40, 90), (700, 1100))),
    ):
        x = played(BA, **{knob: 12})[1][:, 0]
        assert db(x, *own) - db(flat, *own) > 6
        assert all(abs(db(x, *band) - db(flat, *band)) < 1.6 for band in others)


def test_pan_adds_to_the_place_of_each_drum():
    def lean(x):
        return db(x[:, 1]) - db(x[:, 0])

    centre, right = played(4)[1], played(4, pan=0.5)[1]
    assert lean(centre) < -2 and lean(right) > 1


def test_the_phaser_digs_moving_holes_but_keeps_the_low_end():
    flat, wet = played(BA, 2.0)[1], played(BA, 2.0, phaser=1.0)[1]
    assert abs(db(wet[:, 0], 30, 100) - db(flat[:, 0], 30, 100)) < 1.5
    assert db(wet[:, 0], 400, 8000) < db(flat[:, 0], 400, 8000) - 1

    def width(x):
        return db(x[:, 0] - x[:, 1]) - db(x[:, 0])

    assert width(flat) < -90 and width(wet) > -30  # les creux ne tombent pas au même endroit à gauche et à droite


def test_strips_open_and_close_without_a_click_and_vanish_exactly():
    a, b = Rig(), Rig()
    for rig in (a, b):
        rig.note(SY, 57)
        rig.run(0.5)
    usual = np.abs(np.diff(a.run(0.3), axis=0)).max()
    b.run(0.3)
    for key, v in (("synth.low", 12), ("synth.phaser", 0.7), ("synth.pan", 0.4), ("comp", 0.6)):
        b.set(**{key if key != "comp" else "fx.comp": v})
        assert np.abs(np.diff(b.run(0.15), axis=0)).max() < 3 * usual
        b.set(**{key if key != "comp" else "fx.comp": 0})
        assert np.abs(np.diff(b.run(0.35), axis=0)).max() < 3 * usual
    a.run(2.0)
    assert np.allclose(a.run(0.1), b.run(0.1), atol=1e-6) and not b.mem.mix[:, 1].any()


def test_glue_tames_peaks_and_keeps_the_loudness():
    params, patterns, song, pads = project.demo()
    song = song.part(12, 16)
    out = {}
    for amount in (0.0, 0.5, 1.0):
        params[p.F_COMP] = amount
        out[amount] = render_offline(params, patterns, song, pads, tail=0)

    def loud(x):
        return 20 * np.log10(np.sqrt((x**2).mean()))

    def crest(x):
        return 20 * np.log10(np.abs(x).max()) - loud(x)

    assert abs(loud(out[0.5]) - loud(out[0.0])) < 2 and abs(loud(out[1.0]) - loud(out[0.0])) < 3

    # la sortie arrondit déjà les crêtes : on compare les coups au reste, par tranches de dix millisecondes
    def swing(x):
        return np.ptp(
            np.percentile(
                20 * np.log10(np.sqrt((x[: len(x) // 480 * 480].reshape(-1, 480, 2) ** 2).mean(axis=(1, 2))) + 1e-6),
                [10, 95],
            )
        )

    assert swing(out[1.0]) < swing(out[0.0]) - 1 and crest(out[1.0]) < crest(out[0.0]) + 1


def test_the_console_reads_each_track():
    rig = Rig()
    rig.note(BA, 40)
    rig.run(0.2)
    levels = rig.X[p.X_LEVEL0 : p.X_LEVEL0 + p.N_TRACKS]
    assert levels[BA] > 0.05 and not np.delete(levels, BA).any()
    rig.set(**{"bass.mute": 1})
    rig.run(1.5)
    assert rig.X[p.X_LEVEL0 + BA] < 1e-3


def test_a_strip_can_be_looped():
    rig = Rig(tempo=120)
    rig.CTL[p.C_PLAY] = 1
    moves(rig, synth_pan=np.linspace(-0.5, 0.5, 64))
    rig.run(1.0)
    assert rig.sh.NOW[p.BY_KEY["synth.pan"].index] == pytest.approx(0.0, abs=0.05)
    rig.run(0.5)
    assert rig.sh.NOW[p.BY_KEY["synth.pan"].index] == pytest.approx(0.5, abs=0.05)


# --- la suite de la tranche ---
def through(track, x, seconds=None, **mix):
    """Un son connu, passé dans la tranche d'une piste : ce que le moteur en fait, sans les instruments ni la sortie."""
    rig = Rig(**{f"{p.TRACKS[track]}.{k}": v for k, v in mix.items()})
    mem, out = rig.mem, np.array(x, float)
    mem.now[:] = rig.P
    for at in range(0, len(out) // 16 * 16, 16):
        dsp._busy(mem, track)
        dsp._strip(mem, track, out[at : at + 16], mem.bus[1], 16, float(SR))
    return out[: len(out) // 16 * 16]


def measured(track, **mix):
    """La courbe réelle d'une tranche, lue dans sa réponse à une impulsion."""
    x = np.zeros(1 << 16)
    x[0] = 1.0
    f = np.fft.rfftfreq(len(x), 1 / SR)
    keep = (f > 30) & (f < 18000)
    return f[keep][::7], 20 * np.log10(np.abs(np.fft.rfft(through(track, x, **mix)))[keep][::7])


def sine(hz, amp, seconds=0.5):
    return amp * np.sin(2 * np.pi * hz * np.arange(int(SR * seconds)) / SR)


def rms(x):
    return 20 * np.log10(np.sqrt(np.mean(np.asarray(x, float) ** 2)) + 1e-12)


def test_low_cut_and_moved_bands_land_where_they_say():
    f, y = measured(SY, cut=200)

    def at(hz):
        return y[np.argmin(np.abs(f - hz))]

    assert at(200) == pytest.approx(-3, abs=0.3) and at(50) < -23 and abs(at(2000)) < 0.1
    f, y = measured(SY, mid=-12, midf=3000, midq=8)
    assert f[np.argmin(y)] == pytest.approx(3000, rel=0.02) and at(3000) == pytest.approx(-12, abs=0.3)
    assert abs(at(2000)) < 1 and abs(at(4500)) < 1  # une entaille fine : les voisins ne bougent pas
    f, y = measured(SY, mid=-12, midf=3000)
    assert at(2000) < -4  # large au départ


def test_the_frequencies_alone_change_nothing():
    x = np.random.default_rng(2).normal(0, 0.2, 4800)
    assert np.array_equal(through(BA, x), x)
    assert np.array_equal(through(BA, x, lowf=300, midf=4000, midq=9, highf=2000, catt=0.05, crel=0.5), x)


def test_compression_brings_quiet_and_loud_together():
    amps = (0.03, 0.5)

    def gap(**mix):
        return np.diff([rms(through(SY, sine(300, a), **mix)[SR // 4 :]) for a in amps])[0]

    flat, half, full = (gap(comp=c) for c in (0, 0.5, 1))
    assert flat == pytest.approx(24.4, abs=0.2) and flat - half > 5 and half - full > 3
    # le volume moyen d'une piste normale ne fait pas de bond
    assert abs(rms(through(SY, sine(300, 0.3), comp=0.5)[SR // 4 :]) - rms(sine(300, 0.3))) < 3


def test_attack_lets_the_hit_through_and_release_lets_go():
    x = np.concatenate([sine(300, 0.01, 0.3), sine(300, 0.6, 0.3), sine(300, 0.01, 0.7)])
    hit = slice(int(0.3 * SR), int(0.31 * SR))
    fast, slow = (through(SY, x, comp=0.8, catt=a) for a in (0.001, 0.06))
    assert rms(slow[hit]) > rms(fast[hit]) + 4
    after = slice(int(0.65 * SR), int(0.7 * SR))
    quick, long = (through(SY, x, comp=0.8, crel=r) for r in (0.02, 0.8))
    assert rms(quick[after]) > rms(long[after]) + 4


def test_saturation_thickens_without_shouting():
    x = sine(200, 0.35)
    out = {d: through(SY, x, sat=d)[SR // 10 :] for d in (0, 0.3, 1.0)}

    def harmonics(y):
        return db(y, 500, 20000) - db(y, 150, 250)

    assert harmonics(out[0]) < -60 and -40 < harmonics(out[0.3]) < harmonics(out[1.0])
    assert all(abs(rms(y) - rms(x)) < 4 for y in out.values())  # plus épais, pas plus fort


def test_saturation_does_not_fold_back():
    """Un son aigu saturé ne fabrique presque rien qui ne soit pas une de ses harmoniques."""
    hz = 5038.5
    x = sine(hz, 0.5, 1.0)

    def folded(y):
        y = y[4800:]
        f, spec = np.fft.rfftfreq(len(y), 1 / SR), np.abs(np.fft.rfft(y * np.blackman(len(y)))) ** 2
        own = np.any([np.abs(f - k * hz) < 30 for k in range(1, 5)], axis=0)
        return 10 * np.log10(spec[~own & (f > 40) & (f < 18000)].sum() / spec.sum())

    ours, naive = folded(through(SY, x, sat=0.6)), folded(np.tanh((1 + 1.8 + 7.92) * x))
    assert ours < -31 and ours < naive - 9


def groove(track, **values):
    """Un kick à chaque temps, et une piste tenue par-dessus."""
    rig = Rig(tempo=120, kick__level=0, **values)
    rig.PAT[0, 0, ::4, p.P_VEL] = 1
    if track == PADS:
        noise = np.random.default_rng(1).normal(0, 0.1, (SR * 3, 2)).astype(np.float32)
        rig.sh.SOUND[0, : len(noise)], rig.sh.LENGTH[0] = noise, len(noise)
    if track < p.N_DRUMS:
        rig.set(openhat__decay=2.0)
        rig.PAT[0, track, 2::4, p.P_VEL] = 1
    rig.CTL[p.C_PLAY] = 1
    rig.mem.sm[:] = rig.P
    if track >= p.N_DRUMS:
        rig.note(track, 45, 1)
    return rig, rig.run(1.0)[:, 0]


def dip(x):
    """De combien le son plonge sous le deuxième kick, par rapport à juste avant lui."""
    return rms(x[int(0.45 * SR) : int(0.49 * SR)]) - rms(x[int(0.505 * SR) : int(0.53 * SR)])


@pytest.mark.parametrize("track", [SY, p.T_BASS2, PADS])
def test_each_track_has_its_own_pump(track):
    name = p.TRACKS[track]
    still = dip(groove(track)[1])
    assert dip(groove(track, **{f"{name}.pump": 0.8})[1]) > still + 6
    if track != PADS:
        assert dip(groove(track, fx__duck=0.7)[1]) > still + 4
        # elle peut y échapper
        assert dip(groove(track, fx__duck=0.7, **{f"{name}.pump": -0.7})[1]) == pytest.approx(still, abs=0.5)
    else:
        assert dip(groove(track, fx__duck=0.7)[1]) == pytest.approx(still, abs=0.1)


def test_a_drum_can_pump_too_and_the_kick_never_does():
    # le charley ouvert sonne encore quand le kick suivant tombe
    assert dip(groove(4, openhat__pump=0.9)[1]) > dip(groove(4)[1]) + 6
    a, b = Rig(tempo=120), Rig(tempo=120, kick__pump=1.0)
    for rig in (a, b):
        rig.note(0, 45, 1)
    assert np.array_equal(a.run(0.4), b.run(0.4))


def test_the_rest_of_the_strip_opens_and_closes_without_a_click():
    a, b = Rig(), Rig()
    for rig in (a, b):
        rig.note(SY, 57)
        rig.run(0.5)
    usual = np.abs(np.diff(a.run(0.3), axis=0)).max()
    b.run(0.3)
    for key, v, rest in (("cut", 400, 20), ("sat", 0.5, 0), ("comp", 0.8, 0), ("pump", 0.6, 0)):
        b.set(**{f"synth.{key}": v})
        assert np.abs(np.diff(b.run(0.15), axis=0)).max() < 4 * usual, key
        b.set(**{f"synth.{key}": rest})
        assert np.abs(np.diff(b.run(0.6), axis=0)).max() < 4 * usual, key
    a.run(3.0)
    assert np.allclose(a.run(0.1), b.run(0.1), atol=1e-6) and not b.mem.mix[:, 1].any() and not b.mem.rack.any()


def test_the_console_shows_what_is_held():
    rig = Rig(synth__comp=0.9)
    rig.note(SY, 45)
    rig.run(0.3)
    held = rig.X[p.X_HELD0 : p.X_HELD0 + p.N_TRACKS]
    assert held[SY] > 3 and not np.delete(held, SY).any()


def test_the_rest_of_the_strip_can_be_looped():
    rig = Rig(tempo=120)
    rig.CTL[p.C_PLAY] = 1
    moves(rig, synth_cut=np.linspace(0.0, 0.6, 64))
    rig.run(1.0)
    assert rig.sh.NOW[p.BY_KEY["synth.cut"].index] == pytest.approx(p.BY_KEY["synth.cut"].from_norm(0.3), rel=0.08)


def test_a_project_keeps_the_strips_and_older_ones_open_neutral(tmp_path):
    params, *rest = project.demo()
    params[p.BY_KEY["bass.midf"].index], params[p.BY_KEY["pads.pump"].index] = 2222, 0.5
    path = tmp_path / "a.braise"
    project.save(path, params, *rest)
    assert (
        project.load(path)[0][p.BY_KEY["bass.midf"].index] == pytest.approx(2222, abs=0.01)
        and project.load(path)[0][p.BY_KEY["pads.pump"].index] == 0.5
    )
    import json

    data = json.loads(path.read_text("utf-8"))
    text = json.dumps(data)
    old = json.loads(text)
    block = next(v for v in old.values() if isinstance(v, dict) and "bass.midf" in v)
    for q in p.PARAMS[p.RACK0 : p.MUTE0]:
        block.pop(q.key, None)
    path.write_text(json.dumps(old), "utf-8")
    assert all(project.load(path)[0][q.index] == q.default for q in p.PARAMS[p.RACK0 : p.MUTE0])
