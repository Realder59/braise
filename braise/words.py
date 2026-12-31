"""Les langues de Braise. Le français est écrit dans le code ; chaque autre langue est un fichier à part.

Un fichier de langue est un JSON : son nom, le signe des décimales, et chaque texte français avec sa traduction. Ceux de
Braise sont dans `braise/langues`. Un fichier posé dans le dossier « Langues » des réglages ajoute une langue, ou
corrige celle du même nom. Un texte qui manque reste en français.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Self, override

from . import places
from .files import read_text

FRENCH = "fr"
GIVEN = Path(__file__).resolve().parent / "langues"
SPOKEN = "BRAISE_LANGUE"  # la langue du moment, que le processus audio et celui du MIDI trouvent en naissant
ASIDE = "§"  # dans un texte français, ce qui suit ne se montre pas : cela distingue deux sens d'un même mot
KNOWN: set[str] = set()  # les textes rangés dans des constantes, pour vérifier que chaque langue les a tous

_table: dict[str, str] | None = None
_comma = ","


def mine() -> Path:
    """Le dossier où l'on pose ses propres fichiers de langue."""
    return places.DATA / "Langues"


def _read(path: Path) -> dict:
    """Un fichier de langue ; vide s'il est abîmé."""
    try:
        data = json.loads(read_text(path, encoding="utf-8-sig"))
        texts = data.get("textes")
        return data | {
            "textes": {k: v for k, v in texts.items() if isinstance(v, str) and v.strip()}
            if isinstance(texts, dict)
            else {}
        }
    except (OSError, ValueError, AttributeError):
        return {}


def _files() -> dict[str, list[Path]]:
    """Le code de chaque langue, et ses fichiers : celui de Braise, puis le tien."""
    out: dict[str, list[Path]] = {}
    for folder in (GIVEN, mine()):
        for f in sorted(folder.glob("*.json")) if folder.is_dir() else ():
            out.setdefault(f.stem.lower(), []).append(f)
    return out


def languages() -> dict[str, str]:
    """Le code et le nom de chaque langue qu'on peut choisir, le français d'abord."""
    out = {FRENCH: "Français"}
    for code, files in _files().items():
        read = [d for f in files if (d := _read(f)).get("textes")]
        if read:
            out[code] = str(next((d["langue"] for d in reversed(read) if d.get("langue")), out.get(code, code)))
    return out


def current() -> str:
    """Le code de la langue parlée."""
    return os.environ.get(SPOKEN) or FRENCH


def _load() -> dict[str, str]:
    global _table, _comma  # noqa: PLW0603 (la langue du moment vaut pour tout le processus)
    _table, _comma = {}, ","
    for data in map(_read, _files().get(current(), ())):
        _table |= data.get("textes", {})
        _comma = "." if data.get("virgule", _comma) == "." else ","
    return _table


def speak(code: str) -> None:
    """Passe à cette langue, pour ce qui s'écrit à partir de maintenant."""
    os.environ[SPOKEN] = code
    _load()


def chosen() -> str | None:
    """La langue choisie une fois pour toutes, s'il y en a une."""
    try:
        return read_text(places.DATA / "langue.txt").strip() or None
    except (OSError, ValueError):
        return None


def choose(code: str) -> None:
    """Change de langue et s'en souvient."""
    speak(code)
    places.DATA.mkdir(parents=True, exist_ok=True)
    (places.DATA / "langue.txt").write_text(code, "utf-8")


def start(system: str) -> None:
    """Au lancement : la langue choisie, sinon celle de l'ordinateur, sinon l'anglais."""
    known = languages()
    wanted = (chosen(), system[:2].lower(), "en", FRENCH)
    speak(next(code for code in wanted if code in known))


def tr(text: str, /, **fields: object) -> str:
    """Ce texte dans la langue du moment. Les {champs} y sont remplis, dans l'ordre que la traduction leur donne."""
    said = (_load() if _table is None else _table).get(text) or text.partition(ASIDE)[0]
    if not fields:
        return said
    try:
        return said.format(**fields)
    except (LookupError, ValueError, AttributeError, TypeError):  # une traduction abîmée ne doit rien casser
        return text.partition(ASIDE)[0].format(**fields)


def comma(number: str) -> str:
    """Un nombre écrit avec le signe des décimales de la langue."""
    if _table is None:
        _load()
    return number.replace(".", _comma)


def known(*texts: str) -> None:
    """Note ces textes parmi ceux que chaque langue doit avoir."""
    KNOWN.update(t for t in texts if any(c.isalpha() for c in t))


class Words(tuple):
    """Des textes rangés dans une constante : elle garde le français, et rend chacun dans la langue du moment."""

    def __new__(cls, *texts: str) -> Self:
        """Note ces textes : chaque langue devra les avoir."""
        known(*texts)
        return super().__new__(cls, texts)

    @property
    def raw(self) -> tuple[str, ...]:
        """Les textes tels qu'ils sont écrits ici, en français."""
        return tuple(super().__iter__())

    def __getitem__(self, i: Any) -> Any:
        got = super().__getitem__(i)
        return Words(*got) if isinstance(i, slice) else tr(got)

    def __iter__(self) -> Iterator[str]:
        return map(tr, super().__iter__())

    def __add__(self, other: Any) -> Words:
        return Words(*self.raw, *(other.raw if isinstance(other, Words) else other))


class WordMap(dict):
    """La même chose pour un dictionnaire dont les valeurs sont des textes."""

    def __init__(self, texts: dict) -> None:
        super().__init__(texts)
        known(*texts.values())

    def __getitem__(self, key: Any) -> str:
        return tr(super().__getitem__(key))

    @override
    def get(self, key: Any, default: Any = None) -> Any:
        return self[key] if key in self else default  # noqa: SIM401 (`self.get`, c'est cette fonction-ci)

    @override
    def values(self) -> list[str]:  # type: ignore[override]
        return [self[k] for k in self]

    @override
    def items(self) -> list[tuple[Any, str]]:  # type: ignore[override]
        return [(k, self[k]) for k in self]


HOW = """Une langue de plus pour Braise

1. Copie « modele.json » et donne à la copie le code de ta langue : es.json, it.json, pt.json...
2. Ouvre-la dans un éditeur de texte. En face de « langue », écris son nom ; en face de « virgule », le signe des décimales.
3. À gauche, chaque texte en français ; écris sa traduction à droite. Ce que tu laisses vide reste en français.
   Garde tels quels les mots entre accolades, comme {name} : Braise y met un nom ou un nombre. Tu peux les changer de place.
   Ce qui suit un § n'est qu'une précision pour toi : ne le traduis pas.
4. Choisis ta langue dans le menu Langue de Braise.

Un fichier en.json ou de.json corrige l'anglais ou l'allemand fournis : il suffit d'y mettre les textes à changer.


One more language for Braise

1. Copy "modele.json" and name the copy after the code of your language: es.json, it.json, pt.json...
2. Open it in a text editor. Next to "langue", write its name; next to "virgule", the decimal sign.
3. On the left, each text in French; write its translation on the right. What you leave empty stays in French.
   Keep the words in curly brackets as they are, like {name}: Braise puts a name or a number there. You may move them around.
   What follows a § is only a note for you: do not translate it.
4. Choose your language in Braise's Language menu.

A file named en.json or de.json corrects the English or German that come with Braise: just put in the texts to change.
"""


def prepare() -> Path:
    """Le dossier des traductions, avec de quoi en écrire une. Rend le modèle : tous les textes de Braise, à traduire."""
    folder = mine()
    folder.mkdir(parents=True, exist_ok=True)
    model = folder / "modele.json"
    # si quelqu'un a commencé à le remplir sans le copier, son travail reste, même s'il y a laissé une faute de frappe
    if not model.exists() or _read(model).get("textes") == {}:
        texts = dict.fromkeys(_read(GIVEN / "en.json").get("textes", {}), "")
        model.write_text(
            json.dumps({"langue": "", "virgule": ",", "textes": texts}, ensure_ascii=False, indent=1), "utf-8"
        )
    (folder / "LISEZ-MOI.txt").write_text(HOW, "utf-8-sig")
    return model
