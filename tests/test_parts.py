"""La seconde basse, le second synthé, les pads de sons importés, la répétition et le métronome."""

import json
import subprocess

import numpy as np
import pytest
from rig import SR, Rig, cents, db, heard, pitch, tone

from braise import dsp, pads, project
from braise import params as p
from braise.engine import render_offline, write_wav
from braise.pads import Pads, Sound
from braise.song import Song

STEP = 15 / 126  # un pas au tempo de départ, en secondes


def loud(x, at, width=0.01):
    a = int(at * SR)
    return float(np.abs(x[a : a + int(width * SR)]).max())


# --- secondes lignes ---


@pytest.mark.parametrize("track, key, note", [(p.T_BASS2, "bass2.level", 45), (p.T_SYNTH2, "synth2.level", 69)])
def test_second_lines_are_in_tune_and_have_their_own_knobs(track, key, note):
    first = p.BY_KEY[key.replace("2", "")].index
    out = []
    for silenced in (None, first, p.BY_KEY[key].index):
        rig = Rig(synth2__voices=0, synth2__width=0, synth2__chorus=0, synth2__lev2=0, synth2__sub=0)
        if silenced is not None:
            rig.P[silenced] = rig.mem.sm[silenced] = 0.0
        rig.note(track, note)
        out.append(rig.run(1.5)[SR // 2 :, 0])
    assert abs(cents(pitch(out[0]), 440 * 2 ** ((note - 69) / 12))) < 12
    assert np.array_equal(out[0], out[1])  # le bouton de la première ligne n'y change rien
    assert np.abs(out[2]).max() < 1e-5


def test_four_lines_play_together_and_mute_apart():
    params, pat = project.default_params(), project.empty_patterns()
    for track, notes in ((p.T_BASS, [33]), (p.T_SYNTH, [69]), (p.T_BASS2, [40]), (p.T_SYNTH2, [57, 60, 64])):
        for s in range(16):
            cell = pat[0, track, s]
            cell[p.P_VEL], cell[p.P_TIE] = 1, 1
            project.set_notes(cell, notes)
    full = render_offline(params, pat, [0, 0], tail=0)
    apart = 0.0
    params[p.F_DRIVE] = 0.0
    for track in (p.T_BASS, p.T_SYNTH, p.T_BASS2, p.T_SYNTH2):
        song = Song([0, 0])
        song.mute[:, :] = True
        song.mute[:, track] = False
        x = render_offline(params, pat, song, tail=0)
        assert db(x[SR:]) > -45
        apart += 10 ** (db(x[SR:]) / 10)
    assert db(full[SR:]) == pytest.approx(10 * np.log10(apart), abs=3)


def test_same_settings_give_the_same_sound():
    """La seconde ligne est bien le même instrument : mêmes réglages, même niveau et même timbre."""
    out = []
    for track, prefix in ((p.T_SYNTH, "synth"), (p.T_SYNTH2, "synth2")):
        rig = Rig()
        for q in p.PARAMS[p.S_WAVE1 : p.S_VOICES + 1]:
            rig.P[p.BY_KEY[q.key.replace("synth", prefix)].index] = rig.P[q.index]
        rig.note(track, 57)
        x = rig.run(4.0)[SR:, 0]
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        out.append(
            [db(x)]
            + [20 * np.log10(spec[int(3 * a) : int(3 * b)].max()) for a, b in ((200, 240), (420, 460), (1000, 2000))]
        )
    assert np.allclose(out[0], out[1], atol=2.5)


# --- pads ---


def kit_rig(sound, **values):
    rig = Rig(**values)
    rig.sh.put_sound(0, sound)
    return rig


def hit(rig, *steps, tie=(), pad=0):
    for s in steps:
        rig.PAT[0, p.T_PADS + pad, s, p.P_VEL] = 1
        rig.PAT[0, p.T_PADS + pad, s, p.P_TIE] = s in tie


@pytest.mark.parametrize("rate", [44100, 48000, 96000])
def test_pad_plays_the_file_faithfully(rate):
    rig = Rig(rate, pad1__level=0.75)
    rig.sh.put_sound(0, tone(1000, 1.0))
    rig.note(p.T_PADS, 0, 2)
    x = rig.run(1.3)[:, 0].astype(float)
    body = x[rate // 10 : rate // 2]
    spec = np.abs(np.fft.rfft(body * np.hanning(len(body)))) ** 2
    f = np.fft.rfftfreq(len(body), 1 / rate)
    near = abs(f - 1000) < 15
    assert abs(f[spec.argmax()] - 1000) < 4 and spec[~near].sum() / spec[near].sum() < 1e-5  # rien d'ajouté
    assert np.abs(x[rate + 8 :]).max() < 2e-3 < np.abs(x[int(0.98 * rate) : int(0.99 * rate)]).max()


def test_pad_tune_start_end_and_pan():
    rig = kit_rig(np.concatenate([tone(500, 0.5), tone(1500, 0.5)]), pad1__tune=12)
    rig.note(p.T_PADS, 0)
    x = rig.run(0.7)
    assert heard(x[4800:9600], [83, 95], -20) == [83] or abs(pitch(x[2400:9600, 0]) - 1000) < 5  # une octave plus haut
    assert loud(x, 0.48) > 0.05 and loud(x, 0.52) < 1e-3  # et deux fois plus court
    rig.set(pad1__tune=0, pad1__start=0.5, pad1__end=0.75, pad1__pan=1.0)
    rig.run(0.1)
    rig.note(p.T_PADS, 0)
    x = rig.run(0.4)
    assert abs(pitch(x[2400:9600, 1]) - 1500) < 6 and np.abs(x[:, 0]).max() < 1e-3
    assert loud(x, 0.23) > 0.05 and loud(x, 0.26) < 1e-3


def test_pad_modes():
    for mode, (while_held, after, late) in {
        0: (True, True, False),
        1: (True, False, False),
        2: (True, False, True),
    }.items():
        rig = kit_rig(tone(500, 0.5), pad1__mode=mode)
        rig.note(p.T_PADS, 0)
        a = rig.run(0.2)
        rig.note(p.T_PADS, 0, 0)
        b = rig.run(0.2)
        assert (loud(a, 0.1) > 0.05, loud(b, 0.1) > 0.05) == (while_held, after)
        rig.run(0.5)
        rig.note(p.T_PADS, 0)
        assert (loud(rig.run(2.0), 1.7) > 0.05) == late  # seule la boucle dure plus que le son


def test_pads_follow_the_sequencer():
    rig = kit_rig(tone(500, 0.05))
    hit(rig, 0, 4, 10)
    rig.CTL[p.C_PLAY] = 1
    x = rig.run(16 * STEP)
    on = [s for s in range(16) if loud(x, s * STEP + 0.01) > 0.05]
    assert on == [0, 4, 10]
    first = np.argmax(np.abs(x[int(3.9 * STEP * SR) :, 0]) > 1e-4) + int(3.9 * STEP * SR)
    assert abs(first - 4 * STEP * SR) < 6  # à l'échantillon près, ou presque
    rig.P[p.MUTE0 + p.T_PADS] = 1
    rig.run(16 * STEP)
    assert np.abs(rig.run(16 * STEP)).max() < 1e-4


def test_held_pads_last_as_long_as_their_ties():
    rig = kit_rig(tone(500, 0.3), pad1__mode=p.LOOPED)
    hit(rig, 2, 3, 4, 5, tie=(2, 3, 4))
    rig.CTL[p.C_PLAY] = 1
    x = rig.run(16 * STEP)
    on = [s for s in range(16) if loud(x, (s + 0.6) * STEP) > 0.05]
    assert on == [2, 3, 4, 5]
    assert rig.X[p.X_TRIG0 + p.T_PADS] == 1  # un seul départ


def test_group_cuts_and_stop_silences():
    rig = kit_rig(tone(500, 3.0), pad1__group=1, pad2__group=1)
    rig.sh.put_sound(1, tone(500, 0.05))
    rig.note(p.T_PADS, 0)
    rig.run(0.2)
    rig.note(p.T_PADS + 1, 0)
    assert loud(rig.run(0.3), 0.2) < 1e-3
    hit(rig, 0)
    rig.CTL[p.C_PLAY] = 1
    rig.run(0.5)
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.1)
    assert np.abs(rig.run(0.2)).max() < 1e-3


def test_retriggering_does_not_click():
    rig = kit_rig(tone(80, 3.0, 0.8))

    def crack(x):
        return np.abs(np.diff(x[:, 0], 2)).max()

    rig.note(p.T_PADS, 0)
    rig.run(0.303)
    calm = crack(rig.run(0.05))
    for _ in range(5):
        rig.note(p.T_PADS, 0)
        assert crack(rig.run(0.0371)) < 0.02 + 5 * calm  # un vrai saut ferait dix fois plus


def test_swapping_a_sound_while_it_plays():
    rig = kit_rig(tone(80, 3.0))
    rig.note(p.T_PADS, 0)
    rig.run(0.2)
    rig.sh.LENGTH[0] = 0
    rig.run(0.1)
    assert np.abs(rig.run(0.1)).max() < 1e-3
    rig.sh.put_sound(0, tone(500, 0.5))
    assert np.abs(rig.run(0.1)).max() < 1e-3
    rig.note(p.T_PADS, 0)
    assert loud(rig.run(0.2), 0.1) > 0.05
    rig.sh.put_sound(0, tone(500, 0.0005))  # vingt-quatre échantillons
    rig.note(p.T_PADS, 0)
    assert np.isfinite(rig.run(0.2)).all()


# --- répétition et métronome ---


@pytest.mark.parametrize("every", [1, 2, 4])
def test_repeat_fires_on_the_grid(every):
    rig = Rig(kick__decay=0.08)
    rig.CTL[p.C_REPEAT] = every
    rig.CTL[p.C_PLAY] = 1
    rig.run(0.5 * STEP)

    def n():
        return int(rig.X[p.X_TRIG0])

    rig.note(0, 0)
    rig.run(0.2 * STEP)
    assert n() == 0  # le premier coup attend la grille
    rig.run(16 * STEP)
    assert n() == 16 // every
    rig.note(0, 0, 0)
    rig.run(8 * STEP)
    assert n() == 16 // every
    rig.PAT[0, 0, :, p.P_VEL] = 1  # déjà dans le motif : pas de coup double
    rig.note(0, 0)
    at = n()
    rig.run(16 * STEP)
    assert n() == at + 16


def test_repeat_restarts_notes_and_chords():
    rig = Rig(synth__voices=0)
    rig.CTL[p.C_REPEAT], rig.CTL[p.C_PLAY] = 2, 1
    rig.note(p.T_SYNTH, 60)
    for n in (57, 60, 64):
        rig.note(p.T_SYNTH2, n)
    rig.run(8.5 * STEP)
    assert rig.X[p.X_TRIG0 + p.T_SYNTH] == 5 and rig.X[p.X_TRIG0 + p.T_SYNTH2] == 15
    assert (rig.mem.S[1, :, dsp.M_GATE] > 0).sum() == 3
    for t, n in ((p.T_SYNTH, 60), (p.T_SYNTH2, 57), (p.T_SYNTH2, 60), (p.T_SYNTH2, 64)):
        rig.note(t, n, 0)
    rig.run(0.1)
    assert not (rig.mem.S[:, :, dsp.M_GATE] > 0).any()


def test_click_and_clock():
    rig = Rig()
    rig.run(0.01)
    assert rig.X[p.X_CLOCK] == -1
    rig.CTL[p.C_CLICK] = rig.CTL[p.C_PLAY] = 1
    x = rig.run(16.5 * STEP)
    assert [s for s in range(16) if loud(x, s * STEP) > 0.05] == [0, 4, 8, 12]
    assert rig.X[p.X_CLOCK] == pytest.approx(16.5, abs=0.1)
    rig.CTL[p.C_PLAY] = 0
    rig.run(0.3)
    assert rig.X[p.X_CLOCK] == -1 and np.abs(rig.run(0.2)).max() < 1e-4


# --- import et projets ---


def files(folder):
    """Le même son dans plusieurs formats."""
    write_wav(folder / "un kick.wav", tone(440, 0.8))
    out = {"wav": folder / "un kick.wav"}
    for ext, kind, codec in (
        ("aiff", "AIFF", "BEI16"),
        ("m4a", "m4af", "aac"),
        ("flac", "flac", "flac"),
        ("caf", "caff", "LEF32@22050"),
    ):
        out[ext] = folder / f"un kick.{ext}"
        subprocess.run(
            ["afconvert", "-f", kind, "-d", codec, str(out["wav"]), str(out[ext])], check=True, capture_output=True
        )
    return out


def test_import_common_formats(tmp_path):
    for ext, path in files(tmp_path).items():
        s = pads.import_file(path)
        assert s.name == "un kick" and s.data.shape[1] == 2 and s.seconds == pytest.approx(0.8, abs=0.06), ext
        assert abs(cents(pitch(s.data[4800:24000, 0].astype(float)), 440)) < 3 and np.abs(
            s.data
        ).max() == pytest.approx(0.5, abs=0.03)


def test_import_refuses_politely(tmp_path):
    (tmp_path / "notes.txt").write_text("pas du son")
    (tmp_path / "vide.wav").write_bytes(b"")
    write_wav(tmp_path / "-f bizarre.wav", tone(440, 0.2))
    write_wav(tmp_path / "long.wav", np.zeros((SR * 33, 2), np.float32))
    good, bad = pads.import_files(
        [tmp_path / n for n in ("notes.txt", "vide.wav", "absent.wav", "-f bizarre.wav", "long.wav")]
    )
    assert [s.name for s in good] == ["-f bizarre", "long"] and len(bad) == 3
    assert good[1].seconds == 30


def test_project_carries_its_sounds(tmp_path, monkeypatch):
    params, pat, song, kit = project.demo()
    write_wav(tmp_path / "boucle.wav", tone(300, 0.5))
    kit.sounds[3] = pads.import_file(tmp_path / "boucle.wav")
    kit.live[0] = (p.T_SYNTH2, (57, 60, 64))
    pat[0, p.T_PADS + 3, :4, p.P_VEL] = (1, 1, 2, 0)
    pat[0, p.T_PADS + 3, 0, p.P_TIE] = 1
    params[p.PAD0 + 3 * p.PAD_STRIDE + p.A_TUNE] = -3.5
    project.save(tmp_path / "a.braise", params, pat, song, kit)
    project.save(tmp_path / "session.braise", params, pat, song, kit, embed=False)
    assert (tmp_path / "session.braise").stat().st_size < 25000
    (tmp_path / "boucle.wav").unlink()  # l'original disparaît
    for empty in (False, True):
        pads._loaded.clear()
        if empty:  # et même la bibliothèque : le projet se suffit
            monkeypatch.setattr(pads, "LIBRARY", tmp_path / "Ailleurs")
        p2, pat2, _, kit2 = project.load(tmp_path / "a.braise")
        assert kit2.sounds[3].name == "boucle" and np.array_equal(kit2.sounds[3].data, kit.sounds[3].data)
        assert [s is None for s in kit2.sounds].count(False) == 1 and kit2.live == kit.live
        assert np.array_equal(pat2[0, p.T_PADS + 3], pat[0, p.T_PADS + 3]) and p2[p.PAD0 + 3 * p.PAD_STRIDE] == -3.5
    monkeypatch.setattr(pads, "LIBRARY", tmp_path / "Nulle part")
    pads._loaded.clear()
    assert project.load(tmp_path / "session.braise")[3].sounds[3] is None  # perdu, mais le projet s'ouvre


def test_emptied_library_loses_nothing(tmp_path):
    params, pat, song, kit = project.demo()
    write_wav(tmp_path / "x.wav", tone(300, 0.2))
    kit.sounds[0] = pads.import_file(tmp_path / "x.wav")
    for f in pads.LIBRARY.iterdir():
        f.unlink()
    project.save(tmp_path / "a.braise", params, pat, song, kit)
    for f in pads.LIBRARY.iterdir():
        f.unlink()
    pads._loaded.clear()
    assert np.array_equal(project.load(tmp_path / "a.braise")[3].sounds[0].data, kit.sounds[0].data)


def test_hostile_pads_are_ignored(tmp_path):
    data = project.to_dict(*project.demo())
    data["pads"] = {
        "jeu_a": [["kick"], ["synth2", 999, -4], ["pad3", 0], ["bass"], None, ["inconnu", 1]],
        "jeu_b": [
            {"id": "../../../etc/passwd", "nom": "x"},
            {"id": "a" * 40, "flac": "%%%"},
            7,
            None,
            {"id": "b" * 40, "flac": "AAAA"},
        ],
    }
    kit = project.from_dict(json.loads(json.dumps(data)))[3]
    assert kit.live[0] == (0, (0,)) and kit.live[1] == (p.T_SYNTH2, (36, 84)) and kit.live[2:] == Pads().live[2:]
    assert kit.sounds == [None] * 16


def test_old_projects_still_open():
    data = project.to_dict(*project.demo())
    del data["pads"]
    data["reglages"] = {k: v for k, v in data["reglages"].items() if "2." not in k and not k.startswith("pad")}
    params, pat, _song, kit = project.from_dict(data)
    assert (
        np.array_equal(params, project.demo()[0]) and np.array_equal(pat, project.demo()[1]) and kit.live == Pads().live
    )


def test_export_contains_the_pads():
    params, pat = project.default_params(), project.empty_patterns()
    pat[0, p.T_PADS + 5, 0, p.P_VEL] = 2
    kit = Pads()
    kit.sounds[5] = Sound("x", "0" * 40, tone(500, 0.5))
    assert np.abs(render_offline(params, pat, [0], kit, tail=0)).max() > 0.1
    assert np.abs(render_offline(params, pat, [0], tail=0)).max() < 1e-6
