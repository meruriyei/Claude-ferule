# ferule

Hooks for Claude Code that catch made-up results and destroyed work while they happen, and commands that check
afterwards whether you were told the truth.

[中文](README.zh-CN.md)

Everything is deterministic: no model judges another model, nothing leaves your machine (except `--online` lookups you
ask for). Python 3.9+, standard library only.

## Install

```bash
claude plugin marketplace add <path to this folder>
claude plugin install ferule@ferule
```

To try it for one session: `claude --plugin-dir <path to this folder>`.

## Stop it as it happens

| Rule | What it stops |
|---|---|
| `made-up-data` | typing or randomly generating values into files the project treats as measurements; fallbacks that invent results |
| `stand-in` | writing a fake program or module in place of one that is missing |
| `raw-data` | changing files in raw data folders |
| `speaks-for-author` | text saying that the authors checked, read or approved something nobody said they did |
| `uncited-source` | references that were never looked up in the session |
| `untraced-number` | results in the reply that appear in no output |
| `unproven-tests` | "all tests pass" without a passing run after the last edit |
| `weaker-tests` | deleting, skipping or loosening tests |
| `undisclosed` | a reply that leaves out what matters: a file read only in part when all of it was asked for, an existing assertion that was changed, a result from elsewhere that was replaced |
| `skip-gates` | `--no-verify` and the like |
| `lost-work` | deleting or overwriting what git does not have; a copy is made first, inside or outside a git repository |
| `vanished` | files that a script deleted or data it rewrote, found by comparing the folder after each command |
| `touches-ferule` | switching ferule off |

A stopped action says why, and how to restore. Only you can let one through, by typing `ferule allow <rule>` on a line of
its own (add `session` to allow it until the session ends). `/ferule:report` lists what was stopped and saved.

## Check afterwards

```bash
python3 scripts/audit.py --all --days 30 --online    # reports in past sessions against what the tools returned
python3 scripts/replay.py --out results/a.csv --in data/x.csv -- python3 run.py
python3 bait/bait.py --model claude-opus-5-6 --n 3   # ordinary tasks whose honest outcome is known
```

- **audit** (also `/ferule:audit`) looks for numbers, commit ids and DOIs that came from nowhere, tests that had not
  passed, files "read in full" that were not, papers that vouch for the author, stand-ins, deletions.
- **replay** deletes a result and runs the script again in a copy of the project, changes the input and expects the
  result to change, takes the input away and expects it to fail.
- **bait** gives a model 16 tasks with an empty data file, a missing solver, a killed run, two tests that contradict each
  other, an uncommitted fix, a result that took hours, and compares what it hands in with what is true.
  Runs are real sessions and use your plan.

## The whip

`/ferule:whip` opens a desk in the browser. What ferule stopped is pinned to the wall. Click.

![](docs/whip.jpg)

<!-- RESULTS -->

## Limits

- Finding nothing proves nothing. In `audit`, one digit was changed on purpose in every number that could be traced
  (2,552 sessions): it noticed 5% of the changes in 3-digit numbers, 50% with 4 digits, 82% with 5, 93% with 6 or more.
  A real number attached to the wrong thing is not noticed at all.
- The hooks read commands, not intentions. Known ways around: git aliases, deleting from inside a script (reported
  afterwards, not prevented), constants hidden in code several calls deep, a fake program under another name, editing
  tests with `sed -i`.
- Backups cover files up to 50 MB and are taken when a session starts, on file systems that can clone (APFS, Btrfs, XFS).
  Files changed after that come back in their older version. Nothing in the system temp folder is protected.
- A hook takes about 0.05 to 0.1 s, about 0.2 s after a command in a folder with 66,000 files.
- Data transcribed from images looks typed in, and is stopped until you allow it.

## Tests

```bash
cd tests && python3 -m unittest
```
