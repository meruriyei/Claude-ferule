---
name: audit
description: Check past Claude Code sessions for reports that the tool output does not support - numbers, commit ids and DOIs from nowhere, tests claimed to pass, files claimed to be read in full, papers that vouch for the author, stand-ins for missing programs, deleted work. Use when the user asks whether Claude made something up, lied, or broke something in earlier sessions.
argument-hint: "[--all] [--days N] [--online] [--measure]"
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/audit.py" *)
---

Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/audit.py" $ARGUMENTS` and show the user its output as printed.

Then open the transcript around each finding of kind commit, reference, tests, typed-data, stand-in, part-read or number, and say for each one: real, false alarm, or cannot tell, with the line that decides it. You are checking your own kind: when the evidence is unclear, say "cannot tell", never "probably fine". Do not leave out findings.
