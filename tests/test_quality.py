"""Le moteur affiné : des aigus plus propres, une réverb plus dense, des crêtes entières à l'export, et la suite du
kick."""

import wave

import numpy as np
import pytest
from rig import SR, Player, Rig, sine

from braise import compare, project, sounds
from braise import params as p
from braise.engine import render_offline
from braise.finish import finish, master
from braise.loud import loudness, peaks, soften
from braise.places import DEMOS
from braise.song import Song
from braise.ui.main import Window


@pytest.fixture
def win(mute_win):
    return mute_win


def spectrum(x):
    return np.fft.rfftfreq(len(x), 1 / SR), np.abs(np.fft.rfft(x * np.blackman(len(x)))) ** 2


def junk(x, tol=60):
    """Ce qui n'est pas une harmonique de la note, en dB sous le son."""
    f, s = spectrum(x)
    hz = f[np.argmax(np.where((f > 50) & (f < 3000), s, 0))]
    own = np.abs(f - hz * np.round(f / hz)) < tol
    return 10 * np.log10(s[~own & (f > 60) & (f < 18000)].sum() / s.sum())


def held(fine, note, wave1):
    r = Rig(
        moteur=fine,
        synth__wave1=wave1,
        synth__lev2=0,
        synth__sub=0,
        synth__cutoff=16000,
        synth__env=0,
        synth__reso=0,
        **{"synth.as": 1.0},
    )
    r.note(p.T_SYNTH, note)
    r.run(0.3)
    return r.run(1.0)[:, 0].astype(float)


@pytest.mark.parametrize("note, wave1", [(60, 0), (84, 0), (96, 0), (84, 1), (96, 2)])
def test_the_highs_are_cleaner_and_the_level_is_the_same(note, wave1):
    old, new = held(0, note, wave1), held(1, note, wave1)
    assert junk(new) < junk(old) - 12 and junk(new) < -72
    assert abs(20 * np.log10(new.std() / old.std())) < 0.15


def test_the_acid_bass_is_cleaner_too():
    out = []
    for fine in (0, 1):
        r = Rig(moteur=fine, bass__cutoff=6000, bass__env=0, bass__reso=0.2, bass__decay=2.0)
        r.note(p.T_BASS, 69)
        r.run(0.1)
        out.append(r.run(0.6)[:, 0].astype(float))
    assert junk(out[1], 40) < junk(out[0], 40) - 6


def tail(fine, seconds=2.0):
    r = Rig(moteur=fine, fx__rtime=5.0, fx__rtone=14000, pad1__reverb=1.0)
    burst = np.zeros((4800, 2), np.float32)
    burst[:3] = 0.9
    r.sh.SOUND[0, :4800], r.sh.LENGTH[0] = burst, 4800
    r.note(p.T_PADS, 60)
    return r.run(seconds)[200:].astype(float)


def test_the_reverb_does_not_ring_like_a_pipe():
    def rings(x):
        f, s = spectrum(x[SR // 2 : 3 * SR // 2, 0])
        b = 10 * np.log10(s[(f > 200) & (f < 6000)] + 1e-30)
        return (b - np.convolve(b, np.ones(201) / 201, "same"))[200:-200].max()

    old, new = tail(0), tail(1)
    assert rings(new) < rings(old) - 3 and rings(new) < 17.5  # un bruit pur : 14
    assert abs(10 * np.log10((new**2).sum() / (old**2).sum())) < 1.5  # au même volume que la première
    assert abs(np.corrcoef(new[SR // 2 :, 0], new[SR // 2 :, 1])[0, 1]) < 0.2


def test_the_reverb_hears_where_things_are():
    def lean(fine):
        r = Rig(moteur=fine, rim__reverb=1.0, rim__pan=-0.9)
        quiet = Rig(moteur=fine, rim__pan=-0.9)
        for one in (r, quiet):
            one.note(6, 0, 2)
        wet = (r.run(0.6) - quiet.run(0.6)).astype(float)
        return 10 * np.log10((wet[:, 0] ** 2).sum() / (wet[:, 1] ** 2).sum())

    assert abs(lean(0)) < 1 and lean(1) > 2.5


@pytest.mark.parametrize("way", [(0, 1), (1, 0)])
def test_changing_engine_while_playing_does_not_click(way):
    r = Rig(moteur=way[0], fx__rtime=3.0, synth__reverb=0.8, synth__cutoff=600, synth__env=0, **{"synth.as": 1.0})
    r.note(p.T_SYNTH, 45)
    before = r.run(1.0)
    r.set(moteur=way[1])
    during, after = r.run(0.2), r.run(1.0)

    def step(x):
        return np.abs(np.diff(x, 2, axis=0)).max()

    assert step(during) < 2.5 * max(step(before), step(after))
    assert abs(20 * np.log10(after.std() / before.std())) < 1.5
    assert (r.mem.rv if way[1] else r.mem.hall).any() == False  # noqa: E712  celle qui s'est tue est vide


def test_only_the_fine_engine_lets_whole_peaks_out():
    P, pat, _, pads = project.demo()
    P[p.F_MASTER] = 1.0
    top = {}
    for fine in (0, 1):
        P[p.G_FINE] = fine
        for whole in (False, True):
            top[fine, whole] = np.abs(render_offline(P, pat, Song([2]), pads, tail=0.2, whole=whole)).max()
    assert top[0, True] == top[0, False] <= 0.98 and top[1, False] <= 0.98 and top[1, True] > 1.05


def test_an_old_project_keeps_its_engine_and_a_new_one_gets_the_fine_one(app):
    for f in DEMOS.glob("*.braise"):
        assert project.load(f)[0][p.G_FINE] == 1, f.stem  # composé pour le moteur affiné
    params, pat, song, pads = project.demo()
    assert params[p.G_FINE] == 1 and project.from_dict(project.to_dict(params, pat, song, pads))[0][p.G_FINE] == 1
    data = project.to_dict(params, pat, song, pads)
    del data["reglages"]["moteur"]
    assert project.from_dict(data)[0][p.G_FINE] == 0


# --- La finition des crêtes entières ---


def test_soften_only_touches_the_peaks():
    x = np.concatenate([sine(300, 0.2, 0.5), sine(300, 1.6, 0.5), sine(300, 0.2, 0.5)])
    y = soften(x, 1.0, 0.9)
    assert np.array_equal(y[: SR // 2 - 40], x[: SR // 2 - 40]) and np.array_equal(y[SR + 40 :], x[SR + 40 :])
    assert 0.85 < peaks(y)[SR // 2 : SR].max() < 0.93
    f, s = spectrum(soften(sine(7000, 1.4, 1.0), 1.0, 0.9)[:, 0].astype(float))
    own = np.abs(f - 7000) < 25
    assert 10 * np.log10(s[~own & (f < 20000)].sum() / s.sum()) < -60  # l'harmonique 3 (21 kHz) ne se replie pas


@pytest.mark.parametrize("key, level", [("soundcloud", -14), ("club", -9)])
def test_a_whole_song_reaches_its_level(key, level):
    P, pat, _, pads = project.demo()
    song = Song([1, 2, 2, 2])
    P[p.F_MASTER] = 0.9
    sound, report = master(P, pat, song, pads, key, tail=1.0)
    assert abs(report.level - level) < 0.3 and abs(loudness(sound) - report.level) < 0.05 and report.peak <= -0.95
    assert "LUFS" in report.text()


def test_the_kick_stands_out_more_than_before():
    """Arrondir une seule fois, au niveau final, laisse des coups plus hauts pour le même niveau perçu."""
    P, pat, _, pads = project.demo()
    P[p.F_MASTER] = 1.0
    P[p.G_FINE] = 1
    raw, played = (render_offline(P, pat, Song([1, 2, 1, 2]), pads, tail=0.5, whole=w) for w in (True, False))
    new, old = finish(raw, "soundcloud", whole=True)[1], finish(played, "soundcloud")[1]
    assert abs(new.level - old.level) < 0.2 and new.peak > old.peak + 1


# --- La suite du kick ---


def kick(**values):
    r = Rig(kick__decay=0.4, **values)
    r.note(0, 0, 2)
    return r.run(0.8)[:, 0].astype(float)


def test_the_new_kick_starts_where_the_old_one_was():
    """Un bouton à peine tourné change à peine le son : la suite des boutons part bien du kick de toujours."""
    old, new = kick(), kick(kick__click=1.0001)
    assert np.abs(old - new)[200:].max() < 0.02


def test_each_kick_knob_does_what_it_says():
    old = kick()

    def crossings(x):
        return int((np.diff(np.sign(x[:3000])) != 0).sum())

    assert crossings(kick(kick__drop=3)) > crossings(old) >= crossings(kick(kick__drop=0))
    assert crossings(kick(kick__fall=0.15)) > crossings(old)
    late = slice(int(0.15 * SR), int(0.3 * SR))
    assert kick(kick__hold=0.15)[late].std() > 1.5 * old[late].std()

    def share(x, lo, hi):
        f, s = spectrum(np.pad(x, (4000, 0)))
        return 10 * np.log10(s[(f > lo) & (f < hi)].sum() / s.sum())

    assert share(kick(kick__click=3), 2000, 9000) > share(old, 2000, 9000) + 4
    assert share(kick(kick__grit=0.8), 150, 2000) > share(old, 150, 2000) + 3
    assert np.abs(kick(kick__grit=1.0, kick__click=3, kick__drop=4)).max() < 1.3 * np.abs(old).max()


def test_the_kick_belongs_to_the_drum_sounds():
    P = project.default_params()
    sounds.write(P, 0, sounds.factory("batterie", "Marteau"))
    assert P[p.KICK0 + p.KK_GRIT] > 0.3 and sounds.plays(P, 0, sounds.factory("batterie", "Marteau"))
    sounds.write(P, 0, sounds.factory("batterie", "Sec"))
    assert all(P[i] == p.PARAMS[i].default for i in range(p.KICK0, p.KICK_END))
    assert p.KICK0 in p.lockable(0) and p.KICK0 not in p.lockable(1)


# --- La comparaison ---


def noise(low=1.0, side=0.3, seconds=12):
    rng = np.random.default_rng(4)
    n = SR * seconds
    X = np.fft.rfft(rng.normal(0, 1, (n, 2)), axis=0)
    f = np.fft.rfftfreq(n, 1 / SR)
    X *= (np.minimum(1, (100 / np.maximum(f, 20)) ** 0.5) * np.where((f > 50) & (f < 120), low, 1))[:, None]
    x = np.fft.irfft(X, n, axis=0)
    mid, apart = x[:, :1], side * x[:, 1:]
    y = np.hstack([mid + apart, mid - apart])
    return (0.1 * y / y.std()).astype(np.float32)


def test_the_portrait_does_not_depend_on_the_volume_nor_on_a_long_intro():
    x = noise()
    one, two = compare.portrait(x), compare.portrait(np.concatenate([0.02 * noise(3.0), 0.5 * x]))
    assert np.abs(one.zones - two.zones).max() < 0.4 and compare.advice(one, compare.portrait(x)) == [
        "Les deux se ressemblent beaucoup : même équilibre, même relief, même largeur"
    ]


def test_the_advice_names_what_differs():
    said = compare.advice(compare.portrait(noise(low=2.0, side=0.3)), compare.portrait(noise(side=0.8)))
    assert said[0].startswith("Graves : ") and "de plus que la référence" in said[0]
    assert any("étroit" in line for line in said)
    with pytest.raises(ValueError):
        compare.portrait(np.zeros((SR, 2), np.float32))


# --- La fenêtre ---


def test_the_engine_menu(win):
    m = win.model
    m.P[p.G_FINE] = 0
    win.menus.show_engine()
    win.menus.engines[1].trigger()
    assert m.P[p.G_FINE] == 1 and win.menus.engines[1].isChecked() and "affiné" in win.status.text()
    m.undo()
    win.menus.show_engine()
    assert m.P[p.G_FINE] == 0 and win.menus.engines[0].isChecked()
    win.setWindowModified(False)
    win.new()
    assert m.P[p.G_FINE] == 1


def test_the_kick_panel(win):
    panel = win.drums_panel.kick
    assert not panel.used() and [k.q.label for k in panel.knobs] == ["Plongeon", "Chute", "Clic", "Tenue", "Grain"]
    win.model.set_param(p.KICK0 + p.KK_GRIT, 0.5)
    assert panel.used()
    panel.open_under(win.drums_panel)
    assert panel.isVisible() and panel.width() > 200
    panel.hide()


def test_the_compare_panel(app, tmp_path):
    from PySide6.QtCore import QEventLoop, QTimer

    w = Window(Player(), session=tmp_path / "s" / "session.braise")
    try:
        w.finish = "brut"
        w.model.load(*project.demo()[:2], Song([1, 2, 2]), None)
        path = tmp_path / "Référence.wav"
        with wave.open(str(path), "wb") as f:
            f.setnchannels(2), f.setsampwidth(2), f.setframerate(SR)
            f.writeframes((noise() * 32000).clip(-32000, 32000).astype("<i2").tobytes())
        w.compare()
        q = w.compare_panel
        q.load(path)
        loop = QEventLoop()
        q.ready.connect(lambda *_: q.busy or loop.quit())
        QTimer.singleShot(60000, loop.quit)
        if q.busy:
            loop.exec()
        assert q.curves.mine and q.curves.other and "Référence" in q.legend.text() and "dB" in q.said.text()
        q.grab()
        q._done("other", None, "format audio non reconnu")
        assert "Lecture impossible" in q.said.text() and q.pick.isEnabled()
    finally:
        w.setWindowModified(False)
        w.close()
