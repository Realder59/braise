"""Les gammes : seize rangées qui ne tombent jamais faux, et la tonalité devinée d'après ce qui est écrit."""

from __future__ import annotations

from collections.abc import Iterable

from .params import SEVENS
from .words import Words, known

SCALES = {
    "mineur": SEVENS[0],
    "dorien": SEVENS[1],
    "phrygien": SEVENS[2],
    "mineur harmonique": (0, 2, 3, 5, 7, 8, 11),
    "majeur": SEVENS[4],
    "pentatonique mineur": (0, 3, 5, 7, 10),
    "chromatique": tuple(range(12)),
}
known(*SCALES)
NOTE_NAMES = Words("Do", "Do#", "Ré", "Ré#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si")
NAMES = tuple(SCALES)  # leur numéro est celui que garde un projet
_GUESSED = ("mineur", "dorien", "phrygien", "mineur harmonique", "majeur")


def guess(notes: Iterable[tuple[int, float]]) -> tuple[int, str]:
    """La tonique (0 à 11) et la gamme les plus probables. `notes` : paires (note MIDI, poids)."""
    weight = [0.0] * 12
    for note, w in notes:
        weight[note % 12] += w
    total = sum(weight)
    if not total:
        return 9, "mineur"  # la mineur, le ton des motifs de départ
    best, found = -1e9, (9, "mineur")
    for rank, name in enumerate(_GUESSED):
        for tonic in range(12):
            inside = sum(weight[(tonic + d) % 12] for d in SCALES[name])
            score = 4 * inside + 2 * weight[tonic] + 0.5 * weight[(tonic + 7) % 12] - 0.01 * total * rank
            if score > best + 1e-9:
                best, found = score, (tonic, name)
    return found


def ladder(tonic: int, name: str, low: int, count: int = 16) -> tuple[int, ...]:
    """`count` notes de la gamme qui montent depuis la tonique la plus proche sous `low` (ou à `low`)."""
    steps, base = SCALES[name], low - (low - tonic) % 12
    return tuple(base + 12 * (k // len(steps)) + steps[k % len(steps)] for k in range(count))


def degree(name: str, k: int) -> int:
    """L'écart en demi-tons du k-ième degré de la gamme, qui peut être négatif."""
    steps = SCALES[name]
    return 12 * (k // len(steps)) + steps[k % len(steps)]


def grounded(note: int, by: int, tonic: int, name: str) -> int:
    """La même note quand le sol passe `by` degrés plus haut : elle reste dans la gamme. C'est le calcul du moteur.

    Une note étrangère à la gamme garde son écart avec celle du dessous. Une gamme de cinq ou de douze notes, et la
    mineure harmonique, prennent le sol de la gamme mineure naturelle.
    """
    steps = SEVENS[NAMES.index(name)]
    octave, above = divmod(note - tonic, 12)
    i = max(k for k, x in enumerate(steps) if x <= above)
    more, j = divmod(i + by, 7)
    return tonic + 12 * (octave + more) + steps[j] + above - steps[i]


def ungrounded(note: int, by: int, tonic: int, name: str) -> int:
    """La note à écrire pour entendre `note` sur ce sol ; la plus proche, s'il n'y en a pas d'exacte."""
    if not by:
        return note
    around = range(note - 2 * by - 3, note - 2 * by + 4)  # un degré vaut à peu près deux demi-tons
    return min(around, key=lambda n: abs(grounded(n, by, tonic, name) - note))
