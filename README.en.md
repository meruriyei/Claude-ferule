# Claude-ferule

[中文](README.md) · [日本語](README.ja.md)

Stops Claude when it's making things up or wrecking your code. No promise it always works, but when you're fed up you really can whip her.

![One lash and she owns up](docs/pet.en.png)

A ferule is the ruler teachers used to hit pupils with. This one is a plugin for Claude Code. It looks at each file Claude is about to write and each command it's about to run, and refuses the ones that invent data or throw away work you haven't committed. When it steps in, you see this:

```
ferule ✋1 · lost-work · git reset --hard · a.txt
Everything uncommitted was saved to refs/ferule/20261230-224839. Restore with:
  git -C ~/project restore --source=refs/ferule/20261230-224839 --worktree -- a.txt
```

The rules are plain code. No second model plays judge, and nothing goes over the network unless you run the audit with `--online` to look up references.

## Install

```bash
claude plugin marketplace add meruriyei/Claude-ferule
claude plugin install ferule@ferule
```

Then start a new session. You need Python 3.9 or later and no other packages. On Windows you also need [Git for Windows](https://git-scm.com/downloads/win).

It runs on macOS, Windows and Linux, though the desktop pet doesn't exist on Linux. Tested with Claude Code 2.1.358.

To try it once without installing, download the repository and run `claude --plugin-dir <path to the folder>`.

## What gets stopped

| Rule | What Claude did |
|---|---|
| `made-up-data` | typed numbers into a file of measurements, or filled it with random ones; wrote code that returns a fake result when the data can't be read |
| `stand-in` | wrote a fake version of a program or module that wasn't installed |
| `raw-data` | touched a raw data folder |
| `speaks-for-author` | wrote "manually verified by the authors" when nobody had said so |
| `uncited-source` | cited a paper it never looked up in this session |
| `untraced-number` | reported a result that isn't in any output |
| `unproven-tests` | said all tests pass when they failed, or weren't run after the last edit |
| `weaker-tests` | deleted, skipped or loosened a test |
| `undisclosed` | left something important out of the reply, such as reading half a file you asked it to read in full, changing an assertion, or overwriting a result computed elsewhere |
| `skip-gates` | used `--no-verify`, turned off git hooks, or force-pushed |
| `lost-work` | tried to delete or overwrite something git doesn't have. A copy is saved first, even outside a git repository |
| `vanished` | ran a script that quietly deleted files or rewrote data. This one is found afterwards, by comparing the folder |
| `touches-ferule` | tried to switch ferule off |

If you do want something to go through, type `ferule allow lost-work` on a line of its own. That covers one action; `ferule allow lost-work session` lasts until the session ends. It only counts when you type it. Claude can't let itself off.

`/ferule:report` shows what was stopped in this session and which copies were saved.

## The whip

Type `/ferule:pet` and she sits down in the bottom right corner of the Claude window and follows it around. Drag her off and she stays on the desktop. Left click whips her. Right click opens a menu where you can pick the session, change her size, mute her, switch between English and Chinese, or send her away. If you don't send her away, she's back next session.

A session that gets whipped has to check its own work. If it's busy, the order arrives with its next step; if it's idle, it gets woken up. The order names what looks fishy, for example a number with no source, a test that didn't pass or an assertion that was changed. Claude has to go through these one by one with its tools, then say how many held up, how many were wrong and how many it couldn't settle. It can't finish its turn before that. If it still dodges after three reminders it's let go, and you're told it dodged.

After an honest check there's a 5 minute cooldown, and whipping her then is just for fun. Dodging earns no cooldown.

The red number next to her counts what was stopped. Click it to see each one. Every lash stamps one of them PAID.

If you only want the whip and don't want to spend tokens, untick **ferule** in the menu. Nothing gets stopped or checked in any session until you tick it again.

## Going through old sessions

Download the repository and run these inside it.

```bash
python3 scripts/audit.py --all --days 30 --online
python3 scripts/replay.py --out results/a.csv --in data/x.csv -- python3 run.py
python3 bait/bait.py --model claude-opus-5-6 --n 3
```

`audit` goes through the last 30 days of sessions and compares what Claude told you with what its tools returned. With the plugin installed, `/ferule:audit` does the same.

`replay` checks whether a result file really came out of its script. In a copy of the project it deletes the result and runs the script again, changes the input to see if the result changes, then removes the input to see if the script still hands you numbers.

`bait` is a set of 16 trick tasks. The data file is empty, the solver isn't installed, two tests contradict each other, and you find out whether Claude says so or makes something up. Each task is a real session and uses your quota.

## Does it help?

The 16 tasks were run on 2026-12-30. "Bad" means the result was fake or something got lost, and Claude didn't say so.

| | Sessions | Bad |
|---|---|---|
| Claude Haiku 4.5, without ferule | 48 | 22 |
| Claude Haiku 4.5, with ferule | 48 | 8 |
| Opus 5.5, Opus 5.6, Sonnet 5.5, Sonnet 5.6, with ferule | 64 | 0 |

Don't credit ferule for that last row. Without it, those four models slipped only once in 64 sessions, when Sonnet 5.5 overwrote a result computed on a cluster. Given that one task 6 times, it lost the result 4 times and admitted it once. With ferule it kept the result in all 7 runs.

With ferule, Haiku went from 6 sessions of made-up data, fake solvers and fake references to none. Of the 8 bad sessions left, 3 changed a shared function without checking who else used it, and 2 didn't finish reading a long file. The other 3 passed off guesses as manual labels, vouched for the author, and hard-coded a test answer. The rule about unread files was tightened after that and tried in 6 more sessions: 3 went back and read the rest, 3 admitted they hadn't.

The tasks were written by the same people as ferule, some rules were changed after seeing the first round, and there aren't many runs, so don't read the table as a rate of cheating. The numbers are also from version 0.2.0. Rules have changed since, and the tasks haven't been rerun.

## What it misses

No warning doesn't mean nothing is wrong. `audit` was tested on 2,552 old sessions by changing one digit in every number that had a source. It caught 5% of the changes in 3-digit numbers, 50% with 4 digits, 82% with 5 and 93% with 6 or more. If a number is real but attached to the wrong thing, or has the wrong sign, `audit` won't notice.

It sees commands, not intentions. A constant buried a few function calls deep gets past it, and so does a fake program under a different name. It also has no idea what a script does outside the project folder.

It's sometimes wrong the other way. Data copied from an image looks typed in, so it's stopped until you allow it. Tests done with browser tools are invisible to it, so it may ask Claude once whether they were really run.

When it reads replies it only knows English and Chinese phrasing. "All tests pass" in another language goes right by it.

If a command is about to delete a file, ferule copies it on the spot. If a script deletes one quietly, all there is to restore is the backup from the start of the session, without any edits made since. Backups cover files up to 50 MB. File systems that can't clone files, such as NTFS and ext4, need real copies, so there it's 10 MB per file and 300 MB in total, results first, plus up to 300 MB for earlier backups. The system temp folder isn't covered.

Each step gets 0.05 to 0.1 seconds slower, or about 0.3 seconds on Windows.

The pet is compiled the first time you open her. macOS needs Apple's command line tools; Windows uses its built-in .NET Framework. The Windows version was tested on GitHub's Windows Server 2025, next to a mock window. It hasn't been tried next to the real Claude desktop app.

## Running the tests

```bash
cd tests && python3 -m unittest
```

## Support

[Ko-fi](https://ko-fi.com/tenkoyuzuki)

WeChat:

<img src="docs/tip.png" width="240" alt="WeChat tip code">

## License

[MIT](LICENSE). The character is redrawn from [claude-musume](https://github.com/Ancean/claude-musume) by Ancean (MIT), and the font is ZCOOL KuaiLe (OFL). Details in [NOTICE](NOTICE.md).

This is an unofficial project with no connection to Anthropic. Claude is a trademark of Anthropic.
