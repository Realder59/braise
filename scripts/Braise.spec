# PyInstaller : l'application autonome dist/Braise.app
import re
import sys
from pathlib import Path

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from braise.places import EXAMPLES

version = re.search(r'VERSION = "(.+?)"', (root / "braise" / "__init__.py").read_text("utf-8")).group(1)
a = Analysis(
    [str(root / "braise" / "__main__.py")],
    pathex=[str(root)],
    datas=[(str(root / "demos" / f"{name}.braise"), "demos") for name in EXAMPLES] + [
        *((str(f), "braise/langues") for f in (root / "braise" / "langues").glob("*.json")),
        (str(root / "images" / "pochette.png"), "images"), (str(root / "build" / "moteur"), "moteur")],
    hiddenimports=["braise.compiled", "braise.dsp", "braise.engine", "braise.midi", "braise.ui.app", "rtmidi2", "sounddevice"],
    excludes=["PySide6.QtNetwork", "av", "tkinter", "PIL", "pytest", "setuptools", "IPython", "matplotlib", "scipy"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Braise", console=False, target_arch="arm64")
coll = COLLECT(exe, a.binaries, a.datas, name="Braise")
app = BUNDLE(
    coll, name="Braise.app", icon=str(root / "build" / "Braise.icns"),
    bundle_identifier="local.braise.groovebox", version=version,
    info_plist={
        "CFBundleDisplayName": "Braise",
        "CFBundleDevelopmentRegion": "fr",
        "CFBundleLocalizations": ["fr", "en", "de"],
        "LSApplicationCategoryType": "public.app-category.music",
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Braise écoute le micro ou la prise ligne quand tu choisis « Entrée », pour poser ce que tu joues sur un pad.",
        "CFBundleDocumentTypes": [{
            "CFBundleTypeName": "Projet Braise", "CFBundleTypeRole": "Editor",
            "CFBundleTypeExtensions": ["braise"], "LSHandlerRank": "Owner",
        }],
    },
)
