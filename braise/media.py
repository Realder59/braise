"""Lire et écrire des fichiers audio avec FFmpeg (PyAV), là où le convertisseur de macOS n'existe pas."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import av
import numpy as np

from .words import tr


def _stereo(frame: Any) -> np.ndarray:
    """n x 2, float32. Un son mono joue à plein des deux côtés."""
    x = frame.to_ndarray()
    x = x.reshape(-1, len(frame.layout.channels)) if not frame.format.is_planar else x.T
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    return x[:, :2]


def read(path: Path, rate: int, most: int) -> np.ndarray:
    """Décode un fichier audio quelconque, à cette fréquence, en stéréo. Au plus `most` échantillons."""
    parts, n = [], 0
    try:
        with av.open(str(path)) as box:
            if not box.streams.audio:
                raise ValueError(tr("format audio non reconnu"))
            stream, resampler = box.streams.audio[0], None

            def frames() -> Iterator[Any]:
                yield from box.decode(stream)
                yield None  # le resampler rend alors ce qu'il gardait

            for frame in frames():
                if resampler is None:
                    if frame is None:
                        break
                    layout = frame.layout.name if len(frame.layout.channels) <= 2 else "stereo"
                    resampler = av.AudioResampler(format="fltp", layout=layout, rate=rate)
                if frame is not None:
                    frame.pts = None  # un fichier mal horodaté se lit quand même d'un bout à l'autre
                for out in resampler.resample(frame):
                    parts.append(_stereo(out))
                    n += len(parts[-1])
                if n >= most:
                    break
    except av.error.FFmpegError as e:
        raise ValueError(tr("format audio non reconnu")) from e
    if not parts:
        return np.zeros((0, 2), np.float32)
    # en 24 bits, comme sur Mac : l'empreinte d'un son est la même partout
    x = np.concatenate(parts)[:most].astype(np.float64)
    return (np.clip(np.round(x * 8388608.0), -8388608, 8388607) / 8388608.0).astype(np.float32)


def write_flac(path: Path, data: np.ndarray, rate: int) -> None:
    """Écrit un son en FLAC 24 bits, sans perte."""
    ints = np.clip(np.round(data.astype(np.float64) * 8388608.0), -8388608, 8388607).astype(np.int32) << 8
    with av.open(str(path), "w", format="flac") as box:
        stream = box.add_stream("flac", rate=rate, layout="stereo", format="s32")
        for at in range(0, len(ints), 4096):
            block = np.ascontiguousarray(ints[at : at + 4096]).reshape(1, -1)
            frame = av.AudioFrame.from_ndarray(block, format="s32", layout="stereo")
            frame.sample_rate, frame.pts = rate, at
            box.mux(stream.encode(frame))
        box.mux(stream.encode(None))
