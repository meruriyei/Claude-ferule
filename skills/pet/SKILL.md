---
name: pet
description: Put the ferule desktop pet on the screen (macOS), a small Claude at her laptop on the corner of the Claude window. Clicking her cracks the whip and makes the session check its own work. Use when the user asks for the pet, or for her to come back.
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/pet.py")
---

Run `CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" python3 "${CLAUDE_PLUGIN_ROOT}/scripts/pet.py"` and pass on what it prints. If it fails on another system, offer the whip skill instead.
