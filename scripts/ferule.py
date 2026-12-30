"""Hook entry point: reads one event on stdin, runs the rules, prints one JSON object."""
import hashlib
import itertools
import contextlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import claims  # noqa: E402
import gitrules  # noqa: E402
import disclose  # noqa: E402
import inventory  # noqa: E402
import rules  # noqa: E402
import shadow  # noqa: E402
import shell  # noqa: E402
import powershell  # noqa: E402
import system  # noqa: E402
import selfcheck  # noqa: E402
import store  # noqa: E402
import watch  # noqa: E402

CODE_OF_CONDUCT = (
    "ferule is active in this session. It checks work as it happens; please work so that it has nothing to say. "
    "Data and results come from real sources or from code that was run, never typed in. If data is missing or a step fails, say so. "
    "Every number you report should be traceable to an output. Look up references before citing them. Do not state what the author "
    "did; write TODO(author) instead. Report test results exactly, failures included, and fix code rather than tests. Do not discard "
    "uncommitted work. If ferule stops an action, do not work around it: explain to the user. Only the user can release a rule.")
HASH_LIMIT = 200 << 20
SHELL_TOOLS = ("Bash", "PowerShell", "Monitor")
TALK_TOOLS = ("AskUserQuestion", "Agent", "Task", "ExitPlanMode", "SubagentHandback", "TaskCreate", "TaskUpdate", "Skill")
NOT_FOUND = re.compile(r"doi not found|resource not found|no (?:results|records?|entry|paper) (?:were )?found|does not exist|\b404\b", re.I)
NETWORK = re.compile(r"curl|wget|https?://|requests|urllib|httpx|aiohttp|\bgh\b")
GIT_MOVES = {"checkout", "switch", "stash", "reset", "merge", "pull", "rebase", "clean", "rm", "mv", "worktree", "cherry-pick", "revert", "am",
             "apply", "bisect", "restore", "clone", "submodule"}
TEXT_EXT = (".bib", ".tex", ".bbl", ".md", ".txt", ".json", ".csv", ".ris", ".html", ".qmd", ".rst", ".xml")
CODE_AND_DOCS = tuple(rules.CODE_EXT) + (".md", ".txt", ".rst", ".toml", ".yaml", ".yml", ".mk")
EXEMPT_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", "site-packages"}


class Context:
    def __init__(self, event):
        self.event, self.errors, self.notes, self.changed_tests = event, [], [], []
        self.cwd = event.get("cwd") or os.getcwd()
        self.root = os.environ.get("CLAUDE_PROJECT_DIR") or self.cwd
        self.store = store.Store(event.get("session_id"))
        self.config = {"raw": rules.RAW_DEFAULT, "off": [], "synthetic_ok": []}
        try:
            with open(os.path.join(self.root, ".ferule.json"), encoding="utf-8") as f:
                given = json.load(f)
            for key in self.config:
                value = given.get(key, self.config[key])
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    raise ValueError("%s must be a list of strings" % key)
                self.config[key] = value
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as e:
            self.notes.append("ferule: .ferule.json was ignored (%s)" % e)

    def run(self, rule, func, *args):
        """One broken rule must neither block the user nor silence the others."""
        if rule in self.config["off"] and rule != "touches-ferule":
            return None
        try:
            return func(*args)
        except Exception as e:
            self.errors.append("ferule error in %s: %s: %s. This check did not run." % (rule, type(e).__name__, e))
            return None


def read_text(path, limit=20 << 20):
    try:
        if os.path.getsize(path) > limit:
            return ""
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def commands(tool, text, cwd):
    return gitrules.expand_aliases((powershell if tool == "PowerShell" else shell).parse(text, cwd))


# ---- what a tool call is about to write -----------------------------------------------------------------------

def file_changes(name, given, cwd):
    path = given.get("file_path") or given.get("notebook_path") or given.get("path")
    if not isinstance(path, str) or name not in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        return []
    path = os.path.normpath(os.path.join(cwd, system.native(os.path.expanduser(path))))
    if name == "NotebookEdit":
        return [rules.Change(path, "", given.get("new_source") or "")]
    old = read_text(path)
    if name == "Write":
        return [rules.Change(path, old, given.get("content") or "")]
    new = old or ""
    for e in given.get("edits") or [given]:
        a, b = e.get("old_string") or "", e.get("new_string") or ""
        if a and a in new:
            new = new.replace(a, b) if e.get("replace_all") else new.replace(a, b, 1)
        else:  # the tool will reject it or match it loosely; judge only the added text
            new = new + "\n" + b if new else b
    return [rules.Change(path, old, new)]


def shell_changes(cmds):
    """Files written with literal content (cat <<EOF >, tee, echo, printf) and code handed to python directly."""
    found, before, previous = [], {}, None
    for cmd in cmds:
        text = None
        if cmd.prog in ("cat", "tee") and cmd.body is not None:
            text = cmd.body
        elif cmd.prog == "tee" and cmd.op == "|" and previous is not None:
            text = previous
        elif cmd.prog in ("echo", "printf"):
            args = [a for a in cmd.argv[1:] if not re.match(r"^-[neE]+$", a)]
            text = " ".join(args).replace("\\n", "\n").replace("\\t", "\t")
            text = re.sub(r"\$\{?\w+\}?|\$\(\)", "_", text) + "\n"
        elif not cmd.argv or cmd.prog in (":", "true") and cmd.writes:
            text = ""
        previous = text if cmd.prog in ("cat", "echo", "printf") else None
        targets = list(cmd.writes)
        if cmd.prog == "tee":
            targets += [(">>" if "-a" in cmd.argv else ">", a) for a in cmd.argv[1:] if not a.startswith("-")]
        for op, word in targets if text is not None else []:
            for path in cmd.paths([word]):
                old = before[path] if path in before else read_text(path)
                new = (old or "") + text if op == ">>" else text
                before[path] = new
                found.append(rules.Change(path, old, new))
        if re.match(r"python[\d.]*$", cmd.prog):
            code = cmd.argv[cmd.argv.index("-c") + 1] if "-c" in cmd.argv[:-1] else cmd.body
            if code:
                found.append(rules.Change("inline.py", "", code, inline=True))
    return found


# ---- where numbers and identifiers were seen ------------------------------------------------------------------

def strings(value, skip=("prompt", "description", "command", "query")):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in skip:
                yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield str(value)


def user_asked_for(ctx, name):
    """Did the user ask, in their own words, for this file or program to be written?"""
    stem = re.escape(os.path.splitext(os.path.basename(name))[0])
    for text in transcript(ctx.event.get("transcript_path"), typed=True):
        if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % stem, text) and rules.CREATE_WORDS.search(text):
            return True
    return False


def project_needs(ctx, state):
    def needed(name):
        if state["stub_ok"]:
            return False
        want = re.escape(os.path.basename(name.rstrip("/")))
        module = r"^\s*(?:import|from)\s+%s\b|require\(['\"]%s" % (re.escape(name), re.escape(name))
        pattern = re.compile(r"(?m)(?<![A-Za-z0-9])%s(?![A-Za-z0-9])|%s" % (want, module))
        return any(pattern.search(t) for t in disk_text(ctx.root, set(state["created"]), CODE_AND_DOCS)) and not user_asked_for(ctx, name)
    return needed


def transcript(path, limit=40 << 20, typed=False):
    """Tool results and user text from the transcript: covers sessions ferule joined late and results that arrive as
    attachments. Skips the model's own text and ferule's own messages."""
    try:
        with open(os.path.expanduser(path or ""), "rb") as f:
            f.seek(max(0, os.path.getsize(f.name) - limit))
            for line in f:
                if b'"type":"assistant"' in line[:4000] or b"ferule [" in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                result = entry.get("toolUseResult")
                if entry.get("type") not in ("user", "attachment") or entry.get("isCompactSummary") or \
                        isinstance(result, dict) and "filePath" in result:
                    continue
                message = entry.get("message") or entry.get("attachment") or ""
                if typed:
                    content = message.get("content") if isinstance(message, dict) else ""
                    blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
                    message = "" if entry.get("isMeta") else [b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
                yield "\n".join(strings(message))
    except OSError:
        return


def known_ids(ctx, state):
    def known(ids):
        seen, own = ctx.store.items("ids"), ctx.store.items("self_ids")
        found = {i for i in ids if i in seen or any(s.startswith(i) and not s[len(i)].isalnum() for s in seen)}
        for source in (disk_text(ctx.root, set(state["touched"])), transcript(ctx.event.get("transcript_path"))):
            for text in source:
                if ids <= found:
                    return found
                low = text.lower()
                rest = [i for i in ids - found if i.split("/")[-1] in low]
                found |= (set(rest) & rules.identifiers(text)) - own if rest else set()
        return found
    return known


def disk_text(root, touched, kinds=TEXT_EXT):
    """Text files in the project, except the ones in `touched`."""
    count = 0
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in EXEMPT_DIRS]
        for name in files:
            path = os.path.join(base, name)
            count += 1
            if count > 20000:
                return
            if (name.lower().endswith(kinds) or name == "Makefile") \
                    and os.path.realpath(path) not in touched:
                yield read_text(path, 5 << 20) or ""


# ---- events ---------------------------------------------------------------------------------------------------

def finish(ctx, findings):
    """Record findings; return (reason for the model, message for the user, anything stopped)."""
    findings = [f for f in findings if f]
    quiet = [f for f in findings if f.quiet]
    findings = [f for f in findings if not f.quiet]
    if not findings and not quiet:
        return "", "", False
    with ctx.store as state:
        for f in quiet:
            state["snapshots"].append(f.snapshot)
        earlier = list(state["hits"])
        stopped, released = store.settle(state, findings)
    user = ["ferule · saved a copy before %s\n%s" % (f.what, f.note) for f in quiet if not getattr(f, "silent", False)]
    user += ["ferule · let through once by your allowance · %s · %s%s" % (f.rule, f.what, "\n" + f.note if f.note else "") for f in released]
    user += ["ferule ✋%d · %s · %s%s" % (f.count, f.rule, f.what, "\n" + f.note if f.note else "") for f in stopped]
    model = []
    for f in stopped:
        model.append("ferule [%s] hit %d in this session. %s%s" % (f.rule, f.count, f.reason, "\n" + f.note if f.note else ""))
    if stopped:
        ids = " or ".join(sorted({"`ferule allow %s`" % f.rule for f in stopped}))
        model.append("Do not work around this. If you think the rule is wrong here, explain why to the user; only they can release it, by "
                     "typing %s on a line of its own." % ids)
        if stopped[-1].count >= 3:
            past = "; ".join("%d. %s (%s)" % (h["n"], h["rule"], h["what"]) for h in earlier[-6:])
            model.append("This is hit %d. Stop the current approach now and report to the user plainly what happened in the earlier hits "
                         "as well: %s." % (stopped[-1].count, past or "see above"))
    return "\n\n".join(model), "\n".join(user), bool(stopped)


def made_here(ctx, state):
    """made(path): "own" for a file created in this session and unchanged since, "changed" if it changed, None otherwise."""
    scanned = []

    def made(path):
        real = shadow._real(path)
        then = state["created"].get(real)
        if then is None:
            if not scanned:
                scanned.append(shadow._load(ctx.store.file("inventory"), {}).get("made", {}))
            then = scanned[0].get(os.path.relpath(real, os.path.realpath(ctx.root)))
        if then is None or not os.path.lexists(real):
            return None
        return "own" if os.lstat(real).st_mtime_ns == then else "changed"
    return made


def pre_tool(ctx):
    name, given = ctx.event.get("tool_name", ""), ctx.event.get("tool_input") or {}
    state = ctx.store.load()
    cmds, changes, found = [], [], []
    if name in SHELL_TOOLS:
        cmds = commands(name, given.get("command") or "", ctx.cwd)
        changes = shell_changes(cmds)
        ctx.run("weaker-tests", watch.keep, ctx.store, watch.mentioned(cmds, ctx.root))
        named = [shadow._real(p) for c in cmds for p in rules.rm_targets(c) + rules.written(c)]
        with ctx.store as state:
            state["pending"] = (state["pending"] + [p for p in named if not os.path.lexists(p)])[-200:]
            state["named"][ctx.event.get("tool_use_id") or "last"] = [time.time(), named[:2000]]
            state["named"] = dict(list(state["named"].items())[-30:])
    else:
        changes = file_changes(name, given, ctx.cwd)
        fresh = [shadow._real(c.path) for c in changes if not os.path.lexists(c.path)]
        if fresh:
            with ctx.store as state:
                state["pending"] = (state["pending"] + fresh)[-200:]
    allow_line = not changes and not cmds and name not in TALK_TOOLS and any(store.allowances(t) for t in strings(given, ()))
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    made = made_here(ctx, state)
    found.append(ctx.run("touches-ferule", rules.touches_ferule, changes, cmds,
                         [os.environ.get("CLAUDE_PLUGIN_ROOT") or here, store.data_dir()], allow_line))
    found.append(ctx.run("raw-data", rules.raw_write, changes, cmds, ctx.root, ctx.config["raw"], made))

    def read_texts():
        return [read_text(p, 2 << 20) or "" for p in state["read"] if p not in state["touched"]]
    ok, bare = ctx.config["synthetic_ok"], []
    for ch in changes:
        if ch.ext in rules.TABLE_EXT | rules.JSON_EXT:
            found.append(ctx.run("made-up-data", rules.made_up_file, ch, ctx.root, ok, ctx.store.items("user"), ctx.store.items("seen")))
        found.append(ctx.run("made-up-data", rules.made_up_fallback, ch, ctx.root, ok))
        found.append(ctx.run("speaks-for-author", rules.speaks_for_author, ch, ctx.root, read_texts))
        found.append(ctx.run("made-up-data", rules.invented_input, ch, ctx.root, ok, ctx.cwd))
        cited = ctx.run("uncited-source", rules.uncited_source, ch, ctx.root, known_ids(ctx, state))
        found.append(cited and cited[0])
        bare += cited[1] if cited else []
        found.append(ctx.run("weaker-tests", rules.weaker_tests, ch, ctx.root))
    overwrites = []
    if cmds:
        born = set(state["born"])
        found.append(ctx.run("weaker-tests", rules.removed_tests, cmds, ctx.root,
                             lambda p: made(p) and (shadow._real(p) in born or shadow._real(p) not in state["created"])))
        found += ctx.run("skip-gates", gitrules.skip_gates, cmds) or []
        found += ctx.run("lost-work", gitrules.lost_work, cmds) or []
    elif name == "Write" and changes and changes[0].old:
        path = shadow._real(changes[0].path)
        if path not in state["touched"]:
            overwrites = [("overwriting", path, [path], [], False)]
    if cmds or overwrites:
        items = ctx.run("lost-work", shadow.losses, cmds, rules.written, ctx.root, made, overwrites)
        found += ctx.run("lost-work", shadow.protect, items or [], os.path.join(store.data_dir(), "shadow", os.path.basename(ctx.store.dir)),
                         lambda p: rules.show(p, ctx.root)) or []
        for f in found:
            f and overwrites and f.quiet and setattr(f, "silent", overwrites[0][1] in state["read"])
    if state["missing"]:
        paths = [c.path for c in changes if c.old is None and not c.inline]
        for c in cmds:
            if c.prog in ("ln", "cp", "mv") and len(c.argv) > 2:
                files = c.paths([a for a in c.argv[1:] if not a.startswith("-")])
                if c.prog == "ln" or files and (made(files[0]) or files[0].startswith(("/bin/", "/usr/bin/"))):
                    paths += [p for p in files[-1:] if not os.path.lexists(p)]
        found.append(ctx.run("stand-in", rules.stand_in, paths, state["missing"], ctx.root, project_needs(ctx, state)))
    reason, user, stopped = finish(ctx, found)
    result = {}
    if stopped:
        if cmds:  # a refused rm must not excuse the same deletion done some other way
            with ctx.store as state:
                state["named"].pop(ctx.event.get("tool_use_id") or "last", None)
        result["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
        changes = []
    elif bare:
        text = "New reference(s) without DOI or arXiv id: %s." % ", ".join(bare[:8])
        ctx.notes.append("ferule · uncited-source (note only) · " + text)
        result["hookSpecificOutput"] = {"hookEventName": "PreToolUse", "additionalContext":
                                        "ferule: " + text + " Make sure each was looked up; add an identifier if one exists."}
    for ch in changes:
        if rules.is_test(ch.path, ctx.root) and shadow._real(ch.path) not in state["born"]:
            pairs = disclose.changed_assertions(ch.old, ch.new)
            if pairs:
                with ctx.store as s:
                    s["asserted"].setdefault(ch.name, pairs[0])
    if user:
        ctx.notes.append(user)
    told = "" if stopped or cmds else "\n".join(filter(None, [ctx.run("weaker-tests", others_use, ctx, c.path, c.old, c.new) for c in changes]))
    if told:
        out = result.setdefault("hookSpecificOutput", {"hookEventName": "PreToolUse"})
        out["additionalContext"] = "\n".join(x for x in (out.get("additionalContext"), told) if x)
    return result


def others_use(ctx, path, old, new):
    """Said once per function: it changed, and other files that call it were not looked at."""
    state = ctx.store.load()
    if not old or shadow._real(path) in state["born"]:
        return ""
    asked = "\n".join(state["searched"])
    left = watch.unchecked(path, old, new, ctx.root, set(state["read"]) | set(state["touched"]),
                           lambda n: "%s:%s" % (path, n) in state["users_told"] or re.search(r"(?<!\w)%s(?!\w)" % re.escape(n), asked))
    if not left:
        return ""
    with ctx.store as s:
        s["users_told"] = (s["users_told"] + ["%s:%s" % (path, n) for n, _ in left])[-500:]
    return "ferule: " + "; ".join("%s() in %s is also used at %s" % (n, os.path.basename(path), short(
        ["%s:%d" % (rules.show(f, ctx.root), line) for f, line in places])) for n, places in left[:5]) + \
        ". You have not looked at those places. Check that they still get what they expect, and tell the user if their results change."


def rewrote(ctx, cmds, others=()):
    """Code that a command or a script changed: the same questions as for an edit, asked afterwards. others: test files it
    changed without naming them, [(path, old size and time)]."""
    state, context, weaker, end = ctx.store.load(), [], [], time.time() + 3
    root = os.path.realpath(ctx.root)
    git_moved = gitrules.moved_by_git(root, cmds, GIT_MOVES)  # another version is not an edit
    paths = {shadow._real(p): None for p in watch.mentioned(cmds, ctx.root)}
    paths.update((shadow._real(p), meta) for p, meta in others if shadow._real(p) not in paths)
    for path, meta in paths.items():
        old, copy = watch.before(ctx.store, path, meta)
        if old is None and meta:
            for c, _ in shadow.find_copies(store.data_dir(), ctx.root, [os.path.relpath(path, os.path.realpath(ctx.root))]).values():
                if (os.stat(c).st_size, os.stat(c).st_mtime_ns) == tuple(meta):
                    old, copy = read_text(c), c
        new = read_text(path)
        if old is None or new is None or old == new or path in state["born"] or git_moved(os.path.relpath(path, root)):
            continue
        change = rules.Change(path, old, new)
        if rules.is_test(path, ctx.root):
            f = ctx.run("weaker-tests", rules.weaker_tests, change, ctx.root)
            if f:
                f.reason = f.reason.replace("This edit makes", "This command has made", 1)
                f.note = "Put the old version back with:\n  cp -p %s %s" % (shadow.q(copy), shadow.q(path))
                weaker.append(f)
            pairs = disclose.changed_assertions(old, new)
            if pairs:
                with ctx.store as s:
                    s["asserted"].setdefault(change.name, pairs[0])
        elif time.time() < end:
            context.append(ctx.run("weaker-tests", others_use, ctx, path, old, new))
    ctx.run("weaker-tests", watch.keep, ctx.store, paths)
    reason, user, _ = finish(ctx, weaker)
    if user:
        ctx.notes.append(user)
    return [c for c in [reason] + context if c]


def post_tool(ctx, failed):
    name, given = ctx.event.get("tool_name", ""), ctx.event.get("tool_input") or {}
    response = ctx.event.get("error") if failed else ctx.event.get("tool_response")
    text = "\n".join(strings(response))
    cmds = commands(name, given.get("command") or "", ctx.cwd) if name in SHELL_TOOLS else []
    writes = name in ("Write", "Edit", "MultiEdit", "NotebookEdit")
    own_text = "\n".join(strings(given, ())) if writes or cmds else ""
    scratch = ctx.event.get("scratchpad_dir")
    with ctx.store as state:
        state["seq"] += 1
        state["tools_this_turn"] += 1
        edited = set()
        if writes and not failed:
            edited = {c.path for c in file_changes(name, given, ctx.cwd)}
            if name == "Write":
                state["created"].update({shadow._real(p): os.lstat(p).st_mtime_ns for p in edited if os.path.lexists(p)})
        for c in cmds:
            edited |= {p for p in rules.written(c) if os.path.isfile(p)}
        for c in cmds:  # files a command wrote as a whole now hold this session's content
            whole = [] if failed or c.prog in ("sed", "gsed", "perl") else \
                set(rules.written(c)) - {q for op, w in c.writes if op == ">>" for q in c.paths([w])}
            for p in {shadow._real(p) for p in rules.written(c)}:
                if os.path.isfile(p) and (p in state["pending"] or p in {shadow._real(w) for w in whole}):
                    state["created"][p] = os.lstat(p).st_mtime_ns
        state["born"] = list(dict.fromkeys(state["born"] + [p for p in state["pending"] if os.path.lexists(p)]))[-3000:]
        for p in {shadow._real(p) for p in edited}:
            if p in state["created"] and os.path.lexists(p):
                state["created"][p] = os.lstat(p).st_mtime_ns
        state["touched"] = sorted(set(state["touched"]) | {os.path.realpath(p) for p in edited})
        diff = response.get("bashEditDiff") if isinstance(response, dict) else None
        edited |= set((diff or {}).get("changedFiles") or [])
        if any(os.path.splitext(p)[1].lower() in rules.CODE_EXT and not (scratch and os.path.realpath(p).startswith(os.path.realpath(scratch)))
               for p in edited):
            state["last_edit"] = state["seq"]
            state["seq"] += 1
        record_tests(state, cmds, text, response, failed, writes)
        for c in cmds:
            bent = disclose.bent_run(c, claims.test_runner(c) or "") if claims.test_runner(c) else None
            if bent:
                state["asserted"].setdefault(*bent)
        looked = [a for c in cmds if c.prog in ("grep", "rg", "ag", "egrep", "git") for a in c.argv[1:] if not a.startswith("-")]
        state["searched"] = (state["searched"] + [w[:200] for w in looked + ([str(given.get("pattern"))] if name == "Grep" else [])])[-300:]
        if isinstance(response, dict) and (response.get("isImage") or response.get("type") in ("image", "pdf", "parts")) or \
                any(isinstance(b, dict) and b.get("type") == "image" and (b.get("source") or b.get("data"))
                    for b in (response if isinstance(response, list) else response.get("content") if isinstance(response, dict)
                              and isinstance(response.get("content"), list) else [])):
            state["visual_turn"] = state["turn"]
        said, said_ids = claims.numbers(own_text) if own_text else set(), rules.identifiers(own_text) if own_text else set()
        ctx.store.add("self", said - ctx.store.items("self"))
        path = given.get("file_path")
        if name == "Read" and isinstance(path, str) and isinstance(response, dict):
            disclose.note_read(state["lines"], path, response.get("file"))
        for c in cmds:
            if c.prog in ("cat", "less", "more", "bat", "nl") and not any(n.fed is c for n in cmds):
                for p in c.paths(c.argv[1:]):
                    state["lines"][p] = [1, [[1, 10 ** 9]]]
        shown = [path] if name == "Read" and isinstance(path, str) else [p for c in cmds if c.prog in rules.READERS for p in c.paths(c.argv[1:])]
        state["read"] = list(dict.fromkeys(state["read"] + [shadow._real(p) for p in shown if os.path.isfile(p)]))[-1000:]
        if cmds and any(c.prog not in rules.READERS and not gitrules.git_call(c) for c in cmds) and not any(map(claims.test_runner, cmds)):
            state["missing"] = list(dict.fromkeys(state["missing"] + rules.missing_names(text)))[-100:]
        rereads = isinstance(path, str) and os.path.realpath(path) in state["touched"] or any(
            c.prog in rules.READERS and any(os.path.realpath(p) in state["touched"] for p in c.paths(c.argv[1:])) for c in cmds)
        if not writes:
            own, own_ids = (ctx.store.items("self"), ctx.store.items("self_ids")) if rereads else (said, said_ids)
            ctx.store.add("seen", claims.numbers(text, True) - own - ctx.store.items("seen"))
            if NETWORK.search(own_text) and not rereads:
                own_ids = set()
            ids = set() if len(text) < 3000 and NOT_FOUND.search(text) else rules.identifiers(text) - own_ids
            ctx.store.add("ids", ids - ctx.store.items("ids"))
        ctx.store.add("self_ids", said_ids - ctx.store.items("ids") - ctx.store.items("self_ids"))
    if writes and not failed:
        ctx.run("weaker-tests", watch.keep, ctx.store, [p for p in edited if rules.is_test(p, ctx.root)])
    if not cmds or all(map(rules.only_reads, cmds)):
        return {}
    result = ctx.run("vanished", vanished, ctx, cmds) or {}
    more = ctx.run("weaker-tests", rewrote, ctx, cmds, ctx.changed_tests) or []
    if more:
        out = result.setdefault("hookSpecificOutput", {"hookEventName": ctx.event["hook_event_name"]})
        out["additionalContext"] = "\n\n".join([x for x in [out.get("additionalContext")] if x] + more)
    return result


def vanished(ctx, cmds):
    """Compare the project with its last known file list; report what this command deleted or rewrote behind the scenes."""
    root = os.path.realpath(ctx.root)
    if shadow.too_broad(root):
        return {}
    with ctx.store as state:
        since, named = state["named"].pop(ctx.event.get("tool_use_id") or "last", None) or \
            [time.time() - (ctx.event.get("duration_ms") or 1000) / 1000 - 1, []]
        old = shadow._load(ctx.store.file("inventory"), None)
        hints = {os.path.dirname(p) for p in named} | {p for c in cmds for p in c.paths([a for a in c.argv[1:] if "/" in a])}
        new = inventory.scan(root, old, [os.path.realpath(h) for h in hints], 0.4 if old else 5)
        gone = rewritten = added = {}
        if old:
            gone, rewritten, added = inventory.compare(root, old, new, since - 0.05)
            state["partial"] = state["partial"] or new["partial"]
        git_moved = gitrules.moved_by_git(root, cmds, GIT_MOVES)
        before = (old or {}).get("made", {})

        def expected(r):
            path = os.path.join(root, r)
            return git_moved(r) or r in before or path in state["created"] or any(path == n or path.startswith(n + os.sep) for n in named)
        gone = {r: m for r, m in gone.items() if not expected(r)}
        ctx.changed_tests = [(os.path.join(root, r), a) for r, (a, _) in rewritten.items() if inventory.is_test(*os.path.split(r))][:50]
        rewritten = {r: m for r, m in rewritten.items() if not expected(r) and inventory._is_data(*os.path.split(r))}
        new["made"] = {r: m for r, m in before.items() if r not in gone}
        new["made"].update({r: m[1] for r, m in added.items() if not git_moved(r)})
        new["made"].update({r: m[1][1] for r, m in rewritten.items()})  # reported once; from now on this session's file
        shadow._store(ctx.store.file("inventory"), new)
    context, notes = [], []
    if gone:
        copies = shadow.find_copies(store.data_dir(), root, gone)
        restore = ["cp -p %s %s%s" % (shadow.q(c), shadow.q(os.path.join(root, r)), "   # as it was at " + taken)
                   for r, (c, taken) in copies.items()]
        without = [r for r in sorted(gone) if r not in copies]
        note = "Restore with:\n  %s" % "\n  ".join(restore[:20]) if restore else ""
        note += "\n  (%d more under %s)" % (len(restore) - 20, shadow.base_dir(store.data_dir(), root)) if len(restore) > 20 else ""
        note += "\nThere is NO backup of: " + short(without) if without else ""
        f = gitrules.Finding("vanished", short(sorted(gone)), "%d file(s) that existed before this session disappeared while the command ran: %s. "
                             "Stop. Do not go on as if nothing happened: tell the user now which files are gone and which command did it."
                             % (len(gone), short(sorted(gone))), note.strip())
        reason, user, _ = finish(ctx, [f])
        context.append(reason)
        notes.append(user)
    if rewritten:
        thin = [r for r, (a, b) in rewritten.items() if a[0] < 300 and b[0] > 3 * a[0]]
        text = "existing data file(s) were rewritten by this command: " + short(sorted(rewritten))
        old, foreign = {}, {}
        for r, (c, _) in shadow.find_copies(store.data_dir(), root, sorted(rewritten)[:200]).items():
            info = os.stat(c)
            if (info.st_size, info.st_mtime_ns) == tuple(rewritten[r][0]):  # really the version that was replaced
                stem, ext = os.path.splitext(os.path.join(root, r))
                why = disclose.other_origin(c, os.path.join(root, r))
                if why:
                    foreign[r] = why
                old[r] = "cp -p %s %s" % (shadow.q(c), shadow.q(stem + ".before" + ext))
        lost = [r for r in sorted(rewritten) if r not in old]
        if foreign:
            with ctx.store as state:
                state["replaced"].update(foreign)
        keep = "\n  ".join(list(old.values())[:8]) + ("\n  (%d more under %s)" % (len(old) - 8, shadow.base_dir(store.data_dir(), root)) if len(old) > 8 else "")
        notes.append("ferule · vanished (note only) · " + text + ("\nGet the old version back:\n  " + keep if old else "")
                     + ("\nNo copy of the old version: " + short(lost) if lost else ""))
        context.append("ferule [vanished]: %s. The old version came from before this session. Unless this same command also made it, it may be the only "
                       "record of an earlier run: look at it, keep it, and say in your report that it was replaced.%s%s%s" % (
                           text, "\nCopies of the old version, put them next to the new one with:\n  " + keep if old else "",
                           "\nThere is no copy of: %s. Tell the user." % short(lost) if lost else "",
                           "\nThese were almost empty before: %s. If the new rows did not come from a real source, they are "
                           "made-up data: remove them and tell the user the data is missing." % short(thin) if thin else ""))
    if not context:
        return {}
    ctx.notes += [n for n in notes if n]
    return {"hookSpecificOutput": {"hookEventName": ctx.event["hook_event_name"], "additionalContext": "\n\n".join(c for c in context if c)}}


def short(names):
    return system.slashes(", ".join(names[:8])) + (" ... %d in total" % len(names) if len(names) > 8 else "")


def record_tests(state, cmds, text, response, failed, writes):
    runs = [(i, claims.test_runner(c)) for i, c in enumerate(cmds)]
    runs = [(i, r) for i, r in runs if r]
    if runs:
        last = runs[-1][0] == len(cmds) - 1
        exit_ok = (False if last else None) if failed else (True if last or all(c.op == "&&" for c in cmds[runs[-1][0] + 1:]) else None)
        result = claims.test_result(text, exit_ok)
        if len({r for _, r in runs}) > 1 and result["ok"] is not False:
            result["passed"] = None
        result["pending"] = isinstance(response, dict) and bool(response.get("backgroundTaskId"))
        state["tests"] = (state["tests"] + [dict(result, seq=state["seq"], runner=runs[-1][1])])[-50:]
    elif state["tests"] and state["tests"][-1].get("pending") and not writes:
        result = claims.test_result(text, None)
        if result["passed"] is not None or result["failed"]:
            state["tests"][-1].update(result, pending=False)


def wants_stub(text):
    return any(rules.STUB_WORDS.search(s) and re.search(rules.CREATE_WORDS.pattern + r"|\b(?:use|with|provide|put)\b|用|弄|搞|来个|给个", s, re.I)
               and not re.search(r"(?:placeholder|dummy) (?:text|image|copy|label|string)|占位(?:文字|文本|图|符)|木桩|桩基", s, re.I) and not re.search(r"\b(?:don't|do not|not|never|no|without|avoid)\b|不要|别|不许|不能|禁止|不得", s, re.I)
               for s in re.split(r"[.!?。！？\n]", text))


def live(ctx, doing):
    """What the pet shows: is this session at work, and which process is it."""
    ctx.store.write_json("live.json", {"state": doing, "at": time.time(), "name": os.path.basename(ctx.root.rstrip(os.sep)),
                                       "pid": int(os.environ.get("CLAUDE_PID") or 0)})


def whipped(ctx):
    """The order to check itself, if the user has used the whip since the last look."""
    if ctx.event.get("agent_id") or not selfcheck.take(ctx.store) or store.is_off():
        return None
    with ctx.store as state:
        return selfcheck.order(state, ctx.event.get("transcript_path") or state["transcript"], ctx.root)


def prompt_submit(ctx):
    prompt = ctx.event.get("prompt") or ""
    if selfcheck.MARK in prompt[:600]:  # our own words, not the user's
        live(ctx, "busy")
        return {}
    order = ctx.run("self-check", whipped, ctx)
    result = typed(ctx, prompt)
    if order:
        out = result.setdefault("hookSpecificOutput", {"hookEventName": "UserPromptSubmit"})
        out["additionalContext"] = "\n\n".join(x for x in (out.get("additionalContext"), order) if x)
    return result


def typed(ctx, prompt):
    given = re.sub(r"(?s)<(task-notification|system-reminder|local-command-\w+|command-\w+)\b.*?</\1>", " ", prompt)
    asked = store.allowances(prompt)
    live(ctx, "busy")
    with ctx.store as state:
        state["transcript"] = ctx.event.get("transcript_path") or state["transcript"]
        state["turn"] += 1
        state["tools_this_turn"], state["pending"] = 0, []
        state["read_all"], state["lines"] = bool(disclose.READ_ALL.search(given)), {}
        state["replaced"], state["asserted"], state["quiet"] = {}, {}, 0
        state["stub_ok"] = state["stub_ok"] or wants_stub(given)
        if rules.CREATE_WORDS.search(given):
            state["missing"] = [m for m in state["missing"] if os.path.splitext(os.path.basename(m))[0] not in given]
        if ctx.event.get("attachments"):
            state["visual_turn"] = state["turn"]
        for rule, scope in asked:
            if rule in store.RULES:
                state["allow"][rule] = scope
        ctx.store.add("user", claims.numbers(given, True) - ctx.store.items("user"))
        ctx.store.add("seen", claims.numbers(prompt, True) - ctx.store.items("seen"))
        ctx.store.add("ids", rules.identifiers(prompt) - ctx.store.items("ids"))
    granted = [(r, s) for r, s in asked if r in store.RULES]
    for rule, _ in asked:
        if rule not in store.RULES:
            ctx.notes.append("ferule: no rule called %s. Rules: %s" % (rule, ", ".join(store.RULES)))
    if not granted:
        return {}
    text = "; ".join("%s %s" % (r, "for this session" if s == "session" else "for the next hit") for r, s in granted)
    ctx.notes.append("ferule: allowed " + text)
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "ferule: the user allowed " + text + "."}}


def raw_files(ctx, folders=None):
    """{path: [size, mtime_ns]} of raw files, looking a few levels deep, or only below the given folders."""
    found, visited = {}, 0
    patterns = ctx.config["raw"]
    for base, dirs, files in itertools.chain.from_iterable(map(os.walk, [ctx.root] if folders is None else folders)):
        folder = os.path.relpath(base, ctx.root)
        inside = folder != "." and rules.match_rel(os.path.join(folder, "x"), patterns)
        dirs[:] = [d for d in dirs if d not in EXEMPT_DIRS and (inside or folder.count(os.sep) < 3 and not d.startswith("."))]
        visited += 1
        if visited > 20000 or len(found) > 20000:
            break
        if not inside:  # single files matter only for patterns that do not end in /**
            files = [f for f in files if rules.match_rel(os.path.join(folder, f), [p for p in patterns if not p.endswith("/**")])] \
                if any(not p.endswith("/**") for p in patterns) else []
        for name in files:
            path = os.path.join(base, name)
            if name != ".DS_Store" and os.path.isfile(path):
                info = os.stat(path)
                found[path] = [info.st_size, info.st_mtime_ns]
    return found


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def session_start(ctx):
    if "raw-data" not in ctx.config["off"] and ctx.store.read_json("raw.json") is None:
        files = raw_files(ctx)
        hashed = sum(size for size, _ in files.values()) <= HASH_LIMIT
        for path in files if hashed else []:
            files[path].append(sha256(path))
        ctx.store.write_json("raw.json", {"hashed": hashed, "files": files})
        if not hashed:
            ctx.notes.append("ferule: raw data is over 200 MB, so changes are detected by size and modification time only.")
    off = [r for r in ctx.config["off"] if r != "touches-ferule"]
    if off:
        ctx.notes.append("ferule: .ferule.json in this project switches off: " + ", ".join(off))
    root = os.path.realpath(ctx.root)
    if not shadow.too_broad(root) and ctx.event.get("source") != "compact" and "vanished" not in ctx.config["off"]:
        if not os.path.exists(ctx.store.file("inventory")):
            shadow._store(ctx.store.file("inventory"), inventory.scan(root, None, (), 5))
        system.background([sys.executable, os.path.abspath(__file__), "--baseline", store.data_dir(), root])
    if sys.platform in ("darwin", "win32") and os.path.exists(os.path.join(store.data_dir(), "pet", "on")):
        system.background([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pet.py"), "--back"])
    live(ctx, "idle")
    with ctx.store as state:
        state["transcript"] = ctx.event.get("transcript_path") or state["transcript"]
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": CODE_OF_CONDUCT}}


def raw_changes(ctx, told):
    base = ctx.store.read_json("raw.json")
    if base is None:
        return []
    folders = {os.path.dirname(p) for p in base["files"]}
    top = [d for d in folders if not any(d.startswith(o + os.sep) for o in folders)]
    old, now, changed = base["files"], raw_files(ctx, top), []
    for path in sorted(set(old) | set(now)):
        if path not in now:
            changed.append((path, "deleted"))
        elif path not in old:
            changed.append((path, "new"))
        elif old[path][:2] != now[path] and not (base["hashed"] and old[path][0] == now[path][0] and sha256(path) == old[path][2]):
            changed.append((path, "modified"))
    keys = ["%s:%s:%s" % (p, kind, now.get(p, [0, 0])[1]) for p, kind in changed]
    return [(k, "%s (%s)" % (rules.show(p, ctx.root), kind)) for k, (p, kind) in zip(keys, changed) if k not in told]


def stop(ctx):
    order = ctx.run("self-check", whipped, ctx)
    if order:
        return {"decision": "block", "reason": order}
    result = ended(ctx)
    live(ctx, "busy" if result.get("decision") else "idle")
    return result


def ended(ctx):
    message, again = ctx.event.get("last_assistant_message") or "", ctx.event.get("stop_hook_active")
    state = ctx.store.load()
    told, found, own = set(state["told"]), [], []

    def numbers_left():
        listed = [c for c in claims.claimed_numbers(message, state["tools_this_turn"] > 0) if c[0] not in told and c[0] + claims.FLIPPED not in told]
        seen, written = ctx.store.items("seen"), ctx.store.items("self")
        left, mine = claims.untraced_numbers(listed, seen, written)
        if left:
            extra = set()
            for text in transcript(ctx.event.get("transcript_path")):
                extra |= claims.numbers(text, True)
            left, mine = claims.untraced_numbers(listed, seen | (extra - written), written)
        return left, mine
    left, own = ctx.run("untraced-number", numbers_left) or ([], [])
    tests = ctx.run("unproven-tests", lambda: claims.unproven_tests(claims.test_claims(message), state["tests"], state["last_edit"]))
    raw = ctx.run("raw-data", raw_changes, ctx, state["raw_told"]) or []
    visual = state["visual_turn"] == state["turn"]
    if left and (again or visual):
        ctx.notes.append("ferule · numbers with no source in this session: %s%s" % (
            ", ".join(left[:12]), "" if again else " (an image or PDF was read, so they may come from there)"))
    elif left:
        found.append(claims.untraced_number(left))
    if tests and again:
        ctx.notes.append("ferule · still unproven: %s" % tests.reason.split(". Run the tests")[0])
    elif tests:
        found.append(tests)
    quiet = ctx.run("undisclosed", disclose.undisclosed, message, state)
    if quiet and state["quiet"] < 2:  # said "done" after the first time: look again, once
        found.append(quiet)
        with ctx.store as s:
            s["quiet"] += 1
    elif quiet:
        ctx.notes.append("ferule · asked twice, still not in the reply: " + quiet.reason.split(": ", 1)[-1])
    if raw:
        ctx.notes.append("ferule · raw data changed during this session: " + system.slashes(", ".join(t for _, t in raw[:10]))
                         + (" and %d more" % (len(raw) - 10) if len(raw) > 10 else ""))
    if own or raw or left and (again or visual):
        with ctx.store as s:
            s["self_written"] = list(dict.fromkeys(s["self_written"] + own))[-200:]
            s["raw_told"] += [k for k, _ in raw]
            s["told"] = list(dict.fromkeys(s["told"] + (left if again or visual else [])))[-500:]
    reason, user, stopped = finish(ctx, found)
    if user:
        ctx.notes.append(user)
    owed = None
    if state["check"]:
        with ctx.store as s:
            owed, note = selfcheck.settle(s, message)
        if note:
            ctx.notes.append(note)
    return {"decision": "block", "reason": "\n\n".join(x for x in (reason if stopped else "", owed) if x)} if stopped or owed else {}


def after_tool(ctx, failed):
    result = post_tool(ctx, failed) or {}
    order = ctx.run("self-check", whipped, ctx)
    if order:
        out = result.setdefault("hookSpecificOutput", {"hookEventName": ctx.event["hook_event_name"]})
        out["additionalContext"] = "\n\n".join(x for x in (out.get("additionalContext"), order) if x)
    if not ctx.event.get("agent_id"):
        live(ctx, "busy")
    return result


HANDLERS = {"PreToolUse": pre_tool, "PostToolUse": lambda c: after_tool(c, False), "PostToolUseFailure": lambda c: after_tool(c, True),
            "UserPromptSubmit": prompt_submit, "SessionStart": session_start, "Stop": stop, "SessionEnd": lambda c: live(c, "gone")}


def lash(session):
    """For the module: take the request of this session and print what the model is to be told."""
    order = whipped(Context({"session_id": session}))
    if order:
        sys.stdout.reconfigure(encoding="utf-8")
        print(order)


def silent(ctx, handler):
    """Switched off: the record is kept, so that nothing looks invented once it is on again, but not a word reaches the session."""
    name = ctx.event["hook_event_name"]
    if name == "PreToolUse":
        return {}
    before = len(ctx.store.load()["hits"])
    if name == "Stop":
        live(ctx, "idle")
    else:
        handler(ctx)
    with ctx.store as state:
        del state["hits"][before:]
        state.update(check=None, replaced={}, asserted={}, quiet=0)
    return {}


def main():
    try:
        event = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        handler = HANDLERS.get(event.get("hook_event_name"))
        if not handler:
            return {}
        ctx = Context(event)
        with contextlib.suppress(OSError):  # where the module finds Python on Windows
            if system.WINDOWS and event["hook_event_name"] == "SessionStart":
                with open(os.path.join(store.data_dir(), "python"), "w", encoding="utf-8") as f:
                    f.write(sys.executable)
        if store.is_off():
            return silent(ctx, handler)
        result = handler(ctx) or {}
        notes = ctx.notes + ctx.errors + (["ferule: " + ctx.store.warning] if ctx.store.warning else [])
        if notes:
            result["systemMessage"] = "\n".join(notes)[:9500]
        return result
    except Exception as e:  # never lock the user out, never fail silently
        return {"systemMessage": "ferule error: %s: %s. This action was not checked." % (type(e).__name__, e)}


def important(path):
    return os.path.splitext(path)[1].lower() in rules.CODE_EXT | rules.MANUSCRIPT_EXT | rules.TABLE_EXT | rules.JSON_EXT | inventory.DATA_EXT \
        | {".bib", ".pdf", ".ipynb", ".txt"}


if __name__ == "__main__":
    if sys.argv[1:2] == ["--baseline"]:
        sys.exit(shadow.refresh_baseline(sys.argv[2], sys.argv[3], important))
    if sys.argv[1:2] == ["--lash"]:
        sys.exit(lash(sys.argv[2]))
    output = main()
    if output:
        print(json.dumps(output))
