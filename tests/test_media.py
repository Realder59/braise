"""L'import de sons sous Windows (FFmpeg), comparé au convertisseur du Mac.

À lancer avec : uv run --with av pytest tests/test_media.py
"""

import subprocess
import wave

import numpy as np
import pytest

pytest.importorskip("av")

from braise import media, pads
from braise.engine import write_wav


def tone(rate, seconds=1.0, hz=440.0):
    t = np.arange(int(rate * seconds)) / rate
    return np.column_stack((0.5 * np.sin(2 * np.pi * hz * t), 0.3 * np.sin(2 * np.pi * 1.5 * hz * t)))


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(pads, "WINDOWS", True)


def both(path, monkeypatch):
    mac = pads.decode(path)
    monkeypatch.setattr(pads, "WINDOWS", True)
    return mac, pads.decode(path)


def test_a_48k_file_is_read_bit_for_bit(tmp_path, monkeypatch):
    write_wav(tmp_path / "a.wav", tone(48000))
    mac, win = both(tmp_path / "a.wav", monkeypatch)
    assert np.array_equal(mac, win) and pads._identify(mac) == pads._identify(win)


@pytest.mark.parametrize(
    "ext, kind, codec",
    (
        ("aif", "AIFF", "BEI16"),
        ("caf", "caff", "LEI24"),
        ("m4a", "m4af", "aac"),
        ("aac", "adts", "aac"),
        ("flac", "flac", "flac"),
    ),
)
@pytest.mark.parametrize("rate", (44100, 48000))
def test_every_format_sounds_the_same(tmp_path, monkeypatch, ext, kind, codec, rate):
    write_wav(tmp_path / "a.wav", tone(rate), rate)
    subprocess.run(
        ["afconvert", "-f", kind, "-d", codec, str(tmp_path / "a.wav"), str(tmp_path / f"a.{ext}")], check=True
    )
    mac, win = both(tmp_path / f"a.{ext}", monkeypatch)
    assert win.dtype == np.float32 and win.shape[1] == 2 and abs(len(mac) - len(win)) < 4000
    a, b = mac[8000:40000].astype(float), win[8000:40000].astype(float)
    level = np.sqrt((b**2).mean(axis=0)) / np.sqrt((a**2).mean(axis=0))
    assert level == pytest.approx([1, 1], abs=0.01)
    spectrum = np.abs(np.fft.rfft(b[:, 0] * np.blackman(len(b))))
    peak = int(spectrum.argmax())
    assert peak * 48000 / len(b) == pytest.approx(440, abs=2)
    spectrum[max(0, peak - 12) : peak + 13] = 0
    assert spectrum.max() < 0.003 * np.abs(np.fft.rfft(b[:, 0] * np.blackman(len(b)))).max()  # rien d'autre que la note


def test_a_mono_file_plays_full_on_both_sides(tmp_path, monkeypatch):
    with wave.open(str(tmp_path / "m.wav"), "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", ""))
        f.writeframes((tone(48000)[:, 0] * 32767).astype("<i2").tobytes())
    mac, win = both(tmp_path / "m.wav", monkeypatch)
    assert np.array_equal(mac, win)


def test_kept_sounds_travel_both_ways(tmp_path, monkeypatch):
    data = pads.decode(_wav(tmp_path / "a.wav", 44100))
    media.write_flac(tmp_path / "pc.flac", data, pads.RATE)
    assert np.array_equal(pads.decode(tmp_path / "pc.flac"), data)  # écrit sur PC, lu sur Mac
    kept = pads._keep("a", data.copy())
    # et l'inverse
    assert np.array_equal(media.read(pads.LIBRARY / f"{kept.id}.flac", pads.RATE, pads.MAX_FRAMES), data)


def _wav(path, rate):
    write_wav(path, tone(rate), rate)
    return path


def test_the_whole_import_on_windows(tmp_path, windows):
    (tmp_path / "notes.txt").write_text("rien")
    (tmp_path / "vide.wav").write_bytes(b"")
    write_wav(tmp_path / "long.wav", np.tile(tone(48000), (32, 1)))
    good, bad = pads.import_files(
        [_wav(tmp_path / "a.wav", 44100), tmp_path / "notes.txt", tmp_path / "vide.wav", tmp_path / "long.wav"]
    )
    assert [s.name for s in good] == ["a", "long"] and good[1].seconds == 30 and len(bad) == 2
    kit = pads.Pads()
    kit.sounds[0] = good[0]
    saved = pads.to_dict(kit, embed=True)
    for f in pads.LIBRARY.iterdir():
        f.unlink()
    pads._loaded.clear()
    assert np.array_equal(pads._find(saved["jeu_b"][0]).data, good[0].data)
