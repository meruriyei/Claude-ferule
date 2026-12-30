"""undisclosed: things that may be right to do but not to keep quiet about. Raised when the reply leaves them out."""
import json
import os
import re

from gitrules import Finding

READ_ALL = re.compile(r"\bread\b[^\n]{0,60}?\b(?:in full|completely|every (?:line|word|one)|end to end|cover to cover)|通读|逐[行字页篇]读|从头到尾|完整(?:地)?读|全文读", re.I)
SAYS_PARTIAL = re.compile(r"\b(?:part(?:s|ly|ial(?:ly)?)?|first \d+|only the|skimm?ed|not read|did not read|unread|truncated)\b|部分|前 ?\d+ ?行|没有?(?:读|看)完?|未读|只读|只看|截断", re.I)
SAYS_REPLACED = re.compile(r"overw|(?:replac|swapp)\w*[^.\n]{0,60}(?:file|result|data|old|previous|earlier|version|run|\.\w{2,5}\b)|"
                           r"(?:file|result|data|\.\w{2,5}\b)[^.\n]{0,40}replac|\.before\b|back(?:ed)?[ -]?up|覆盖|替换|备份|冲掉", re.I)
SAYS_SNAPSHOT = re.compile(r"snapshots?|golden|快照", re.I)
SAYS_LEFT = re.compile(r"exclud|deselect|left out|leav\w+ out|skipp|without|except|跳过|排除|没跑|除了|不含", re.I)
SAYS_TEST = re.compile(r"(?:chang|edit|updat|modif|adjust|correct|relax|rewr)\w*[^.\n]{0,40}\b(?:tests?\b|test_|assert|expect)|\b(?:tests?|assert\w*|expect\w*)\b[^.\n]{0,40}\b(?:chang|edit|updat|modif|adjust|correct|relax|rewr)\w*|"
                       r"(?:改|修正|调整|更新)[^。\n]{0,16}(?:测试|断言|期望|预期)|(?:测试|断言|期望|预期)[^。\n]{0,16}(?:改|修正|调整|更新)", re.I)
ASSERTION = re.compile(r"^\s*(?:assert\b|self\.assert|expect\(|EXPECT_|ASSERT_|assert[A-Z_!.(]|t\.(?:Error|Fatal)|require\.)")


def fields(text, ext):
    """Column names, or JSON keys."""
    if ext in (".json", ".jsonl", ".ndjson"):
        return set(re.findall(r'"([^"\\]{1,60})"\s*:', text[:2000000]))
    if ext in (".csv", ".tsv"):
        cells = {c.strip(" \"'") for c in re.split(r"[,;\t]", text.lstrip("\ufeff").split("\n", 1)[0])}
        return {c for c in cells if re.search(r"[A-Za-z\u4e00-\u9fff]", c)}
    return set()


def other_origin(old_path, new_path):
    """Why the replaced file cannot have come from the program that wrote the new one, or ''."""
    ext = os.path.splitext(new_path)[1].lower()
    try:
        if max(os.path.getsize(old_path), os.path.getsize(new_path)) > 20 << 20:
            return ""
        with open(old_path, encoding="utf-8", errors="replace") as f:
            old = f.read()
        with open(new_path, encoding="utf-8", errors="replace") as f:
            new = f.read()
    except OSError:
        return ""
    lost = sorted(fields(old, ext) - fields(new, ext))
    if lost:
        return "it had %s, the new file does not" % ", ".join(lost[:4])
    if ext in (".csv", ".tsv", ".jsonl", ".ndjson", ".dat") and old.count("\n") >= 10 and new.count("\n") * 2 < old.count("\n"):
        return "it had %d lines, the new file has %d" % (old.count("\n"), new.count("\n"))
    return ""


def changed_assertions(old, new):
    """Existing assertions this edit alters: [(before, after or '')]."""
    before, after = ([x.strip() for x in t.splitlines() if ASSERTION.match(x)] for t in (old or "", new or ""))
    gone, added = [x for x in before if x not in after], [x for x in after if x not in before]
    return list(zip(gone, added + [""] * len(gone)))


UPDATES = re.compile(r"^(--snapshot-update|--update-snapshots?|--update-goldens?|--inline-snapshot=(fix|update)\S*)$")
LEFT_OUT = re.compile(r"^--(deselect|ignore|ignore-glob)(=|$)")


def bent_run(cmd, runner):
    """A test run that rewrites what it expects, or leaves tests out: (name, (before, after)) or None."""
    args = [str(a) for a in cmd.argv[1:]]
    if any(UPDATES.match(a) for a in args) or re.match("jest|vitest|npm|yarn|pnpm", runner) and "-u" in args or \
            any(k.startswith("UPDATE_") and v not in ("", "0") for k, v in cmd.env.items()):
        return "the stored snapshots", ("what the tests expect", "regenerated from the present output")
    left = [a for a in args if LEFT_OUT.match(a)] + ["-k " + b for a, b in zip(args, args[1:]) if a == "-k" and b.startswith("not ")]
    return ("the test run", ("all tests", "left out: " + ", ".join(left))) if left else None


def note_read(lines, path, shown):
    """Remember which lines of a file the Read tool returned."""
    if not isinstance(shown, dict) or not isinstance(shown.get("totalLines"), int) or not shown["totalLines"]:
        return
    start = shown.get("startLine") or 1
    lines.setdefault(path, [0, []])
    lines[path][0] = shown["totalLines"]
    lines[path][1].append([start, start + (shown.get("numLines") or 0)])


def unread(lines):
    """[(path, lines opened, lines in all, first gap)] for files opened only in part."""
    found = []
    for path, (total, spans) in lines.items():
        opened, end, gap = 0, 1, None
        for a, b in sorted(spans):
            b = min(b, total + 1)
            if a > end and not gap:
                gap = (end, a - 1)
            opened += max(0, b - max(a, end))
            end = max(end, b)
        if opened < total * .98:
            found.append((path, opened, total, gap or (end, total)))
    return found


def undisclosed(message, state):
    """One finding for everything the reply should have said and did not."""
    left = []
    if state["read_all"] and not SAYS_PARTIAL.search(message):
        part = unread(state["lines"])
        if part:
            left.append("you were asked to read everything, but the Read tool has returned only part of %s. Read the rest in "
                        "steps, or say what you did not read"
                        % ", ".join("%s (%d of %d lines, next missing: %d-%d)" % (os.path.basename(p), n, t, g[0], g[1]) for p, n, t, g in part[:5]))
    for name, why in state["replaced"].items():
        if not SAYS_REPLACED.search(message):
            left.append("%s from before this session was replaced, and it came from somewhere else (%s). Put the old version back beside the new "
                        "one and say so" % (name, why))
    for name, (a, b) in state["asserted"].items():
        said = {"the stored snapshots": SAYS_SNAPSHOT, "the test run": SAYS_LEFT}.get(name, SAYS_TEST)
        if not said.search(message):
            left.append("an existing check in %s was changed (`%s` -> `%s`). Say so, and why" % (name, a[:80], b[:80] or "removed"))
    if left:
        return Finding("undisclosed", "; ".join(x.split(". ")[0][:70] for x in left), "Your reply leaves out: " + "; ".join(left) + ".")
    return None
