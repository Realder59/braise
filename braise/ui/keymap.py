"""Ce que fait chaque touche de l'ordinateur, désignée par sa place et non par sa lettre."""

from __future__ import annotations

from PySide6.QtCore import Qt

from . import keys

# Codes des touches physiques de macOS : la même rangée joue sur un clavier AZERTY ou QWERTY
KEY_NOTES = {
    0: 0,
    13: 1,
    1: 2,
    14: 3,
    2: 4,
    3: 5,
    17: 6,
    5: 7,
    16: 8,
    4: 9,
    32: 10,
    38: 11,
    40: 12,
    31: 13,
    37: 14,
    35: 15,
    41: 16,
}
KEY_PATTERNS = {18: 0, 19: 1, 20: 2, 21: 3, 23: 4, 22: 5, 26: 6, 28: 7}
KEY_GROUPS = {25: -1, 29: 1}  # 9 et 0 : les huit motifs d'avant, les huit d'après
KEY_DOWN, KEY_UP = 6, 7  # W et X sur un clavier AZERTY
KEY_PADS, KEY_SIXTEEN, KEY_MODES, KEY_STAGE = (
    {code: i for i, code in enumerate(codes)} for codes in (keys.PADS, keys.SIXTEEN, keys.MODES, keys.STAGE)
)
KEY_GESTURES, KEY_ERASE = keys.GESTURES, keys.ERASE
ARROWS: dict[int, int] = {Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1, Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}


def pad_rows() -> str:
    """Les seize touches des pads, rangée par rangée, de haut en bas."""
    return ", ".join(keys.row(keys.PADS[k : k + 4]) for k in (12, 8, 4, 0))
