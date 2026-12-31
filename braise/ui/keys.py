"""Les touches physiques du clavier, quel que soit le système : la même rangée joue en AZERTY et en QWERTY.

Braise les nomme par leur code macOS. Windows donne à la place le numéro de la touche sur le clavier.
"""

from __future__ import annotations

import ctypes
from collections.abc import Iterable
from functools import cache

from PySide6.QtGui import QKeyEvent

from ..places import WINDOWS

_ROWS = (  # premier numéro Windows de la rangée, puis les codes macOS de gauche à droite
    (0x02, (18, 19, 20, 21, 23, 22, 26, 28, 25, 29, 27, 24)),  # 1 à 0, puis deux touches
    (0x10, (12, 13, 14, 15, 17, 16, 32, 34, 31, 35, 33, 30)),  # AZERTYUIOP
    (0x1E, (0, 1, 2, 3, 5, 4, 38, 40, 37, 41, 39)),  # QSDFGHJKLM ù
    (0x2C, (6, 7, 8, 9, 11, 45, 46, 43, 47, 44)),  # WXCVBN , ; : !
)
FROM_WINDOWS = {first + k: code for first, codes in _ROWS for k, code in enumerate(codes)}


def physical(e: QKeyEvent, windows: bool = WINDOWS) -> int:
    """La touche d'un événement clavier ; -1 si elle ne joue rien."""
    return FROM_WINDOWS.get(e.nativeScanCode(), -1) if windows else e.nativeVirtualKey()


# Quand le clavier joue les pads, un carré de seize touches : 1234, AZER, QSDF, WXCV de haut en bas ; du pad 1 au 16
PADS = (6, 7, 8, 9, 0, 1, 2, 3, 12, 13, 14, 15, 18, 19, 20, 21)
# En vue Live : AZERTYUI et QSDFGHJK sont les seize touches de la grille, O P L M ù $ disent ce qu'elles
# font, avec « ) » à côté des chiffres pour lancer des motifs piste par piste, et la rangée du bas (W à ;) tient les
# effets. Puis « : » boucle les gestes et « = » les efface
SIXTEEN = (12, 13, 14, 15, 17, 16, 32, 34, 0, 1, 2, 3, 5, 4, 38, 40)
MODES = (31, 35, 37, 41, 39, 30, 27)
STAGE = (6, 7, 8, 9, 11, 45, 46, 43)
GESTURES, ERASE = 47, 44
WHITES, BLACKS = (0, 1, 2, 3, 5, 4, 38, 40, 37, 41), (13, 14, 17, 16, 32, 31, 35)

_DIGITS = {18: "1", 19: "2", 20: "3", 21: "4", 23: "5", 22: "6", 26: "7", 28: "8", 25: "9", 29: "0"}
_FRENCH = {
    code: letter
    for (_, codes), letters in zip(_ROWS[1:], ("AZERTYUIOP^$", "QSDFGHJKLMÙ", "WXCVBN,;:="), strict=True)
    for code, letter in zip(codes, letters, strict=True)
} | {27: ")"}


def _of_mac() -> dict[int, str]:
    """Ce qui est écrit sur chaque touche du clavier de cet ordinateur."""
    kit = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
    for name, gives, takes in (
        ("TISCopyCurrentKeyboardLayoutInputSource", ctypes.c_void_p, ()),
        ("TISGetInputSourceProperty", ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_void_p)),
        ("CFDataGetBytePtr", ctypes.c_void_p, (ctypes.c_void_p,)),
        ("CFRelease", None, (ctypes.c_void_p,)),
        ("LMGetKbdType", ctypes.c_uint8, ()),
    ):
        getattr(kit, name).restype, getattr(kit, name).argtypes = gives, takes
    source = kit.TISCopyCurrentKeyboardLayoutInputSource()
    out: dict[int, str] = {}
    if not source:
        return out
    try:
        data = kit.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(kit, "kTISPropertyUnicodeKeyLayoutData"))
        if data:
            layout, kind = ctypes.c_void_p(kit.CFDataGetBytePtr(data)), ctypes.c_uint32(kit.LMGetKbdType())
            for code in _FRENCH:
                dead, size, text = ctypes.c_uint32(0), ctypes.c_ulong(0), (ctypes.c_uint16 * 4)()
                shown, no_dead_keys = ctypes.c_uint16(3), ctypes.c_uint32(1)
                if (
                    not kit.UCKeyTranslate(
                        layout,
                        ctypes.c_uint16(code),
                        shown,
                        ctypes.c_uint32(0),
                        kind,
                        no_dead_keys,
                        ctypes.byref(dead),
                        ctypes.c_ulong(4),
                        ctypes.byref(size),
                        text,
                    )
                    and size.value
                ):
                    out[code] = "".join(map(chr, text[: size.value]))
    finally:
        kit.CFRelease(source)
    return out


def _of_windows() -> dict[int, str]:
    user, out = ctypes.windll.user32, {}  # type: ignore[attr-defined]  # n'existe que sous Windows
    for scan, code in FROM_WINDOWS.items():
        letter = user.MapVirtualKeyW(user.MapVirtualKeyW(scan, 3), 2) & 0xFFFF
        if letter:
            out[code] = chr(letter)
    return out


@cache
def _letters() -> dict[int, str]:
    """La lettre de chaque touche : celles du clavier branché, sinon celles d'un AZERTY."""
    try:
        read = _of_windows() if WINDOWS else _of_mac()
    except (OSError, AttributeError, ValueError):
        read = {}
    return (
        _FRENCH
        | {code: letter.upper() for code, letter in read.items() if letter.isprintable() and letter.strip()}
        | _DIGITS
    )


def letter(code: int) -> str:
    """Ce qui est écrit sur cette touche."""
    return _letters().get(code, "?")


def row(codes: Iterable[int], between: str = "") -> str:
    """Ce qui est écrit sur ces touches, à la suite."""
    return between.join(map(letter, codes))
