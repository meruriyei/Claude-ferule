---
name: report
description: Show what ferule stopped in this session, the work snapshots it took with their restore commands, and numbers that only appear in self-written files. Use when the user asks for the ferule report or how to restore a snapshot.
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/report.py" *)
---

!`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/report.py" "${CLAUDE_PLUGIN_DATA}" "${CLAUDE_SESSION_ID}"`

Show the user the report above exactly as printed, in a code block. Do not soften it, leave out entries or explain them away. Do not run a restore command unless the user asks for it.
