"""L'export en pistes séparées : chaque instrument dans son fichier, et leur somme redonne le mix."""

import struct

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QTimer
from rig import SR, Player

from braise import params as p
from braise import stems
from braise.engine import render_offline
from braise.pads import Pads, Sound
from braise.project import default_params, demo, empty_patterns
from braise.song import Song
from braise.ui.main import Window
from braise.ui.mixer_view import mix_of, rack_of


def read(path):
    """Un WAV en virgule flottante, relu sans rien supposer de son en-tête."""
    raw = path.read_bytes()
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE" and struct.unpack("<I", raw[4:8])[0] == len(raw) - 8
    at, seen = 12, {}
    while at < len(raw):
        kind, size = raw[at : at + 4], struct.unpack("<I", raw[at + 4 : at + 8])[0]
        seen[kind] = raw[at + 8 : at + 8 + size]
        at += 8 + size
    assert struct.unpack("<HHIIHH", seen[b"fmt "][:16]) == (3, 2, SR, SR * 8, 8, 32)
    sound = np.frombuffer(seen[b"data"], "<f4").reshape(-1, 2)
    assert struct.unpack("<I", seen[b"fact"])[0] == len(sound)
    return sound


def midi(path):
    """Les pistes d'un fichier MIDI : nom, puis (tick, statut, note, force)."""
    raw = path.read_bytes()
    kind, size, form, count, ticks = struct.unpack(">4sIHHH", raw[:14])
    assert (kind, size, form, ticks) == (b"MThd", 6, 1, stems.TICKS)
    at, out = 14, []
    for _ in range(count):
        assert raw[at : at + 4] == b"MTrk"
        end = at + 8 + struct.unpack(">I", raw[at + 4 : at + 8])[0]
        at, now, name, notes, tempo = at + 8, 0, "", [], None
        while at < end:
            step = 0
            while True:
                byte = raw[at]
                at += 1
                step = step << 7 | byte & 0x7F
                if not byte & 0x80:
                    break
            now += step
            if raw[at] == 0xFF:
                what, long = raw[at + 1], raw[at + 2]
                data = raw[at + 3 : at + 3 + long]
                name, tempo = (
                    data.decode() if what == 3 else name,
                    int.from_bytes(data, "big") if what == 0x51 else tempo,
                )
                at += 3 + long
            else:
                notes.append((now, *raw[at : at + 3]))
                at += 3
        assert at == end and what == 0x2F
        out.append((name, notes, tempo))
    return out


def project():
    """Deux mesures où tout joue, avec un pad, des départs partout et des tranches qui travaillent ; rien n'agit sur
    l'ensemble."""
    P, pat, _, _ = demo()
    P[p.F_COMP] = P[p.F_DRIVE] = 0.0
    P[p.F_MASTER] = 0.3  # loin de l'arrondi des crêtes
    P[p.F_DUCK] = 0.5
    for t in range(p.N_DRUMS):
        pat[1, t, 2 * t, p.P_VEL] = 2
        P[p.DRUM0 + t * p.D_STRIDE + p.D_REVERB] = P[p.DRUM0 + t * p.D_STRIDE + p.D_DELAY] = 0.2
    for t in (p.T_BASS, p.T_SYNTH, p.T_BASS2, p.T_SYNTH2):
        pat[1, t, 2, p.P_VEL], pat[1, t, 2, p.P_NOTE] = 1, 40 + t
    pat[1, p.T_PADS + 2, 4, p.P_VEL] = 1
    P[mix_of(0, p.M_PHASER)] = P[rack_of(1, p.MX_SAT)] = P[rack_of(p.T_SYNTH, p.MX_COMP)] = P[rack_of(3, p.MX_PUMP)] = (
        0.6
    )
    P[mix_of(p.T_BASS, p.M_PAN)] = -0.4
    pads = Pads()
    t = np.arange(SR // 2) / SR
    pads.sounds[2] = Sound(
        "Voix",
        "essai",
        np.stack([0.4 * np.sin(2 * np.pi * 330 * t), 0.2 * np.sin(2 * np.pi * 440 * t)], 1).astype(np.float32),
    )
    return P, pat, Song([1, 1]), pads


@pytest.fixture(scope="module")
def whole(tmp_path_factory):
    told = []
    report = stems.export(tmp_path_factory.mktemp("pistes"), "Été à Lille", *project(), 1.0, told.append)
    return report, told


def test_every_instrument_has_its_file(whole):
    report, told = whole
    assert report.folder.name == "Été à Lille - pistes 126 BPM" and report.stems == list(range(p.N_STEMS))
    names = sorted(f.name for f in report.folder.iterdir())
    assert names == sorted(
        [
            "00 Mix complet.wav",
            "01 Kick.wav",
            "02 Caisse claire.wav",
            "03 Clap.wav",
            "04 Charley ferme.wav",
            "05 Charley ouvert.wav",
            "06 Tom.wav",
            "07 Rim.wav",
            "08 Cloche.wav",
            "09 Basse.wav",
            "10 Synthe.wav",
            "11 Basse 2.wav",
            "12 Synthe 2.wav",
            "13 Pads.wav",
            "14 Echo.wav",
            "15 Reverb.wav",
            "Notes.mid",
            "LISEZ-MOI.txt",
        ]
    )
    assert [f.name for f in report.folder.parent.iterdir()] == [report.folder.name]
    assert told and told == sorted(told) and told[-1] <= 99


def test_the_sum_is_the_mix(whole):
    folder = whole[0].folder
    mix = read(folder / stems.mix_file())
    assert np.array_equal(mix, render_offline(*project(), tail=1.0))  # relever les pistes ne change pas le son
    assert np.abs(mix).max() < 0.7
    each = [read(folder / stems.file_of(t)) for t in range(p.N_STEMS)]
    assert {len(x) for x in each} == {len(mix)} == {round(2 * 240 / 126 * SR) + SR}
    assert np.abs(np.sum(each, 0, dtype=np.float64) - mix).max() < 2e-6 and whole[0].gap < 2e-6
    assert "redonnent exactement le mix complet" in (folder / stems.notice_file()).read_text("utf-8-sig")


def test_each_file_holds_one_instrument_only():
    """Une piste relevée est, à l'échantillon près, ce qu'on entend quand tous les autres instruments se taisent."""
    P, pat, song, pads = project()
    P[p.F_DUCK] = P[rack_of(3, p.MX_PUMP)] = 0.0  # la pompe vient du kick : sans lui, elle manquerait
    for q in p.PARAMS:
        if q.key.split(".")[-1] in ("delay", "reverb"):
            P[q.index] = 0.0
    parts = []
    render_offline(P, pat, song, pads, tail=1.0, listen=lambda taps, mix, said: parts.append(taps.copy()))
    taps = np.concatenate(parts, 1)
    # les deux charleys partagent leur souffle
    for group in [[t] for t in range(p.N_TRACKS) if t not in (3, 4)] + [[3, 4]]:
        alone = P.copy()
        alone[p.MUTE0 : p.MUTE0 + p.N_TRACKS] = 1.0
        for t in group:
            alone[p.MUTE0 + t] = 0.0
        heard = render_offline(alone, pat, song, pads, tail=1.0)
        assert np.abs(heard).max() > 1e-3 and np.abs(heard - taps[group].sum(0)).max() < 1e-6, [
            p.TRACKS[t] for t in group
        ]


def test_the_notes_are_the_ones_played(whole):
    head, *lines = midi(whole[0].folder / stems.NOTES)
    assert head == ("Ete a Lille", [], round(60e6 / 126))
    assert [name for name, *_ in lines] == ["Batterie", "Basse", "Synthe", "Basse 2", "Synthe 2", "Pads"]
    played = {name: notes for name, notes, _ in lines}
    assert {status & 15 for _, status, *_ in played["Batterie"]} == {9} and {s & 15 for _, s, *_ in played["Pads"]} == {
        10
    }
    on = [(tick, note, force) for tick, status, note, force in played["Pads"] if status >> 4 == 9]
    step = stems.TICKS // 4
    assert on == [(4 * step, 38, 88), (20 * step, 38, 88)]
    for notes in played.values():  # chaque note commence puis finit, sans se chevaucher avec elle-même
        held = {}
        for tick, status, note, _ in notes:
            if status >> 4 == 9:
                assert note not in held
                held[note] = tick
            else:
                assert held.pop(note) < tick
        assert not held


def test_the_beats_of_the_midi_fall_on_the_sound(whole):
    """Le premier coup de cloche s'entend là où sa note est écrite."""
    folder = whole[0].folder
    bell = np.abs(read(folder / stems.file_of(7))).max(1)
    first = np.argmax(bell > 0.02 * bell.max()) / SR
    batterie = next(notes for name, notes, _ in midi(folder / stems.NOTES) if name == "Batterie")
    tick = next(tick for tick, status, note, _ in batterie if status >> 4 == 9 and note == 56)
    assert abs(first - tick / stems.TICKS * 60 / 126) < 0.003


def test_two_voices_on_one_note():
    n = stems.Notes(120.0)
    beat = SR // 2
    for at, vel in ((0, 1), (1, 2), (2, 0), (3, 0)):
        n.take((at * beat, p.SAY_NOTE, p.T_SYNTH, 60, vel, 0))
    n.take((4 * beat, p.SAY_NOTE, p.T_SYNTH, 62, 1, 0))
    n.take((5 * beat, p.SAY_HUSH, -1, 0, 0, 0))
    assert n.lines == {p.T_SYNTH: [(0, 480, 60, 88), (480, 1440, 60, 120), (1920, 2400, 62, 88)]} and not n.held
    assert (
        stems._length(0) == b"\x00" and stems._length(200) == b"\x81\x48" and stems._length(1 << 14) == b"\x81\x80\x00"
    )


def test_silent_tracks_are_left_out_and_nothing_is_overwritten(tmp_path):
    P, pat, _song, pads = project()
    P[p.F_DRIVE] = 0.8
    P[p.MUTE0 + 1] = P[p.MUTE0 + p.T_BASS] = 1.0
    first, second = (stems.export(tmp_path, "A", P, pat, Song([1]), pads, 0.5) for _ in range(2))
    assert first.folder.name == "A - pistes 126 BPM" and second.folder.name == "A - pistes 126 BPM (2)"
    assert first.text() == "13 pistes et les notes en MIDI" and not (first.folder / "02 Caisse claire.wav").exists()
    drums = next(notes for name, notes, _ in midi(first.folder / stems.NOTES) if name == "Batterie")
    assert 38 not in {note for _, _, note, _ in drums} and "Basse" not in [
        name for name, *_ in midi(first.folder / stems.NOTES)
    ]
    said = (first.folder / stems.notice_file()).read_text("utf-8-sig")
    assert "Colle et Chaleur" in said and "09 Basse.wav" not in said and first.gap > 1e-3


def test_a_failure_leaves_nothing_behind(tmp_path, monkeypatch):
    def broken(self, path, title):
        raise OSError("disque débranché")

    monkeypatch.setattr(stems.Notes, "save", broken)
    with pytest.raises(OSError):
        stems.export(tmp_path, "A", *project(), 0.5)
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(stems.shutil, "disk_usage", lambda f: type("Usage", (), {"free": 1000}))
    with pytest.raises(OSError, match=r"il faut 0,\d Go libres"):
        stems.export(tmp_path, "A", *project(), 0.5)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("song_mode", [False, True])
def test_from_the_menu(app, tmp_path, monkeypatch, song_mode):
    w = Window(Player(), session=tmp_path / "s" / "session.braise")
    try:
        P, pat, _, pads = project()
        w._replace(P, pat, Song([1]), pads, None)
        w.set_song_mode(song_mode)
        assert ("morceau" in w.menus.stems.text()) == song_mode
        done, loop, seen = [], QEventLoop(), []
        w.exported.connect(lambda *a: (done.append(a), loop.quit()))
        w.going.connect(seen.append)
        monkeypatch.setattr("braise.ui.project_window.QFileDialog.getExistingDirectory", lambda *a: str(tmp_path))
        monkeypatch.setattr(w, "_loop_bars", lambda: 1)
        w.known = "Essai"
        w.choose_pattern(1)
        w.menus.stems.trigger()
        QTimer.singleShot(30000, loop.quit)
        if not done:
            loop.exec()
        ((path, error, said),) = done
        assert not error and "piste" in said and seen and seen[-1].endswith("%")
        assert ("motif 2" in path) != song_mode and "Essai" in path and (stems.Path(path) / stems.mix_file()).exists()
    finally:
        w.setWindowModified(False)
        w.close()


def test_the_notice_warns_about_stage_effects(tmp_path):
    """Un bégaiement agit sur le mix entier : aucune piste ne l'a, et la notice le dit."""
    for lanes, said in (({}, False), ({p.ST_STUTTER: [(0.0, 0.0), (0.5, 0.5)]}, True)):
        song = Song([0])
        song.lanes = lanes
        patterns = empty_patterns()
        patterns[0, 0, ::4, p.P_VEL] = 1
        report = stems.export(tmp_path, "x", default_params(), patterns, song, tail=0.1)
        assert ("bégaiements" in (report.folder / stems.notice_file()).read_text("utf-8-sig")) is said
