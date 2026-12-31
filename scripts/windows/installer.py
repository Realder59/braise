"""Installe Braise pour l'utilisateur en cours, ou l'enlève (--desinstaller).

Lancé par « Installer Braise.cmd », avec le Python fourni dans le même dossier. Rien n'est téléchargé,
et rien n'est écrit hors du dossier de l'utilisateur.
"""

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIST = "fichiers.json"  # chaque fichier du paquet, sa taille et son empreinte
APP_ID = "Braise.Groovebox"
OLDEST = 17763  # Windows 10 version 1809
UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Braise"
CLASSES = r"Software\Classes"
HIDDEN = 0x08000000  # sans fenêtre de console

SHORTCUT = """
$ErrorActionPreference = 'Stop'
$folder = [Environment]::GetFolderPath($env:BRAISE_PLACE)
$file = Join-Path $folder ($env:BRAISE_NAME + '.lnk')
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($file)
$link.TargetPath = $env:BRAISE_EXE
$link.Arguments = $env:BRAISE_ARGS
$link.WorkingDirectory = $env:USERPROFILE
$link.IconLocation = $env:BRAISE_ICON
$link.Description = $env:BRAISE_ABOUT
$link.Save()
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Write-Output $file
"""


class Stop(Exception):  # noqa: N818 (pas une erreur : une raison de s'arrêter)
    """Une raison de s'arrêter, à dire telle quelle."""


def local() -> Path:
    """Le dossier des programmes et des données de l'utilisateur."""
    return Path(os.environ["LOCALAPPDATA"])


def target() -> Path:
    """Où s'installe Braise."""
    return local() / "Programs" / "Braise"


def busy(folder: Path) -> bool:
    """Braise tourne : Windows refuse alors qu'on écrive dans son programme."""
    for exe in ("pythonw.exe", "python.exe"):
        try:
            with (folder / "python" / exe).open("r+b"):
                pass
        except FileNotFoundError:
            continue
        except OSError:
            return True
    return False


def copy(source: Path, to: Path, say) -> int:
    """Copie le paquet en vérifiant chaque fichier. Rend la taille totale."""
    try:
        files = json.loads((source / LIST).read_text("utf-8"))
    except (OSError, ValueError):
        raise Stop("Le dossier est incomplet. Extrais de nouveau tout le fichier zip.") from None
    if to.exists():
        shutil.rmtree(to)
    whole, done, shown = sum(size for size, _ in files.values()), 0, -1
    for name, (size, mark) in files.items():
        try:
            data = (source / name).read_bytes()
        except OSError:
            data = b""
        if len(data) != size or hashlib.sha256(data).hexdigest() != mark:
            shutil.rmtree(to, ignore_errors=True)
            raise Stop(
                f"Le fichier {name} manque ou est abîmé. Extrais de nouveau tout le fichier zip.\n"
                "  Si cela recommence, regarde si l'antivirus l'a mis de côté."
            )
        (to / name).parent.mkdir(parents=True, exist_ok=True)
        (to / name).write_bytes(data)
        done += size
        if (step := done * 20 // whole) != shown:
            shown = step
            say(f"\r  Copie des fichiers... {5 * step} %", end="", flush=True)
    (to / LIST).write_text(json.dumps(files), "utf-8")
    say("")
    return whole


def rename(what: Path, to: Path, patience: float = 5.0) -> None:
    """Renomme un dossier. L'antivirus y lit souvent encore ce qu'on vient d'écrire : on lui laisse le temps de finir."""
    end = time.monotonic() + patience
    while True:
        try:
            what.rename(to)
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.2)
        else:
            return


def swap(new: Path, place: Path) -> None:
    """Met la nouvelle version à la place de l'ancienne, ou garde l'ancienne."""
    old = place.with_name("Braise.ancien")
    if old.exists():
        shutil.rmtree(old)
    if place.exists():
        rename(place, old)
    try:
        rename(new, place)
    except OSError:
        if old.exists():
            rename(old, place)
        raise
    shutil.rmtree(old, ignore_errors=True)


def shortcut(folder: str, name: str, exe: Path, args: str, icon: Path, about: str) -> Path | None:
    """Pose un raccourci et rend son chemin ; None si Windows l'a refusé."""
    env = {
        **os.environ,
        "BRAISE_PLACE": folder,
        "BRAISE_NAME": name,
        "BRAISE_EXE": str(exe),
        "BRAISE_ARGS": args,
        "BRAISE_ICON": f"{icon},0",
        "BRAISE_ABOUT": about,
    }
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SHORTCUT],
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
            creationflags=HIDDEN,
        )
        made = Path(done.stdout.strip().splitlines()[-1]) if done.returncode == 0 and done.stdout.strip() else None
        return made if made and made.exists() else None
    except (OSError, subprocess.SubprocessError):
        return None


def identify(link: str) -> None:
    """Donne au raccourci le même identifiant qu'à la fenêtre : épinglé à la barre des tâches, il relance bien Braise."""
    import ctypes
    from ctypes import wintypes

    class Guid(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    class Key(ctypes.Structure):
        _fields_ = [("group", Guid), ("number", wintypes.DWORD)]

    class Value(ctypes.Structure):
        _fields_ = [
            ("kind", ctypes.c_ushort),
            ("_", ctypes.c_ushort * 3),
            ("text", ctypes.c_wchar_p),
            ("__", ctypes.c_void_p),
        ]

    store_id = Guid(0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
    key = Key(Guid(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3)), 5)
    value = Value(kind=31, text=APP_ID)
    ctypes.OleDLL("ole32").CoInitialize(None)
    store = ctypes.c_void_p()
    get = ctypes.OleDLL("shell32").SHGetPropertyStoreFromParsingName
    get.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(Guid),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    get(link, None, 2, ctypes.byref(store_id), ctypes.byref(store))
    table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(Key), ctypes.POINTER(Value))(table[6])(
        store, key, value
    )
    ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(table[7])(store)
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(store)


def register(place: Path, size: int, version: str) -> None:
    """Déclare Braise dans les applications installées, et les projets .braise."""
    import winreg

    icon, python = place / "app" / "braise.ico", place / "python"

    def write(path: str, values: dict) -> None:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path) as key:
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ, value)

    write(
        UNINSTALL,
        {
            "DisplayName": "Braise",
            "DisplayVersion": version,
            "DisplayIcon": str(icon),
            "InstallLocation": str(place),
            "EstimatedSize": size // 1024,
            "NoModify": 1,
            "NoRepair": 1,
            "UninstallString": f'"{python / "python.exe"}" -B "{place / "installer.py"}" --desinstaller',
        },
    )
    write(CLASSES + r"\.braise", {"": "Braise.Projet"})
    write(CLASSES + r"\Braise.Projet", {"": "Projet Braise"})
    write(CLASSES + r"\Braise.Projet\DefaultIcon", {"": f"{icon},0"})
    write(CLASSES + r"\Braise.Projet\shell\open\command", {"": f'"{python / "pythonw.exe"}" -m braise "%1"'})
    refresh()


def unregister() -> None:
    """Oublie tout ce que l'installation a inscrit dans Windows."""
    import winreg

    for path in (
        UNINSTALL,
        CLASSES + r"\Braise.Projet\shell\open\command",
        CLASSES + r"\Braise.Projet\shell\open",
        CLASSES + r"\Braise.Projet\shell",
        CLASSES + r"\Braise.Projet\DefaultIcon",
        CLASSES + r"\Braise.Projet",
        CLASSES + r"\.braise",
    ):
        with contextlib.suppress(OSError):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    refresh()


def refresh() -> None:
    """Prévient l'Explorateur que les associations de fichiers ont changé."""
    try:
        import ctypes

        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except (OSError, AttributeError):
        pass


def install(source: Path, say=print, ask=input) -> int:
    """Installe Braise, ou la met à jour. Rend le code de sortie."""
    if sys.getwindowsversion().build < OLDEST:
        raise Stop("Braise demande Windows 10 version 1809 ou plus récent. Mets Windows à jour, puis recommence.")
    place = target()
    if source == place:
        raise Stop("Braise est déjà installée ici.")
    while busy(place):
        ask("  Braise est ouverte. Ferme-la, puis appuie sur Entrée. ")
    if shutil.disk_usage(local()).free < 1_500_000_000:
        raise Stop("Il faut 1,5 Go libres sur le disque de Windows.")
    place.parent.mkdir(parents=True, exist_ok=True)
    new = place.with_name("Braise.nouveau")
    size = copy(source, new, say)
    swap(new, place)

    python, icon = place / "python", place / "app" / "braise.ico"
    register(place, size, (place / "version.txt").read_text("utf-8").strip())
    links = [
        shortcut(folder, "Braise", python / "pythonw.exe", "-m braise", icon, "Groovebox logicielle")
        for folder in ("Programs", "Desktop")
    ]
    shortcut(
        "Programs",
        "Vérifier Braise",
        python / "python.exe",
        "-m braise.check --attendre",
        icon,
        "Essaie chaque partie de Braise sur ce PC",
    )
    for link in links:
        if link:
            subprocess.run(
                [str(python / "python.exe"), "-B", str(place / "installer.py"), "--identifier", str(link)],
                capture_output=True,
                check=False,
            )
    if not any(links):
        starter = Path.home() / "Lancer Braise.cmd"
        starter.write_text(
            '@echo off\r\nstart "" "%LOCALAPPDATA%\\Programs\\Braise\\python\\pythonw.exe" -m braise\r\n',
            "ascii",
            newline="",
        )
        say(f"  Windows a refusé les raccourcis. Pour ouvrir Braise : {starter}")

    say("\n  Essai de chaque partie sur ce PC, et préparation du son (une à trois minutes) :")
    worst = subprocess.run([str(python / "python.exe"), "-m", "braise.check"], check=False).returncode
    report = local() / "Braise" / "verification.txt"
    if worst not in (0, 1):
        raise Stop(f"Braise est copiée, mais elle ne pourra pas s'ouvrir sur ce PC.\n  Le détail est dans {report}")
    if worst:
        say(f"\n  Braise est installée. Une partie ne marche pas encore : le détail est dans\n  {report}")
    else:
        say("\n  Braise est installée. Elle est dans le menu Démarrer et sur le bureau.")
    subprocess.Popen(
        [str(python / "pythonw.exe"), "-m", "braise"], cwd=Path.home(), creationflags=0x00000008 | 0x00000200
    )
    return 0


def uninstall(say=print, ask=input) -> int:
    """Enlève Braise. Les projets de l'utilisateur restent."""
    place = target()
    if place.resolve() != HERE or not (place / LIST).exists():
        raise Stop("Braise n'est pas installée ici : rien n'a été enlevé.")
    if ask("  Enlever Braise de ce PC ? Tes morceaux et tes sons restent. (o/n) ").strip().lower() not in ("o", "oui"):
        return 0
    while running(place):
        ask("  Braise est ouverte. Ferme-la, puis appuie sur Entrée. ")
    unregister()
    find = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "[Environment]::GetFolderPath('Programs'); [Environment]::GetFolderPath('Desktop')"
    )
    try:
        folders = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", find],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
            creationflags=HIDDEN,
        ).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        folders = []
    for folder in filter(None, map(str.strip, folders)):
        for name in ("Braise.lnk", "Vérifier Braise.lnk"):
            (Path(folder) / name).unlink(missing_ok=True)
    (Path.home() / "Lancer Braise.cmd").unlink(missing_ok=True)
    shutil.rmtree(local() / "Braise", ignore_errors=True)  # le moteur préparé et les comptes rendus
    say(
        f"\n  Braise est enlevée. Tes sons gardés et ta dernière session restent dans\n  {Path(os.environ['APPDATA']) / 'Braise'}"
    )
    ask("\n  Appuie sur Entrée pour fermer. ")
    # ce Python-ci fait partie du dossier : Windows l'effacera juste après sa fermeture
    subprocess.Popen(
        'cmd.exe /d /c "ping -n 4 127.0.0.1 >nul & rmdir /s /q "%BRAISE_PLACE%""',
        env={**os.environ, "BRAISE_PLACE": str(place)},
        cwd=os.environ.get("TEMP", str(Path.home())),
        creationflags=HIDDEN,
    )
    return 0


def running(place: Path) -> bool:
    """La même question, posée depuis le dossier installé : ce Python-ci est python.exe, Braise est pythonw.exe."""
    try:
        with (place / "python" / "pythonw.exe").open("r+b"):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def main(args: list[str]) -> int:
    """Choisit entre installer et enlever ; dit clairement ce qui ne va pas."""
    if args[:1] == ["--identifier"]:
        identify(args[1])
        return 0
    print("\n  BRAISE\n")
    try:
        return uninstall() if "--desinstaller" in args else install(HERE)
    except Stop as e:
        print(f"\n  {e}")
    except KeyboardInterrupt:
        print("\n  Arrêté.")
    except Exception as e:  # noqa: BLE001 (sinon la fenêtre se fermerait sans rien dire)
        import traceback

        traceback.print_exc()
        print(f"\n  L'installation s'est arrêtée : {e}\n  Copie ce texte pour qu'on comprenne pourquoi.")
    return 1


if __name__ == "__main__":
    code = main(sys.argv[1:])
    if "--desinstaller" in sys.argv and code:
        input("\n  Appuie sur Entrée pour fermer. ")
    sys.exit(code)
