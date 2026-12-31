"""Les machines imaginaires, les modulations libres et les macros, dans le moteur et dans les fichiers."""

import itertools
import json

import numpy as np
import pytest
from rig import SR, Rig, chord, db, goal, moves, pitch, steps_rig

from braise import dsp, project, sounds
from braise import params as p
from braise.engine import render_offline
from braise.song import Song

SY = p.T_SYNTH
PLAIN = {"synth.cutoff": 6000, "synth.env": 0, "synth.reso": 0, "synth.as": 1.0, "synth.sub": 0, "synth.ar": 0.05}
MADE = range(1, len(p.MACHINES))


def name(m):
    return p.MACHINES[m]


def held(note=45, seconds=1.0, **values):
    rig = Rig(**(PLAIN | values))
    rig.note(SY, note)
    return rig.run(seconds)


def bright(x):
    """Le centre du spectre, en hertz."""
    x = x[:, 0] * np.hanning(len(x))
    power = np.abs(np.fft.rfft(x)) ** 2
    return float((power * np.fft.rfftfreq(len(x), 1 / SR)).sum() / power.sum())


# --- les machines ---


@pytest.mark.parametrize("machine", MADE, ids=name)
def test_a_machine_plays_in_tune_and_as_loud_as_the_oscillators(machine):
    calm = {
        "synth.foule": 0,
        "synth.agitation": 0,
        "synth.nuee": 0,
        "synth.remous": 0,
        "synth.profondeur": 0,
        "synth.abysse": 0,
        "synth.matiere": 0,
        "synth.souffle": 0,
        "synth.courant": 0,
    }
    for note in (33, 45, 57):
        x = held(note, synth__machine=machine, **calm)
        assert np.isfinite(x).all() and np.abs(x).max() < 0.9
        assert 12 * abs(np.log2(pitch(x[SR // 4 :, 0].astype(float)) / (440 * 2 ** ((note - 69) / 12)))) < 0.12
    if name(machine) != "Ferraille":  # elle s'éteint d'elle-même
        assert abs(db(held(synth__machine=machine)) - db(held())) < 4


@pytest.mark.parametrize("machine", MADE, ids=name)
def test_every_knob_of_a_machine_is_heard(machine):
    f = np.fft.rfftfreq(8192, 1 / SR)
    edges = np.geomspace(40, 12000, 25)

    def bands(x):
        spec = [
            np.abs(np.fft.rfft(x[at : at + 8192, 0] * np.hanning(8192))) ** 2 for at in range(0, len(x) - 8192, 8192)
        ]
        return 10 * np.log10(
            [[s[(f >= lo) & (f < hi)].sum() + 1e-5 for lo, hi in itertools.pairwise(edges)] for s in spec]
        )

    for i in p.knobs_of(SY, machine):
        key = p.PARAMS[i].key
        low, high = (bands(held(40, 1.2, synth__machine=machine, **{key: v})) for v in (p.PARAMS[i].lo, p.PARAMS[i].hi))
        assert np.abs(low - high).mean() > 1.0, key


@pytest.mark.parametrize("machine", range(len(p.MACHINES)), ids=name)
def test_changing_machine_on_a_held_note_does_not_click(machine):
    rig = Rig(**(PLAIN | {"synth.cutoff": 700, "synth.machine": machine}))
    rig.note(SY, 40)
    before = rig.run(0.6)
    rig.set(synth__machine=(machine + 1) % len(p.MACHINES))
    after = rig.run(0.4)
    bends = np.abs(np.diff(np.concatenate([before, after])[:, 0], 2))
    at = len(before)
    assert bends[at - 100 : at + 1000].max() < 12 * max(bends[at // 2 : at - 100].max(), bends[at + 4000 :].max())
    assert db(after[4000:]) > -45


@pytest.mark.parametrize("machine", MADE, ids=name)
def test_a_machine_can_be_wide_or_not(machine):
    x = held(synth__machine=machine)
    assert np.array_equal(x[:, 0], x[:, 1])
    x = held(synth__machine=machine, synth__width=0.8)
    assert not np.allclose(x[:, 0], x[:, 1], atol=1e-3) and abs(db(x[:, :1]) - db(x[:, 1:])) < 4


def test_a_knob_of_another_machine_changes_nothing():
    a, b = held(synth__machine=1), held(synth__machine=1, synth__voyelle=0.9, synth__matiere=0.9)
    assert np.array_equal(a, b)
    assert np.array_equal(held(), held(synth__gel=1.0, synth__nuee=1.0))


def test_everything_at_once_stays_sane():
    """Machines, modulations et macros au hasard, sur un motif plein."""
    rng = np.random.default_rng(8)
    rig = steps_rig()
    rig.P[:], rig.PAT[:] = project.demo()[:2]
    rig.CTL[p.C_PATTERN] = 2
    chord(rig, range(16), pattern=2)
    goal(rig, cutoff=8000, reso=0.9)
    new = [i for t in p.SYNTHS for i in range(p.S_MACHINE + p.offset(t), p.S_END + 1 + p.offset(t))]
    new += [i + p.offset(t) for t in p.SYNTHS for i in (p.S_VOICES, p.S_WIDTH, p.S_CUT, p.S_RES)] + [
        p.MACRO0 + k for k in range(p.N_MACROS)
    ]
    linked = [i for i in range(p.N_PARAMS) if p.can_link(i)]
    for _ in range(80):
        for i in rng.choice(new, 24):
            rig.P[i] = p.PARAMS[i].from_norm(float(rng.random()))
        rig.sh.LINK[:] = 0
        for k in range(p.N_MACROS):
            rig.sh.LINK[k, rng.choice(linked, 5)] = rng.uniform(-1, 1, 5)
        out = rig.run(0.05)
        assert np.isfinite(out).all() and np.abs(out).max() <= 1.0
    assert rig.X[p.X_FAULTS] == 0


# --- les modulations ---


def wire(source, to, amount):
    return {"synth.from1": p.MOVERS.index(source), "synth.to1": p.MOVED.index(to), "synth.amount1": amount}


def test_a_wire_of_no_strength_changes_almost_nothing():
    a, b = held(), held(**wire("Ondulation 1", "Coupure", 0.0))
    assert db(a - b) < db(a) - 20  # la même note, par un autre chemin


@pytest.mark.parametrize("machine", (0, 1, 4))
def test_a_contour_can_bend_the_pitch(machine):
    x = held(
        45,
        1.2,
        synth__machine=machine,
        synth__rapport=1,
        synth__remous=0,
        synth__courant=0,
        synth__abysse=0,
        synth__fine=0,
        synth__a3=0.001,
        synth__d3=0.4,
        **wire("Contour 3", "Hauteur", 0.7),
    )[:, 0].astype(float)
    assert pitch(x[1000:5000]) > 1.25 * pitch(x[-20000:])
    assert pitch(x[-20000:]) == pytest.approx(110, rel=0.01)


def test_a_wire_opens_the_filter_and_a_negative_one_closes_it():
    plain, up, down = (
        bright(held(33, synth__cutoff=1200, **wire("Contour volume", "Coupure", x))) for x in (0.0, 0.4, -0.4)
    )
    assert up > 1.3 * plain and plain > 1.2 * down


def test_a_wire_moves_the_knob_of_the_machine():
    values = {"synth__machine": 1, "synth__gel": 0.0, "synth__eclat": 0.0}
    moved = bright(held(**values, **wire("Contour volume", "Bouton 2", 0.8)))
    assert moved > 1.5 * bright(held(**values))
    assert bright(held(synth__machine=1, synth__gel=0.8, synth__eclat=0)) == pytest.approx(moved, rel=0.1)


def test_luck_changes_from_note_to_note():
    rig = Rig(**(PLAIN | {"synth.cutoff": 800, "synth.ar": 0.01} | wire("Hasard", "Coupure", 0.6)))
    seen = []
    for _ in range(5):
        rig.note(SY, 45)
        rig.run(0.1)
        seen.append(bright(rig.run(0.2)))
        rig.note(SY, 45, 0)
        rig.run(0.2)
    assert np.std(np.log2(seen)) > 0.1


def test_the_second_lfo_follows_the_tempo():
    rig = steps_rig(**{"synth.lsync2": 5, "synth.lshape2": 0, "swing": 0} | wire("Ondulation 2", "Coupure", 0.2))
    rig.note(SY, 45)
    y = []
    for _ in range(64):  # quatre temps, par quarts de pas
        rig.run(60 / float(rig.P[p.G_TEMPO]) / 16, 125)
        y.append(float(rig.mem.lfo2[0, 0]))
    assert np.allclose(y[:16], y[16:32], atol=0.1) and max(y) > 0.9 and min(y) < -0.9


# --- les macros ---


def test_a_macro_pushes_what_it_is_linked_to():
    def play(value, links):
        rig = Rig(**(PLAIN | {"synth.cutoff": 400}))
        for i, x in links.items():
            rig.sh.LINK[0, i] = x
        rig.P[p.MACRO0] = rig.mem.sm[p.MACRO0] = value
        rig.note(SY, 45)
        return rig.run(0.8)[SR // 4 :]

    plain = play(0.0, {})
    assert np.array_equal(play(1.0, {}), plain)
    assert np.array_equal(play(0.0, {p.S_CUT: 0.4}), plain)
    half, full = play(0.5, {p.S_CUT: 0.4}), play(1.0, {p.S_CUT: 0.4})
    assert bright(plain) * 1.2 < bright(half) < bright(full) / 1.2
    q = p.PARAMS[p.S_CUT]
    same = held(45, 0.8, synth__cutoff=q.from_norm(q.to_norm(400) + 0.4))[SR // 4 :]
    assert bright(full) == pytest.approx(bright(same), rel=0.02)  # à fond, exactement là où on l'a menée
    assert db(play(1.0, {p.S_LEVEL: -1.0})) < -80


def test_a_macro_can_drive_a_fade():
    rig = steps_rig(**{"synth.cutoff": 300, "synth.env": 0})
    goal(rig, cutoff=9000)
    rig.sh.LINK[1, p.morph_of(SY)] = 1.0
    chord(rig, range(16))
    dark = bright(rig.run(1.0))
    rig.P[p.MACRO0 + 1] = 1.0
    rig.run(0.2)
    assert bright(rig.run(1.0)) > 2 * dark


def test_a_gesture_or_the_song_can_turn_a_macro():
    rig = steps_rig(**{"synth.cutoff": 300, "synth.env": 0, "synth.as": 1.0})
    chord(rig, range(16))
    rig.sh.LINK[0, p.S_CUT] = 0.6
    rig.run(1.0)
    dark = bright(rig.run(1.0))
    moves(rig, macro1=[1.0] * 64)
    rig.sh.LINK[0, p.S_CUT] = 0.6  # écrire le geste réécrit tout le morceau
    rig.run(0.5)
    assert bright(rig.run(1.0)) > 2 * dark
    params, patterns, song = project.default_params(), project.empty_patterns(), Song([0, 0])
    project._line(patterns, 0, SY, "45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45~ 45")
    params[p.S_CUT], params[p.S_ENV] = 300, 0
    song.macros = {0: ("", {p.S_CUT: 0.6})}
    song.lanes[p.MACRO0] = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (2.0, 1.0)]
    x = render_offline(params, patterns, song, tail=0)
    assert bright(x[len(x) // 2 + 4800 :]) > 2 * bright(x[: len(x) // 2 - 4800])


def test_macros_belong_to_the_song_and_come_back(tmp_path):
    params, patterns, song, pads = project.default_params(), project.empty_patterns(), Song(), None
    song.macros = {0: ("Ouverture", {p.S_CUT: 0.35, p.F_DFB: -0.2}), 2: ("", {p.B_RES: 0.5})}
    params[p.MACRO0] = 0.6
    params[p.S_MACHINE + p.OFF2] = 3
    params[p.S_FROM], params[p.S_TO], params[p.S_AMOUNT] = 5, 9, -0.4
    path = tmp_path / "a.braise"
    project.save(path, params, patterns, song, pads or project.Pads())
    back, _, again, _ = project.load(path)
    assert np.allclose(back, params)
    assert again.macros.keys() == song.macros.keys()
    for k, (title, links) in song.macros.items():
        assert again.macros[k][0] == title and again.macros[k][1] == pytest.approx(links)
    table = again.link_table()
    assert table[0, p.S_CUT] == pytest.approx(0.35) and np.count_nonzero(table) == 3
    copy = again.copy()
    copy.macros.pop(0)
    assert 0 in again.macros


def test_a_strange_macro_in_a_file_is_ignored(tmp_path):
    path = tmp_path / "a.braise"
    project.save(path, project.default_params(), project.empty_patterns(), Song(), project.Pads())
    data = json.loads(path.read_text("utf-8"))
    data["macros"] = {
        "1": {
            "nom": "X",
            "boutons": {"synth.cutoff": 0.5, "nimporte": 1, "tempo": 1, "macro2": 1, "synth.reso": "beaucoup"},
        },
        "9": {},
        "z": 3,
    }
    path.write_text(json.dumps(data), "utf-8")
    song = project.load(path)[2]
    assert song.macros == {0: ("X", {p.S_CUT: 0.5})}


def test_an_exported_piece_hears_its_macros():
    params, patterns = project.default_params(), project.empty_patterns()
    project._line(patterns, 0, SY, "45~ 45~ 45~ 45~ 45~ 45~ 45~ 45")
    params[p.S_CUT], params[p.S_ENV], params[p.MACRO0] = 300, 0, 1.0
    song = Song([0])
    plain = render_offline(params, patterns, song)
    song.macros = {0: ("", {p.S_CUT: 0.5})}
    assert bright(render_offline(params, patterns, song)) > 1.5 * bright(plain)


# --- les sons fournis ---


def test_each_machine_comes_with_sounds():
    groups = sounds.groups("synthe")
    assert list(groups) == list(p.MACHINES) and min(len(v) for v in groups.values()) >= 3
    assert sorted(n for v in groups.values() for n in v) == sorted(sounds.FACTORY["synthe"])
    assert list(sounds.groups("basse")) == ["Fournis"] and sounds.groups("pads") == {}


def test_a_round_trip_between_machines_does_not_click():
    """Repasser par les oscillateurs sans s'y arrêter : le fondu en cours finit avant que le suivant commence."""
    rig = Rig(**(PLAIN | {"synth.cutoff": 700, "synth.machine": 1}))
    rig.note(SY, 45)
    calm = np.abs(np.diff(rig.run(0.6)[SR // 4 :, 0])).max()
    out = []
    for machine in (0, 2, 0):
        rig.set(synth__machine=machine)
        out.append(rig.run(0.008, 64))
    rough = np.abs(np.diff(np.concatenate([*out, rig.run(0.2, 64)])[:, 0])).max()
    assert rough < 4 * calm


def test_a_machine_starts_from_nothing():
    """Changer de machine oublie aussi la composante continue suivie sur chaque voix."""
    rig = Rig(**(PLAIN | {"synth.machine": 1}))
    rig.note(SY, 45)
    rig.run(0.3)
    rig.mem.q[0, :, dsp.Q_DC : dsp.Q_DC + 2] = 5.0  # une dérive énorme, pour qu'elle s'entende
    rig.set(synth__machine=2)
    assert np.abs(rig.run(0.3)).max() < 2.0 and np.abs(rig.mem.q[0, :, dsp.Q_DC : dsp.Q_DC + 2]).max() < 1.0
