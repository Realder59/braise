"""python -m braise"""

import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()  # le processus audio repasse par ici dans l'application empaquetée
    from braise.engine import use_cache
    from braise.places import journal

    journal("fenêtre")
    use_cache()
    from braise.ui.app import run

    sys.exit(run())
