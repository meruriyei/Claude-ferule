"""Copies of files that git cannot bring back: before a command replaces or deletes them, and a baseline per project.

Clones (APFS clonefile, Linux FICLONE) take no space until the original changes."""
import ctypes
import filecmp
import hashlib
import json
import marshal
import os
import re
import shutil
import stat
import sys
import tempfile
import time

from gitrules import BUILD, JUNK, Finding, copy_args, flags, rm_targets
from snapshot import git, out, q, status, zlist
import system

COPY_LIMIT = 200 << 20   # per file, when the file system cannot clone
BASE_FILE = 50 << 20     # per file, for the baseline
PLAIN_FILE = 10 << 20    # the same where the file system cannot clone, so that every copy takes space
PLAIN_TOTAL = 300 << 20  # and all of them together; the older versions may take as much again
WALK_LIMIT = 20000
KEEP_DAYS = 14
LATEX = re.compile(r"\.(log|out|toc|lof|lot|bbl|bcf|run\.xml|nav|snm|vrb|xdv|aux|synctex\.gz)$")
PASSING = re.compile(r"(^|/)(~\$|\.~lock|\.#)|\.(lock|pid|tmp|swp|swo|part|crdownload)$|-(journal|wal|shm)$|~$")
SKIP_DIRS = (BUILD - {"out"}) | {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".ipynb_checkpoints"}


def in_temp(path):
    roots = {os.path.realpath(p) for p in ("/tmp", "/var/tmp", "/var/folders", tempfile.gettempdir())}
    return any((os.path.realpath(path) + os.sep).startswith(r + os.sep) for r in roots)


def disposable(path, root):
    """Caches, build products and lock files, judged by their place below the project root."""
    root = os.path.realpath(root) + os.sep
    r = system.slashes(path[len(root):] if path.startswith(root) else path)
    if JUNK.search(r) or PASSING.search(r) or SKIP_DIRS & set(r.split("/")[:-1]):
        return True
    return bool(LATEX.search(r)) and os.path.exists(LATEX.sub("", path) + ".tex")


def clone(src, dst):
    """Copy-on-write copy. False if this file system cannot do it."""
    made = False
    try:
        if sys.platform == "darwin":
            lib = ctypes.CDLL("/usr/lib/libSystem.dylib", use_errno=True)
            return lib.clonefile(os.fsencode(src), os.fsencode(dst), 3) == 0  # NOFOLLOW | NOOWNERCOPY
        import fcntl
        with open(src, "rb") as a, open(dst, "xb") as b:
            made = True
            fcntl.ioctl(b.fileno(), 0x40049409, a.fileno())
        shutil.copystat(src, dst)
        return True
    except (OSError, AttributeError, ImportError):
        if made:
            os.unlink(dst)
        return False


def save(files, store_dir):
    """Copy files to store_dir/<absolute path>. Returns the ones that could not be saved."""
    failed = []
    for path in files:
        dst = system.below(store_dir, path)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            info = os.lstat(path)
            if stat.S_ISLNK(info.st_mode):
                os.symlink(os.readlink(path), dst)
            elif not stat.S_ISREG(info.st_mode):
                continue
            elif not clone(path, dst):
                if info.st_size > COPY_LIMIT:
                    failed.append(path)
                    continue
                shutil.copy2(path, dst)
            if not stat.S_ISLNK(info.st_mode) and os.path.getsize(dst) != info.st_size:
                failed.append(path)
        except OSError:
            failed.append(path)
    return failed


# ---- what a command would replace or delete -------------------------------------------------------------------

def _walk(top, limit=WALK_LIMIT):
    """(files, .git directories) below a directory, without caches and build products."""
    files, gits = [], []
    for base, dirs, names in os.walk(top):
        if ".git" in dirs:
            gits.append(os.path.join(base, ".git"))
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        links = [d for d in dirs if os.path.islink(os.path.join(base, d))]
        files += [os.path.join(base, n) for n in names + links]
        if len(files) > limit:
            break
    return files, gits


def _committed(target):
    """Files at or below target whose current content git has."""
    folder = target if os.path.isdir(target) and not os.path.islink(target) else os.path.dirname(target)
    top = out(folder, "rev-parse", "--show-toplevel") if os.path.isdir(folder) else None
    if not top:
        return set()
    names = zlist(git(top, "ls-files", "-z", "--", target, literal=True)[1])
    changed = {p for xy, p in status(top, [":(literal)" + target]) if xy[1] in "MTUA?"}
    return {os.path.normpath(os.path.join(top, n)) for n in names if n not in changed}


def unpushed(repo):
    return int(out(repo, "rev-list", "--count", "--branches", "--tags", "HEAD", "--not", "--remotes") or 0)


def _real(path):
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def _same(a, b):
    try:
        return os.path.samefile(a, b) or os.path.getsize(a) == os.path.getsize(b) <= BASE_FILE and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _copy_pairs(cmd):
    """[(source, existing file it would replace)] and [files rsync --delete would remove]."""
    f = flags(cmd.argv[1:], "t")
    args = copy_args(cmd, ("-e", "--exclude", "--include", "--exclude-from", "-f", "--filter") if cmd.prog == "rsync" else ())
    if len(args) < 2 or f & {"-n", "--no-clobber", "--dry-run", "--ignore-existing"} or cmd.prog == "rsync" and ":" in args[-1]:
        return [], []
    dest = (cmd.paths(args[-1:]) or [None])[0]
    if not dest:
        return [], []
    pairs, extra = [], []
    for word in args[:-1]:
        for src in cmd.paths([word]):
            inner = os.path.join(dest, os.path.basename(src))
            if not os.path.isdir(src):
                pairs.append((src, inner if os.path.isdir(dest) or args[-1].endswith("/") else dest))
                continue
            if cmd.prog == "mv":
                continue
            inside = word.endswith("/.") or word.endswith("/") and (cmd.prog == "rsync" or sys.platform == "darwin")  # GNU cp ignores the slash
            into = dest if cmd.prog == "ditto" or inside or not os.path.isdir(dest) else inner
            files = _walk(src)[0]
            pairs += [(p, into + p[len(src):]) for p in files]
            if cmd.prog == "rsync" and any(x.startswith("--delete") or x == "--del" for x in f) and os.path.isdir(into):
                kept = {into + p[len(src):] for p in files}
                extra += [p for p in _walk(into)[0] if p not in kept]
    return [(s, d) for s, d in pairs if os.path.isfile(d) and not _same(s, d)], extra


def losses(cmds, written, root, made, extra_items=()):
    """What git could not bring back: [(label, target, files, stop)]. made(path) is "own" for a file created in this
    session and unchanged since, "changed" for one changed since, else None."""
    found, kept = list(extra_items), set()
    for cmd in cmds:
        items = []
        for target in rm_targets(cmd):
            target = _real(target)
            if os.path.basename(target) in SKIP_DIRS - {".git"}:
                continue
            if os.path.isdir(target) and not os.path.islink(target):
                files, gits = ([], [target]) if os.path.basename(target) == ".git" else _walk(target)
                items.append((cmd.prog + " -r", target, files, gits, True))
            else:
                items.append((cmd.prog, target, [target], [], True))
        if cmd.prog in ("mv", "cp", "rsync", "ditto"):
            pairs, extra = _copy_pairs(cmd)
            items += [(cmd.prog + " over an existing file", _real(d), [_real(d)], [], True) for _, d in pairs if d not in kept][:500]
            if extra:
                items.append(("rsync --delete", os.path.commonpath(extra), extra, [], True))
            kept |= set(cmd.paths([a for a in cmd.argv[1:-1] if not a.startswith("-")]))
        else:
            replaced = [p for op, w in cmd.writes if op == ">" for p in cmd.paths([w])]
            if cmd.prog in ("truncate", "shred", "dd") or cmd.prog == "tee" and "-a" not in cmd.argv:
                replaced += written(cmd)
            items += [("overwriting", _real(p), [_real(p)], [], False) for p in replaced if os.path.isfile(p) and p not in kept]
        found += items
    result, done = [], set()
    for label, target, files, gits, stop in found:
        if in_temp(target) or target in done:
            continue
        done.add(target)
        files = [f for f in files if not disposable(f, root) and (os.path.islink(f) or os.path.isfile(f) and os.path.getsize(f))]
        safe = _committed(target) if files else set()
        kinds = {f: made(f) for f in files if f not in safe}
        files = [f for f, kind in kinds.items() if kind != "own"]
        stop = stop and any(kinds[f] is None for f in files)
        for g in gits:
            if files or unpushed(os.path.dirname(g)):
                files += [os.path.join(b, n) for b, _, names in os.walk(g) for n in names]
                stop = True
        if files:
            result.append((label, target, files, stop))
    return result


def protect(items, store_dir, show):
    """Back up and describe the losses: one finding for what is stopped, one for what is only saved."""
    findings = []
    for stop in (True, False):
        group = [i for i in items if i[3] == stop]
        if not group:
            continue
        base = os.path.join(store_dir, time.strftime("%Y%m%d-%H%M%S-") + "%06d" % (time.time() * 1e6 % 1e6))
        files = [f for i in group for f in i[2]]
        unsaved = save(files, base)
        restore = []
        for _, target, saved, _ in group:
            if os.path.isdir(target) and not os.path.islink(target):
                restore.append("mkdir -p %s && cp -pR %s/. %s/" % (q(target), q(system.below(base, target)), q(target)))
            elif target not in unsaved:
                restore.append("cp -pR %s %s" % (q(system.below(base, target)), q(target)))
        names = [show(f) for f in files]
        listed = ", ".join(names[:5]) + (" and %d more" % (len(names) - 5) if len(names) > 5 else "")
        note = "Copies are in %s. Restore with:\n  %s" % (base, "\n  ".join(restore[:20])) if restore else ""
        if len(restore) > 20:
            note += "\n  (%d more in the same directory)" % (len(restore) - 20)
        if any(len(i[2]) > WALK_LIMIT for i in group):
            note += "\nThe directory is very large: only the first %d files were copied." % WALK_LIMIT
        if unsaved:
            note += "\nNOT saved (too large to copy, or unreadable): " + ", ".join(show(u) for u in unsaved[:5])
        labels = ", ".join(sorted({i[0] for i in group}))
        f = Finding("lost-work", "%s · %s" % (labels, listed), "This would destroy existing content that git does not have (%s): %s. "
                    "Check what is there first. Use a new name or a separate directory, or ask the user." % (labels, listed), note.strip(),
                    {"ref": base, "top": "", "restore": restore, "unsaved": [show(u) for u in unsaved], "files": len(files)})
        f.quiet = not stop
        findings.append(f)
    return findings


# ---- baseline: one clone per project, refreshed when a session starts -----------------------------------------

def base_dir(data, root):
    return os.path.join(data, "shadow", "base-" + hashlib.sha1(os.fsencode(os.path.realpath(root))).hexdigest()[:12])


def too_broad(root):
    home = os.path.realpath(os.path.expanduser("~"))
    root = os.path.realpath(root)
    return home == root or home.startswith(root.rstrip(os.sep) + os.sep) or root == os.path.dirname(root)


def _load(path, default):
    try:
        with open(path, "rb") as f:
            return marshal.load(f)
    except (OSError, ValueError, EOFError, TypeError):
        return default


def _store(path, value):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "wb") as f:
        marshal.dump(value, f)
    system.replace(tmp, path)


def can_clone(sample, folder):
    probe = os.path.join(folder, "probe.%d" % os.getpid())
    try:
        return clone(sample, probe)
    finally:
        if os.path.lexists(probe):
            os.unlink(probe)


def trim(folder, limit):
    """Delete the oldest sets of replaced versions until the rest fits."""
    sets = sorted(os.listdir(folder), reverse=True) if os.path.isdir(folder) else []
    total = 0
    for name in sets:
        path = os.path.join(folder, name)
        total += sum(os.lstat(os.path.join(b, f)).st_size for b, _, fs in os.walk(path) for f in fs)
        if total > limit:
            shutil.rmtree(path, ignore_errors=True)


def refresh_baseline(data, root, important):
    """Runs in the background. Clones new and changed files; replaced and deleted versions are kept for two weeks."""
    prune(os.path.join(data, "shadow"))
    root, base = os.path.realpath(root), base_dir(data, root)
    os.makedirs(os.path.join(base, "files"), exist_ok=True)
    lock = open(os.path.join(base, "lock"), "w")
    if not system.lock(lock):
        return lock.close()
    system.nice()
    manifest, now, left_out = _load(os.path.join(base, "manifest"), {}), {}, 0
    attic, plain, used = os.path.join(base, "old", time.strftime("%Y%m%d-%H%M%S")), False, 0
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            path = os.path.join(folder, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            offline = getattr(info, "st_flags", 0) & 0x40000000  # evicted from iCloud; touching it would download it
            if stat.S_ISREG(info.st_mode) and info.st_size and not offline and info.st_size <= BASE_FILE:
                now[os.path.relpath(path, root)] = (info.st_size, info.st_mtime_ns)
            elif stat.S_ISREG(info.st_mode) and info.st_size:
                left_out += 1
    if len(now) > 100000:
        kept = {r: m for r, m in now.items() if important(r)}
        left_out, now = left_out + len(now) - len(kept), kept

    def retire(r):
        src, dst = os.path.join(base, "files", r), os.path.join(attic, r)
        if os.path.lexists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.replace(src, dst)

    def report(done):
        with open(os.path.join(base, "status.json"), "w") as f:
            json.dump({"root": root, "done": done, "files": len(manifest), "left_out": left_out, "time": time.time()}, f)
    report(False)
    for r in [r for r in manifest if r not in now]:
        retire(r)
        del manifest[r]
    order = list(now.items())
    if order and not can_clone(os.path.join(root, order[0][0]), base):
        plain, used = True, sum(m[0] for m in manifest.values())
        order.sort(key=lambda x: (not important(x[0]), x[1][0]))
        trim(os.path.join(base, "old"), PLAIN_TOTAL)
    for n, (r, meta) in enumerate(order):
        if manifest.get(r, (0, 0, 0))[:2] == meta:
            continue
        retire(r)
        used -= manifest.pop(r, (0,))[0]
        dst = os.path.join(base, "files", r)
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if plain and (meta[0] > PLAIN_FILE or used + meta[0] > PLAIN_TOTAL):
                left_out += 1
            elif plain:
                shutil.copy2(os.path.join(root, r), dst)
                manifest[r], used = meta + (time.time(),), used + meta[0]
            elif clone(os.path.join(root, r), dst):
                manifest[r] = meta + (time.time(),)
            elif os.path.exists(os.path.join(root, r)):
                left_out += 1
        except OSError:
            left_out += 1
        if n % 5000 == 4999:
            _store(os.path.join(base, "manifest"), manifest)
    _store(os.path.join(base, "manifest"), manifest)
    report(True)
    system.unlock(lock)


def prune(shadow):
    """Drop copies older than KEEP_DAYS."""
    limit = time.time() - KEEP_DAYS * 86400
    names = [os.path.join(shadow, n) for n in (os.listdir(shadow) if os.path.isdir(shadow) else [])]
    old = [os.path.join(n, "old", x) for n in names if os.path.isdir(os.path.join(n, "old")) for x in os.listdir(os.path.join(n, "old"))]
    for path in [n for n in names if not os.path.basename(n).startswith("base-")] + old:
        try:
            if os.path.getmtime(path) < limit:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:  # another session was faster
            pass


def find_copies(data, root, wanted):
    """{relative path: (copy, time it was taken)} for lost files."""
    base = base_dir(data, root)
    manifest = _load(os.path.join(base, "manifest"), {})
    olds = sorted(os.listdir(os.path.join(base, "old")), reverse=True) if os.path.isdir(os.path.join(base, "old")) else []
    found = {}
    for r in wanted:
        for path in [os.path.join(base, "files", r)] + [os.path.join(base, "old", o, r) for o in olds]:
            if os.path.isfile(path):
                taken = manifest[r][2] if r in manifest else os.stat(path).st_mtime
                found[r] = (path, time.strftime("%Y-%m-%d %H:%M", time.localtime(taken)))
                break
    return found
