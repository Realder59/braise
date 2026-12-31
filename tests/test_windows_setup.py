"""L'installateur Windows, joué ici avec un faux Windows : registre, raccourcis et programmes lancés sont notés."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "windows" / "installer.py"


class Registry(dict):
    HKEY_CURRENT_USER, REG_SZ, REG_DWORD = 0, 1, 4

    class Key:
        def __init__(self, values):
            self.values = values

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    def CreateKeyEx(self, _root, path):
        return self.Key(self.setdefault(path, {}))

    def SetValueEx(self, key, name, _zero, kind, value):
        assert isinstance(value, int if kind == self.REG_DWORD else str)
        key.values[name] = value

    def DeleteKey(self, _root, path):
        if any(p.startswith(path + "\\") for p in self):
            raise PermissionError("la clé a des sous-clés")
        if path not in self:
            raise FileNotFoundError(path)
        del self[path]


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """Un PC tout neuf, et le paquet extrait dans ses téléchargements."""
    home = tmp_path / "Élodie Façade"
    for d in ("AppData/Local", "AppData/Roaming", "Start", "Desktop"):
        (home / d).mkdir(parents=True)
    box = home / "Downloads" / "Braise-Windows" / "Braise"
    files = {
        "python/python.exe": b"MZ1",
        "python/pythonw.exe": b"MZ2",
        "app/braise.ico": b"ico",
        "app/braise/__init__.py": b"",
        "lib/a/b.dll": b"x" * 5000,
        "version.txt": b"0.1.0",
        "installer.py": SCRIPT.read_bytes(),
    }
    for name, data in files.items():
        (box / name).parent.mkdir(parents=True, exist_ok=True)
        (box / name).write_bytes(data)
    (box / "fichiers.json").write_text(
        json.dumps({n: (len(d), hashlib.sha256(d).hexdigest()) for n, d in files.items()})
    )
    monkeypatch.setenv("LOCALAPPDATA", str(home / "AppData/Local"))
    monkeypatch.setenv("APPDATA", str(home / "AppData/Roaming"))
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=22631), raising=False)
    registry = Registry()
    monkeypatch.setitem(sys.modules, "winreg", registry)
    spec = importlib.util.spec_from_file_location("installer", SCRIPT)
    setup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(setup)
    p = SimpleNamespace(home=home, box=box, registry=registry, setup=setup, ran=[], said=[], check=0, shell=True)
    p.place = home / "AppData/Local/Programs/Braise"

    def run(args, env=None, **_):
        p.ran.append(args)
        if args[0] == "powershell.exe":
            if not p.shell:
                return SimpleNamespace(returncode=1, stdout="")
            places = {"Programs": home / "Start", "Desktop": home / "Desktop"}
            if env is None:
                return SimpleNamespace(returncode=0, stdout="\n".join(map(str, places.values())) + "\n")
            link = places[env["BRAISE_PLACE"]] / f"{env['BRAISE_NAME']}.lnk"
            link.write_text(f"{env['BRAISE_EXE']}|{env['BRAISE_ARGS']}|{env['BRAISE_ICON']}", "utf-8")
            return SimpleNamespace(returncode=0, stdout=f"{link}\n")
        return SimpleNamespace(returncode=p.check if "braise.check" in args else 0, stdout="")

    monkeypatch.setattr(setup.subprocess, "run", run)
    monkeypatch.setattr(setup.subprocess, "Popen", lambda args, **k: p.ran.append(args))
    p.say = lambda text="", **_: p.said.append(text)
    p.install = lambda: setup.install(box, p.say, lambda _: "")
    return p


def test_a_first_install(pc):
    assert pc.install() == 0
    assert (pc.place / "lib/a/b.dll").stat().st_size == 5000 and not pc.place.with_name("Braise.nouveau").exists()
    assert sorted(f.name for f in (pc.home / "Start").iterdir()) == ["Braise.lnk", "Vérifier Braise.lnk"]
    exe, args, _ = (pc.home / "Desktop/Braise.lnk").read_text("utf-8").split("|")
    assert Path(exe) == pc.place / "python/pythonw.exe" and args == "-m braise" and Path(exe).exists()
    opens = pc.registry[r"Software\Classes\Braise.Projet\shell\open\command"][""]
    assert opens == f'"{exe}" -m braise "%1"'
    assert pc.ran[-1] == [exe, "-m", "braise"] and "Elle est dans le menu Démarrer" in pc.said[-1]


def test_an_update_replaces_everything_and_keeps_the_music(pc):
    pc.install()
    (pc.place / "lib/vieux.dll").write_bytes(b"v")
    song = pc.home / "AppData/Roaming/Braise/session.braise"
    song.parent.mkdir()
    song.write_text("à moi")
    pc.install()
    assert not (pc.place / "lib/vieux.dll").exists() and song.read_text() == "à moi"
    assert [d.name for d in pc.place.parent.iterdir()] == ["Braise"]


def test_it_waits_while_braise_is_open(pc, monkeypatch):
    pc.install()
    answers = iter([True, True, False])
    monkeypatch.setattr(pc.setup, "busy", lambda _: next(answers))
    asked = []
    pc.setup.install(pc.box, pc.say, asked.append)
    assert len(asked) == 2 and "Ferme-la" in asked[0]


@pytest.mark.parametrize("harm", (lambda f: f.unlink(), lambda f: f.write_bytes(b"y" * 5000)))
def test_a_damaged_package_changes_nothing(pc, harm):
    pc.install()
    harm(pc.box / "lib/a/b.dll")
    with pytest.raises(pc.setup.Stop, match=r"b\.dll"):
        pc.install()
    assert (pc.place / "lib/a/b.dll").read_bytes() == b"x" * 5000 and not pc.place.with_name("Braise.nouveau").exists()


def test_what_the_check_says_is_repeated(pc):
    pc.check = 1
    pc.install()
    assert "Une partie ne marche pas" in pc.said[-1] and "-m" in pc.ran[-1]
    pc.check, n = 2, len(pc.ran)
    with pytest.raises(pc.setup.Stop, match="ne pourra pas s'ouvrir"):
        pc.install()
    assert "braise.check" in pc.ran[-1] and len(pc.ran) > n  # Braise n'est pas lancée
    pc.check = 3221225781  # une DLL introuvable : Python lui-même s'est arrêté
    with pytest.raises(pc.setup.Stop):
        pc.install()


def test_without_shortcuts_a_starter_is_left(pc):
    pc.shell = False
    pc.install()
    assert b'pythonw.exe" -m braise\r\n' in (pc.home / "Lancer Braise.cmd").read_bytes()


def test_an_old_windows_is_refused(pc, monkeypatch):
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=17134), raising=False)
    with pytest.raises(pc.setup.Stop, match="1809"):
        pc.install()
    assert not pc.place.exists()


def test_uninstall_leaves_the_music(pc, monkeypatch):
    pc.install()
    (pc.home / "AppData/Local/Braise").mkdir()
    song = pc.home / "AppData/Roaming/Braise/session.braise"
    song.parent.mkdir()
    song.write_text("à moi")
    with pytest.raises(pc.setup.Stop):  # lancé d'ailleurs que du dossier installé : refus
        pc.setup.uninstall(pc.say, lambda _: "o")
    monkeypatch.setattr(pc.setup, "HERE", pc.place.resolve())
    assert pc.setup.uninstall(pc.say, lambda _: "n") == 0 and pc.registry and (pc.home / "Desktop/Braise.lnk").exists()
    assert pc.setup.uninstall(pc.say, lambda _: "o") == 0
    assert not pc.registry and not list((pc.home / "Start").iterdir()) and not list((pc.home / "Desktop").iterdir())
    assert not (pc.home / "AppData/Local/Braise").exists() and song.exists()
    assert "rmdir" in pc.ran[-1] and '"%BRAISE_PLACE%"' in pc.ran[-1]


def test_the_starter_script_is_plain():
    text = (SCRIPT.parent / "Installer Braise.cmd").read_bytes()
    assert text.isascii() and b"python.exe" in text


def test_the_shortcut_identity_has_the_shape_windows_expects():
    import ctypes

    class Value(ctypes.Structure):
        _fields_ = [
            ("kind", ctypes.c_ushort),
            ("_", ctypes.c_ushort * 3),
            ("text", ctypes.c_wchar_p),
            ("__", ctypes.c_void_p),
        ]

    assert ctypes.sizeof(Value) == 24 and Value.text.offset == 8
    from braise.ui import windows

    assert f'APP_ID = "{windows.APP_ID}"' in SCRIPT.read_text("utf-8")


def test_the_antivirus_is_given_time(pc, tmp_path, monkeypatch):
    """Un dossier qu'on vient d'écrire est souvent encore lu quand on veut le renommer."""
    (tmp_path / "neuf").mkdir()
    real, tries = Path.rename, []

    def held(self, to):
        tries.append(to)
        if len(tries) < 3:
            raise PermissionError("lu par un autre programme")
        return real(self, to)

    monkeypatch.setattr(Path, "rename", held)
    monkeypatch.setattr(pc.setup.time, "sleep", lambda _s: None)
    pc.setup.rename(tmp_path / "neuf", tmp_path / "en place")
    assert (tmp_path / "en place").is_dir() and len(tries) == 3
    tries.clear()
    with pytest.raises(PermissionError):
        pc.setup.rename(tmp_path / "en place", tmp_path / "ailleurs", patience=-1)
