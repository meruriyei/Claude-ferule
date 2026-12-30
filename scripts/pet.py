#!/usr/bin/env python3
"""Put her on the desktop (macOS): click to whip, drag to move, right-click for the menu.

    pet.py            start, and come back with every session until sent away from the menu
    pet.py --back     start only if she was not sent away
"""
import fcntl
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
import whip     # noqa: E402

ROOT = os.path.dirname(whip.WEB)
SOURCE = os.path.join(ROOT, "pet", "pet.swift")
SENT_AWAY = 10


def home():
    path = os.path.join(store.data_dir(), "pet")
    os.makedirs(path, exist_ok=True)
    return path


def built():
    """The window program, compiled once per version of its source. Its file name never changes: macOS keeps her settings under it."""
    with open(SOURCE, "rb") as f:
        folder = hashlib.sha256(f.read()).hexdigest()[:12]
    path = os.path.join(home(), folder, "ferule-desk")
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new = "%s.%d.new" % (path, os.getpid())
        p = subprocess.run(["xcrun", "swiftc", "-O", "-o", new, SOURCE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if p.returncode:
            sys.exit("ferule: the pet did not compile. It needs Apple's command line tools (xcode-select --install).\n" + p.stdout.decode()[-1500:])
        os.replace(new, path)
        for old in os.listdir(home()):
            if re.fullmatch(r"[0-9a-f]{12}", old) and old != folder:
                shutil.rmtree(os.path.join(home(), old), ignore_errors=True)
            elif re.fullmatch(r"ferule-pet-[0-9a-f]{12}", old):
                os.remove(os.path.join(home(), old))
    return path


def alone():
    """The lock that makes her the only one, or None."""
    lock = open(os.path.join(home(), "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lock
    except OSError:
        lock.close()
        return None


def run(program):
    lock = alone()
    if not lock:
        return
    server, url = whip.serve(8378)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if subprocess.run([program, url, os.path.join(whip.WEB, "img", "icon.png"), os.path.join(store.data_dir(), "off")]).returncode == SENT_AWAY:
        os.remove(os.path.join(home(), "on"))
    lock.close()


def main():
    if sys.platform != "darwin":
        sys.exit("ferule: the pet needs macOS.")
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
    lock.close()
    program = built()
    open(flag, "w").close()
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--run", program], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return print("ferule: here she is.")


if __name__ == "__main__":
    main()
