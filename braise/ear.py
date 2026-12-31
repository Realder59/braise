"""L'entrée audio : le micro, ou une machine branchée. Vit dans le processus du son, et n'écoute que quand on le demande."""

from __future__ import annotations

import ctypes
import sys
import time
from collections.abc import Callable
from types import ModuleType
from typing import TYPE_CHECKING, Any

import numpy as np

from .places import log
from .tape import E_COUNT, E_OPEN, E_PEAK, E_RATE, E_ZERO, SOUND, spans, steady

if TYPE_CHECKING:
    from .engine import Shared

AV = "/System/Library/Frameworks/AVFoundation.framework/AVFoundation"
GRANTED = 3  # AVAuthorizationStatusAuthorized
LAZY = 1024  # rien ne s'entend en direct : autant prendre de gros blocs, qui ne gênent pas la sortie


def inputs(sd: ModuleType) -> list[tuple[int, str]]:
    """Les entrées qu'on peut choisir. Windows les montre une fois par pilote : on garde celles de WASAPI."""
    api = next((i for i, a in enumerate(sd.query_hostapis()) if "WASAPI" in a["name"]), None)
    return [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d.get("max_input_channels", 0) >= 1 and (api is None or d["hostapi"] == api)
    ]


def allowed() -> bool | None:
    """Le Mac laisse-t-il cette appli écouter ? None s'il ne l'a pas encore demandé, ou si ce n'est pas un Mac. Lire la
    réponse n'ouvre aucune question."""
    if sys.platform != "darwin":
        return None
    try:
        objc, media = ctypes.CDLL("/usr/lib/libobjc.A.dylib"), ctypes.CDLL(AV)
        kind = ctypes.c_void_p.in_dll(media, "AVMediaTypeAudio")
        for look in (objc.objc_getClass, objc.sel_registerName):
            look.restype, look.argtypes = ctypes.c_void_p, (ctypes.c_char_p,)
        ask = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
        said = ask(
            objc.objc_getClass(b"AVCaptureDevice"), objc.sel_registerName(b"authorizationStatusForMediaType:"), kind
        )
    except (OSError, ValueError, AttributeError):
        return None
    return None if said == 0 else said == GRANTED


class Ear:
    """Écrit ce qui entre sur sa bande. Fermée, elle n'écoute rien : le micro du Mac est vraiment éteint."""

    def __init__(self, sd: ModuleType, shared: Shared, tell: Callable[[str, object], None]) -> None:
        self.sd, self.sh, self.tell = sd, shared, tell
        self.stream: Any = None
        self.wanted: str | None = None  # l'entrée demandée ; vide : celle de l'ordinateur ; None : aucune

    def listen(self, wanted: str | None) -> None:
        """Ouvre cette entrée, ou se ferme. Dit « listening », ou « deaf » avec la raison."""
        self.close()
        self.wanted = wanted
        if wanted is None:
            return
        try:
            self.tell("listening", self._open(wanted))
        except Exception as e:  # noqa: BLE001 (une carte son a mille façons de refuser)
            log.exception("ouverture de l'entrée « %s »", wanted or "par défaut")
            self.close()
            self.wanted = None
            self.tell("deaf", str(e))

    def close(self) -> None:
        """Se tait. `resume` la rouvrira si on y écoutait."""
        stream, self.stream = self.stream, None
        try:
            if stream is not None:
                stream.close()
        finally:
            self.sh.LINE_IN[E_OPEN] = self.sh.LINE_IN[E_PEAK] = 0.0

    def resume(self) -> None:
        """La sortie a changé, et tout a été relancé avec elle : l'entrée se rouvre."""
        if self.wanted is not None:
            self.listen(self.wanted)

    def _open(self, wanted: str) -> dict:
        device = next((i for i, name in inputs(self.sd) if name == wanted), None)
        info = self.sd.query_devices(device, "input")
        own = float(info["default_samplerate"])
        for rate in (float(SOUND), own) if own > SOUND else (own,):
            try:
                self._start(device, min(2, int(info["max_input_channels"])), rate)
                break
            except self.sd.PortAudioError:
                self.close()
                if rate == own:
                    raise
        return {"device": info["name"], "rate": rate}

    def _start(self, device: int | None, channels: int, rate: float) -> None:
        e, ring, clock = self.sh.LINE_IN, self.sh.LINE, time.perf_counter
        e[E_COUNT], e[E_RATE], e[E_ZERO], e[E_PEAK] = 0, rate, 0.0, 0.0

        def callback(x: np.ndarray, frames: int, at: Any, _status: Any) -> None:
            count, late = int(e[E_COUNT]), at.currentTime - at.inputBufferAdcTime
            # l'heure où le premier échantillon est entré ; certains pilotes ne disent rien
            when = clock() - (late if 0.0 < late < 1.0 else frames / rate)
            for there, here in spans(count, frames, len(ring)):
                ring[there] = x[here]  # une seule voie remplit les deux côtés
            e[E_PEAK] = max(float(e[E_PEAK]), float(np.abs(x).max()))
            e[E_ZERO] = steady(float(e[E_ZERO]), when - count / rate)
            e[E_COUNT] = count + frames

        self.stream = self.sd.InputStream(
            samplerate=rate, blocksize=LAZY, device=device, channels=channels, dtype="float32", callback=callback
        )
        e[E_OPEN] = 1.0
        self.stream.start()
