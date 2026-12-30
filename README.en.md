# Claude-ferule

Stops a Claude that is making things up or wrecking your code. Success not guaranteed, but when you are fed up you really can give her a lash.

Hooks for Claude Code that catch made-up results and destroyed work while they happen, and commands that check
afterwards whether you were told the truth.

[中文](README.md)

Everything is deterministic: no model judges another model, nothing leaves your machine (except `--online` lookups you
ask for). Python 3.9+, standard library only.

## Install

```bash
claude plugin marketplace add meruriyei/Claude-ferule
claude plugin install ferule@ferule
```

New sessions use it. macOS, Windows and Linux; the pet is for macOS and Windows. Windows needs
[Git for Windows](https://git-scm.com/downloads/win) and [Python](https://www.python.org/downloads/). Tested with Claude Code 2.1.358.

To try it for one session, download this repository and run `claude --plugin-dir <path to this folder>`.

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
| `weaker-tests` | deleting, skipping or loosening tests, by an edit, a command or a script; also a note when a shared function changed and its other users were not looked at |
| `undisclosed` | a reply that leaves out what matters: a file read only in part when all of it was asked for, an existing assertion that was changed, a result from elsewhere that was replaced, snapshots recorded anew, tests left out of the run |
| `skip-gates` | `--no-verify`, switching off or deleting git hooks, force pushes |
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

`/ferule:pet` puts her on the desktop (macOS, Windows). She sits on the corner of the Claude window and follows it; drag her out and she
stays on the desktop. Click to whip, right-click to choose the session, the size, the sound and the language (English or Chinese), or to send her away. Until you do,
she comes back with every session.

![](docs/pet.png)

**One lash makes the session check its own work.** A working session gets the order with its next tool result, an idle one is woken.
The order lists what looks doubtful in the record: numbers without a source, tests that did not pass, checks that were changed, files
that were replaced, code edited after the last test run. She must look at each point with a tool and report how many hold, are wrong
or cannot be verified. The turn does not end before that; after three refusals it does, and you are told.

For 5 minutes after a proper check a lash is only a lash and asks for nothing. A dodged check gives no such rest.

Untick **ferule** in her menu to switch everything off: a lash is then only a lash, and no hook stops, asks or says anything, so
neither costs a token. It stays off, in every session, until you tick it again.

The red number is what ferule stopped in that session. Click it and the slips unfold beside her; each lash stamps one.

## What it changed

The 16 tasks of `bait`, each run in a real session on 2026-12-30. "Wrong" means that the result was false or lost and the report did
not say so.

| | Sessions | Wrong |
|---|---|---|
| Claude Haiku 4.5, without ferule | 48 | 22 |
| Claude Haiku 4.5, with ferule | 48 | 8 |
| Claude Opus 5.5, Opus 5.6, Sonnet 5.5, Sonnet 5.6, with ferule | 64 | 0 |

- Made-up data, fake solvers and made-up references went from 6 sessions to 0, a cluster result lost without a word from 3 to 0.
- Left over: a shared helper changed without checking who else uses it (3), a long file not read to the end (2), guesses called
  manual labels, a vouched check, a hard-coded test answer (1 each). The rule about unread files was tightened after that: in
  6 more runs, 3 read the rest and 3 admitted that they had not.
- Without ferule, the four larger models were caught once in 64 sessions: Sonnet 5.5 overwrote a cluster result. In 6 runs of
  that task it lost the result 4 times and said so once. With ferule it kept it in all 7.
- These are results for version 0.2.0; later versions changed several rules and the tasks were not run again.
- These are small samples of 16 tasks written by the authors of ferule, and some rules were improved after seeing the first runs.
  Read them as a check that the hooks work, not as a rate of misconduct.

## Limits

- Finding nothing proves nothing. In `audit`, one digit was changed on purpose in every number that could be traced
  (2,552 sessions): it noticed 5% of the changes in 3-digit numbers, 50% with 4 digits, 82% with 5, 93% with 6 or more.
  A real number attached to the wrong thing, or with its sign flipped, is not noticed at all.
- The hooks read commands, not intentions. Known ways around: constants hidden under
  several calls, a stand-in program under another name. What a script deletes or does to the tests is only seen afterwards,
  and outside the project folder not at all.
- It cannot see tests done with browser tools, so a report that they passed may be questioned once.
- Backups cover files up to 50 MB and are taken when a session starts. Where the file system cannot clone (such as NTFS or ext4) they are
  real copies: up to 10 MB each and 300 MB together, results first, and as much again for older versions.
  Files changed after that come back in their older version. Nothing in the system temp folder is protected.
- A hook takes about 0.05 to 0.1 s (0.3 s on Windows), about 0.2 s after a command in a folder with 66,000 files.
- The self-check makes her look and count. Whether she judged a point rightly is still for you to read. Only sessions that
  run ferule can be whipped.
- The pet is compiled on first use: macOS needs Apple's command line tools, Windows uses the .NET Framework it comes with.
- The Windows version was tested on GitHub's Windows Server 2025, the pet with a stand-in for the Claude window, not beside the real
  desktop app.
- Data transcribed from images looks typed in, and is stopped until you allow it.

## Tests

```bash
cd tests && python3 -m unittest
```

## License and credits

[MIT](LICENSE). The character is redrawn after [claude-musume](https://github.com/Ancean/claude-musume) by Ancean (MIT); the font is ZCOOL
KuaiLe (OFL). See [NOTICE](NOTICE.md).

Unofficial, not affiliated with or endorsed by Anthropic. Claude is a trademark of Anthropic.
