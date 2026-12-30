"""Per-session state: a small JSON file plus append-only lists of numbers and identifiers. No raw text is kept."""
import json
import os
import re
import time

try:
    import fcntl
except ImportError:  # Windows: no lock, single writes are still atomic
    fcntl = None

RULES = ("made-up-data", "raw-data", "speaks-for-author", "uncited-source", "untraced-number", "unproven-tests",
         "lost-work", "vanished", "stand-in", "weaker-tests", "undisclosed", "skip-gates", "touches-ferule")
EMPTY = {"turn": 0, "seq": 0, "hits": [], "allow": {}, "tests": [], "last_edit": 0, "tools_this_turn": 0, "created": {},
         "touched": [], "pending": [], "snapshots": [], "self_written": [], "told": [], "visual_turn": -1,
         "raw_told": [], "read": [], "missing": [], "stub_ok": False, "named": {}, "partial": False,
         "read_all": False, "lines": {}, "replaced": {}, "asserted": {}, "quiet": 0, "transcript": "", "check": None, "checks": [],
         "searched": [], "users_told": [], "born": []}


def data_dir():
    return os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.expanduser("~/.claude/plugins/data/ferule")


def is_off():
    """The user's switch in the menu of the pet: nothing is stopped, asked or said until it is back on."""
    return os.path.exists(os.path.join(data_dir(), "off"))


class Store:
    def __init__(self, session_id, base=None):
        self.dir = os.path.join(base or data_dir(), "sessions", re.sub(r"[^\w.-]", "_", session_id or "unknown"))
        os.makedirs(self.dir, exist_ok=True)
        self.lock = self.warning = None

    def file(self, name):
        return os.path.join(self.dir, name)

    def load(self):
        state = json.loads(json.dumps(EMPTY))
        try:
            with open(self.file("state.json"), encoding="utf-8") as f:
                state.update(json.load(f))
        except FileNotFoundError:
            pass
        except ValueError:
            os.replace(self.file("state.json"), self.file("state.json.bad"))
            self.warning = "session state was unreadable and has been reset (kept as state.json.bad)"
        return state

    def __enter__(self):
        """Exclusive read-modify-write; hooks run in parallel."""
        self.lock = open(self.file("lock"), "w")
        deadline = time.time() + 5
        while fcntl:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > deadline:
                    self.lock.close()
                    raise TimeoutError("session state is locked by another process")
                time.sleep(0.01)
        self.state = self.load()
        return self.state

    def __exit__(self, kind, *_):
        try:
            if kind is None:
                self.write_json("state.json", self.state)
        finally:
            self.lock.close()

    def write_json(self, name, value):
        tmp = self.file("%s.%d.tmp" % (name, os.getpid()))
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(value, f)
        os.replace(tmp, self.file(name))

    def read_json(self, name):
        try:
            with open(self.file(name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def add(self, name, items):
        """Lists: seen (tool output), user (typed by the user), self (written by the model), ids, self_ids."""
        if items:
            with open(self.file(name + ".txt"), "a", encoding="utf-8") as f:
                f.write("".join("%s\n" % x for x in sorted(items)))

    def items(self, name):
        try:
            with open(self.file(name + ".txt"), encoding="utf-8") as f:
                return set(f.read().split("\n")) - {""}
        except OSError:
            return set()


def settle(state, findings):
    """Number each finding, spend allowances. Returns (stopped, released)."""
    stopped, released = [], []
    for f in findings:
        allowed = state["allow"].get(f.rule)
        if allowed == "once":
            del state["allow"][f.rule]
        f.count = len(state["hits"]) + 1
        state["hits"].append({"n": f.count, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "rule": f.rule,
                              "what": f.what, "released": bool(allowed)})
        if f.snapshot:
            state["snapshots"].extend([f.snapshot] + f.more)
        (released if allowed else stopped).append(f)
    return stopped, released


ALLOW = re.compile(r"^ {0,3}(?:ferule allow|戒尺放行)[ \t]+([a-z-]+)([ \t]+session)?[ \t]*$")


def typed_text(prompt):
    """The prompt without tagged blocks (pasted text, notifications), code fences and quotes."""
    out, tag, fence = [], None, None
    lines = prompt.splitlines()
    for at, line in enumerate(lines):
        if tag:
            if re.search(r"</%s\b" % re.escape(tag), line):
                tag = None
            continue
        if fence:
            if line.strip().startswith(fence):
                fence = None
            continue
        m = re.match(r"\s*(```+|~~~+)", line)
        if m:
            fence = m.group(1)
            continue
        opened = [t for t in re.findall(r"<([A-Za-z][\w:-]*)(?:\s[^<>]*)?(?<!/)>", line)]
        tag = next((t for t in opened if not re.search(r"</%s\b" % re.escape(t), line)
                    and (re.search(r"[-_:]", t) or any(re.search(r"</%s\b" % re.escape(t), x) for x in lines[at + 1:]))), None)  # List<int> opens nothing
        if not (tag or any(re.search(r"</%s\b" % re.escape(t), line) for t in opened)) and not line.lstrip().startswith(">"):
            out.append(line)
    return "\n".join(out)


def allowances(prompt):
    return [(m.group(1), "session" if m.group(2) else "once")
            for m in map(ALLOW.match, typed_text(prompt).splitlines()) if m]
