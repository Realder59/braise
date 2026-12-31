import json
from pathlib import Path

import numpy as np
import pytest

from braise import params as p
from braise import project


def test_round_trip(tmp_path):
    params, pats, song, _ = project.demo()
    project.save(tmp_path / "a.braise", params, pats, song)
    params2, pats2, song2, _ = project.load(tmp_path / "a.braise")
    assert np.allclose(params, params2, atol=1e-5)
    on = pats[..., p.P_VEL] > 0
    assert np.array_equal(pats[..., p.P_VEL], pats2[..., p.P_VEL])
    assert np.array_equal(pats[on], pats2[on])
    assert song2.size == song.size == 36
    assert np.array_equal(song.chain, song2.chain) and np.array_equal(song.mute, song2.mute)
    assert song.lanes.keys() == song2.lanes.keys()
    for i, pts in song.lanes.items():
        assert np.allclose(pts, song2.lanes[i], atol=1e-4)


def test_a_project_without_song_still_opens():
    """Les projets enregistrés avant l'arrangeur."""
    data = project.to_dict(*project.demo())
    del data["morceau"]
    params, _, song, _ = project.from_dict(data)
    assert params[p.G_TEMPO] == 126 and song.size == 0 and not song.lanes


def test_odd_songs_are_repaired_or_refused():
    song = project.from_dict(
        {
            "braise": 1,
            "morceau": {
                "mesures": [0, 3, 99] + [1] * 400,
                "coupures": {"kick": "M.M", "inconnu": "M"},
                "mouvements": {
                    "tempo": [[0, 1]],
                    "synth.cutoff": [[9, 5], [2, -1]],
                    "bidule": [[0, 0]],
                    "bass.reso": [[0, float("nan")]],
                },
            },
        }
    )[2]
    assert song.size == p.MAX_BARS and list(song.chain[:3]) == [0, 2, p.N_PATTERNS - 1]
    assert list(song.mute[:4, 0]) == [True, False, True, False]
    assert song.lanes == {p.S_CUT: [(2.0, 0.0), (9.0, 1.0)]}


def test_bad_files_are_refused(tmp_path):
    f = tmp_path / "x.braise"
    for text in ("", "[]", "{}", '{"braise": 99}', '{"braise": 1, "motifs": [{"bass": [[1]]}]}', "\x00\xff"):
        f.write_text(text, "utf-8")
        with pytest.raises(ValueError):
            project.load(f)


def test_values_are_clamped():
    params, pats, *_ = project.from_dict(
        {
            "braise": 1,
            "reglages": {"tempo": 9999, "inconnu": 1, "swing": "x"},
            "motifs": [{"bass": [[7, 200, 1]], "kick": "X?x"}],
        }
    )
    assert params[p.G_TEMPO] == 220
    assert tuple(pats[0, p.T_BASS, 0, :6]) == (2, 60, 1, 0, 0, 0)
    assert list(pats[0, 0, :3, p.P_VEL]) == [2, 0, 1]


def test_random_fills_stay_in_range():
    import random

    pats = project.empty_patterns()
    for seed in range(50):
        for t in range(p.T_PADS):
            project.randomize(pats, 0, t, random.Random(seed))
            if t in project.NOTE_RANGE:
                lo, hi = project.NOTE_RANGE[t]
                assert (pats[0, t, :, p.P_NOTE] >= lo).all() and (pats[0, t, :, p.P_NOTE] <= hi).all()
    json.dumps(project.to_dict(project.default_params(), pats))


def test_the_tests_stay_away_from_the_real_folder():
    from conftest import REAL

    from braise import pads, sounds
    from braise.ui import main

    assert main.SESSION.name == "session.braise" and REAL not in main.SESSION.parents
    assert REAL not in pads.LIBRARY.parents and REAL not in sounds.FOLDER.parents


def test_no_setting_ever_changes_its_range():
    """Un projet ne garde que des valeurs : une autre plage ou un autre départ changerait le son des morceaux d'avant."""
    kept = json.loads((Path(__file__).parent / "reglages.json").read_text("utf-8"))
    now = {q.key: [q.lo, q.hi, q.default, q.curve] for q in p.PARAMS}
    assert {key: now.get(key) for key in kept} == kept
    assert now.keys() == kept.keys(), "un nouveau réglage s'ajoute aussi à reglages.json"
