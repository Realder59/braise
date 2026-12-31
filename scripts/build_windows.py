"""Assemble dist/Braise-Windows.zip depuis un Mac : Python, les bibliothèques, Braise et son installateur.

    uv run --with pefile python scripts/build_windows.py

Le Python vient de python.org, les bibliothèques de PyPI, aux versions de uv.lock ; toutes les empreintes sont
vérifiées.
"""

import ast
import fnmatch
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import pefile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from braise.places import EXAMPLES  # noqa: E402

WORK = ROOT / "build" / "windows"
OUT = WORK / "paquet"
APP = OUT / "Braise"
ZIP = ROOT / "dist" / "Braise-Windows.zip"

PYTHON = "3.13.17"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embeddable-amd64.zip"
PYTHON_SHA = "0ba1ee4bfcbdc3a559d27e2e9ce76d04a7839947a23f46375872c755c0d463b8"  # publiée par python.org

# De Qt, seulement ce que Braise charge
QT = (
    "__init__.py",
    "_config.py",
    "_git_pyside_version.py",
    "support/*.py",
    "pyside6.abi3.dll",
    *(f"Qt{m}.pyd" for m in ("Core", "Gui", "Widgets", "Network")),
    *(f"Qt6{m}.dll" for m in ("Core", "Gui", "Widgets", "Network")),
    "msvcp140*.dll",
    "vcruntime140*.dll",
    "plugins/platforms/qwindows.dll",
    "plugins/platforms/qoffscreen.dll",
    "plugins/imageformats/qico.dll",
    "translations/qtbase_fr.qm",
    "translations/qtbase_de.qm",
)
# ce dernier demande une bibliothèque de calcul que Braise n'utilise pas
DROP = (
    "*.pyi",
    "*.lib",
    "*.h",
    "*.c",
    "*.cpp",
    "*.pxd",
    "*.pyx",
    "*/tests/*",
    "*/__pycache__/*",
    "bin/*",
    "shiboken6/lib/*",
    "shiboken6/include/*",
    "av/include/*",
    "numpy/_core/include/*",
    "*/portaudio-binaries/*asio*",
    "*/portaudio-binaries/*32bit*",
    "*/portaudio-binaries/*arm64*",
    "*.dylib",
    ".lock",
    "shiboken6/vcamp140.dll",
    "shiboken6/vccorlib140.dll",
    "numba/np/ufunc/tbbpool*",
)
KEEP = ("numba/tests/__init__.py",)

# Ce que tout Windows 10 ou 11 fournit
SYSTEM = {
    f"{n}.dll"
    for n in [
        "advapi32",
        "authz",
        "avrt",
        "bcrypt",
        "bcryptprimitives",
        "cfgmgr32",
        "comctl32",
        "comdlg32",
        "crypt32",
        "d2d1",
        "d3d11",
        "d3d12",
        "d3d9",
        "dbghelp",
        "dcomp",
        "dnsapi",
        "dwmapi",
        "dwrite",
        "dxgi",
        "dxva2",
        "gdi32",
        "icuuc",
        "icuin",
        "imm32",
        "iphlpapi",
        "kernel32",
        "mf",
        "mfplat",
        "mfreadwrite",
        "mpr",
        "msvcrt",
        "ncrypt",
        "netapi32",
        "ntdll",
        "ole32",
        "oleaut32",
        "oleacc",
        "powrprof",
        "propsys",
        "psapi",
        "rpcrt4",
        "secur32",
        "setupapi",
        "shcore",
        "shell32",
        "shlwapi",
        "ucrtbase",
        "user32",
        "userenv",
        "usp10",
        "uxtheme",
        "version",
        "winhttp",
        "winmm",
        "winspool.drv",
        "wintrust",
        "ws2_32",
        "wsock32",
        "wtsapi32",
        "avicap32",
        "mfuuid",
        "strmiids",
        "opengl32",
        "pdh",
        "mscms",
        "uiautomationcore",
    ]
}


def fetch() -> Path:
    """Le Python officiel pour Windows, téléchargé une fois et vérifié par son empreinte."""
    archive = WORK / f"python-{PYTHON}.zip"
    if not archive.exists():
        with urllib.request.urlopen(PYTHON_URL) as page:  # nosec B310 (une adresse https fixe, vérifiée par son empreinte)
            archive.write_bytes(page.read())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != PYTHON_SHA:
        archive.unlink()
        sys.exit("Le Python téléchargé n'a pas l'empreinte attendue.")
    return archive


def libraries(to: Path) -> None:
    """Pose dans `to` les bibliothèques de Windows, aux versions du verrou."""
    wanted = WORK / "bibliotheques.txt"
    subprocess.run(
        ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "-q", "-o", str(wanted)], cwd=ROOT, check=True
    )
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "-q",
            "--target",
            str(to),
            "--python-platform",
            "x86_64-pc-windows-msvc",
            "--python-version",
            "3.13",
            "--only-binary",
            ":all:",
            "--require-hashes",
            "-r",
            str(wanted),
        ],
        cwd=ROOT,
        check=True,
    )
    for f in sorted(to.rglob("*"), reverse=True):
        name = f.relative_to(to).as_posix()
        if f.is_dir():
            if not any(f.iterdir()):
                f.rmdir()
            continue
        qt = name.startswith("PySide6/") and not any(fnmatch.fnmatch(name[8:], q) for q in QT)
        if name not in KEEP and (qt or any(fnmatch.fnmatch(name, d) for d in DROP)):
            f.unlink()


def check_dlls() -> int:
    """Chaque DLL demandée doit être dans le paquet, là où elle sera cherchée, ou faire partie de Windows."""
    lib, python = APP / "lib", APP / "python"
    everywhere = {
        f.name.lower()
        for d in (python, lib / "PySide6", lib / "shiboken6", *lib.glob("*.libs"))
        for f in d.glob("*.dll")
    }
    missing, n = [], 0
    for f in [*APP.rglob("*.dll"), *APP.rglob("*.pyd"), *APP.rglob("*.exe")]:
        pe = pefile.PE(str(f), fast_load=True)
        if pe.FILE_HEADER.Machine != 0x8664:
            missing.append(f"{f.relative_to(APP)} n'est pas en 64 bits")
        pe.parse_data_directories(
            [
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
            ]
        )
        near = {g.name.lower() for g in f.parent.glob("*.dll")}
        for entry in [*getattr(pe, "DIRECTORY_ENTRY_IMPORT", []), *getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])]:
            name = entry.dll.decode().lower()
            if (
                name not in near
                and name not in everywhere
                and name not in SYSTEM
                and not name.startswith(("api-ms-win-", "ext-ms-"))
            ):
                missing.append(f"{f.relative_to(APP)} demande {name}")
        pe.close()
        n += 1
    if missing:
        sys.exit("DLL introuvables :\n" + "\n".join(missing))
    return n


def check_imports() -> int:
    """Chaque module que Braise importe, au premier niveau, existe dans le paquet."""
    inside = {Path(n).parts[0].split(".")[0] for n in zipfile.ZipFile(APP / "python" / "python313.zip").namelist()}
    inside |= {f.name.split(".")[0] for d in ("python", "lib", "app") for f in (APP / d).iterdir()} | set(
        sys.builtin_module_names
    )
    inside |= {"winreg", "msvcrt", "nt", "math", "zlib", "binascii", "array", "mmap"}  # intégrés à python313.dll
    asked = set()
    for f in [*(APP / "app").rglob("*.py"), APP / "installer.py"]:
        for node in ast.walk(ast.parse(f.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                asked |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and not node.level:
                asked.add(node.module.split(".")[0])
                if (
                    node.module.startswith("PySide6.")
                    and not (APP / "lib" / "PySide6" / f"{node.module[8:]}.pyd").exists()
                ):
                    sys.exit(f"{f.name} importe {node.module}, absent du paquet")
    if asked - inside:
        sys.exit(f"Modules absents du paquet : {sorted(asked - inside)}")
    return len(asked)


def main() -> None:
    """Fabrique le paquet Windows."""
    shutil.rmtree(OUT, ignore_errors=True)
    for d in ("python", "lib", "app"):
        (APP / d).mkdir(parents=True)
    zipfile.ZipFile(fetch()).extractall(APP / "python")
    # ce fichier fixe où Python cherche : rien de ce qui est installé sur le PC ne peut s'y mêler
    (APP / "python" / "python313._pth").write_text("python313.zip\n.\n..\\lib\n..\\app\n", "ascii", newline="\r\n")
    libraries(APP / "lib")
    shutil.copytree(ROOT / "braise", APP / "app" / "braise", ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    (APP / "app" / "demos").mkdir()
    for name in EXAMPLES:
        shutil.copy(ROOT / "demos" / f"{name}.braise", APP / "app" / "demos")
    (APP / "app" / "images").mkdir()
    shutil.copy(ROOT / "images" / "pochette.png", APP / "app" / "images")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_icon.py")], check=True)
    shutil.copy(ROOT / "build" / "braise.ico", APP / "app")
    here = ROOT / "scripts" / "windows"
    shutil.copy(here / "installer.py", APP)
    version = re.search(r'VERSION = "(.+?)"', (ROOT / "braise" / "__init__.py").read_text("utf-8")).group(1)
    (APP / "version.txt").write_text(version, "ascii")
    (OUT / "Installer Braise.cmd").write_text(
        (here / "Installer Braise.cmd").read_text("ascii"), "ascii", newline="\r\n"
    )
    (OUT / "LISEZ-MOI.txt").write_text((here / "LISEZ-MOI.txt").read_text("utf-8"), "utf-8-sig", newline="\r\n")

    print(
        f"{check_dlls()} fichiers binaires contrôlés, aucune DLL ne manque ; {check_imports()} modules importés, tous présents"
    )
    files = {
        f.relative_to(APP).as_posix(): (f.stat().st_size, hashlib.sha256(f.read_bytes()).hexdigest())
        for f in sorted(APP.rglob("*"))
        if f.is_file()
    }
    (APP / "fichiers.json").write_text(json.dumps(files), "utf-8")
    longest = max(files, key=len)
    if len(longest) > 150:
        sys.exit(f"Chemin trop long pour Windows : {longest}")
    ZIP.parent.mkdir(exist_ok=True)
    ZIP.unlink(missing_ok=True)
    with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(OUT.rglob("*"), key=lambda f: (f.relative_to(OUT).parts[0] == "Braise", str(f))):
            if f.is_file():
                z.write(f, f.relative_to(OUT).as_posix())
    size, installed = ZIP.stat().st_size / 1e6, sum(s for s, _ in files.values()) / 1e6
    print(f"{ZIP.relative_to(ROOT)} : {size:.0f} Mo, {len(files)} fichiers, {installed:.0f} Mo une fois installé")


if __name__ == "__main__":
    main()
