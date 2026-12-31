"""Compile le moteur dans build/moteur, pour que l'appli joue dès son premier lancement. Une minute, si le moteur a
changé."""

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from braise import compiled  # noqa: E402
from braise.engine import _warm_up, use_cache  # noqa: E402

ready, half = ROOT / "build" / "moteur", ROOT / "build" / "moteur.encours"
mark = ready / compiled.STAMP
if mark.exists() and mark.read_text("utf-8") == compiled.stamp():
    print("Le moteur n'a pas changé : celui d'avant est encore bon.")
    sys.exit()
start = time.perf_counter()
shutil.rmtree(half, ignore_errors=True)
if compiled.folder().is_dir():  # les tests l'ont déjà compilé : il ne reste que ce qui manquerait
    shutil.copytree(compiled.folder(), half)
compiled.place = half
use_cache()
from braise import dsp  # noqa: E402
from braise.finish import TARGETS, finish  # noqa: E402

_warm_up(dsp, 48000.0)
sound = np.random.default_rng(1).normal(0, 0.1, (48000, 2)).astype(np.float32)
for target in TARGETS:  # la finition d'un export est compilée elle aussi
    finish(sound, target)
    finish(sound, target, whole=True)
(half / compiled.STAMP).write_text(compiled.stamp(), "utf-8")
shutil.rmtree(ready, ignore_errors=True)
half.rename(ready)
print(
    f"Moteur compilé en {time.perf_counter() - start:.0f} s, {sum(f.stat().st_size for f in ready.iterdir()) / 1e6:.0f} Mo."
)
