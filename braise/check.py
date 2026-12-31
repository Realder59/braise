"""python -m braise.check : essaie chaque partie de Braise sur cet ordinateur, et prépare le moteur audio.

Tout est noté dans un fichier, avec un aperçu de la fenêtre : de quoi comprendre une panne à distance.
"""

from __future__ import annotations

import io
import multiprocessing
import os
import platform
import sys
import time
import traceback

from .places import CACHE, WINDOWS

REPORT = CACHE / "verification.txt"


def _libraries() -> str:
    import llvmlite
    import numba
    import numpy
    import PySide6
    import rtmidi2  # noqa: F401
    import sounddevice as sd

    if WINDOWS:
        import av  # noqa: F401
    return (
        f"numpy {numpy.__version__}, numba {numba.__version__}, llvmlite {llvmlite.__version__}, "
        f"Qt {PySide6.__version__}, {sd.get_portaudio_version()[1]}"
    )


def _compile() -> str:
    from .engine import _warm_up

    t = time.perf_counter()
    from . import dsp

    _warm_up(dsp, 48000.0)
    return f"prêt en {time.perf_counter() - t:.0f} s"


def _import_sound() -> str:
    import tempfile
    from pathlib import Path

    import numpy as np

    from . import pads
    from .engine import write_wav

    t = np.arange(22050) / 44100
    wave = 0.5 * np.sin(2 * np.pi * 441 * t)
    kept = pads.LIBRARY
    with tempfile.TemporaryDirectory() as tmp:
        pads.LIBRARY = Path(tmp) / "Sons"
        try:
            write_wav(Path(tmp) / "essai.wav", np.column_stack((wave, -wave)), 44100)
            sound = pads.import_file(Path(tmp) / "essai.wav")
            again = pads.decode(pads.LIBRARY / f"{sound.id}.flac")
        finally:
            pads.LIBRARY = kept
    if abs(len(sound.data) - 24000) > 64 or not 0.49 < float(np.abs(sound.data).max()) < 0.52:
        raise ValueError(f"son mal lu : {len(sound.data)} échantillons, crête {np.abs(sound.data).max():.3f}")
    if not np.array_equal(again, sound.data):
        raise ValueError("un son rangé ne se relit pas à l'identique")
    return "lecture, conversion et rangement"


def _window() -> str:
    from PySide6.QtWidgets import QApplication

    from .engine import Engine
    from .ui.app import dress
    from .ui.main import Window
    from .ui.panels import LIVE, MOTIF

    if WINDOWS:
        from .ui import windows

        windows.prepare()
    now = QApplication.instance()
    app = now if isinstance(now, QApplication) else QApplication(sys.argv[:1])
    dress(app)
    engine = Engine()
    w = None
    try:
        w = Window(engine, session=None)
        w.timer.stop()
        for view, name in ((LIVE, "live"), (MOTIF, "motif")):
            w.set_view(view)
            app.processEvents()
            w.grab().save(str(CACHE / f"apercu_{name}.png"))
        least, screen = w.minimumSize(), app.primaryScreen()
        text = (
            f"{least.width()} x {least.height()} au moins, écran {screen.availableGeometry().width()} x "
            f"{screen.availableGeometry().height()}, zoom {screen.devicePixelRatio():g}, police {app.font().family()}"
        )
        w.setWindowModified(False)
    finally:
        w.close() if w else engine.stop()  # la fenêtre arrête elle-même le moteur
        app.processEvents()
    return text


def _sound() -> str:
    """Le vrai moteur, dans son processus, sans rien jouer."""
    from . import params as p
    from .engine import Engine

    engine = Engine()
    try:
        engine.start()
        end = time.perf_counter() + 180
        while (said := engine.poll()) is None:
            if time.perf_counter() > end:
                raise TimeoutError("le moteur ne répond pas")
            time.sleep(0.05)
        if said[0] != "ok":
            raise RuntimeError(said[1])
        a = float(engine.X[p.X_BEAT])
        time.sleep(1.0)
        if float(engine.X[p.X_BEAT]) - a < 20:
            raise RuntimeError("la sortie audio s'ouvre mais ne tourne pas")
        d = said[1]
        return (
            f"{d['device']}, {d['rate'] / 1000:g} kHz, latence {1000 * d['latency']:.0f} ms, "
            f"charge {100 * float(engine.X[p.X_LOAD]):.0f} %, coupures {float(engine.X[p.X_XRUNS]):.0f}"
        )
    finally:
        engine.stop()


def _midi() -> str:
    from . import midi
    from .engine import Shared

    shared = Shared()
    m = midi.Midi(shared)
    try:
        m.start()
        s = midi.default_settings()
        m.order("settings", s)
        end = time.perf_counter() + 20
        while (said := m.poll()) is None or said[0] == "fell":  # tombé, il repart tout seul
            if time.perf_counter() > end:
                raise TimeoutError("le processus MIDI ne répond pas")
            time.sleep(0.05)
        if said[0] != "ports":
            raise RuntimeError(said[1])
        found = sorted({*said[1]["inputs"], *said[1]["outputs"]})
        return ", ".join(found) or "aucun appareil branché"
    finally:
        m.stop()
        shared.close()


# le titre, l'essai, et si Braise peut vivre sans
STEPS = (
    ("Bibliothèques", _libraries, False),
    ("Moteur audio (une à trois minutes la première fois)", _compile, False),
    ("Fenêtre", _window, False),
    ("Import de sons", _import_sound, True),
    ("Sortie audio", _sound, True),
    ("MIDI", _midi, True),
)


def main() -> int:
    """0 : tout va ; 1 : une partie manque ; 2 : Braise ne pourra pas s'ouvrir."""
    from .engine import use_cache

    use_cache()
    for out in (sys.stdout, sys.stderr):
        if isinstance(out, io.TextIOWrapper):  # sans fenêtre de commande, Windows n'en donne pas
            out.reconfigure(encoding="utf-8", errors="replace")
    CACHE.mkdir(parents=True, exist_ok=True)
    worst = 0
    with REPORT.open("w", encoding="utf-8") as log:

        def say(text: str, end: str = "\n") -> None:
            log.write(text + end)
            log.flush()
            print(text, end=end, flush=True)

        print(flush=True)
        log.write(
            f"{platform.platform()}, {platform.machine()}, {os.cpu_count()} cœurs, Python {platform.python_version()}\n"
        )
        for title, step, spare in STEPS:
            say(f"  {title}... ", "")
            try:
                say(f"oui ({step()})")
            except Exception as e:  # noqa: BLE001 (c'est un diagnostic : tout échec se raconte)
                say(f"NON : {e}")
                log.write(traceback.format_exc())
                worst = max(worst, 1 if spare else 2)
    return worst


if __name__ == "__main__":
    multiprocessing.freeze_support()
    code = main()
    if "--attendre" in sys.argv:  # lancé d'un raccourci : la console se fermerait aussitôt
        print(f"\n  Le détail est dans {REPORT}")
        input("  Appuie sur Entrée pour fermer. ")
    sys.exit(code)
