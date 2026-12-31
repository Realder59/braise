"""La finition : le niveau perçu, la crête réelle, le limiteur, et l'export qui s'en sert."""

import time
import wave

import numpy as np
import pytest
from rig import SR, Player, sine

from braise import publish
from braise.finish import MOST, TARGETS, finish
from braise.loud import limit, loudness, peaks
from braise.places import DEMOS
from braise.ui.main import Window


def beats(level=0.9, seconds=12.0, bed=0.03):
    """Des coups secs sur une nappe : beaucoup de relief."""
    t = np.arange(int(SR * seconds)) / SR
    hit = np.exp(-40 * (t % 0.5)) * np.sin(2 * np.pi * 60 * (t % 0.5))
    noise = np.random.default_rng(3).normal(0, bed, (len(t), 2))
    return (level * hit[:, None] + noise).astype(np.float32)


def test_loudness_follows_the_standard():
    # la norme : un sinus de 997 Hz à pleine échelle des deux côtés vaut 0 LUFS, d'un seul côté -3,01
    assert loudness(sine(997)) == pytest.approx(0.0, abs=0.05) and loudness(sine(997, 0.1)) == pytest.approx(
        -20.0, abs=0.05
    )
    one = sine(997)
    one[:, 1] = 0
    assert loudness(one) == pytest.approx(-3.01, abs=0.05)
    # l'oreille entend moins les graves
    assert loudness(sine(40)) < loudness(sine(997)) - 3 and loudness(sine(4000)) > loudness(sine(997)) + 2
    # un silence ne fait pas baisser la moyenne
    assert loudness(np.concatenate([sine(997, 0.1), np.zeros((SR * 8, 2), np.float32)])) == pytest.approx(
        -20.0, abs=0.3
    )
    assert loudness(np.zeros((SR, 2), np.float32)) == -70 and loudness(np.zeros((10, 2), np.float32)) == -70


def test_a_peak_hidden_between_two_samples_is_found():
    x = sine(12000, 0.7, 1.0, np.pi / 4)  # chaque échantillon tombe à côté du sommet
    assert np.abs(x).max() == pytest.approx(0.7 * np.sqrt(0.5), abs=0.001)
    assert peaks(x)[1000:-1000].max() == pytest.approx(0.7, rel=0.015)
    assert peaks(sine(50, 0.5)).max() == pytest.approx(0.5, abs=0.001)


@pytest.mark.parametrize("push", [0.5, 1.0, 2.0])
def test_nothing_goes_over_the_ceiling(push):
    x = beats()
    curve = limit(peaks(x), push, 0.5)
    y = x * curve[:, None]
    assert peaks(y).max() < 0.505 and curve.max() <= push + 1e-6
    # le volume bouge sans à-coup : aucune marche d'un échantillon à l'autre
    assert np.abs(np.diff(curve)).max() < 0.02 * push


def test_a_quiet_song_goes_through_without_being_held():
    x = beats(0.1)
    assert np.allclose(limit(peaks(x), 1.5, 0.9), 1.5)


def test_soundcloud_keeps_the_punch_and_club_goes_loud():
    x = beats(bed=0.12)
    _calm, a = finish(x, "soundcloud")
    assert a.level == pytest.approx(-14, abs=0.3) and a.peak <= -1
    _loud, b = finish(x, "club")
    assert b.level > a.level + 1 and b.peak <= -1 and 0 < b.held <= MOST + 0.01
    assert np.abs(x - beats(bed=0.12)).max() == 0  # le son reçu n'a pas bougé
    # des coups trop secs pour monter si haut : la finition s'arrête avant de les écraser, et le dit
    _, c = finish(beats(), "club")
    assert c.level < -9.5 and c.held <= MOST + 0.01 and "au lieu de" in c.text() and "au lieu de" not in a.text()


def test_raw_is_the_very_same_sound():
    x = beats()
    y, r = finish(x, "brut")
    assert y is x and r.peak == r.was and r.held == 0
    y, r = finish(np.zeros((SR, 2), np.float32), "club")
    assert not y.any() and r.level == -70


def test_the_report_warns_about_mono_and_peaks():
    x = beats()
    assert "solide en mono" in finish(x, "club")[1].text()
    apart = np.stack([x[:, 0], -x[:, 0]], 1)  # les deux côtés s'annulent
    assert "attention" in finish(apart, "brut")[1].text()
    assert "saturer" in finish(2 * x, "brut")[1].text() and "saturer" not in finish(2 * x, "club")[1].text()


def test_the_export_uses_the_chosen_finish_and_remembers_it(app, tmp_path):
    def window():
        w = Window(Player(), session=tmp_path / "s" / "session.braise")
        w.timer.stop()
        return w

    def export(w, name):
        w.status.setText("")
        w.export_to(tmp_path / name)
        end = time.time() + 20
        while "Exporté" not in w.status.text() and time.time() < end:
            app.processEvents()
            time.sleep(0.005)
        with wave.open(str(tmp_path / name)) as f:
            raw = np.frombuffer(f.readframes(f.getnframes()), np.uint8).reshape(-1, 3)
        x = (
            raw[:, 0].astype(np.int32)
            | raw[:, 1].astype(np.int32) << 8
            | raw[:, 2].astype(np.int8).astype(np.int32) << 16
        )
        return (x.reshape(-1, 2) / 8388607).astype(np.float32), w.status.text()

    w = window()
    w.load_example(DEMOS / "Premières braises.braise")
    w.model.song.remove(4, w.model.song.size)
    w.set_song_mode(True)
    assert w.finish == "club" and w.finish_actions["club"].isChecked()
    w.finish_actions["soundcloud"].trigger()
    x, said = export(w, "a.wav")
    assert loudness(x) == pytest.approx(-14, abs=0.3) and peaks(x).max() < 10 ** (-1 / 20) and "LUFS" in said
    w.finish_actions["brut"].trigger()
    raw, _ = export(w, "b.wav")
    assert loudness(raw) > -14 and set(TARGETS) == set(w.finish_actions)
    w.finish_actions["club"].trigger()
    w.set_song_mode(False)
    loop, said = export(w, "c.wav")  # un motif sort tel quel, pour boucler sans accroc
    assert "LUFS" not in said and len(loop)
    w.finish_actions["soundcloud"].trigger()
    w.setWindowModified(False)
    w.close()
    again = window()
    assert again.finish == "soundcloud" and again.finish_actions["soundcloud"].isChecked()
    again.setWindowModified(False)
    again.close()


def test_a_damaged_choice_falls_back(tmp_path):
    for bad in ({"finitions": 3}, {"finitions": {"export": "fort"}}, {}):
        assert publish.finish_of(bad, "export", "club") == "club"
