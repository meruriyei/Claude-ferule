"""What differs between macOS, Linux and Windows."""
import os
import re
import shutil
import subprocess
import tempfile
import time

WINDOWS = os.name == "nt"
QUIET = {"creationflags": 0x08000000} if WINDOWS else {}  # no console window


def lock(file, wait=0.0):
    """Take the exclusive lock of an open file; False if another process keeps it longer than wait seconds."""
    end = time.time() + wait
    while True:
        try:
            if WINDOWS:
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.time() > end:
                return False
            time.sleep(0.01)


def unlock(file):
    if WINDOWS:
        import msvcrt
        try:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    file.close()


def _patient(action):
    """On Windows a file that another process has open cannot be replaced or read for a moment."""
    for n in range(100):
        try:
            return action()
        except PermissionError:
            if not WINDOWS or n == 99:
                raise
            time.sleep(0.01)


def replace(src, dst):
    _patient(lambda: os.replace(src, dst))


def read(path):
    def action():
        with open(path, encoding="utf-8") as f:
            return f.read()
    return _patient(action)


def alive(pid):
    if WINDOWS:  # os.kill(pid, 0) would interrupt it
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.WaitForSingleObject.argtypes = k.CloseHandle.argtypes = None
        handle = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return ctypes.get_last_error() == 5  # it exists and is not ours
        try:
            return k.WaitForSingleObject(wintypes.HANDLE(handle), 0) == 0x102  # still running
        finally:
            k.CloseHandle(wintypes.HANDLE(handle))
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def background(args):
    """Start a program that outlives this one."""
    more = {"creationflags": 0x08000000 | 0x00000200} if WINDOWS else {"start_new_session": True}
    return subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **more)


def native(word):
    """A path as Git Bash writes it (/c/work, /tmp) in the form Python understands."""
    if WINDOWS:
        m = re.match(r"/([A-Za-z])(?=/|$)", word)
        if m:
            return m.group(1).upper() + ":" + (word[2:] or "/")
        if re.match(r"/tmp(?=/|$)", word):
            return tempfile.gettempdir() + word[4:]
    return word


def slashes(path):
    """For patterns and for commands that a shell will read."""
    return path.replace("\\", "/") if WINDOWS else path


def mentions(text, path):
    """Is this path written in a script, whichever way its separators are written?"""
    if WINDOWS:
        text, path = (re.sub(r"[\\/]+", "/", x).lower() for x in (text, path))
    return path in text


def below(folder, path):
    """Where the copy of an absolute path stands in a folder of copies."""
    return folder + (re.sub(r"^([A-Za-z]):", r"\\\1", path) if WINDOWS else path)


def nice():
    if hasattr(os, "nice"):
        os.nice(10)
    elif WINDOWS:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)  # below normal


def tool(name):
    """A Unix program: on Windows the one that comes with Git, not Microsoft's of the same name."""
    git = WINDOWS and shutil.which("git")
    if git:
        for folder in (os.path.join(git, "..", ".."), os.path.join(git, "..", "..", "..")):
            path = os.path.normpath(os.path.join(folder, "usr", "bin", name + ".exe"))
            if os.path.exists(path):
                return path
    return name


def changed_at(info):
    """When content or place last changed. st_ctime is the time of creation on Windows."""
    return max(info.st_ctime, info.st_mtime) if WINDOWS else info.st_ctime
