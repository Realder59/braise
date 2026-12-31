"""Toute la relecture de Braise, en une commande.

    uv run python scripts/verify.py             une minute : l'écriture, les types, la sécurité, le code mort, les tests,
                                                et les failles connues des bibliothèques (sauté sans réseau)
    uv run python scripts/verify.py --tout      trois minutes : la même chose, le vrai MIDI du Mac, et chaque morceau
                                                fourni rendu puis comparé à son empreinte
    uv run python scripts/verify.py --retenir   après un changement de son voulu : retient les nouvelles empreintes

Rend 0 si tout va. Six tâches à la fois au plus, pour laisser respirer le Mac.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TITLES = ROOT / "tests" / "titres.json"
AT_ONCE = 6
NOTHING_RUN = 5  # pour pytest : tous les tests de ce fichier demandent quelque chose qui n'est pas là
NO_NETWORK = "error sending request"  # ce que dit uv quand il ne joint pas la base des failles
# les plus longs d'abord : le dernier parti ne fait attendre personne
LONG = ("demos", "midi", "dsp", "quality", "sounds", "publish", "ui_pads")

TOOLS = {
    "écriture (ruff)": ("ruff", "check", "."),
    "mise en forme (ruff)": ("ruff", "format", "--check", "."),
    "types (mypy)": ("mypy",),
    "sécurité (bandit)": ("bandit", "-q", "-r", "braise", "scripts", "-c", "pyproject.toml"),
    "code mort (vulture)": ("vulture",),
}
# envoie à osv.dev le nom et la version des bibliothèques, rien d'autre ; `--frozen` : ne touche pas à uv.lock
AUDIT = ("uv", "audit", "--frozen", "--preview-features", "audit-command")
ALONE = {  # un seul fil de calcul par tâche : elles sont déjà six
    "OMP_NUM_THREADS": "1",
    "VECLIB_MAXIMUM_THREADS": "1",
    "NUMBA_NUM_THREADS": "1",
    "QT_QPA_PLATFORM": "offscreen",
}


SHORT = (sys.executable, "scripts/longueurs.py")


def tool(*args: str) -> tuple[str, ...]:
    """La commande d'un outil du projet, jamais celle d'un autre endroit du Mac."""
    return (sys.executable, "-m", *args)


def launch(name: str, command: tuple[str, ...]) -> bool:
    """Lance une vérification et dit ce qu'elle a donné ; tout ce qu'elle a écrit si elle échoue."""
    start = time.perf_counter()
    done = subprocess.run(
        command, cwd=ROOT, env={**os.environ, **ALONE}, capture_output=True, text=True, encoding="utf-8", check=False
    )
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    said = lines[-1].strip() if lines and "pytest" in command else ""
    away = command == AUDIT and done.returncode != 0 and NO_NETWORK in done.stderr
    if away:
        said = "pas de réseau : à relancer plus tard"
    skipped = done.returncode == NOTHING_RUN or away
    good = done.returncode == 0 or skipped
    print(
        f"{'sauté  ' if skipped else '  ok   ' if good else 'ÉCHEC  '}{name:<28}{time.perf_counter() - start:5.0f} s   {said}",
        flush=True,
    )
    if not good:
        print(done.stdout + done.stderr, flush=True)
    return good


def together(jobs: dict[str, tuple[str, ...]]) -> bool:
    """Lance ces vérifications six à la fois. Toutes vont au bout, même si l'une échoue."""
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return all(list(pool.map(launch, jobs, jobs.values())))


def tests() -> dict[str, tuple[str, ...]]:
    """Un processus par fichier de tests : ils ne se gênent pas, et un seul plantage ne cache pas les autres."""
    names = sorted(f.stem.removeprefix("test_") for f in (ROOT / "tests").glob("test_*.py"))
    names.sort(key=lambda n: LONG.index(n) if n in LONG else len(LONG))
    return {n: tool("pytest", "-q", "-p", "no:cacheprovider", f"tests/test_{n}.py") for n in names if n != "midi_ports"}


def compile_once() -> bool:
    """Compile le moteur s'il a changé, une seule fois et avant tout le monde : deux minutes d'un seul processeur."""
    code = "from braise.engine import _warm_up, use_cache; use_cache(); from braise import dsp; _warm_up(dsp, 48000.0)"
    return launch("moteur prêt", (sys.executable, "-c", code))


def apart(folder: str) -> None:
    """Donne à ce processus un dossier de réglages et de sons à lui : ceux du joueur ne sont ni lus ni écrits."""
    sys.path.insert(0, str(ROOT))
    from braise import places

    places.DATA = Path(folder)


def mark(song: Path) -> tuple[str, str]:
    """L'empreinte exacte d'un morceau rendu : un seul bit de travers la change. `apart` est passé avant."""
    from braise.engine import render_offline, use_cache

    use_cache()
    from braise import project

    return song.stem, hashlib.sha256(render_offline(*project.load(song)).tobytes()).hexdigest()


def titles(keep: bool) -> bool:
    """Rend chaque morceau fourni, et le compare à ce qu'il était ; `keep` retient plutôt ce qu'il est."""
    os.environ.update(ALONE)
    songs = sorted((ROOT / "demos").rglob("*.braise"), key=lambda f: -f.stat().st_size)
    with (
        tempfile.TemporaryDirectory() as folder,
        ProcessPoolExecutor(AT_ONCE, initializer=apart, initargs=(folder,)) as pool,
    ):
        now = dict(sorted(pool.map(mark, songs)))
    if keep:
        TITLES.write_text(json.dumps(now, ensure_ascii=False, indent=1) + "\n", "utf-8")
        print(f"  ok   {len(now)} empreintes retenues")
        return True
    before = json.loads(TITLES.read_text("utf-8"))
    changed = [n for n in before.keys() | now.keys() if before.get(n) != now.get(n)]
    print(f"{'ÉCHEC  ' if changed else '  ok   '}{len(now)} morceaux, {len(changed)} changés   {', '.join(changed)}")
    return not changed


def main(args: list[str]) -> int:
    """Lance tout ce qui est demandé et résume."""
    start = time.perf_counter()
    if "--retenir" in args:
        return 0 if compile_once() and titles(keep=True) else 1
    good = together(
        {name: tool(*command) for name, command in TOOLS.items()} | {"longueurs": SHORT, "failles connues (uv)": AUDIT}
    )
    good = compile_once() and together(tests()) and good
    if "--tout" in args:
        real = tool("pytest", "-q", "-p", "no:cacheprovider", "-m", "materiel", "tests/test_midi_ports.py")
        good = launch("vrai MIDI", real) and good
        # FFmpeg ne sert que sous Windows : il est prêté le temps de ce test, s'il a déjà été téléchargé
        lent = ("uv", "run", "--offline", "--no-sync", "--with", "av", "python")
        good = launch("import audio de Windows", (*lent, *tool("pytest", "-q", "tests/test_media.py")[1:])) and good
        good = titles(keep=False) and good
    print(f"\n{'Tout va bien' if good else 'Il y a des choses à revoir'}, en {time.perf_counter() - start:.0f} s")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
