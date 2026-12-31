"""La pression du doigt sur le trackpad d'un Mac. Qt ne la transmet pas : on la demande au système.

Le trackpad a deux crans. Le premier est le clic ordinaire. Le second se sent en appuyant plus fort : c'est
seulement au-delà que la pression compte, pour ne jamais agir sans qu'on l'ait voulu.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .. import places
from ..files import read_text

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget


SECOND = 2  # le cran à partir duquel la pression compte
DEEP_DRAG = 6  # NSPressureBehaviorPrimaryDeepDrag : le second cran reste là quand on glisse

REACH, LEAST = 0.25, 0.05  # la part de sa course dont monte un bouton quand on appuie à fond : au départ, et au moins

held: Any = None  # le bouton que tient la souris ; il reçoit push(force), de 0 à 1

_kept: list = []  # ce que le système appelle doit rester en vie


def settings() -> tuple[bool, float]:
    """La pression agit-elle, et jusqu'où pousse-t-elle ? Le choix se retient d'un lancement à l'autre."""
    try:
        on, *reach = read_text(places.DATA / "pression.txt").split()
        return on != "non", min(1.0, max(LEAST, int(reach[0]) / 100)) if reach else REACH
    except (OSError, ValueError):
        return True, REACH


def remember(on: bool, reach: float) -> None:
    """Retient si la pression du trackpad agit, et avec quelle course."""
    places.DATA.mkdir(parents=True, exist_ok=True)
    (places.DATA / "pression.txt").write_text(f"{'oui' if on else 'non'} {round(100 * reach)}", "utf-8")


def feel(stage: int, pressure: float) -> None:
    """Le système dit à quel cran est le doigt, et où il en est dans ce cran, de 0 à 1."""
    if held is not None:
        held.push(min(1.0, max(0.0, pressure)) if stage >= SECOND else 0.0)


def listen(window: QWidget) -> bool:
    """Reçoit la pression au-dessus de cette fenêtre. Faux s'il n'y a rien à recevoir : ce n'est pas un Mac, ou Qt s'en
    charge."""
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa":
        return False
    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    ptr, name = ctypes.c_void_p, ctypes.c_char_p
    for f, gives, takes in (
        ("objc_getClass", ptr, (name,)),
        ("sel_registerName", ptr, (name,)),
        ("class_addMethod", ctypes.c_bool, (ptr, ptr, ptr, name)),
    ):
        getattr(objc, f).restype, getattr(objc, f).argtypes = gives, takes

    def ask(what: bytes, gives: Any = ptr, *takes: Any) -> Callable[..., Any]:
        """Un message à envoyer à un objet du système."""
        call, sel = ctypes.CFUNCTYPE(gives, ptr, ptr, *takes)(("objc_msgSend", objc)), objc.sel_registerName(what)
        return lambda target, *args: call(target, sel, *args)

    view = ptr(int(window.winId()))
    if not _kept:
        stage, pressure = ask(b"stage", ctypes.c_long), ask(b"pressure", ctypes.c_float)
        heard = ctypes.CFUNCTYPE(None, ptr, ptr, ptr)(lambda _view, _sel, event: feel(stage(event), pressure(event)))
        cls = objc.objc_getClass(b"QNSView")
        if not cls or not objc.class_addMethod(
            cls, objc.sel_registerName(b"pressureChangeWithEvent:"), ctypes.cast(heard, ptr), b"v@:@"
        ):
            return False
        _kept.append(heard)
    made = ask(b"initWithPressureBehavior:", ptr, ctypes.c_long)(
        ask(b"alloc")(objc.objc_getClass(b"NSPressureConfiguration")), DEEP_DRAG
    )
    ask(b"setPressureConfiguration:", None, ptr)(view, made)
    ask(b"release", None)(made)
    return True
