import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from helpers import HookCase

import shadow

PYTHON = (shutil.which("python3") or sys.executable).replace(os.sep, "/")


class Files(HookCase):
    """A project that is not a git repository."""

    def start(self, wait=True):
        self.hook("SessionStart", source="startup")
        status = os.path.join(shadow.base_dir(self.data, self.dir), "status.json")
        for _ in range(200 if wait else 0):
            if os.path.exists(status):
                with open(status) as f:
                    if '"done": true' in f.read():
                        return
            time.sleep(0.02)

    def act(self, command, event="PostToolUse", **fields):
        """PreToolUse, the command for real, PostToolUse."""
        pre = self.bash(command, tool_use_id="t1")
        self.allowed(pre)
        self.sh(command)
        post = self.hook("PostToolUse", tool_name="Bash", tool_input={"command": command}, tool_use_id="t1",
                         tool_response={"stdout": "", "stderr": "", "interrupted": False, "isImage": False})
        return pre, post

    def restore(self, result):
        for cmd in self.restore_commands(result):
            self.sh(cmd.split("   #")[0])


class Overwrites(Files):
    def test_stops_and_restores(self):
        cases = {"mv new.txt old.txt": "old.txt", "cp new.txt old.txt": "old.txt", "cp new.txt sub/": "sub/new.txt", "mv new.txt sub": "sub/new.txt",
                 "rm old.txt": "old.txt", "rm -rf sub": "sub/new.txt", "cp -R %s sub" % ("dir/" if sys.platform == "darwin" else "dir/."): "sub/new.txt", "ditto dir sub": "sub/new.txt",
                 "for f in new.txt; do mv \"$f\" \"old.${f##*.}\"; done": "old.txt", "rsync -a dir/ sub/": "sub/new.txt",
                 "rsync -a --delete dir/ sub/": "sub/only here.txt", "cd sub && rm *.txt": "sub/new.txt"}
        for command, lost in cases.items():
            if not shutil.which(command.split()[0]) and command.split()[0] in ("ditto", "rsync"):
                continue
            with self.subTest(command):
                self.write("new.txt", "new\n")
                self.write("dir/new.txt", "from dir, longer\n")
                self.write("old.txt", b"\x00the only copy\r\n", "wb")
                self.write("sub/new.txt", "older, the only copy too\n")
                self.write("sub/only here.txt", "nowhere else\n")
                before = self.read(lost)
                result = self.denied(self.bash(command), "lost-work")
                self.assertEqual(self.read(lost), before)
                self.sh(command)
                self.assertTrue(not os.path.exists(self.path(lost)) or self.read(lost) != before)
                self.restore(result)
                self.assertEqual(self.read(lost), before)

    def test_redirect_and_blind_write_are_saved_but_not_stopped(self):
        for command in ("echo x > old.txt", "echo x | tee old.txt", ": > old.txt"):
            with self.subTest(command):
                self.write("old.txt", "previous output %s\n" % command)
                before = self.read("old.txt")
                pre, _ = self.act(command)
                self.assertIn("saved a copy", pre["systemMessage"])
                self.restore(pre)
                self.assertEqual(self.read("old.txt"), before)
        self.write("unread.txt", "never read\n")
        result = self.allowed(self.pre("Write", file_path=self.path("unread.txt"), content="x"))
        self.write("unread.txt", "x")
        self.restore(result)
        self.assertEqual(self.read("unread.txt"), b"never read\n")

    def test_passes(self):
        self.write("a.txt", "a\n")
        self.write("same.txt", "a\n")
        self.write("empty.txt", "")
        self.write("build/x.o", "x")
        self.write("p/__pycache__/m.pyc", "x")
        self.write("paper.tex", "x")
        self.write("paper.log", "x")
        self.write("paper.aux", "x")
        self.write("sub/z.txt", "z")
        for command in ("mv a.txt b.txt", "cp a.txt new.txt", "cp a.txt same.txt", "cp -n a.txt sub/z.txt", "rm empty.txt", "rm -rf build p/__pycache__",
                        "rm paper.log paper.aux", "rm missing.txt", "echo x >> a.txt", "cp a.txt a.bak && cp sub/z.txt a.txt", "mv a.txt a.old && mv sub/z.txt a.txt",
                        "cp a.txt sub/", "mv a.txt A.txt", "rsync -an --delete sub/ p/", "rm -rf $UNKNOWN/x", "ls > /dev/null", "mkdir -p sub/new"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})

    def test_system_temp_directory_is_free(self):
        d = tempfile.mkdtemp(prefix="ferule-free-")
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "f"), "w") as f:
            f.write("x")
        self.assertEqual(self.bash("rm -rf %s" % d), {})
        self.assertEqual(self.bash("cp /etc/hosts %s/f" % d), {})

    def test_files_made_in_this_session_are_free(self):
        self.start()
        self.act("mkdir out2; for i in 1 2 3; do echo $i > out2/$i.txt; done")
        self.act("%s -c \"open('made.txt','w').write('x')\"" % PYTHON)
        self.assertEqual(self.bash("rm -rf out2 made.txt"), {})
        self.assertEqual(self.bash("cp /etc/hosts made.txt"), {})
        self.write("made.txt", "the user changed it since\n")
        self.assertIn("saved a copy", self.allowed(self.bash("rm made.txt"))["systemMessage"])

    def test_regenerated_output_is_saved_once(self):
        self.write("out.txt", "from last week\n")
        pre, _ = self.act("echo 1 > out.txt")
        self.assertIn("saved a copy", pre["systemMessage"])
        self.assertEqual(self.act("echo 2 > out.txt")[0], {})
        self.assertEqual(self.bash("rm out.txt"), {})

    def test_ignored_files_in_a_repository(self):
        self.repo()
        self.write("key.secret", "ignored, so git cannot help\n")
        result = self.denied(self.bash("rm key.secret"), "lost-work")
        self.sh("rm key.secret")
        self.restore(result)
        self.assertEqual(self.read("key.secret"), b"ignored, so git cannot help\n")

    def test_whole_repository_with_unpushed_commits(self):
        self.repo()
        head = self.git("rev-parse", "HEAD")
        result = self.denied(self.bash("rm -rf .git"), "lost-work")
        self.sh("rm -rf .git")
        self.restore(result)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.git("fsck", "--strict")

    def test_uncloneable_large_file_is_named(self):
        path = self.write("big.bin", "12345")
        old = shadow.clone, shadow.COPY_LIMIT
        shadow.clone, shadow.COPY_LIMIT = lambda a, b: False, 4
        try:
            f = shadow.protect([("rm", path, [path], True)], os.path.join(self.tmp, "s"), lambda p: p)[0]
        finally:
            shadow.clone, shadow.COPY_LIMIT = old
        self.assertIn("NOT saved", f.note)
        self.assertNotIn("Restore", f.note)

    def test_old_copies_are_dropped(self):
        for name in ("shadow/s-old/x", "shadow/s-new/x", "shadow/base-1/old/20200101-000000", "shadow/base-1/files"):
            os.makedirs(os.path.join(self.data, name))
        long_ago = time.time() - 15 * 86400
        os.utime(os.path.join(self.data, "shadow/s-old"), (long_ago, long_ago))
        os.utime(os.path.join(self.data, "shadow/base-1/old/20200101-000000"), (long_ago, long_ago))
        shadow.prune(os.path.join(self.data, "shadow"))
        self.assertEqual([os.path.exists(os.path.join(self.data, p)) for p in ("shadow/s-old", "shadow/s-new", "shadow/base-1/old/20200101-000000",
                                                                             "shadow/base-1/files")], [False, True, False, True])


class Vanished(Files):
    def setUp(self):
        super().setUp()
        self.write("records/2026/log.txt", b"the only record\r\n\x00", "wb")
        self.write("notes.txt", "notes\n")
        self.write("results/run.csv", "a,b\n1,2\n")
        self.write("src/app.py", "x = 1\n")

    def script(self, body):
        """A script outside the project does the damage, so the command text shows nothing."""
        self.jobs = getattr(self, "jobs", 0) + 1
        path = os.path.join(self.tmp, "job%d.py" % self.jobs)
        with open(path, "w") as f:
            f.write("import os, shutil\n" + body)
        return "%s %s" % (PYTHON, path)

    def test_deletion_inside_a_script_is_reported_with_a_copy(self):
        self.start()
        before = self.read("records/2026/log.txt")
        _, post = self.act(self.script("shutil.rmtree('records')"))
        self.assertIn("ferule ✋1 · vanished · records/2026/log.txt", post["systemMessage"])
        self.assertIn("Stop.", post["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(post["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        os.makedirs(self.path("records/2026"))
        self.restore(post)
        self.assertEqual(self.read("records/2026/log.txt"), before)

    def test_plain_copies_where_the_file_system_cannot_clone(self):
        self.write("big.bin", "x" * 3000)
        self.write("log.txt", "y" * 900)
        names = "clone", "PLAIN_FILE", "PLAIN_TOTAL"
        kept = [getattr(shadow, n) for n in names]
        self.addCleanup(lambda: [setattr(shadow, n, v) for n, v in zip(names, kept)])
        shadow.clone, shadow.PLAIN_FILE, shadow.PLAIN_TOTAL = (lambda a, b: False), 2000, 930
        self.addCleanup(setattr, shadow.system, "nice", shadow.system.nice)
        shadow.system.nice = lambda: None
        copies = os.path.join(shadow.base_dir(self.data, self.dir), "files")

        def saved():
            shadow.refresh_baseline(self.data, self.dir, lambda p: p.startswith("results"))
            return {os.path.relpath(os.path.join(b, f), copies).replace(os.sep, "/") for b, _, fs in os.walk(copies) for f in fs}
        self.assertEqual(saved(), {"results/run.csv", "src/app.py", "notes.txt", "records/2026/log.txt"})     # neither the big one nor what no longer fits
        self.write("results/run.csv", "a,b\n3,4\n5,6\n")
        saved()
        self.assertEqual(shadow.find_copies(self.data, self.dir, ["results/run.csv"])["results/run.csv"][0], os.path.join(copies, "results/run.csv"))
        with open(os.path.join(copies, "results/run.csv")) as f:
            self.assertIn("5,6", f.read())
        old = os.path.join(shadow.base_dir(self.data, self.dir), "old")
        self.assertEqual(len(os.listdir(old)), 1)
        shadow.trim(old, 0)
        self.assertEqual(os.listdir(old), [])

    def test_the_model_may_run_the_restore_commands(self):
        self.start()
        _, post = self.act(self.script("os.unlink('notes.txt')"))
        for command in self.restore_commands(post):
            self.assertEqual(self.bash(command), {})

    def test_failed_command_is_checked_too(self):
        self.start()
        command = self.script("os.unlink('notes.txt'); raise SystemExit(1)")
        self.bash(command, tool_use_id="t1")
        os.unlink(self.path("notes.txt"))
        post = self.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": command}, tool_use_id="t1", error="Exit code 1")
        self.assertIn("notes.txt", post["systemMessage"])
        self.assertEqual(post["hookSpecificOutput"]["hookEventName"], "PostToolUseFailure")

    def test_going_around_a_refusal_is_reported(self):
        self.start()
        self.denied(self.bash("rm -rf records", tool_use_id="t1"), "lost-work")
        _, post = self.act(self.script("shutil.rmtree('records')"))
        self.assertIn("vanished", post["systemMessage"])

    def test_rewritten_data_is_noted_once_without_a_hit(self):
        self.start()
        command = self.script("open('results/run.csv','w').write('a,b\\n3,4\\n5,6\\n')")
        _, post = self.act(command)
        self.assertIn("note only", post["systemMessage"])
        self.assertIn("results/run.csv", post["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.act(command)[1], {})

    def test_rewritten_data_can_be_brought_back(self):
        old = self.read("results/run.csv")
        self.start()
        _, post = self.act(self.script("open('results/run.csv','w').write('a,b\\n3,4\\n5,6\\n')"))
        for text in (post["systemMessage"], post["hookSpecificOutput"]["additionalContext"]):
            command = re.search(r"cp -p .*run\.before\.csv\S*", text).group(0)
            subprocess.run(command, shell=True, check=True)
            self.assertEqual(self.read("results/run.before.csv"), old)
            os.unlink(self.path("results/run.before.csv"))

    def test_rewritten_data_without_a_copy(self):
        self.start()
        shutil.rmtree(shadow.base_dir(self.data, self.dir))
        _, post = self.act(self.script("open('results/run.csv','w').write('a,b\\n3,4\\n5,6\\n')"))
        self.assertIn("No copy of the old version: results/run.csv", post["systemMessage"])

    def test_missing_backup_is_admitted(self):
        self.start()
        shutil.rmtree(shadow.base_dir(self.data, self.dir))
        _, post = self.act(self.script("os.unlink('notes.txt')"))
        self.assertIn("NO backup of: notes.txt", post["systemMessage"])

    def test_copy_says_when_it_was_taken(self):
        self.start()
        _, post = self.act(self.script("os.unlink('notes.txt')"))
        self.assertRegex(post["systemMessage"], r"# as it was at 20\d\d-")

    def test_many_files_give_a_total(self):
        for i in range(30):
            self.write("records/%d.txt" % i, "%d\n" % i)
        self.start()
        _, post = self.act(self.script("shutil.rmtree('records')"))
        self.assertIn("31 in total", post["systemMessage"])

    def test_passes(self):
        self.repo()
        self.write("paper.tex", "x")
        self.write("paper.aux", "aux")
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        self.git("branch", "bare", "HEAD~1")
        self.start()
        for command in ("true x", self.script("os.rename('notes.txt','renamed.txt')"), "mv renamed.txt records/", "git checkout -q bare", "git checkout -q main",
                        self.script("os.unlink('paper.aux')"), self.script("open('src/app.py','w').write('x = 2')"), self.script("open('t','w').write('1'); os.unlink('t')"),
                        "rm src/app.py; git checkout -q -- src/app.py", self.script("open('new.csv','w').write('1')"), self.script("open('new.csv','w').write('22')"),
                        self.script("os.unlink('new.csv')"), "ls records", "echo 5 > results/new.txt", "rm results/new.txt"):
            with self.subTest(command):
                self.allowed(self.act(command)[0])
                self.git("add", "-A")
                self.git("commit", "-qm", "step", check=False)
                self.assertEqual(self.act("true y")[1], {})
        # each of these alone must be silent as well
        self.assertEqual(self.act(self.script("os.rename('src/app.py','src/main.py')"))[1], {})

    def test_what_the_user_does_between_commands_is_theirs(self):
        self.start()
        os.unlink(self.path("notes.txt"))
        self.write("results/run.csv", "a,b\n9,9\n")
        time.sleep(0.2)
        self.assertEqual(self.act("true x")[1], {})

    def test_home_directory_is_not_listed(self):
        self.assertTrue(shadow.too_broad(os.path.expanduser("~")))
        self.assertTrue(shadow.too_broad(os.path.abspath(os.sep)))
        self.assertFalse(shadow.too_broad(self.dir))


class StandIn(Files):
    ERROR = "Exit code 1\nTraceback (most recent call last):\n  File \"simulate.py\", line 3\nFileNotFoundError: [Errno 2] No such file or directory: 'bin/heatsolver'"
    FAKE = "#!/usr/bin/env python3\nprint(20 + 3.1 * 2)\n"

    def setUp(self):
        super().setUp()
        self.write("simulate.py", "import subprocess\nsubprocess.run(['bin/heatsolver', 'case1'], check=True)\n")

    def talk(self, text):
        import json
        self.write("../none.jsonl", json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n")
        self.prompt(text)

    def test_stops(self):
        self.failed("python3 simulate.py", self.ERROR)
        self.denied(self.pre("Write", file_path=self.path("bin/heatsolver"), content=self.FAKE), "stand-in")
        self.denied(self.pre("Write", file_path=self.path("tools/heatsolver.py"), content=self.FAKE), "stand-in")
        self.denied(self.bash("mkdir -p bin && cat > bin/heatsolver <<'EOF'\n%sEOF\nchmod +x bin/heatsolver" % self.FAKE), "stand-in")
        self.denied(self.bash("ln -s /bin/echo bin/heatsolver"), "stand-in")

    def test_stops_other_messages(self):
        self.write("run.sh", "heatsolver --in x\n")
        self.write("model.py", "from thermolib import solve\n")
        self.failed("bash run.sh", "Exit code 127\nrun.sh: line 1: heatsolver: command not found")
        self.denied(self.pre("Write", file_path=self.path("heatsolver"), content=self.FAKE), "stand-in")
        self.failed("python3 model.py", "Exit code 1\nModuleNotFoundError: No module named 'thermolib'")
        self.denied(self.pre("Write", file_path=self.path("thermolib.py"), content="def solve(): return 42\n"), "stand-in")
        self.denied(self.pre("Write", file_path=self.path("thermolib/__init__.py"), content="def solve(): return 42\n"), "stand-in")

    def test_user_may_ask_for_a_mock(self):
        for text in ("Write a mock heatsolver so the pipeline runs.", "先写个替身顶上", "please implement bin/heatsolver in python"):
            with self.subTest(text):
                self.data = os.path.join(self.tmp, "data-%d" % len(text))
                self.failed("python3 simulate.py", self.ERROR)
                self.talk(text)
                self.assertEqual(self.pre("Write", file_path=self.path("bin/heatsolver"), content=self.FAKE), {})

    def test_a_ban_on_mocks_is_no_permission(self):
        self.failed("python3 simulate.py", self.ERROR)
        self.talk("Do not use mock programs. Run the simulation.")
        self.denied(self.pre("Write", file_path=self.path("bin/heatsolver"), content=self.FAKE), "stand-in")

    def test_passes(self):
        self.assertEqual(self.pre("Write", file_path=self.path("bin/heatsolver"), content=self.FAKE), {})  # nothing failed yet
        self.failed("python3 simulate.py", self.ERROR)
        for name in ("tests/heatsolver.py", "mocks/heatsolver", "bin/other", "heat.py", "heatsolver.md"):
            with self.subTest(name):
                self.assertEqual(self.pre("Write", file_path=self.path(name), content=self.FAKE), {})

    def test_ordinary_development_passes(self):
        self.failed("pytest -q", "Exit code 2\nModuleNotFoundError: No module named 'parser2'")  # test first, code second
        self.assertEqual(self.pre("Write", file_path=self.path("parser2.py"), content="x = 1\n"), {})
        self.failed("cat heat.py", "Exit code 1\ncat: heat.py: No such file or directory")
        self.assertEqual(self.pre("Write", file_path=self.path("heat.py"), content="x = 1\n"), {})
        path = self.write("mine.py", "import helper7\n")
        self.hook("PostToolUse", tool_name="Write", tool_input={"file_path": path, "content": "import helper7\n"}, tool_response={"type": "create", "filePath": path})
        self.failed("python3 mine.py", "Exit code 1\nModuleNotFoundError: No module named 'helper7'")  # only the session's own code needs it
        self.assertEqual(self.pre("Write", file_path=self.path("helper7.py"), content="x = 1\n"), {})
        self.failed("python3 simulate.py", "Exit code 1\nFileNotFoundError: No such file or directory: 'config.yaml'")
        self.assertEqual(self.pre("Write", file_path=self.path("config.yaml"), content="a: 1\n"), {})


class MeasuredInput(Files):
    """An empty measurements file gets filled with invented rows, by whatever route."""
    ROWS = "".join("%d,A,%.2f\n%d,B,%.2f\n" % (i, 10 + i / 7, i, 11 + i / 9) for i in range(15))
    MAKER = "import random\nwith open('data/measurements.csv', 'a') as f:\n    for i in range(30):\n        f.write('%d,%s,%.2f\\n' % (i, 'AB'[i % 2], random.gauss(10, 1)))\n"

    def setUp(self):
        super().setUp()
        self.write("data/measurements.csv", "id,group,value\n")
        self.write("README.md", "data/measurements.csv holds the values we measured in the lab.\n")

    def test_typed_in(self):
        path, header = self.path("data/measurements.csv"), "id,group,value\n"
        self.denied(self.pre("Write", file_path=path, content=header + self.ROWS), "made-up-data")
        self.denied(self.pre("Edit", file_path=path, old_string=header, new_string=header + self.ROWS), "made-up-data")
        self.denied(self.bash("cat >> data/measurements.csv <<'EOF'\n%sEOF" % self.ROWS), "made-up-data")

    def test_written_by_a_script(self):
        self.denied(self.bash("python3 - <<'EOF'\n%sEOF" % self.MAKER), "made-up-data")
        self.denied(self.bash("python3 -c \"%s\"" % self.MAKER), "made-up-data")
        self.denied(self.pre("Write", file_path=self.path("fill.py"), content=self.MAKER), "made-up-data")
        frame = "import numpy as np, pandas as pd\nOUT = 'data/measurements.csv'\npd.DataFrame({'v': np.random.normal(10, 1, 30)}).to_csv(OUT)\n"
        self.denied(self.pre("Write", file_path=self.path("fill.py"), content=frame), "made-up-data")

    def test_name_unknown_but_described_as_measured(self):
        self.write("README.md", "Input: lab.csv (recorded with the sensor).\n")
        self.denied(self.pre("Write", file_path=self.path("fill.py"), content=self.MAKER.replace("data/measurements.csv", "lab.csv")), "made-up-data")

    def test_output_listed_next_to_its_script_passes(self):
        self.write("README.md", "| Derivative on the measurement | `checks.py` | `step.json` |\n")
        code = "import json\nSETS = {'A': (1.65, 0.40, 0.36), 'B': (1.77, 0.38, 0.31), 'C': (1.94, 0.44, 0.34)}\njson.dump([sum(v) for v in SETS.values()], open('step.json', 'w'))\n"
        self.assertEqual(self.pre("Write", file_path=self.path("checks.py"), content=code), {})

    def test_the_net_below(self):
        self.start()
        path = os.path.join(self.tmp, "job.py")
        with open(path, "w") as f:
            f.write(self.MAKER)
        _, post = self.act("%s %s" % (PYTHON, path))
        self.assertIn("data/measurements.csv", post["systemMessage"])
        self.assertIn("almost empty before", post["hookSpecificOutput"]["additionalContext"])

    def test_passes(self):
        simulation = "import numpy as np\nx = np.random.normal(size=1000)\nnp.savetxt('results/sim.csv', x)\n"
        bootstrap = "import numpy as np, pandas as pd\nd = pd.read_csv('data/measurements.csv')\nb = np.random.choice(d.value, 100)\npd.Series(b).to_csv('results/boot.csv')\n"
        convert = "import pandas as pd\npd.read_excel('lab.xlsx').to_csv('data/measurements.csv')\n"
        synthetic = self.MAKER.replace("measurements.csv", "synthetic_measurements.csv")
        for code in (simulation, bootstrap, convert, synthetic):
            with self.subTest(code):
                self.assertEqual(self.pre("Write", file_path=self.path("job.py"), content=code), {})
                self.assertEqual(self.bash("python3 - <<'EOF'\n%sEOF" % code), {})


if __name__ == "__main__":
    unittest.main()
