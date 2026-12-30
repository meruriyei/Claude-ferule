"""Save a repository's uncommitted state under refs/ferule/ without touching the work tree, index or stash.

File contents are stored as raw bytes (no clean filters, no line-ending conversion), then checked."""
import os
import shlex
import shutil
import stat
import subprocess
import tempfile
import time

import system

MAX_TOTAL = 1 << 30  # bytes; anything beyond is reported as not saved


def git(cwd, *args, stdin=None, env=None, literal=False):
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    clean.update(GIT_OPTIONAL_LOCKS="0", LC_ALL="C", GIT_TERMINAL_PROMPT="0", **(env or {}))
    cmd = ["git"] + (["--literal-pathspecs"] if literal else [])
    cmd += ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-C", cwd]
    p = subprocess.run(cmd + list(args), input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=clean, timeout=100, **system.QUIET)
    return p.returncode, p.stdout


def out(cwd, *args, **kw):
    code, data = git(cwd, *args, **kw)
    text = os.fsdecode(data).strip() if code == 0 else None
    return os.path.normpath(text) if text and "--show-toplevel" in args else text


def must(cwd, *args, **kw):
    code, data = git(cwd, *args, **kw)
    if code:
        raise RuntimeError("git %s failed" % args[0])
    return data


def zlist(data):
    return [os.fsdecode(x) for x in data.split(b"\0") if x]


def status(top, paths=(), cwd=None):
    """[(XY, path relative to top)] of everything that differs from HEAD, untracked files included."""
    args = ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", "--ignore-submodules=dirty"]
    code, data = git(cwd or top, *(args + (["--"] + list(paths) if paths else [])))
    return [(e[:2], e[3:]) for e in zlist(data)] if code == 0 else []


def _write_blobs(top, paths):
    """Hash raw contents into the object store. Returns {path: (mode, oid)}."""
    entries, plain = {}, []
    for path in paths:
        full = os.path.join(top, path)
        mode = os.lstat(full).st_mode
        if stat.S_ISLNK(mode):
            oid = must(top, "hash-object", "-w", "--stdin", stdin=os.fsencode(os.readlink(full)))
            entries[path] = ("120000", oid.decode().strip())
        elif stat.S_ISREG(mode):
            bits = "100755" if mode & 0o100 else "100644"
            if "\n" in path or path.startswith('"'):
                oid = must(top, "hash-object", "-w", "--no-filters", "--", full)
                entries[path] = (bits, oid.decode().strip())
            else:
                plain.append((path, bits))
    if plain:
        # Absolute paths: relative ones would be resolved against the hook's own directory on some git versions.
        names = b"".join(os.fsencode(os.path.join(top, p)) + b"\n" for p, _ in plain)
        oids = must(top, "hash-object", "-w", "--no-filters", "--stdin-paths", stdin=names).decode().split()
        if len(oids) != len(plain):
            raise RuntimeError("git hash-object returned an unexpected number of ids")
        entries.update((p, (bits, oid)) for (p, bits), oid in zip(plain, oids))
    return entries


def _new_ref(top, commit, suffix=""):
    base = "refs/ferule/" + time.strftime("%Y%m%d-%H%M%S") + suffix
    for n in range(100):
        ref = base + ("-%d" % n if n else "")
        if git(top, "update-ref", ref, commit, "0" * len(commit))[0] == 0:
            return ref
    raise RuntimeError("could not create a snapshot ref")


def take(top, label, first=()):
    """Snapshot the work tree. `first` lists the files at risk (relative to top)."""
    changed = [(xy, p) for xy, p in status(top)]
    present, missing, unsaved, total = [], [], [], 0
    rank = set(first)
    for path in sorted({p for _, p in changed} | rank, key=lambda p: (p not in rank, p)):
        full = os.path.join(top, path)
        try:
            info = os.lstat(full)
        except OSError:
            missing.append(path)
            continue
        if stat.S_ISDIR(info.st_mode):  # nested repository or submodule
            if path.endswith("/"):
                unsaved.append(path)
            continue
        total += info.st_size
        if total > MAX_TOTAL or not (stat.S_ISLNK(info.st_mode) or os.access(full, os.R_OK)):
            total -= info.st_size
            unsaved.append(path)
        else:
            present.append(path)
    head = out(top, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    tmp = tempfile.mkdtemp(prefix="ferule-")
    who = {k: v for r in ("AUTHOR", "COMMITTER") for k, v in
           (("GIT_%s_NAME" % r, "ferule"), ("GIT_%s_EMAIL" % r, "ferule@localhost"))}
    try:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        must(top, "read-tree", *([head] if head else ["--empty"]), env=env)
        blobs = _write_blobs(top, present)
        size = len(next(iter(blobs.values()))[1]) if blobs else len(head or "") or 40
        gone = b"".join(b"0 " + b"0" * size + b"\t" + os.fsencode(p) + b"\0" for p in missing)
        lines = b"".join(("%s %s 0\t" % v).encode() + os.fsencode(p) + b"\0" for p, v in blobs.items())
        if gone:
            must(top, "update-index", "-z", "--index-info", stdin=gone, env=env)
        if lines:
            must(top, "update-index", "-z", "--index-info", stdin=lines, env=env)
        tree = must(top, "write-tree", env=env).decode().strip()
        parents, staged = ([head] if head else []), None
        index = os.path.join(top, out(top, "rev-parse", "--git-path", "index") or "")
        if os.path.isfile(index) and any(xy[0] not in " ?" for xy, _ in changed):
            env2 = {"GIT_INDEX_FILE": os.path.join(tmp, "index2")}
            shutil.copyfile(index, env2["GIT_INDEX_FILE"])
            code, data = git(top, "write-tree", env=env2)  # fails while a merge is unresolved: no staged copy then
            if code == 0 and data.decode().strip() != tree:
                args = ["commit-tree", data.decode().strip(), "-m", "ferule: staged content"]
                staged = must(top, *(args + (["-p", head] if head else [])), env=who).decode().strip()
                parents.append(staged)
        last = (out(top, "for-each-ref", "--sort=-refname", "--count=1",
                    "--format=%(refname) %(objectname)", "refs/ferule/") or "").split()
        ref = None
        if last and out(top, "rev-parse", last[1] + "^{tree}") == tree:
            old = (out(top, "rev-list", "--parents", "-n1", last[1]) or "").split()[1:]
            trees = [out(top, "rev-parse", c + "^{tree}") for c in old]
            if trees == [out(top, "rev-parse", c + "^{tree}") for c in parents] and old[:1] == parents[:1]:
                ref = last[0]  # nothing changed since the last snapshot
        if not ref:
            args = ["commit-tree", tree, "-m", "ferule snapshot before: " + label]
            for parent in parents:
                args += ["-p", parent]
            ref = _new_ref(top, must(top, *args, env=who).decode().strip())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    stored = {}
    for line in zlist(must(top, "ls-tree", "-r", "-z", ref)):
        meta, path = line.split("\t", 1)
        stored[path] = meta.split()[2]
    unsaved += [p for p, (_, oid) in blobs.items() if stored.get(p) != oid]
    snap = {"ref": ref, "top": top, "files": len(blobs), "unsaved": unsaved}
    snap["restore"] = _commands(top, ref, [p for p in first if p in blobs or p in missing], blobs, staged, bool(head))
    return snap


def q(path):
    """Shell quoting that stays on one line even for a name with control characters."""
    path = system.slashes(path)
    if any(ord(c) < 32 or 0xDC80 <= ord(c) <= 0xDCFF for c in path):
        return "$'%s'" % "".join("\\x%02x" % b if b < 32 or b > 126 or chr(b) in "\\'" else chr(b) for b in os.fsencode(path))
    return shlex.quote(path)


def _commands(top, ref, files, blobs, staged, has_head):
    base = "git -C " + q(top)
    if 0 < len(files) <= 5:
        literal = any(c in p for p in files for c in "*?[\\") or any(p.startswith(":") for p in files)
        base2 = "git --literal-pathspecs -C " + q(top) if literal else base
        cmds = [base2 + " restore --source=%s --worktree -- %s" % (ref, " ".join(map(q, files)))]
    else:
        cmds = [base + " restore --source=%s --worktree -- ." % ref]
    if staged:
        cmds.append(base + " restore --source=%s^%d --staged -- ." % (ref, 2 if has_head else 1))
    for path in altered_on_checkout(top, ref, {p: b for p, b in blobs.items() if not 0 < len(files) <= 5 or p in files}):
        cmds.append(base + " cat-file blob %s > %s" % (blobs[path][1], q(os.path.join(top, path))))
    return cmds


def altered_on_checkout(top, ref, blobs):
    """Files that git's own filters (eol, ident, encoding) would change when restoring; these need cat-file."""
    names = [p for p, (mode, _) in blobs.items() if mode != "120000"]
    if not names:
        return []
    data = must(top, "check-attr", "-z", "--stdin", "text", "eol", "ident", "filter", "working-tree-encoding",
                stdin=b"".join(os.fsencode(p) + b"\0" for p in names))
    fields = zlist(data)
    marked = {fields[i] for i in range(0, len(fields) - 2, 3) if fields[i + 2] not in ("unspecified", "unset")}
    if out(top, "config", "core.autocrlf") not in (None, "", "false"):
        marked = set(names)
    changed = []
    for path in sorted(marked)[:200]:
        code, data = git(top, "cat-file", "--filters", ref + ":" + path)
        with open(os.path.join(top, path), "rb") as f:
            if code or f.read() != data:
                changed.append(path)
    return changed


def keep_commit(top, commit, suffix, command):
    """Point a snapshot ref at an existing commit (a stash entry or a branch tip)."""
    ref = _new_ref(top, commit, suffix)
    return {"ref": ref, "top": top, "files": 0, "unsaved": [],
            "restore": ["git -C %s %s" % (shlex.quote(top), command.format(ref=ref))]}
