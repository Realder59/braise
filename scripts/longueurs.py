"""Aucune fonction ni aucun fichier trop long : ce qui se lit d'un coup d'œil se corrige sans rien casser.

    uv run python scripts/longueurs.py

Rend 0 si tout tient dans les bornes. `scripts/verify.py` le lance avec le reste.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNCTION, FILE = 60, 900  # en lignes
# Le son validé doit ressortir au bit près : ces boucles compilées par Numba ne se découpent pas
ENGINE = {"dsp.py", "machines.py", "bricks.py", "loud.py"}
TABLES = {"factory.py", "params.py"}  # des listes de sons et de réglages, pas du code à suivre


def too_long(path: Path) -> Iterator[str]:
    """Ce qui dépasse dans ce fichier, une ligne par défaut."""
    text = path.read_text("utf-8")
    where = path.relative_to(ROOT)
    lines = text.count("\n")
    if lines > FILE and path.name not in TABLES:
        yield f"{where} : {lines} lignes, {FILE} au plus"
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.end_lineno:
            lines = node.end_lineno - node.lineno + 1
            if lines > FUNCTION:
                yield f"{where}:{node.lineno} : `{node.name}` fait {lines} lignes, {FUNCTION} au plus"


def main() -> int:
    """Passe tout le code en revue, sauf le moteur."""
    files = [f for folder in ("braise", "scripts", "tests") for f in sorted((ROOT / folder).rglob("*.py"))]
    found = [line for f in files if f.name not in ENGINE for line in too_long(f)]
    print("\n".join(found) or f"{len(files)} fichiers, rien de trop long")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
