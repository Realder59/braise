"""Rien de ce qui a été fait ne se perd : fichiers abîmés, disque plein, coupures."""

import json
import math
import wave
from pathlib import Path

import numpy as np
import pytest

from braise import files, midi, pads, places, project, publish, sounds, words
from braise import params as p
from braise.engine import write_wav
from braise.pads import Pads
from braise.song import Song

DEMOS = Path(__file__).parent.parent / "demos"


def noise(seconds=0.2, seed=1):
    """Du bruit que 24 bits suffisent à écrire sans rien arrondir."""
    x = np.random.default_rng(seed).integers(-(2**21), 2**21, (int(48000 * seconds), 2))
    return (x / 2**23).astype(np.float32)


@pytest.fixture
def kit():
    kit = Pads()
    kit.sounds[3], kit.sounds[7] = pads._keep("Porte", noise()), pads._keep("Verre", noise(seed=2))
    return kit


def forget():
    pads._loaded.clear()


@pytest.mark.parametrize("length", [1, 480, 3360, 4607])
def test_a_very_short_sound_is_kept(tmp_path, monkeypatch, length):
    """Un clic, un charley sec : le convertisseur du Mac en faisait un fichier vide, et le pad se retrouvait muet."""
    monkeypatch.setattr(pads, "LIBRARY", tmp_path / "Sons")
    short, kit = noise()[:length], Pads()
    kit.sounds[0] = pads._keep("Clic", short)
    alone, joined = pads.to_dict(kit, embed=False), pads.to_dict(kit, embed=True)
    for saved, library in ((alone, "Sons"), (joined, "Vide")):
        forget()
        monkeypatch.setattr(pads, "LIBRARY", tmp_path / library)
        back = pads.from_dict(json.loads(json.dumps(saved)), project.NOTE_RANGE).sounds[0]
        assert back and np.array_equal(back.data[:length], short) and not back.data[length:].any()


# --- écrire ---
def test_a_failed_write_changes_nothing(tmp_path):
    f = tmp_path / "a.json"
    files.write_whole(f, "avant")
    with pytest.raises(OSError), files.replacing(f) as fresh:
        fresh.write_text("à moit")
        raise OSError("disque plein")
    assert f.read_text() == "avant" and list(tmp_path.iterdir()) == [f]


def test_a_sound_file_appears_only_when_whole(tmp_path, monkeypatch):
    def full(self, frames):
        raise OSError("disque plein")

    write_wav(tmp_path / "a.wav", noise())
    before = (tmp_path / "a.wav").read_bytes()
    monkeypatch.setattr("wave.Wave_write.writeframes", full)
    for name in ("a.wav", "b.wav"):
        with pytest.raises(OSError):
            write_wav(tmp_path / name, noise())
    assert [f.name for f in tmp_path.iterdir()] == ["a.wav"] and (tmp_path / "a.wav").read_bytes() == before


def test_windows_waits_for_a_busy_file(tmp_path, monkeypatch):
    """Un antivirus ouvre souvent un fichier juste après son écriture."""
    monkeypatch.setattr(files, "WINDOWS", True)
    tries = []

    def act():
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError
        return "fait"

    assert files._patiently(act) == "fait" and len(tries) == 3
    with pytest.raises(PermissionError):
        files._patiently(lambda: (_ for _ in ()).throw(PermissionError()), seconds=0.0)


def test_damaged_files_are_all_kept(tmp_path):
    f = tmp_path / "midi.json"
    for n in range(3):
        f.write_text(f"abîmé {n}")
        files.set_aside(f)
    assert sorted(x.read_text() for x in tmp_path.iterdir()) == ["abîmé 0", "abîmé 1", "abîmé 2"]


# --- relire ---
WRONG = [
    "",
    "{abîmé",
    "[]",
    "3",
    '"braise"',
    "null",
    "[" * 100_000,
    '{"braise": 1}',
    '{"braise": 1, "reglages": 3, "motifs": {}}',
    '{"braise": 1, "reglages": {"tempo": "vite"}, "motifs": [[1]]}',
]


@pytest.mark.parametrize("text", WRONG, ids=lambda t: t[:24])
def test_a_damaged_project_says_so(tmp_path, text):
    (tmp_path / "x.braise").write_text(text)
    try:
        project.load(tmp_path / "x.braise")
    except ValueError as e:
        assert str(e)


def paths(value, at=()):
    """Tous les endroits d'un JSON."""
    yield at
    inside = value.items() if isinstance(value, dict) else enumerate(value[:3]) if isinstance(value, list) else ()
    for k, v in inside:
        yield from paths(v, (*at, k))


def test_any_wrong_value_in_a_project_is_caught(kit):
    """Chaque valeur d'un vrai projet est remplacée par n'importe quoi : il s'ouvre, ou dit qu'il est illisible."""
    params, patterns, song, _ = project.demo()
    text = json.dumps(project.to_dict(params, patterns, song, kit))
    places_ = list(paths(json.loads(text)))[1:]
    chosen = np.random.default_rng(5).permutation(len(places_))[:150]
    for n, k in enumerate(chosen):
        data = json.loads(text)
        *way, last = places_[k]
        spot = data
        for step in way:
            spot = spot[step]
        spot[last] = (None, "x", -1, 1e300, math.inf, math.nan, [], {}, [[]], {"a": 1})[n % 10]
        try:
            project.from_dict(data)
        except ValueError as e:
            assert str(e), places_[k]


def test_wrong_settings_are_set_aside_not_erased(tmp_path):
    for name, read in (("midi.json", midi.load_settings), ("publication.json", publish.recall)):
        f = tmp_path / name
        f.write_text('{"songs": {"Titre": {}}, oups')
        assert read(f) == read(None)
        assert (tmp_path / f"{f.stem}.illisible").read_text().endswith("oups") and not f.exists()


def test_a_typing_error_does_not_erase_a_translation(tmp_path, monkeypatch):
    monkeypatch.setattr(places, "DATA", tmp_path)
    model = words.prepare()
    model.write_text('{"textes": {"Morceau": "Canzone",}}', "utf-8")  # une virgule de trop
    words.prepare()
    assert "Canzone" in model.read_text("utf-8")


# --- les sons des pads ---
def test_a_broken_library_falls_back_on_the_project(kit):
    data = project.to_dict(*project.demo()[:2], None, kit, embed=True)
    for f in pads.LIBRARY.glob("*.flac"):
        f.write_bytes(b"abime")
    forget()
    back = project.from_dict(data)[3]
    assert np.array_equal(back.sounds[3].data, kit.sounds[3].data) and not back.lost
    forget()  # et la bibliothèque est réparée : la session peut de nouveau s'y fier
    assert np.array_equal(
        project.from_dict(project.to_dict(*project.demo()[:2], None, back))[3].sounds[3].data, back.sounds[3].data
    )


def test_an_unreadable_sound_stays_in_the_project(kit, monkeypatch):
    """Le convertisseur du Mac ne répond plus : le pad reste muet, mais l'enregistrement n'efface rien."""
    params, patterns = project.demo()[:2]
    data = project.to_dict(params, patterns, None, kit, embed=True)
    forget()
    for f in pads.LIBRARY.glob("*.flac"):
        f.unlink()
    with monkeypatch.context() as broken:
        broken.setattr(pads, "decode", lambda *a, **k: (_ for _ in ()).throw(ValueError("en panne")))
        back = project.from_dict(data)[3]
    assert back.sounds[3] is None and set(back.lost) == {3, 7}
    again = project.to_dict(params, patterns, None, back.copy(), embed=True)
    assert again["pads"]["jeu_b"] == data["pads"]["jeu_b"]
    healed = project.from_dict(again)[3]
    assert np.array_equal(healed.sounds[7].data, kit.sounds[7].data)
    back.put(3, None)  # vider le pad, lui, est un choix
    assert project.to_dict(params, patterns, None, back)["pads"]["jeu_b"][3] is None


def test_a_full_disk_still_plays_the_sounds_of_a_project(kit, monkeypatch):
    data = project.to_dict(*project.demo()[:2], None, kit, embed=True)
    forget()
    for f in pads.LIBRARY.glob("*.flac"):
        f.unlink()
    monkeypatch.setattr(pads, "_store", lambda *a, **k: (_ for _ in ()).throw(OSError("disque plein")))
    back = project.from_dict(data)[3]
    assert np.array_equal(back.sounds[3].data, kit.sounds[3].data)


# --- les sons gardés ---
def test_capitals_do_not_make_another_sound():
    sounds.save("basse", "Grosse", {"bass.cutoff": 200.0})
    assert sounds.twin("basse", "GROSSE") == "Grosse" and sounds.twin("basse", "Petite") is None
    given = next(iter(sounds.FACTORY["basse"]))
    sounds.save("basse", given.upper(), {"bass.cutoff": 200.0})
    if given.upper() != given:
        assert sounds.load("basse", given)[0] == sounds.factory("basse", given)


@pytest.mark.parametrize("name", ["con", "NUL", "com1"])
def test_names_that_windows_keeps_for_itself(name):
    assert sounds.clean_name(name) == f"{name}_" and publish.file_name(name) == f"{name}_"


def test_a_folder_is_never_set_aside(tmp_path):
    """Un dossier donné à la place d'un fichier garde son nom."""
    place = tmp_path / "dossier"
    place.mkdir()
    assert files.kept(place, lambda data: data) is None and files.set_aside(place) is None
    assert [f.name for f in tmp_path.iterdir()] == ["dossier"]


def test_a_sound_under_another_number_is_kept_only_once(kit):
    """Un projet peut donner à un son un autre numéro que le sien : l'ouvrir ne doit pas réécrire la bibliothèque."""
    data = project.to_dict(*project.demo()[:2], None, kit, embed=True)
    entry = next(e for e in data["pads"]["jeu_b"] if e)
    real, entry["id"] = entry["id"], "0" * 40
    forget()
    first = project.from_dict(data)[3]
    assert real in [s.id for s in first.sounds if s]
    kept = pads.LIBRARY / f"{real}.flac"
    before = kept.stat().st_ino, kept.stat().st_mtime_ns
    forget()
    project.from_dict(data)
    assert (kept.stat().st_ino, kept.stat().st_mtime_ns) == before


# --- les fichiers démesurés ---
def heavy(path, size):
    """Un fichier de cette taille, qui ne prend aucune place sur le disque."""
    with path.open("wb") as f:
        f.truncate(size)
    return path


def test_an_oversized_file_is_refused_unread(tmp_path, monkeypatch):
    big = heavy(tmp_path / "a.braise", files.HEAVY + 1)
    with pytest.raises(files.DamagedError, match="trop gros"):
        project.load(big)
    assert big.stat().st_size == files.HEAVY + 1  # et il n'a pas bougé
    monkeypatch.setattr(places, "DATA", tmp_path)
    words.mine().mkdir()
    heavy(words.mine() / "xx.json", files.LIGHT + 1)
    assert "xx" not in words.languages()
    settings = heavy(tmp_path / "midi.json", files.LIGHT + 1)
    assert midi.load_settings(settings) == midi.load_settings(None)
    assert (tmp_path / "midi.illisible").stat().st_size == files.LIGHT + 1


def test_the_fullest_project_still_opens():
    """Tout ce que Braise sait enregistrer, au plus lourd : la limite ne doit jamais refuser un vrai projet."""
    worst = np.random.default_rng(1).integers(-(2**23), 2**23, (pads.MAX_FRAMES, 2)) / 2**23  # rien à comprimer
    sound = pads._keep("Bruit", worst.astype(np.float32))
    alone = project.to_dict(*project.demo()[:2], None, Pads(sounds=[sound] + [None] * 15), embed=True)
    pads_ = 16 * len(alone["pads"]["jeu_b"][0]["flac"])
    patterns = project.empty_patterns()
    patterns[..., p.P_VEL] = 2
    for cell in patterns.reshape(-1, patterns.shape[-1]):
        project.set_locks(cell, dict.fromkeys(range(100, 100 + p.MAX_LOCKS), 0.123456))
    points = np.random.default_rng(1).random((p.MAX_POINTS, 2))
    song = Song()
    song.lanes = dict.fromkeys(range(p.N_PARAMS), points)
    rest = len(json.dumps(project.to_dict(project.default_params(), patterns, song), ensure_ascii=False, indent=1))
    assert pads_ > 170 * 2**20 and pads_ + 2 * rest < files.HEAVY


def silence(path, minutes):
    """Du silence : minuscule une fois comprimé, énorme une fois déplié."""
    raw = path.with_suffix(".wav")
    with wave.open(str(raw), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(3)
        f.setframerate(48000)
        f.writeframes(bytes(int(48000 * 6 * 60 * minutes)))
    pads._convert("-f", "flac", "-d", "flac", str(raw), str(path))
    raw.unlink()
    return path


@pytest.mark.skipif(places.WINDOWS, reason="là-bas, le décodage s'arrête de lui-même")
def test_a_tiny_file_cannot_fill_the_disk(tmp_path, kit):
    bomb = silence(tmp_path / "bombe.flac", 6)
    assert bomb.stat().st_size < 200_000
    with pytest.raises(ValueError, match="trop long"):
        pads.decode(bomb, longest=pads.STORED)
    # joint à un projet, il laisse son pad muet et le reste s'ouvre
    data = project.to_dict(*project.demo()[:2], None, kit, embed=True)
    data["pads"]["jeu_b"][0] = {"nom": "x", "id": "c" * 40, "flac": pads.base64.b64encode(bomb.read_bytes()).decode()}
    forget()
    back = project.from_dict(data)[3]
    assert back.sounds[0] is None and list(back.lost) == [0] and back.sounds[3] is not None
    # choisi par le joueur, un fichier plus long que trente secondes s'importe toujours, et seul le début reste
    assert len(pads.import_file(bomb).data) == pads.MAX_FRAMES


def test_no_limit_silences_a_song_we_have():
    """Un projet peut porter un son plus long que ce qu'un pad en joue : la limite ne doit pas le rendre muet."""
    for f in sorted(DEMOS.rglob("*.braise")):
        forget()
        assert not project.load(f)[3].lost, f.name
