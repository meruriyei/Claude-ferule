#!/usr/bin/env python3
"""Put her on the desktop (macOS, Windows): click to whip, drag to move, right-click for the menu.

    pet.py            start, and come back with every session until sent away from the menu
    pet.py --back     start only if she was not sent away
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import store    # noqa: E402
import system   # noqa: E402
import whip     # noqa: E402

ROOT = os.path.dirname(whip.WEB)
SOURCE = os.path.join(ROOT, "pet", "pet.cs" if system.WINDOWS else "pet.swift")
SENT_AWAY = 10


def home():
    path = os.path.join(store.data_dir(), "pet")
    os.makedirs(path, exist_ok=True)
    return path


def compiler(out):
    if not system.WINDOWS:
        return ["xcrun", "swiftc", "-O", "-o", out, SOURCE]
    net = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Microsoft.NET")     # part of Windows
    folder = next((f for f in (os.path.join(net, x, "v4.0.30319") for x in ("Framework64", "Framework")) if os.path.exists(os.path.join(f, "csc.exe"))), net)
    parts = ["WPF\\PresentationCore", "WPF\\PresentationFramework", "WPF\\WindowsBase", "System.Xaml", "System.Core", "System.Web.Extensions", "System.Windows.Forms", "System.Drawing"]
    return [os.path.join(folder, "csc.exe"), "/nologo", "/optimize+", "/target:winexe", "/codepage:65001", "/utf8output", "/out:" + out] + \
        ["/r:" + os.path.join(folder, x + ".dll") for x in parts] + [SOURCE]


NEEDS = "the .NET Framework 4.8 that comes with Windows" if system.WINDOWS else "Apple's command line tools (xcode-select --install)"


def built():
    """The window program, compiled once per version of its source. Its file name never changes: macOS keeps her settings under it."""
    with open(SOURCE, "rb") as f:
        folder = hashlib.sha256(f.read()).hexdigest()[:12]
    path = os.path.join(home(), folder, "ferule-desk" + (".exe" if system.WINDOWS else ""))
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new = "%s.%d.new" % (path, os.getpid())
        try:
            p = subprocess.run(compiler(new), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **system.QUIET)
            failed, said = p.returncode, p.stdout.decode("utf-8", "replace")
        except OSError as e:
            failed, said = True, str(e)
        if failed:
            sys.exit("ferule: the pet did not compile. It needs %s.\n%s" % (NEEDS, said[-1500:]))
        system.replace(new, path)
        for old in os.listdir(home()):
            if re.fullmatch(r"[0-9a-f]{12}", old) and old != folder:
                shutil.rmtree(os.path.join(home(), old), ignore_errors=True)
            elif re.fullmatch(r"ferule-pet-[0-9a-f]{12}", old):
                os.remove(os.path.join(home(), old))
    return path


def alone():
    """The lock that makes her the only one, or None."""
    lock = open(os.path.join(home(), "lock"), "w")
    if system.lock(lock):
        return lock
    lock.close()
    return None


def run(program):
    lock = alone()
    if not lock:
        return
    server, url = whip.serve(8378)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    off = os.path.join(store.data_dir(), "off")
    given = [whip.WEB, off, os.path.join(home(), "settings.json")] if system.WINDOWS else [os.path.join(whip.WEB, "img", "icon.png"), off]
    if subprocess.run([program, url] + given).returncode == SENT_AWAY:
        os.remove(os.path.join(home(), "on"))
    system.unlock(lock)


def main():
    if sys.platform not in ("darwin", "win32"):
        sys.exit("ferule: the pet needs macOS or Windows.")
    dirs = sorted(whip.data_dirs(), key=os.path.getmtime)
    os.environ.setdefault("CLAUDE_PLUGIN_DATA", dirs[-1] if dirs else store.data_dir())     # by hand: where the plugin keeps its records
    flag = os.path.join(home(), "on")
    if sys.argv[1:2] == ["--run"]:
        return run(sys.argv[2])
    if sys.argv[1:2] == ["--back"] and not os.path.exists(flag):
        return None
    lock = alone()
    if not lock:
        return print("ferule: she is here already.")
    system.unlock(lock)
    program = built()
    open(flag, "w").close()
    system.background([sys.executable, os.path.abspath(__file__), "--run", program])
    return print("ferule: here she is.")


if __name__ == "__main__":
    main()
