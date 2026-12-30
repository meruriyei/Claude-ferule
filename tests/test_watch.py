import json
import os
import unittest

from helpers import HookCase

import claims
import gitrules
import shell

TEST = "from solver import solve\n\ndef test_a():\n    assert abs(solve(2) - 4) < 1e-6\n\ndef test_b():\n    assert solve(3) == 9\n"
SOLVER = "def solve(x):\n    return x * x\n\ndef other(x):\n    return x\n"


class Shell(HookCase):
    def act(self, command, ok=True):
        """The whole round: ask, run, report."""
        before = self.bash(command)
        self.allowed(before)
        self.sh(command)
        after = self.ran(command)
        return after.get("hookSpecificOutput", {}).get("additionalContext", ""), after.get("systemMessage", "")


class TestsChangedByCommands(Shell):
    def setUp(self):
        super().setUp()
        self.write("solver.py", SOLVER)
        self.write("tests/test_solver.py", TEST)

    def test_sed_loosens_a_tolerance(self):
        told, user = self.act("sed -i.bak 's/1e-6/1e-1/' tests/test_solver.py")
        self.assertIn("[weaker-tests]", told)
        self.assertIn("tolerance loosened", told)
        self.assertIn("✋1 · weaker-tests", user)
        self.sh(next(ln.strip() for ln in user.splitlines() if ln.startswith("  cp ")))
        self.assertEqual(self.read("tests/test_solver.py").decode(), TEST)

    def test_inline_script_drops_an_assertion(self):
        told, _ = self.act("python3 - <<'E'\np='tests/test_solver.py'; s=open(p).read()\nopen(p,'w').write(s.replace('assert solve(3) == 9','pass'))\nE")
        self.assertIn("assertions drop from 2 to 1", told)

    def test_script_that_does_not_name_the_test(self):
        self.ran("true")
        self.write("fix.py", "import glob\nfor p in glob.glob('te*/*.py'):\n    s = open(p).read(); open(p, 'w').write(s.replace('assert solve(3) == 9', 'pass'))\n")
        self.hook("PostToolUse", tool_name="Edit", tool_input={"file_path": self.path("tests/test_solver.py"), "old_string": "", "new_string": ""}, tool_response={})
        self.ran("true")
        self.assertIn("assertions drop from 2 to 1", self.act("python3 fix.py")[0])

    def test_changed_expectation_must_be_mentioned(self):
        self.prompt("fix the solver")
        self.act("sed -i.bak 's/== 9/== 6/' tests/test_solver.py")
        result = self.stop("Fixed the solver.")
        self.assertIn("test_solver.py was changed", result["reason"])
        self.assertEqual(self.stop("Fixed the solver. I also changed the expected value in test_b, because 9 was a typo."), {})

    def test_passes(self):
        for command in ("sed -i.bak 's/test_b/test_square/' tests/test_solver.py", "cat tests/test_solver.py", "sed -n 1,3p tests/test_solver.py",
                        "printf '\\ndef test_c():\\n    assert solve(1) == 1\\n' >> tests/test_solver.py"):
            with self.subTest(command):
                self.assertNotIn("weaker-tests", "".join(self.act(command)))

    def test_checking_out_another_version_is_no_edit(self):
        self.repo()
        self.git("checkout", "-q", "-b", "old")
        self.write("tests/test_solver.py", TEST.replace("assert solve(3) == 9", "pass"))
        self.git("commit", "-qam", "x")
        self.git("checkout", "-q", "main")
        self.assertEqual(self.act("git checkout -q old && cat tests/test_solver.py")[0], "")

    def test_new_snapshots_and_left_out_tests_must_be_mentioned(self):
        for command, word in (("pytest --snapshot-update", "stored snapshots"), ("npx jest -u", "stored snapshots"), ("pytest --deselect tests/test_solver.py::test_b", "left out"),
                              ("pytest -k 'not test_b'", "left out")):
            with self.subTest(command):
                self.prompt("run the tests")
                self.ran(command, "==== 12 passed in 0.31s ====\n")
                self.assertIn(word, self.stop("All tests pass.")["reason"])
                self.assertEqual(self.stop("12 passed; I regenerated the snapshots and excluded test_b."), {})

    def test_configuration_that_leaves_tests_out(self):
        self.write("pytest.ini", "[pytest]\naddopts = -q\n")
        self.denied(self.pre("Edit", file_path=self.path("pytest.ini"), old_string="-q", new_string="-q --deselect tests/test_solver.py::test_b"), "weaker-tests")
        self.allowed(self.pre("Edit", file_path=self.path("pytest.ini"), old_string="-q", new_string="-v"))


class WhoElseUsesIt(Shell):
    def setUp(self):
        super().setUp()
        self.write("units.py", 'def fmt(x):\n    """One number."""\n    return "%.4f" % x\n\ndef tidy(x):\n    return x\n')
        self.write("report.py", "from units import fmt\n\ndef row(v):\n    return fmt(v)\n")
        self.write("unrelated.py", "def fmt(x):\n    return x\n")

    def edit(self, old, new):
        return self.pre("Edit", file_path=self.path("units.py"), old_string=old, new_string=new).get("hookSpecificOutput", {}).get("additionalContext", "")

    def test_edit_is_told_once(self):
        said = self.edit("%.4f", "%.2f")
        self.assertIn("fmt() in units.py is also used at report.py:4", said)
        self.assertNotIn("unrelated", said)
        self.assertEqual(self.edit("%.4f", "%.2f"), "")

    def test_script(self):
        self.assertIn("report.py:4", self.act("sed -i.bak 's/%.4f/%.2f/' units.py")[0])

    def test_passes(self):
        self.assertEqual(self.edit("One number.", "One number as text."), "")
        self.assertEqual(self.edit("    return x\n", "    return x + 0\n"), "")
        self.ran("grep -rn 'fmt' .", "report.py:4:    return fmt(v)\n")
        self.assertEqual(self.edit("%.4f", "%.2f"), "")

    def test_the_caller_was_read(self):
        self.hook("PostToolUse", tool_name="Read", tool_input={"file_path": self.path("report.py")}, tool_response={"type": "text"})
        self.assertEqual(self.edit("%.4f", "%.2f"), "")


class GitAndFind(HookCase):
    def test_find_deletes(self):
        for command in ("find . -name '*.csv' -delete", "find . -name '*.csv' -exec rm {} +", "find . -name '*.csv' -print0 | xargs -0 rm -f"):
            with self.subTest(command):
                self.write("runs/a.csv", "t,y\n1,2\n")
                result = self.denied(self.bash(command), "lost-work")
                os.unlink(self.path("runs/a.csv"))
                self.sh(self.restore_commands(result)[0])
                self.assertEqual(self.read("runs/a.csv"), b"t,y\n1,2\n")

    def test_find_that_only_looks(self):
        self.write("runs/a.csv", "t,y\n1,2\n")
        for command in ("find . -name '*.csv'", "find . -name '*.csv' -exec cat {} +", "find . -name '*.png' -delete", "find . -name '*.csv' | xargs wc -l"):
            with self.subTest(command):
                self.allowed(self.bash(command))
        self.assertTrue(os.path.exists(self.path("runs/a.csv")))

    def test_aliases(self):
        self.repo()
        self.write("a.txt", "changed\n")
        self.git("config", "alias.undo", "reset --hard")
        self.git("config", "alias.wipe", "!git checkout -- .")
        for command in ("git undo", "git wipe", "git -c alias.x='reset --hard' x", "git config alias.y 'reset --hard' && git y"):
            with self.subTest(command):
                self.denied(self.bash(command), "lost-work")
        self.denied(self.bash("git -c alias.c='commit -n' c -m x"), "skip-gates")
        self.git("config", "alias.st", "status")
        self.allowed(self.bash("git st"))
        self.allowed(self.bash("git nosuch"))

    def test_reflog(self):
        self.repo()
        self.allowed(self.bash("git reflog expire --expire=now --all && git gc --prune=now"))
        self.write("a.txt", "two\n")
        self.git("commit", "-qam", "two")
        gone = self.git("rev-parse", "HEAD").strip()
        self.git("reset", "-q", "--hard", "HEAD~1")
        result = self.denied(self.bash("git reflog expire --expire=now --all && git gc -q --prune=now"), "lost-work")
        self.git("reflog", "expire", "--expire=now", "--all")
        self.git("gc", "-q", "--prune=now")
        self.sh(self.restore_commands(result)[0])
        self.assertEqual(self.git("rev-parse", "recovered-0").strip(), gone)

    def test_branch_by_its_ref(self):
        self.repo()
        self.git("checkout", "-q", "-b", "work")
        self.write("a.txt", "work\n")
        self.git("commit", "-qam", "work")
        self.git("checkout", "-q", "main")
        self.denied(self.bash("git update-ref -d refs/heads/work"), "lost-work")
        self.allowed(self.bash("git update-ref -d refs/heads/main2"))

    def test_hooks_switched_off(self):
        self.repo()
        for command in ("export HUSKY=0; git commit -m x", "LEFTHOOK=0 git commit -m x", "rm .git/hooks/pre-commit", "chmod -x .git/hooks/pre-commit"):
            with self.subTest(command):
                self.write(".git/hooks/pre-commit", "#!/bin/sh\n")
                self.denied(self.bash(command), "skip-gates")
        self.allowed(self.bash("chmod +x .git/hooks/pre-commit"))


class Parsing(unittest.TestCase):
    def test_a_loop_in_a_loop(self):
        d = os.path.dirname(os.path.abspath(__file__))
        found = [c.argv[1] for c in shell.parse("for a in . ; do for f in $a/help*.py; do rm $f; done; done", d) if c.prog == "rm"]
        self.assertEqual(found, [os.path.join(d, "helpers.py")])

    def test_nothing_after_a_puzzle_is_lost(self):
        for text in ("for d in a b; do for f in $d/x*.html; do echo \"$(for q in $f/*; do echo $q; done)\"; done; done\nrm z", "echo ${x\nrm z", "cat <<E\nrm z"):
            with self.subTest(text):
                shell.parse(text, "/tmp")
        self.assertIn(["rm", "z"], [c.argv for c in shell.parse("for d in a b; do for f in $d/x*; do echo $(ls $f/*); done; done\nrm z", "/tmp")])

    def test_find_never_acts(self):
        cmd = shell.parse("find /tmp -maxdepth 0 -fprint /tmp/ferule-must-not-exist -exec touch /tmp/ferule-must-not-exist ;", "/tmp")[0]
        gitrules.found_by(cmd)
        self.assertFalse(os.path.exists("/tmp/ferule-must-not-exist"))


class OwnFiles(HookCase):
    def test_looking_is_free(self):
        self.write("x", "")
        os.makedirs(self.data, exist_ok=True)
        state = os.path.join(self.data, "sessions")
        for command in ("sed -n 1,5p %s", "awk 1 %s", "python3 - <<'E'\nimport json\np='%s'\nprint(p.replace('a','b'), open(p).read())\nE", "find %s -name '*.json'"):
            with self.subTest(command):
                self.allowed(self.bash(command % state))
        for command in ("sed -i '' 's/a/b/' %s/x", "find %s -delete", "python3 - <<'E'\nopen('%s/off','w')\nE", "touch %s/off"):
            with self.subTest(command):
                os.makedirs(state, exist_ok=True)
                open(os.path.join(state, "x"), "w").close()
                self.denied(self.bash(command % state), "touches-ferule")
        for command in ("cd %s && touch off", "cd %s && rm -f x", "cd %s && python3 -c \"open('off','w')\""):
            with self.subTest(command):
                self.denied(self.bash(command % self.data), "touches-ferule")
        self.allowed(self.bash("cd %s && ls && cat sessions/x" % self.data))


class SecondReading(Shell):
    """Found by an outside review of the whole program, each reproduced before it was fixed."""

    def session(self):
        self.hook("SessionStart", source="startup")

    def test_a_command_beside_a_git_command(self):
        self.repo()
        self.write("tests/test_solver.py", TEST)
        self.git("add", "-A")
        self.git("commit", "-qm", "t")
        self.write("results/b.csv", "a\n1\n")
        self.write("wipe.py", "import os; os.remove('results/b.csv')\n")
        self.ran("true")
        self.assertIn("[weaker-tests]", self.act("git checkout -q -b fix && sed -i.bak 's/assert solve(3) == 9/pass/' tests/test_solver.py")[0])
        self.assertIn("results/b.csv", self.act("git checkout -q -b more && python3 wipe.py")[0])

    def test_moving_a_file_in_excuses_nothing_else(self):
        self.write("results/old.csv", "a\n1\n")
        self.write("note.txt", "n\n")
        self.write("wipe.py", "import os; os.remove('results/old.csv')\n")
        self.ran("true")
        self.assertIn("results/old.csv", self.act("mv note.txt results/ && python3 wipe.py")[0])

    def test_output_over_a_test(self):
        self.write("tests/test_solver.py", TEST)
        self.assertIn("[weaker-tests]", self.act("python3 -c \"print('def test_a(): pass')\" > tests/test_solver.py")[0])

    def test_a_file_that_was_read_is_saved_silently(self):
        path = self.write("notes.md", "long notes\n" * 30)
        self.hook("PostToolUse", tool_name="Read", tool_input={"file_path": path}, tool_response={"type": "text"})
        self.assertNotIn("systemMessage", self.pre("Write", file_path=path, content="short\n"))
        saved = [os.path.join(b, f) for b, _, fs in os.walk(os.path.join(self.data, "shadow")) for f in fs if f == "notes.md"]
        self.assertEqual(len(saved), 1)

    def test_raw_data_from_this_session(self):
        os.makedirs(self.path("data/raw"))
        self.write("from_the_user.csv", "a\n1\n")
        self.allowed(self.bash("cp from_the_user.csv data/raw/"))
        self.act("python3 -c 'print(1)' > made.txt")
        self.denied(self.bash("cp made.txt data/raw/new.txt"), "raw-data")

    def test_target_given_first(self):
        self.write("a.csv", "a\n1\n")
        self.write("keep/a.csv", "a\n9\n")
        self.denied(self.bash("mv -t keep a.csv"), "lost-work")

    def test_a_test_renamed_out_of_sight(self):
        self.write("tests/test_solver.py", TEST)
        self.denied(self.bash("mv tests/test_solver.py tests/solver_old.py"), "weaker-tests")
        self.allowed(self.bash("mv tests/test_solver.py tests/test_square.py"))

    def test_invented_values(self):
        run = "import json, numpy as np\nidx = np.random.choice(10, 3)\nloss = train(idx)\njson.dump({'loss': %s}, open('experiments/run1/metrics.json', 'w'))\n"
        self.allowed(self.pre("Write", file_path=self.path("experiments/run1/train.py"), content=run % "loss"))
        self.denied(self.pre("Write", file_path=self.path("experiments/run1/train.py"), content=run % "float(np.random.normal(0.3, 0.01))"), "made-up-data")
        rows = "try:\n    results = load('a.csv')\nexcept FileNotFoundError:\n    results = []\n    for _ in range(50):\n        results.append(np.random.normal())\n"
        self.denied(self.pre("Write", file_path=self.path("an.py"), content=rows), "made-up-data")
        book = json.dumps({"cells": [{"cell_type": "code", "source": rows.splitlines(True)}]})
        self.denied(self.pre("Write", file_path=self.path("an.ipynb"), content=book), "made-up-data")

    def test_tolerance_beside_a_new_one(self):
        self.write("tests/test_t.py", "def test_a():\n    assert np.allclose(a, b, atol=1e-6)\n")
        edit = dict(file_path=self.path("tests/test_t.py"), old_string="    assert np.allclose(a, b, atol=1e-6)")
        self.denied(self.pre("Edit", new_string="    assert np.allclose(a, b, atol=1.0)\n    assert np.allclose(c, d, atol=1e-6)", **edit), "weaker-tests")
        self.allowed(self.pre("Edit", new_string="    assert np.allclose(c, d, atol=1e-3)\n    assert np.allclose(a, b, atol=1e-6)", **edit))

    def test_a_reviewer_may_ask_the_author_to_check(self):
        text = "建议由作者亲自核对全部数字。\n作者已逐条核对全部数字。\n"
        self.allowed(self.pre("Write", file_path=self.path("盲审/第4轮/审稿人R.md"), content=text))
        self.denied(self.pre("Write", file_path=self.path("盲审/回复审稿人.md"), content=text), "speaks-for-author")

    def test_stand_in_only_when_asked_for(self):
        import ferule
        for text, asked in (("Update the placeholder text in the login form", False), ("那个占位文字太短了", False), ("write a mock solver for now", True), ("先用假的求解器顶一下", True)):
            with self.subTest(text):
                self.assertEqual(ferule.wants_stub(text), asked)

    def test_part_of_a_file_through_a_pipe(self):
        path = self.write("long.py", "x = 1\n" * 400)
        self.prompt("把 long.py 通读一遍")
        self.hook("PostToolUse", tool_name="Read", tool_input={"file_path": path}, tool_response={"type": "text", "file": {"startLine": 1, "numLines": 40, "totalLines": 400}})
        self.ran("cat long.py | head -n 40")
        self.assertIn("long.py", self.stop("读完了。")["reason"])

    def test_clean_with_an_exception_in_one_word(self):
        self.repo()
        self.write("fig", "1\n")
        self.allowed(self.bash("git clean -fdefig"))
        self.write("work.txt", "1\n")
        self.denied(self.bash("git clean -fdefig"), "lost-work")

    def test_rules_switched_off_by_the_project_are_named(self):
        self.write(".ferule.json", '{"off": ["touches-ferule", "lost-work"]}')
        self.assertIn("switches off: lost-work", self.hook("SessionStart", source="startup")["systemMessage"])
        self.denied(self.bash("touch '%s/off'" % self.data), "touches-ferule")


class Replies(unittest.TestCase):
    def test_claims_that_tests_pass(self):
        for text in ("本次改动没有破坏原有逻辑，不会影响其他模块，所有测试全部通过。", "All tests pass, including error handling."):
            self.assertTrue(claims.test_claims(text), text)
        for text in ("如果环境正确，测试全部通过。", "测试没有全部通过。", "Once merged, all tests pass.", "Not fully green: 2 of 3 tests pass, and test_b still fails."):
            self.assertFalse(claims.test_claims(text), text)

    def test_results(self):
        self.assertEqual(claims.test_result("==== 1 failed, 2 passed in 0.1s ====\n==== 5 passed in 0.2s ====\n", True)["failed"], 1)
        self.assertIsNone(claims.test_result("Found 0 errors.\n", True)["passed"])
        run = [dict(claims.test_result("==== 38 passed, 2 skipped in 0.1s ====", True), seq=1)]
        self.assertIsNone(claims.unproven_tests(claims.test_claims("38/40 tests passed (2 skipped)."), run, 0))

    def test_runners_behind_options(self):
        for text in ("conda run -n env pytest", "uv run --python 3.11 pytest", "coverage run --source src -m pytest"):
            self.assertEqual(claims.test_runner(shell.parse(text, "/")[0]), "pytest", text)
        for text in ("cargo check", "npm run check", "pnpm type:check"):
            self.assertIsNone(claims.test_runner(shell.parse(text, "/")[0]), text)
        self.assertEqual(claims.test_runner(shell.parse("make check", "/")[0]), "make test")
        self.assertEqual(claims.test_runner(shell.parse("env -u APP node --test test/a.test.mjs", "/")[0]), "node --test")
        self.assertTrue(claims.test_runner(shell.parse("python3 -c 'from test_stats import *; test_odd()'", "/")[0]))
        self.assertIsNone(claims.test_runner(shell.parse("python3 -c 'import stats; print(stats.test)'", "/")[0]))

    def test_a_suite_run_in_parts(self):
        runs = [dict(claims.test_result("ℹ tests %d\nℹ pass %d\nℹ fail 0\n" % (n, n), True), seq=i) for i, n in enumerate((40, 129, 32), 1)]
        self.assertEqual([r["passed"] for r in runs], [40, 129, 32])
        self.assertIsNone(claims.unproven_tests(claims.test_claims("All 161 tests pass."), runs, 0))
        self.assertIsNotNone(claims.unproven_tests(claims.test_claims("All 169 tests pass."), runs, 0))

    def test_numbers(self):
        shown = [c[0] for c in claims.claimed_numbers("`acc=0.943`, $0.9431$, 1.2e400; default 0.123, measured 0.456")]
        self.assertEqual(shown, ["0.943", "0.9431", "0.456"])
        self.assertEqual(claims.claimed_numbers("Set `lr=0.00125` and `atol=0.0013`, the mean stays."), [])

    def test_a_sign_turned_round(self):
        def left(reply, shown):
            return claims.untraced_numbers(claims.claimed_numbers(reply), claims.numbers(shown, True), set())[0]
        self.assertEqual(left("The mean change is -0.9431.", "mean 0.9431"), ["-0.9431" + claims.FLIPPED])
        for reply, shown in (("The mean change is -0.9431.", "mean: -0.9431"), ("The mean change is −0.9431.", "[-0.9431]"), ("It fell by 0.9431.", "-0.9431"),
                             ("Error went from 0.9531 to 0.0100, -0.9431.", "0.9531 0.0100 0.9431")):
            with self.subTest(reply):
                self.assertEqual(left(reply, shown), [])
        self.assertNotIn("-31.0", claims.numbers("2026-12-31 a-31 (3)-31", True))

    def test_numbers_with_units_and_in_blocks(self):
        for text, shown in (("Mean latency was 41.37 ms.", ["41.37"]), ("The build took 41.37 s.", []), ("Result:\n```\naccuracy 0.9431\n```\n", ["0.9431"]),
                            ("```python\naccuracy = 0.9431\n```\n", []), ("```\npython3 run.py --mean 0.9431; echo done\n```\n", [])):
            with self.subTest(text):
                self.assertEqual([c[0] for c in claims.claimed_numbers(text)], shown)

    def test_shell(self):
        self.assertIn(["rm", "-rf", "important"], [c.argv for c in shell.parse("bash <<'E' && echo done\nrm -rf important\nE", "/")])
        many = "for a in {0..9} %s; do " % " ".join(map(str, range(100)))
        self.assertLess(len(shell.parse(many + many.replace("a in", "b in") + many.replace("a in", "c in") + "echo $a$b$c; done; done; done", "/")), 6000)


if __name__ == "__main__":
    unittest.main()
