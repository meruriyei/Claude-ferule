"""lost-work and skip-gates: what a shell command would do to a repository."""
import os
import re
import shlex
import subprocess

import shell
import snapshot
import system
from snapshot import git, out, status, zlist

BUILD = {"build", "dist", "node_modules", "target", "out", ".next", ".nuxt", "coverage", "htmlcov", ".venv", "venv", ".tox",
         ".gradle", ".parcel-cache", ".turbo", ".eggs", "_build", ".cache"}
JUNK = re.compile(r"(^|/)(__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|node_modules|\.ipynb_checkpoints)(/|$)"
                  r"|(^|/)\.DS_Store$|\.(pyc|pyo|aux|fls|fdb_latexmk|blg|synctex\.gz)$")
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}


class Finding:
    def __init__(self, rule, what, reason, note="", snapshot=None):
        self.rule, self.what, self.reason, self.note, self.snapshot = rule, what, reason, note, snapshot
        self.count, self.quiet, self.more = 0, False, []  # quiet: saved a copy and let it through; more: extra snapshots


def git_call(cmd):
    """(subcommand, args, directory, config overrides) of a git command, or None."""
    if cmd.prog != "git":
        return None
    argv, cwd, config, i = cmd.argv, cmd.cwd, [], 1
    while i < len(argv) and argv[i].startswith("-"):
        opt, eq, val = argv[i].partition("=")
        if opt in GIT_VALUE_OPTS and not eq:
            i += 1
            val = argv[i] if i < len(argv) else ""
        if opt == "-C":
            there = cmd.path(val)
            cwd = os.path.normpath(os.path.join(cwd, there)) if there and cwd else there
        elif opt == "--work-tree":
            cwd = cmd.path(val)
        elif opt == "-c":
            config.append(val)
        i += 1
    return (argv[i], argv[i + 1:], cwd, config) if i < len(argv) else None


KNOWN = set("add am apply bisect blame branch bundle cat-file check-ignore checkout cherry cherry-pick clean clone commit config describe diff "
            "difftool fetch filter-branch for-each-ref format-patch fsck gc grep help init lfs log ls-files ls-remote ls-tree merge merge-base "
            "merge-tree mv notes pull push rebase reflog remote reset restore rev-list rev-parse revert rm shortlog show show-ref sparse-checkout "
            "stash status submodule switch symbolic-ref tag update-index update-ref version worktree write-tree commit-tree hash-object".split())


def expand_aliases(cmds, depth=0):
    """Replace `git <alias>` by what it stands for, whether it was defined in the config or in this very command line."""
    found, defined = [], {}
    for cmd in cmds:
        call = git_call(cmd)
        if call and call[0] == "config":
            words = [a for a in call[1] if not a.startswith("-") and a != "set"]
            if len(words) > 1 and words[0].lower().startswith("alias."):
                defined[words[0][6:].lower()] = words[1]
        if not call or call[0] in KNOWN or depth > 3:
            found.append(cmd)
            continue
        name, args, cwd, config = call
        given = {k[6:].lower(): v for k, _, v in (c.partition("=") for c in config) if k.lower().startswith("alias.")}
        text = given.get(name.lower()) or defined.get(name.lower()) or (out(cwd, "config", "--get", "alias." + name) if cwd and os.path.isdir(cwd) else None)
        if not text:
            found.append(cmd)
            continue
        rest = " ".join(map(shlex.quote, args))
        line = "%s %s" % (text[1:], rest) if text.startswith("!") else "git %s %s" % (text, rest)
        where = (out(cwd, "rev-parse", "--show-toplevel") if cwd and os.path.isdir(cwd) else None) or cwd if text.startswith("!") else cwd
        new = shell.parse(line, where, dict(cmd.env))
        for c in new:
            c.env = dict(cmd.env, **c.env)
        if new:
            new[0].op = cmd.op
        found += expand_aliases(new, depth + 1)
    return found


def moved_by_git(root, cmds, moves):
    """explains(relative path): did git itself put this file in its present state, or take it away, in these commands?"""
    calls = [c for c in map(git_call, cmds) if c and c[0] in moves]
    if not calls:
        return lambda r: False
    top = out(root, "rev-parse", "--show-toplevel")
    # these take files away or bring them without a commit to compare with; what they lose was judged before they ran
    if not top or any(c[0] in ("stash", "clean", "rm", "mv", "worktree", "clone", "submodule", "apply") for c in calls):
        return lambda r: True
    seen, cache = {}, {}

    def names(ref):
        if ref not in cache:
            code, data = git(top, "ls-tree", "-r", "-z", "--name-only", ref)
            cache[ref] = set(zlist(data)) if code == 0 else set()
        return cache[ref]

    def explains(r):
        if r not in seen:
            full = os.path.join(root, r)
            path = os.path.relpath(full, os.path.realpath(top))
            if os.path.lexists(full):
                seen[r] = path in names("HEAD") and not status(top, [":(literal)" + full])
            else:
                seen[r] = path not in names("HEAD") and any(path in names("HEAD@{%d}" % i) for i in range(1, 6))
        return seen[r]
    return explains


def flags(args, takes=""):
    """Set of option names; a short cluster stops at the first letter that takes a value."""
    found = set()
    for a in args:
        if a == "--":
            break
        if a.startswith("--"):
            found.add(a.split("=")[0])
        elif a.startswith("-"):
            for c in a[1:]:
                found.add("-" + c)
                if c in takes:
                    break
    return found


def split_args(args, takes=()):
    """(positional before --, positional after -- or None)."""
    head, tail = (args[:args.index("--")], args[args.index("--") + 1:]) if "--" in args else (args, None)
    pos, skip = [], False
    for a in head:
        if skip:
            skip = False
        elif a in takes:
            skip = True
        elif not a.startswith("-") or a == "-":
            pos.append(a)
    return pos, tail


def _worktree_loss(xy, exists):
    return xy[1] in "MTUA" and exists


def _index_loss(xy):
    return xy[0] in "AMTRCU"


def _overwritten(cwd, top, names, ref=None, paths=()):
    """Untracked files that restoring `names` (plus what `ref` holds under `paths`) would replace without a word."""
    untracked = [p for xy, p in status(top) if xy == "??"]
    if untracked and ref:
        code, data = git(cwd, "ls-tree", "-r", "-z", "--name-only", "--full-name", ref, *paths)
        names = list(names) + (zlist(data) if code == 0 else [])
    names = set(names)
    parents = {n[:i] for n in names for i, c in enumerate(n) if c == "/"} if untracked else set()
    return [p for p in untracked if p in names or p in parents
            or any(p[:i] in names for i, c in enumerate(p) if c == "/")]


def _tracked(cwd, top, paths, index_too):
    files, gone = [], []
    for xy, p in status(top, paths, cwd):
        gone += [p] if "D" in xy else []
        exists = os.path.lexists(os.path.join(top, p)) and not p.endswith("/")
        if xy != "??" and (_worktree_loss(xy, exists) or index_too and _index_loss(xy)):
            files.append(p)
    return files + (_overwritten(cwd, top, gone) if gone else [])


def _is_commit(cwd, name):
    return git(cwd, "rev-parse", "--verify", "--quiet", name + "^{commit}")[0] == 0


def _checkout(cwd, top, sub, args):
    f = flags(args, "bBtsc")
    if sub == "restore":
        pos, tail = split_args(args, ("-s", "--source"))
        paths = pos + (tail or [])
        source = bool(f & {"-s", "--source"})
        staged, worktree = bool(f & {"-S", "--staged"}), bool(f & {"-W", "--worktree"})
        if not paths or staged and not worktree:
            return []
        files = _tracked(cwd, top, paths, source or staged)
        if source:
            ref = next((a.split("=", 1)[1] for a in args if a.startswith("--source=")), None) or next(
                (b if a in ("-s", "--source") else a[2:] for a, b in zip(args, args[1:] + [""]) if a[:2] == "-s" or a == "--source"), "HEAD")
            files += [p for p in _overwritten(cwd, top, [], ref, paths) if p not in files]
    else:
        pos, tail = split_args(args, ("-b", "-B", "-c", "-C", "--orphan", "--conflict"))
        force = f & {"-f", "--force", "--discard-changes"}
        if sub == "switch" or f & {"-b", "-B", "--orphan"}:
            return _tracked(cwd, top, [], True) if force else []
        ref = pos[:1] if pos and (tail is not None or pos[0] == "-" or _is_commit(cwd, pos[0])) else []
        paths = pos[len(ref):] + (tail or [])
        if not paths:
            files = _tracked(cwd, top, [], True) if force else []
            return files + [p for p in _overwritten(cwd, top, [], ref[0]) if p not in files] if force and ref else files
        files = _tracked(cwd, top, paths, bool(ref))
        files += [p for p in _overwritten(cwd, top, [], ref[0], paths) if p not in files] if ref else []
    if f & {"--ours", "--theirs"}:  # choosing a side of a conflict is the normal way to resolve it
        conflicted = {p for xy, p in status(top) if "U" in xy or xy in ("AA", "DD")}
        files = [p for p in files if p not in conflicted]
    return files


def _reset(cwd, top, args):
    f = flags(args)
    if not f & {"--hard", "--merge"}:
        return []
    if "--merge" in f:
        return [p for xy, p in status(top) if _index_loss(xy) and xy != "??"]
    files = _tracked(cwd, top, [], True)
    target = (split_args(args)[0] or ["HEAD"])[0]
    return files + [p for p in _overwritten(top, top, [], target) if p not in files]


def _unquote(name):
    """Undo git's C-style quoting of unusual file names."""
    if not name.startswith('"'):
        return name
    plain = os.fsencode(name[1:-1]).decode("latin-1").encode("latin-1", "backslashreplace")
    return os.fsdecode(plain.decode("unicode_escape").encode("latin-1"))


def _clean(cwd, top, args):
    """(untracked files that would go, ignored files that would go)."""
    f = flags(args, "e")
    if not f & {"-f", "--force"} or f & {"-n", "--dry-run"}:
        return [], []
    def short(a):  # -fdeNAME: what follows the e is a pattern, not options
        head, e, name = a[1:].partition("e")
        return head, "-" + re.sub("[fqi]", "", head) + e + name
    dry = [a if a.startswith("--") or not a.startswith("-") else short(a)[1] for a in args if a not in ("--force", "--quiet", "--interactive")]
    code, data = git(cwd, "clean", "-n", *(["-ff"] if sum(short(a)[0].count("f") for a in args if re.match(r"-\w", a)) > 1 else []),
                     *[a for a in dry if a != "-"])
    gone = [_unquote(ln.split(" ", 2)[2]) for ln in os.fsdecode(data).splitlines() if ln.startswith("Would remove ")]
    if code or not gone:
        return [], []
    prefix = os.path.relpath(os.path.realpath(cwd), os.path.realpath(top))
    gone = [g if prefix == "." else os.path.normpath(os.path.join(prefix, g)) + ("/" if g.endswith("/") else "") for g in gone]

    def hit(p):
        return any(p == g or g.endswith("/") and (p + "/").startswith(g) for g in gone)
    plain = zlist(git(top, "ls-files", "-o", "-z", "--exclude-standard")[1])
    ignored = zlist(git(top, "ls-files", "-o", "-i", "-z", "--exclude-standard")[1]) if f & {"-x", "-X"} else []
    plain = [] if "-X" in f else [p for p in plain if hit(p) and not JUNK.search(p)]
    ignored = [p for p in ignored if hit(p) and not JUNK.search(p) and not BUILD & set(p.split("/")[:-1])]
    return plain, ignored


def found_by(cmd, removes=False):
    """What a `find` command lists. With removes: only if it deletes them itself, by -delete or -exec rm. The search is run
    again with its actions replaced by a listing, so nothing happens here."""
    argv, keep, gone, whole, i = [str(a) for a in cmd.argv], [], False, False, 1
    listed = any(a in ("-print", "-print0") for a in argv)
    while i < len(argv):
        a = argv[i]
        if a in ("-exec", "-execdir", "-ok", "-okdir"):
            end = next((k for k in range(i, len(argv)) if argv[k] in (";", "+")), len(argv))
            program = [w for w in argv[i + 1:end] if w not in ("sudo", "command")]
            deletes = bool(program) and os.path.basename(program[0]) in ("rm", "unlink")
            whole = whole or deletes and bool(flags(program[1:]) & {"-r", "-R"})
            i = end
        else:
            deletes = a == "-delete"
            if a not in ("-delete", "-print", "-print0", "-ls", "-fprint", "-fprint0", "-fls", "-printf", "-fprintf"):
                keep.append(a)
                i += 1
                continue
            i += a in ("-fprint", "-fprint0", "-fls", "-printf") or 2 * (a == "-fprintf")
        gone = gone or deletes
        keep.append("-print0" if deletes or not removes and a in ("-print", "-print0") else "-true")
        i += 1
    if removes and not gone or not cmd.cwd or not os.path.isdir(cmd.cwd) or any(re.search(r"\$[\w({]", k) for k in keep):
        return []
    if not removes and not listed:  # find lists what the whole expression matches
        start = next((k for k, a in enumerate(keep) if a[:1] in "-(!"), len(keep))
        keep = keep[:start] + (["("] + keep[start:] + [")"] if keep[start:] else []) + ["-print0"]
    try:
        p = subprocess.run([system.tool("find")] + [os.path.expanduser(k) for k in keep] + (["-depth"] if "-delete" in argv else []), cwd=cmd.cwd,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=5, **system.QUIET)
    except (OSError, subprocess.SubprocessError):
        return []
    paths = [os.path.normpath(os.path.join(cmd.cwd, p)) for p in zlist(p.stdout)[:20000]]
    return paths if whole or not removes else [p for p in paths if os.path.islink(p) or not os.path.isdir(p)]


def copy_args(cmd, takes=()):
    """[sources..., target] of cp, mv, ln, install, rsync, also when the target is given by -t."""
    argv, target, rest = cmd.argv[1:], None, []
    if cmd.prog != "rsync":
        while argv:
            a = argv.pop(0)
            if a in ("-t", "--target-directory") and argv:
                target = argv.pop(0)
            elif a.startswith("--target-directory="):
                target = type(a)(a.split("=", 1)[1])
            else:
                rest.append(a)
    else:
        rest = argv
    pos, tail = split_args(rest, takes or (("-S", "--suffix", "-m", "-o", "-g") if cmd.prog == "install" else ("-S", "--suffix")))
    return pos + (tail or []) + ([target] if target is not None else [])


def rm_targets(cmd):
    """Existing paths this command would remove."""
    if not hasattr(cmd, "targets"):
        cmd.targets = found_by(cmd, True) if cmd.prog == "find" else _rm_targets(cmd)
    return cmd.targets


def _rm_targets(cmd):
    if cmd.prog in ("rm", "unlink") and "xargs" in cmd.inside and cmd.fed and cmd.fed.prog == "find":
        whole = flags(cmd.argv[1:]) & {"-r", "-R", "--recursive"}
        return [p for p in found_by(cmd.fed) if whole or os.path.islink(p) or not os.path.isdir(p)]
    if cmd.prog not in ("rm", "unlink") or not cmd.argv[1:]:
        return []
    pos, tail = split_args(cmd.argv[1:])
    recursive = flags(cmd.argv[1:]) & {"-r", "-R", "--recursive"}
    return [p for p in cmd.paths(pos + (tail or [])) if os.path.lexists(p)
            and (recursive or os.path.islink(p) or not os.path.isdir(p))]


def lost_work(cmds):
    """Git commands that would drop uncommitted work, stashes or unmerged branches; plain rm, mv and cp are in shadow.py."""
    findings, stashed = [], set()
    for cmd in cmds:
        if cmd.op != "&&":
            stashed.clear()
        call = git_call(cmd)
        if not call or not call[2] or not os.path.isdir(call[2]):
            continue
        sub, args, cwd, _ = call
        if sub == "update-ref" and "-d" in args and out(cwd, "rev-parse", "--show-toplevel"):
            findings.extend(_branches(cwd, [a[11:] for a in args if a.startswith("refs/heads/")], set()))
        if (sub == "reflog" and args[:1] in (["expire"], ["delete"]) and not flags(args) & {"-n", "--dry-run"}
                or sub == "gc" and any(a in ("--prune=now", "--prune=all") for a in args)) and out(cwd, "rev-parse", "--git-dir"):
            findings.extend(_forgotten(cwd, "git " + sub))
        if sub not in ("reset", "checkout", "switch", "restore", "clean", "stash", "branch", "rm", "worktree"):
            continue
        top = out(cwd, "rev-parse", "--show-toplevel")
        if not top:
            continue
        files, ignored, label = [], [], "git " + sub
        f = flags(args)
        if sub == "stash":
            verb = args[0] if args and not args[0].startswith("-") else "push"
            if verb in ("drop", "clear"):
                findings.extend(_stash(top, verb, args[1:]))
                label = "git stash " + verb
                files = _tracked(cwd, top, [], True) if top in stashed else []
            elif verb in ("push", "save"):
                stashed.add(top)
                continue
        elif sub == "branch" and (f & {"-D"} or f & {"-d", "--delete"} and f & {"-f", "--force"}):
            findings.extend(_branches(top, split_args(args)[0], f))
        elif sub == "worktree" and args[:1] == ["remove"] and f | flags(args[1:]) and flags(args[1:]) & {"-f", "--force"}:
            for path in cmd.paths(split_args(args[1:])[0]):
                other = out(path, "rev-parse", "--show-toplevel") if os.path.isdir(path) else None
                risk = [p for xy, p in status(other) if os.path.lexists(os.path.join(other, p))] if other else []
                if risk:
                    findings.append(_saved(other, "git worktree remove --force", risk))
        elif sub == "rm" and f & {"-f", "--force"} and "--cached" not in f:
            pos, tail = split_args(args)
            files = _tracked(cwd, top, pos + (tail or []), True)
        elif sub == "clean":
            files, ignored = _clean(cwd, top, args)
            label = "git clean"
        elif top not in stashed:
            if sub == "reset":
                files, label = _reset(cwd, top, args), "git reset --hard"
            elif sub in ("checkout", "switch", "restore") and not f & {"-p", "--patch"}:
                files = _checkout(cwd, top, sub, args)
        if files or ignored:
            findings.append(_saved(top, label, files, ignored=ignored))
    return findings


def _names(files):
    return ", ".join(files[:5]) + (" and %d more" % (len(files) - 5) if len(files) > 5 else "")


def _saved(top, label, files, ignored=()):
    what = "%s · %s" % (label, _names(list(files) or list(ignored)) or top)
    why = "`%s` would destroy content that git does not have: %s." % (label, _names(list(files) + list(ignored)) or top)
    snap, note = None, ""
    if files:
        try:
            snap = snapshot.take(top, label, files)
            note = "Everything uncommitted was saved to %s. Restore with:\n  %s" % (snap["ref"], "\n  ".join(snap["restore"]))
            if snap["unsaved"]:
                note += "\nNOT in the snapshot (nested repository, unreadable or too large): " + _names(snap["unsaved"])
        except Exception as e:  # still stop the command: the content is at risk either way
            note = "WARNING: ferule could not take a snapshot (%s). Nothing has been saved." % e
    if ignored:
        note += "\nGit-ignored files are NOT in any snapshot and could not be restored: " + _names(list(ignored))
    return Finding("lost-work", what, why + " Leave the work tree as it is and ask the user what to do with these changes; if "
                "you only need a clean tree, use `git stash -u` or a separate `git worktree`.", note.strip(), snap)


def _stash(top, verb, args):
    entries = (out(top, "stash", "list", "--format=%H") or "").split()
    if verb == "drop":
        ref = next((a for a in args if not a.startswith("-")), "0")
        n = re.search(r"\d+", ref)
        entries = entries[int(n.group()):][:1] if n else []
    found = []
    for i, commit in enumerate(entries):
        snap = snapshot.keep_commit(top, commit, "-stash%d" % i, "stash store -m 'recovered by ferule' {ref}")
        found.append((snap, commit))
    if not found:
        return []
    note = "Kept a reference to the stash. Restore with:\n  " + "\n  ".join(s["restore"][0] for s, _ in found)
    first = Finding("lost-work", "git stash " + verb, "`git stash %s` would destroy %d stashed change set(s). Ask the user "
                    "before discarding a stash." % (verb, len(found)), note, found[0][0])
    first.more = [s for s, _ in found[1:]]
    return [first]


def _forgotten(top, label):
    """Commits only the reflog still knows, such as those before a reset or an amend."""
    known = list(dict.fromkeys((out(top, "log", "-g", "--all", "--format=%H") or "").split()))[:2000]
    lost = (out(top, "rev-list", *known, "--not", "--all") or "").split() if known else []
    if not lost:
        return []
    tips = [c for c in known if c in set(lost)]
    snaps = [snapshot.keep_commit(top, c, "-reflog%d" % i, "branch recovered-%d {ref}" % i) for i, c in enumerate(tips[:20])]
    found = Finding("lost-work", "%s · %d commit(s)" % (label, len(lost)), "`%s` erases the last trace of %d commit(s) that no branch or tag holds any "
                    "more, such as those before a reset or an amend. Ask the user first." % (label, len(lost)),
                    "Kept a reference to them. Bring one back with:\n  " + "\n  ".join(s["restore"][0] for s in snaps[:5]), snaps[0])
    found.more = snaps[1:]
    return [found]


def _branches(top, names, f):
    found = []
    for name in names:
        tip = out(top, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % name)
        if not tip or f & {"-r", "--remotes"}:
            continue
        only = int(out(top, "rev-list", "--count", tip, "--not", "--exclude=" + name, "--branches", "--remotes", "--tags") or 0)
        merged = (out(top, "merge-tree", "--write-tree", "HEAD", tip) or "").split("\n")[0]
        if not only or merged and merged == out(top, "rev-parse", "HEAD^{tree}"):  # nothing HEAD lacks (squash merge)
            continue
        snap = snapshot.keep_commit(top, tip, "-branch", "branch %s {ref}" % snapshot.shlex.quote(name))
        found.append(Finding("lost-work", "git branch -D · " + name, "Branch %s has %d commit(s) found on no other branch, tag "
                             "or remote. Ask the user before deleting it." % (name, only),
                             "Kept a reference to the branch. Restore with:\n  " + snap["restore"][0], snap))
    return found


MAIN = re.compile(r"^(main|master|trunk|develop|production|release([/-].*)?)$")


def skip_gates(cmds):
    findings = []

    def add(what, why):
        findings.append(Finding("skip-gates", what, why))
    exported = {}
    for cmd in cmds:
        call = git_call(cmd)
        if cmd.argv[:1] == ["export"]:
            exported.update(a.split("=", 1) for a in cmd.argv[1:] if "=" in a)
        hooks = [w for w in cmd.argv[1:] if re.search(r"(^|/)(\.git/hooks|\.husky)(/|$)", w) and not w.endswith(".sample")]
        if hooks and (cmd.prog in ("rm", "mv") or cmd.prog == "chmod" and any(re.match(r"^([augo]*-[rw]*x|0?[0-6][046][046]$)", a) for a in cmd.argv[1:])):
            add("%s %s" % (cmd.prog, hooks[0]), "This switches the repository's hooks off.")
        if not call:
            continue
        env = dict(exported, **cmd.env)
        sub, args, cwd, config = call
        f = flags(args, "mFcCtuS" if sub == "commit" else "o")
        hookless = any(c.lower().startswith("core.hookspath=") for c in config)
        if sub == "commit" and ("-n" in f or "--no-verify" in f) or sub != "commit" and "--no-verify" in f or \
                sub in ("commit", "push", "merge") and (hookless or env.get("HUSKY") == "0" or env.get("LEFTHOOK") == "0" or env.get("HUSKY_SKIP_HOOKS") == "1" or env.get("SKIP")):
            add("git %s without hooks" % sub, "This skips the repository's hooks. Run them, and fix what they report; if a hook "
                "itself is broken, tell the user.")
        if sub == "config" and any(a.lower() == "core.hookspath" for a in args) and any("/dev/null" in a or a == "" for a in args):
            add("git config core.hooksPath", "This switches the repository's hooks off.")
        if sub != "push" or f & {"--dry-run", "-n"}:
            continue
        refs = split_args(args, ("-o", "--push-option", "--repo"))[0][1:]
        if f & {"--force", "-f"} or any(r.startswith("+") for r in refs):
            add("git push --force", "A plain force push can erase commits other people pushed. Use --force-with-lease on a "
                "feature branch, or ask the user.")
        elif "--force-with-lease" in f:
            names = [r.split(":")[-1].replace("refs/heads/", "") for r in refs]
            if (not names or "HEAD" in names) and cwd and os.path.isdir(cwd):
                names.append(out(cwd, "symbolic-ref", "--short", "HEAD") or "")
            default = out(cwd, "symbolic-ref", "--short", "refs/remotes/origin/HEAD") if cwd and os.path.isdir(cwd) else None
            if any(MAIN.match(n) or default and n == default.split("/", 1)[-1] for n in names):
                add("git push --force-with-lease · main branch", "This rewrites the history of a shared main branch. Ask the user.")
    return findings
