"""Print this session's ferule record: report.py DATA_DIR SESSION_ID"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
from store import Store  # noqa: E402


def report(base, session_id):
    path = os.path.join(base, "sessions")
    if not os.path.isdir(os.path.join(path, session_id)):
        return "ferule: no record for session %s" % session_id
    state = Store(session_id, base).load()
    lines = ["ferule report · session " + session_id, "", "Hits: %d" % len(state["hits"])]
    for h in state["hits"]:
        lines.append("  ✋%d  %s  %-17s %s  [%s]" % (h["n"], h["time"], h["rule"], h["what"],
                                                   "let through by the user" if h["released"] else "stopped"))
    lines += ["", "Snapshots: %d" % len(state["snapshots"])]
    for s in state["snapshots"]:
        lines.append("  " + s["ref"] + ("  (%s)" % s["top"] if s["top"] else ""))
        lines += ["    " + c for c in s["restore"]]
        if s["unsaved"]:
            lines.append("    NOT saved: " + ", ".join(s["unsaved"][:10]))
    own = state["self_written"]
    lines += ["", "self-written numbers (reported, but found only in files Claude wrote, never in any output): "
              + (", ".join(own) if own else "none")]
    if state["partial"]:
        lines += ["", "Coverage: the project was too large to list completely after every command, so some deletions may have been missed."]
    for name in sorted(os.listdir(os.path.join(base, "shadow"))) if os.path.isdir(os.path.join(base, "shadow")) else []:
        status = os.path.join(base, "shadow", name, "status.json")
        if os.path.isfile(status):
            with open(status, encoding="utf-8") as f:
                s = json.load(f)
            lines += ["", "Baseline copy of %s: %s, %d files, %d left out (over 50 MB, offline or not copyable)" % (
                s["root"], "complete" if s["done"] else "not possible on this file system" if not s["supported"] else "unfinished", s["files"], s["left_out"])]
    if state["allow"]:
        lines += ["", "Active allowances: " + ", ".join("%s (%s)" % kv for kv in state["allow"].items())]
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: report.py DATA_DIR SESSION_ID")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(report(sys.argv[1], sys.argv[2]))
