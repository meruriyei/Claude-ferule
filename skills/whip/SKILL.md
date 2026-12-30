---
name: whip
description: Open the ferule desk in the browser, where every rule Claude broke is pinned to the wall and can be punished with a whip. Use when the user asks for the whip, or wants to whip or punish Claude.
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/whip.py" *)
---

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/whip.py"` in the background and give the user the address it prints. Say nothing in your own defence.
