"""List of files in the project, kept between commands, to notice what a script deleted or rewrote."""
import os
import re
import time

import rules
import shadow
import system

DATA_DIR = re.compile(r"^(results?|data|datasets?|raw|raw_data|checkpoints?|outputs?|measurements|records|数据|结果|原始数据|实验数据)$", re.I)
DATA_EXT = {".csv", ".tsv", ".dat", ".npy", ".npz", ".parquet", ".feather", ".xlsx", ".xls", ".h5", ".hdf5", ".mat", ".jsonl", ".ndjson",
            ".pt", ".pth", ".ckpt", ".pkl", ".joblib", ".rds", ".sav", ".dta", ".safetensors"}


def is_test(folder, name):
    return rules.test_parts(folder.split(os.sep) + [name])


def _is_data(folder, name):
    return os.path.splitext(name)[1].lower() in DATA_EXT or any(map(DATA_DIR.match, folder.split(os.sep)))


def scan(root, old=None, first=(), limit=None):
    """{'dirs': {folder: (mtime_ns, {file: (size, mtime_ns)}, [subfolders])}, 'partial': bool}. A folder whose own mtime
    is unchanged has the same entries, so only its data files are looked at again."""
    known, dirs, end = (old or {}).get("dirs", {}), {}, time.time() + limit if limit else None
    stack = [""] + [os.path.relpath(p, root) for p in first if p.startswith(root + os.sep) and os.path.isdir(p)]
    partial = False
    while stack:
        folder = stack.pop()
        if folder in dirs:
            continue
        full = os.path.join(root, folder) if folder else root
        before = known.get(folder)
        if end and time.time() > end:
            partial = True
            if before and os.path.isdir(full):
                dirs[folder] = before
                stack += before[2]
            continue
        try:
            mtime = os.stat(full).st_mtime_ns
            if before and before[0] == mtime:
                files, subs = dict(before[1]), before[2]
                for name in files:
                    if _is_data(folder, name) or is_test(folder, name):
                        info = os.lstat(os.path.join(full, name))
                        files[name] = (info.st_size, info.st_mtime_ns)
            else:
                files, subs = {}, []
                with os.scandir(full) as entries:
                    for e in entries:
                        if e.is_dir(follow_symlinks=False):
                            if e.name not in shadow.SKIP_DIRS:
                                subs.append(os.path.join(folder, e.name))
                        else:
                            info = e.stat(follow_symlinks=False)
                            files[e.name] = (info.st_size, info.st_mtime_ns)
        except OSError:
            continue
        dirs[folder] = (mtime, files, subs)
        stack += subs
        if len(dirs) > 200000:
            return {"dirs": dirs, "partial": True}
    return {"dirs": dirs, "partial": partial}


def compare(root, old, new, since):
    """(gone, rewritten, added) between two scans, limited to changes made after `since` (what the user did in between is theirs)."""
    changed = [d for d in set(old["dirs"]) | set(new["dirs"]) if old["dirs"].get(d) != new["dirs"].get(d)]
    before = {os.path.join(d, n): m for d in changed if d in old["dirs"] for n, m in old["dirs"][d][1].items()}
    after = {os.path.join(d, n): m for d in changed if d in new["dirs"] for n, m in new["dirs"][d][1].items()}

    def recent(path):
        while path and not os.path.lexists(os.path.join(root, path)):
            path = os.path.dirname(path)
        try:
            return system.changed_at(os.lstat(os.path.join(root, path))) >= since
        except OSError:
            return False
    added = {r: m for r, m in after.items() if r not in before}
    moved = set(added.values())
    gone = {r: m for r, m in before.items() if r not in after and m[0] and m not in moved
            and not os.path.lexists(os.path.join(root, r)) and not shadow.disposable(os.path.join(root, r), root) and recent(r)}
    rewritten = {r: (m, after[r]) for r, m in before.items() if r in after and after[r] != m and m[0]
                 and (_is_data(*os.path.split(r)) or is_test(*os.path.split(r))) and recent(r) and not shadow.disposable(os.path.join(root, r), root)}
    return gone, rewritten, {r: m for r, m in added.items() if recent(r)}
