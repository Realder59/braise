"""Les sons des instruments : fournis, gardés, relus."""

import numpy as np
import pytest
from rig import tone

from braise import pads, project, sounds
from braise import params as p
from braise.engine import render_offline
from braise.pads import Pads

FACTORY = [(kind, name) for kind, names in sounds.FACTORY.items() for name in names]


def level(params, line, track=None):
    """Le niveau moyen perçu : les graves comptent moins."""
    pat = project.empty_patterns()
    params[p.F_DUCK] = params[p.F_DRIVE] = 0
    if track is None:
        project._drums(
            pat,
            0,
            kick="X...x...X...x...",
            clap="....X.......X...",
            hat="..x...x...x...x.",
            openhat="..x...x.",
            snare="......x..x......",
            tom="..............xx",
            rim=".......x........",
            bell="...x............",
        )
    else:
        project._line(pat, 0, track, line)
    x = render_offline(params, pat, [0, 0], tail=0)[48000:]
    assert np.isfinite(x).all() and np.abs(x).max() < 0.97
    f = np.fft.rfftfreq(len(x), 1 / 48000)
    spec = np.fft.rfft(x, axis=0) * ((f**2 / (f**2 + 3600)) * (1 + 0.58 * f**2 / (f**2 + 1700**2)))[:, None]
    return 10 * np.log10((np.fft.irfft(spec, len(x), axis=0) ** 2).mean())


@pytest.mark.parametrize("kind", ["basse", "synthe", "batterie"])
def test_factory_sounds_are_real_and_equally_loud(kind):
    levels, seen = [], set()
    for name in sounds.FACTORY[kind]:
        values = sounds.factory(kind, name)
        params = project.default_params()
        track = {"basse": p.T_BASS, "synthe": p.T_SYNTH, "batterie": None}[kind]
        sounds.write(params, track or 0, values)
        assert sounds.read(params, track or 0) == pytest.approx(values), name  # rien d'inconnu ni hors limites
        line = (
            "33 33~ 45! 33 . 33 36~ 38! 33 . 45~ 33 40! . 33 43"
            if kind == "basse"
            else "57+60+64~ 57+60+64~ 57+60+64~ 57+60+64 . . 55+60+64~ 55+60+64~ 55+60+64 . . . 57+62+65 . 57+62+65 ."
            if values.get("voices")
            else "57! . 64 . 69 . . 72~ 71! . 67 . 64 . 62~ 64"
        )
        levels.append(level(params, line, track))
        seen.add(tuple(values.values()))
    assert len(seen) == len(levels) >= 6
    assert np.abs(np.array(levels) - levels[0]).max() < 3


def test_a_sound_moves_from_one_line_to_the_other():
    params = project.default_params()
    params[p.B_CUT], params[p.B_WAVE] = 1234, 1
    sounds.write(params, p.T_BASS2, sounds.read(params, p.T_BASS))
    assert params[p.OFF2 + p.B_CUT] == 1234 and params[p.OFF2 + p.B_WAVE] == 1
    assert sounds.read(params, p.T_SYNTH2) == sounds.factory("synthe", "Nappe")  # le synthé n'a pas bougé
    assert sounds.plays(params, p.T_SYNTH2, sounds.factory("synthe", "Nappe"))
    assert not sounds.plays(params, p.T_SYNTH2, sounds.factory("synthe", "Orgue"))


def test_saved_sounds_come_back():
    params = project.default_params()
    params[p.S_CUT] = 3210
    sounds.save("synthe", "  Mon/son: à moi ", sounds.read(params, p.T_SYNTH))
    assert sounds.saved("synthe") == ["Mon son à moi"] and sounds.saved("basse") == []
    values, kit = sounds.load("synthe", "Mon son à moi")
    assert values == sounds.read(params, p.T_SYNTH) and kit is None
    with pytest.raises(ValueError):
        sounds.save("synthe", " ../ .", {})
    sounds.save("synthe", "Braise", values)  # un son à soi peut porter le nom d'un son fourni
    assert sounds.load("synthe", "Braise")[0] == values


def test_a_pad_kit_carries_its_audio_files():
    params, kit = project.default_params(), Pads()
    kit.sounds[4] = pads._keep("Voix", tone(300, 0.2))
    kit.live[2] = (p.T_SYNTH2, (57, 60, 64))
    params[p.PAD0 + 4 * p.PAD_STRIDE + p.A_CUT] = 777
    sounds.save("pads", "Scène", sounds.read(params, p.T_PADS), kit)
    values, again = sounds.load("pads", "Scène")
    assert np.allclose(again.sounds[4].data, kit.sounds[4].data, atol=1e-6) and again.sounds[4].name == "Voix"
    assert again.live[2] == kit.live[2] and values["pad5.cutoff"] == 777


def test_damaged_sounds_are_refused_or_tamed():
    path = sounds.save("basse", "Abîmé", {"cutoff": 500})
    params = project.default_params()
    sounds.write(params, p.T_BASS, {"cutoff": 1e9, "wave": float("nan"), "inconnu": 3})
    assert params[p.B_CUT] == 6000 and params[p.B_WAVE] == 0
    for text in (
        "{",
        "[]",
        '{"son": 1}',
        '{"son": 9, "instrument": "basse", "reglages": {}}',
        '{"son": 1, "instrument": "synthe", "reglages": {}}',
    ):
        path.write_text(text)
        with pytest.raises(ValueError):
            sounds.load("basse", "Abîmé")
