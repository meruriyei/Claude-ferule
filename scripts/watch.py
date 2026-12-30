"""Code changed by a shell command or a script: what did it say before? And who else uses the function that changed?"""
import ast
import hashlib
import os
import re
import time

import rules
import shadow

LIMIT = 1 << 20
NAME = re.compile(r"[^\s'\"`,;:()<>|=\[\]{}]+\.\w{1,5}\b")


def _read(path):
    try:
        if os.path.getsize(path) > LIMIT:
            return None
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def mentioned(cmds, root):
    """Existing code files the commands name, as arguments or inside an inline script."""
    found = {}
    for cmd in cmds:
        if not cmd.argv or rules.only_reads(cmd):
            continue
        script = " ".join([cmd.body or ""] + [a for a in cmd.argv[1:] if "\n" in a or "(" in a])
        words = [a for a in cmd.argv[1:] if len(a) < 400] + [w for _, w in cmd.writes] + [cmd.path(w) or "" for w in set(NAME.findall(script))]
        for path in cmd.paths(words) + [os.path.join(root, w) for w in set(NAME.findall(script)) if not w.startswith("/")]:
            if os.path.splitext(path)[1].lower() in rules.CODE_EXT and path not in found and len(found) < 200 and os.path.isfile(path):
                found[path] = True
    return list(found)


def keep(store, paths):
    """Remember what these files say now."""
    folder = store.file("before")
    os.makedirs(folder, exist_ok=True)
    with open(store.file("watch.lock"), "w") as lock:  # hooks run in parallel
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        _keep(store, folder, paths)


def _keep(store, folder, paths):
    index = shadow._load(store.file("watch"), {})
    for path in map(shadow._real, paths):
        try:
            info = os.stat(path)
        except OSError:
            continue
        if index.get(path, [0, 0])[:2] == [info.st_size, info.st_mtime_ns]:
            continue
        text = _read(path)
        if text is None:
            continue
        name = hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:12] + "-" + os.path.basename(path)
        if not os.path.exists(os.path.join(folder, name)):
            with open(os.path.join(folder, name), "w", encoding="utf-8", errors="replace") as f:
                f.write(text)
        index[path] = [info.st_size, info.st_mtime_ns, name]
    shadow._store(store.file("watch"), index)


def before(store, path, meta=None):
    """(text, copy) of the file as last kept; with meta (size, mtime_ns), only if that is the version kept."""
    kept = shadow._load(store.file("watch"), {}).get(shadow._real(path))
    if not kept or meta and tuple(kept[:2]) != tuple(meta):
        return None, None
    copy = os.path.join(store.file("before"), kept[2])
    return _read(copy), copy


# ---- functions that others use --------------------------------------------------------------------------------

DEF = re.compile(r"^[ \t]*(?:export\s+(?:default\s+)?)?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:local\s+)?"
                 r"(?:function\s+(?:\w+[.:])?(\w+)|fn\s+(\w+)|func\s+(?:\([^)]*\)\s*)?(\w+)|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)\n]*\)|\w+)\s*=>)", re.M)
FAMILY = [{".py"}, {".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}, {".c", ".cc", ".cpp", ".h", ".hpp", ".m"}]
COMMON = {"main", "run", "init", "test", "setup", "render", "default", "get", "set", "update", "load", "save", "read", "write", "start", "stop",
          "open", "close", "add", "remove", "next", "name", "new", "log", "print", "show", "call"}


def _functions(text, ext):
    """{name: what it does, as comparable text} for functions other files can use."""
    if ext == ".py":
        tree = rules.parse_python(text)
        found = {}
        for node in tree.body if tree else []:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.body[1:] if ast.get_docstring(node) is not None else node.body
                found[node.name] = ast.dump(node.args) + "".join(map(ast.dump, body))
        return found
    text = re.sub(r"(?m)^\s*(//|--).*$", "", text)
    marks = list(DEF.finditer(text))
    return {next(g for g in m.groups() if g): " ".join(text[m.start():n.start() if n else len(text)].split())
            for m, n in zip(marks, marks[1:] + [None])}


def changed_functions(old, new, ext):
    a, b = _functions(old, ext), _functions(new, ext)
    return [n for n in a if a[n] != b.get(n) and len(n) > 2 and not n.startswith("__") and n not in COMMON]


def users(path, names, root, seconds=0.8):
    """{name: ["file:line", ...]} in other files that name both the function and the file it comes from."""
    stem, ext = os.path.splitext(os.path.basename(path))
    kinds = next((f for f in FAMILY if ext in f), {ext})
    stem = os.path.basename(os.path.dirname(path)) if stem in ("__init__", "index") else stem
    module, wanted = re.compile(r"(?<!\w)%s(?!\w)" % re.escape(stem)), {n: re.compile(r"(?<![\w])%s(?!\w)" % re.escape(n)) for n in names}
    found, end, here = {}, time.time() + seconds, os.path.realpath(path)
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in shadow.SKIP_DIRS and not d.startswith(".")]
        if time.time() > end:
            break
        for name in files:
            other = os.path.join(base, name)
            if os.path.splitext(name)[1].lower() not in kinds or os.path.realpath(other) == here:
                continue
            text = _read(other) or ""
            if not module.search(text):
                continue
            for n, pattern in wanted.items():
                lines = [i for i, line in enumerate(text.split("\n"), 1) if pattern.search(line) and not re.match(r"\s*(from|import|#include)\b", line)]
                if lines:
                    found.setdefault(n, []).append((other, lines[0]))
    return found


def unchecked(path, old, new, root, looked_at, searched):
    """[(function, [(file, line)])]: changed here, used elsewhere, and neither those files nor the name were looked at."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in rules.CODE_EXT or rules.is_test(path, root) or not old or shadow.too_broad(root):
        return []
    names = [n for n in changed_functions(old, new, ext) if not searched(n)]
    if not names or len(names) > 12:  # a rewrite of the whole file is no slip
        return []
    found = users(path, names, root)
    left = [(n, [(f, line) for f, line in places if shadow._real(f) not in looked_at]) for n, places in found.items()]
    return [(n, places) for n, places in left if places]
