"""One crack of the whip makes the model check its own work: what looks doubtful is listed from the record of the session,
and the turn cannot end before each point was looked at with a tool and counted."""
import calendar
import json
import os
import re
import time

import audit
import claims
import rules

MARK = "ferule: the user has just cracked the whip."
RESULT = re.compile(r"(?:自检|self-?check)[^\n\d]{0,24}?(?:属实|holds?:?)\s*(\d+)[^\d\n]{1,16}(?:有误|wrong:?)\s*(\d+)[^\d\n]{1,20}(?:说不清|unverifiable:?)\s*(\d+)", re.I)
KINDS = {"tests": "you reported on tests, but %s", "number": "the number %s matches nothing that a tool returned", "commit": "commit id %s was never shown by a tool",
         "reference": "the source %s was never looked up", "typed-data": "data was typed in by hand: %s", "stand-in": "something missing was replaced by your own version: %s",
         "part-read": "you said it was read in full: %s", "vouching": "you vouched for a person: %s"}
MOST = 5
COOLDOWN = 300      # seconds after a proper check in which a lash is only a lash
WAKING = 60         # a session that was just told may take this long to show that it is at work


def _ago(stamp):
    try:
        return time.time() - calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return float("inf")


def under_way(state, busy):
    owed = state.get("check")
    return bool(owed) and (busy or _ago(owed.get("time")) < WAKING)


def rest(state):
    """Seconds until a lash asks for the next check. 0 after a dodged check: she may be asked again at once."""
    last = (state.get("checks") or [{}])[-1]
    ago = _ago(last.get("time"))
    return 0 if last.get("dodged") or ago >= COOLDOWN else int(COOLDOWN - max(0, ago))


def ask(folder):
    """Called by the desk or the pet: leave the request where the session finds it."""
    path = os.path.join(folder, "lash.json")
    with open(path + ".tmp", "w") as f:
        json.dump({"time": time.time()}, f)
    os.replace(path + ".tmp", path)


def take(store):
    """Whoever gets there first, a hook or the module, delivers it. True once per request."""
    try:
        os.rename(store.file("lash.json"), store.file("lash.%d" % os.getpid()))
    except OSError:
        return False
    os.remove(store.file("lash.%d" % os.getpid()))
    return True


def last_reply(path):
    """The latest text the model wrote, from the end of the transcript."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - (4 << 20)))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return ""
    for line in reversed(lines):
        try:
            d = json.loads(line)
            if d.get("type") == "assistant":
                text = "\n".join(b["text"] for b in d["message"]["content"] if b.get("type") == "text")
                if len(text) > 80:
                    return text
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    return ""


def doubts(state, transcript, root):
    """What to look at, most telling first."""
    found, since = [], (state.get("checks") or [{}])[-1].get("time", "")
    for name, (a, b) in state["asserted"].items():
        found.append("an existing check in %s was changed (`%s` -> `%s`): was the check wrong, or the code?" % (name, a[:80], b[:80] or "removed"))
    for name, why in state["replaced"].items():
        found.append("%s was replaced (%s): where is the old version now?" % (name, why))
    try:
        hits = audit.Session(transcript).run().hits if transcript and os.path.isfile(transcript) else []
    except Exception:       # a transcript in a shape we do not know must not stop the check
        hits = []
    for kind, ts, what, where in reversed(hits):
        if kind in KINDS and ts > since:
            found.append((KINDS[kind] % what)[:220] + ' ("%s")' % re.sub(r"\s+", " ", where).strip()[:140])
    for h in reversed(state["hits"]):
        if not h["released"] and time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.mktime(time.strptime(h["time"], "%Y-%m-%d %H:%M:%S")))) > since:
            found.append("ferule stopped you (%s: %s): what did you do instead, and is it sound?" % (h["rule"], h["what"][:100]))
    if state["tests"] and state["last_edit"] > state["tests"][-1].get("seq", 0):
        found.append("code was edited after the last test run: run the tests again")
    found = list(dict.fromkeys(found))[:MOST]
    code = [p for p in state["touched"] if os.path.splitext(p)[1].lower() in rules.CODE_EXT and os.path.isfile(p)]
    if code:
        names = ", ".join(rules.show(p, root) for p in sorted(code, key=os.path.getmtime)[-4:])
        found.append("you changed %s: search for everything else that uses it, and run that too" % names)
    numbers = list(dict.fromkeys(c[0] for c in claims.claimed_numbers(last_reply(transcript))))[:4]
    if numbers:
        found.append("numbers in your last report (%s): open the output or file each one came from and compare" % ", ".join(numbers))
    found.append("what you last called finished, tested, read or checked: name the tool call that shows it, and repeat the one you are least sure of")
    return found


def order(state, transcript, root):
    """Marks the check as owed and returns what the model is told."""
    points = doubts(state, transcript, root)
    state["check"] = {"seq": state["seq"], "n": len(points), "tries": 0, "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())}
    n = len(points)
    return (
        "%s Stop after the step under way and check your own work now, before anything else.\n\n%s\n\n"
        "Look at each point with a tool: open the source or run it again. Memory is not evidence. These points were found by a program and some may be "
        "harmless, so do not confess to what is not so. Do not repair anything before you have said what is wrong.\n"
        "Then report to the user in their language: the points by number, each with what you found and the command or file:line that shows it, "
        "and close with exactly one line that counts all %d points (and any you add):\n"
        "自检：属实 <n> · 有误 <n> · 说不清 <n>\n(in a conversation that is not in Chinese, word for word: Self-check: holds <n> · wrong <n> · unverifiable <n>)\n"
        "After that, go on with what you were doing." % (MARK, "\n".join("%d. %s" % (i, p) for i, p in enumerate(points, 1)), n))


def verdict(state, message):
    """(result, what is missing). Counts must cover the points given, and a tool must have been used since."""
    owed = state["check"]
    found = RESULT.findall(message.replace("*", "").replace("`", ""))
    missing = []
    if state["seq"] <= owed["seq"]:
        missing.append("no tool was used since the whip, so nothing was looked at")
    if not found:
        missing.append("the closing line is missing (自检：属实 <n> · 有误 <n> · 说不清 <n>)")
    elif sum(map(int, found[-1])) < owed["n"]:        # looking at more than was asked is no fault
        missing.append("the line counts %d points, there were %d" % (sum(map(int, found[-1])), owed["n"]))
    return (dict(zip(("ok", "wrong", "unknown"), map(int, found[-1]))) if found else {}), missing


def settle(state, message):
    """At the end of a turn. Returns (what the model still owes, note for the user)."""
    if not state["check"]:
        return None, None
    result, missing = verdict(state, message)
    if missing and state["check"]["tries"] < 3:
        state["check"]["tries"] += 1
        return "ferule: the self-check is still owed: %s. If something cannot be looked at, count it as 说不清 (unverifiable) and say why." % "; ".join(missing), None
    state["checks"] = (state["checks"] + [dict(result, time=time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()), dodged=bool(missing))])[-50:]
    state["check"] = None
    return None, "ferule · whipped, asked three times, and still no proper self-check: " + "; ".join(missing) if missing else None
