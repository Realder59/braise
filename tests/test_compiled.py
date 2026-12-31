"""Le moteur compilé : relu sans attendre, jamais périmé, et livré avec l'appli."""

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from braise import compiled, dsp
from braise.finish import finish

HERE = Path(compiled.__file__).parent


def test_every_compiled_function_goes_to_the_same_place():
    finish(np.random.default_rng(1).normal(0, 0.1, (9600, 2)).astype(np.float32), "club")
    from braise import loud

    for f in (dsp.render, dsp._ladder, loud.peaks):
        assert Path(f._cache.cache_path) == compiled.folder() == compiled.CACHE / "moteur" / compiled.stamp()
    assert list(compiled.folder().glob("dsp.render-*.nbi")) and list(compiled.folder().glob("loud.peaks-*.nbi"))


def test_all_the_frozen_numbers_are_watched():
    """Le code compilé fige les nombres qu'il importe : chaque module d'où ils viennent doit compter dans l'empreinte."""
    for name in ("dsp.py", "loud.py", "params.py"):
        for node in ast.walk(ast.parse((HERE / name).read_text("utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                for module in [node.module] if node.module else [a.name for a in node.names]:
                    taken = {a.name for a in node.names}
                    # des textes : rien que l'on compile
                    words = module == "words" and taken <= {"WordMap", "Words", "comma", "known", "tr"}
                    assert f"{module}.py" in compiled.SOURCES or taken == {"use_cache"} or words, (
                        f"{name} se sert de {module}"
                    )
    others = [f.name for f in HERE.rglob("*.py") if "@njit" in f.read_text("utf-8")]
    assert set(others) <= set(compiled.SOURCES)


def test_the_print_follows_the_engine_and_only_it(tmp_path):
    for name in compiled.SOURCES:
        (tmp_path / name).write_text("a = 1", "utf-8")
    first = compiled.print_of(tmp_path)
    (tmp_path / "engine.py").write_text("autre chose", "utf-8")
    assert compiled.print_of(tmp_path) == first
    seen = {first}
    for name in compiled.SOURCES:
        (tmp_path / name).write_text("a = 2", "utf-8")
        seen.add(compiled.print_of(tmp_path))
    assert len(seen) == len(compiled.SOURCES) + 1


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Une appli empaquetée pour de faux, avec son moteur."""
    ready = tmp_path / "appli" / "moteur"
    ready.mkdir(parents=True)
    (ready / compiled.STAMP).write_text("neuf\n", "utf-8")
    (ready / "dsp.render.nbi").write_text("compilé", "utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "appli"), raising=False)
    monkeypatch.setattr(compiled, "CACHE", tmp_path / "cache")
    compiled.stamp.cache_clear()
    yield ready
    compiled.stamp.cache_clear()


def test_the_shipped_engine_is_put_in_place_once(app, tmp_path):
    compiled.settle()
    here = tmp_path / "cache" / "moteur" / "neuf"
    assert compiled.folder() == here and (here / "dsp.render.nbi").read_text("utf-8") == "compilé"
    (here / "dsp.render.nbi").write_text("recompilé ici", "utf-8")  # par Numba, pour un autre processeur
    compiled.settle()
    assert (here / "dsp.render.nbi").read_text("utf-8") == "recompilé ici" and [
        f.name for f in here.parent.iterdir()
    ] == ["neuf"]


def test_old_engines_are_removed(app, tmp_path):
    parent = tmp_path / "cache" / "moteur"
    for k, name in enumerate(("a", "b", "c", "d")):
        (parent / name).mkdir(parents=True)
        os.utime(parent / name, (1000 + k, 1000 + k))
    (tmp_path / "cache" / "autre").mkdir()
    compiled.settle()
    assert {f.name for f in parent.iterdir()} == {"neuf", "d", "c"} and (tmp_path / "cache" / "autre").is_dir()


def test_a_copy_that_fails_leaves_nothing_behind(app, tmp_path, monkeypatch):
    def full(_from, to):
        Path(to).mkdir()
        raise OSError("plus de place")

    monkeypatch.setattr(compiled.shutil, "copytree", full)
    compiled.settle()  # Braise s'ouvre quand même, et compilera
    here = tmp_path / "cache" / "moteur" / "neuf"
    assert [f.name for f in here.parent.iterdir()] == ["neuf"] and not list(here.iterdir())


def test_a_new_process_reads_the_engine_back_without_compiling():
    code = """
import json, time
from braise.engine import _warm_up, use_cache
use_cache()
from braise import compiled, dsp
seen = lambda: sorted((f.name, f.stat().st_mtime_ns) for f in compiled.folder().iterdir())
before, start = seen(), time.perf_counter()
_warm_up(dsp, 48000.0)
print(json.dumps([before == seen(), time.perf_counter() - start, len(before)]))
"""
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=HERE.parent, capture_output=True, text=True, check=True
    ).stdout
    same, seconds, count = json.loads(out.splitlines()[-1])
    assert same and seconds < 10 and count > 200
