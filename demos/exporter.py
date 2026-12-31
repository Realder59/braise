"""Écrire un morceau composé par un script : son projet, et sa version audio à côté.

Un titre déjà écrit n'est pas touché : il a pu être retravaillé dans Braise depuis. Pour l'écrire de nouveau, relancer
son script avec `--remplacer`.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

from braise import files, pads, project
from braise.engine import render_offline, write_wav

HERE = Path(__file__).resolve().parent
AGAIN = "--remplacer"


def publish(name, compose, folder=HERE):
    """Écrit le projet et sa version audio dans `folder`. Rien n'y change tant que tout n'est pas prêt."""
    song, audio = folder / f"{name}.braise", folder / f"{name}.m4a"
    if song.exists() and AGAIN not in sys.argv[1:]:
        print(f"« {name} » existe déjà, je n'y touche pas. Pour l'écrire de nouveau : {AGAIN}")
        return
    with tempfile.TemporaryDirectory() as tmp:
        fresh = Path(tmp)
        pads.LIBRARY = fresh / "Sons"  # le projet emporte ses sons : rien à laisser dans la bibliothèque
        parts = compose()
        project.save(fresh / "x.braise", *parts)
        write_wav(fresh / "x.wav", render_offline(*parts, tail=6.0))
        subprocess.run(
            ["afconvert", "-f", "m4af", "-d", "aac", "-b", "256000", str(fresh / "x.wav"), str(fresh / "x.m4a")],
            check=True,
        )
        for made, place in ((fresh / "x.m4a", audio), (fresh / "x.braise", song)):
            with files.replacing(place) as ready:
                ready.write_bytes(made.read_bytes())
