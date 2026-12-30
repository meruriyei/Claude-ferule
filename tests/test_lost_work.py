import os
import re
import unittest

from helpers import HookCase


class LostWork(HookCase):
    def setUp(self):
        super().setUp()
        self.repo()

    def guard(self):
        """Everything a snapshot must leave alone."""
        with open(self.path(".git", "index"), "rb") as f:
            index = f.read()
        return index, self.git("stash", "list"), self.git("status", "--porcelain"), self.git("rev-parse", "HEAD", check=False)

    def roundtrip(self, command, files, really=None):
        """Deny, check nothing moved, really run the command, run the printed restore commands, compare bytes."""
        before = {f: self.read(f) for f in files}
        guard = self.guard()
        result = self.denied(self.bash(command), "lost-work")
        self.assertEqual(guard, self.guard())
        for f in files:
            self.assertEqual(before[f], self.read(f))
        self.sh(really or command)
        self.assertTrue(any(not os.path.lexists(self.path(f)) or self.read(f) != before[f] for f in files), "nothing was lost")
        for cmd in self.restore_commands(result):
            self.assertIn(cmd, result["hookSpecificOutput"]["permissionDecisionReason"])
            self.sh(cmd)
        for f in files:
            self.assertEqual(before[f], self.read(f), f)
        return result

    # must stop, and must be recoverable byte for byte

    def test_reset_hard(self):
        self.write("a.txt", "changed\n")
        self.roundtrip("git reset --hard", ["a.txt"])

    def test_reset_hard_with_staged_and_unstaged_versions(self):
        self.write("a.txt", "staged version\n")
        self.git("add", "a.txt")
        self.write("a.txt", "work tree version\n")
        self.write("new.txt", "staged new\n")
        self.git("add", "new.txt")
        self.roundtrip("git reset --hard HEAD", ["a.txt", "new.txt"])
        self.assertEqual(self.git("show", ":a.txt"), "staged version\n")
        self.assertEqual(self.git("show", ":new.txt"), "staged new\n")

    def test_reset_hard_overwriting_untracked_file(self):
        self.write("later.txt", "committed later\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "later")
        self.git("branch", "later")
        self.git("reset", "-q", "--hard", "HEAD~1")
        self.write("later.txt", "my untracked notes\n")
        self.roundtrip("git reset --hard later", ["later.txt"])

    def test_checkout_dot_and_paths(self):
        for command in ("git checkout .", "git checkout -- a.txt", "git checkout a.txt", "git checkout HEAD -- a.txt",
                        "git restore a.txt", "git restore .", "git restore --source=HEAD --staged --worktree .",
                        "git checkout -f", "git -C . checkout -- .", "git switch --discard-changes main"):
            with self.subTest(command):
                self.write("a.txt", "changed by %s\n" % command)
                self.roundtrip(command, ["a.txt"])

    def test_clean(self):
        self.write("notes/today.txt", "untracked\n")
        self.write("top.txt", "untracked too\n")
        self.roundtrip("git clean -fd", ["notes/today.txt", "top.txt"])

    def test_clean_x_says_ignored_files_are_not_saved(self):
        self.write("key.secret", "k\n")
        self.write("note.txt", "n\n")
        result = self.denied(self.bash("git clean -fdx"), "lost-work")
        self.assertRegex(result["systemMessage"], r"NOT in any snapshot.*key\.secret")
        self.assertEqual(self.git("ls-tree", "--name-only", self.ref(result), "key.secret"), "")

    def ref(self, result):
        return "refs/ferule/" + re.search(r"refs/ferule/([\w-]+)", result["systemMessage"]).group(1)

    def test_rm(self):
        self.write("draft.md", "untracked draft\n")
        self.write("sub/x.txt", "x\n")
        self.write("a.txt", "modified\n")
        self.roundtrip("rm draft.md", ["draft.md"])
        self.roundtrip("rm -rf sub", ["sub/x.txt"])
        self.roundtrip("rm -f a.txt", ["a.txt"])

    def test_rm_variants_of_the_command_line(self):
        for command in ("cd sub && rm -rf inner", "sudo rm -rf sub/inner", "bash -c 'rm -rf sub/inner'", "true; rm -r sub/*",
                        "D=sub/inner; rm -rf \"$D\"", "for d in inner; do rm -rf sub/$d; done", "ls | cat\nrm -rf sub",
                        "(cd sub; rm -rf inner)", "echo $(rm -rf sub/inner)", "env A=1 rm -rf ./sub/"):
            with self.subTest(command):
                self.write("sub/inner/f.txt", "text for %s\n" % command)
                really = command.replace("sudo ", "")
                self.roundtrip(command, ["sub/inner/f.txt"], really)

    def test_awkward_names_and_contents(self):
        names = ["with space.txt", "quote'd.txt", 'dou"ble.txt', "数据 笔记.md", "star[1]*.txt", "-dash.txt", "new\nline.txt", ":colon.txt",
                 '"starts-quoted.txt']
        if os.name == "nt":  # the names it allows
            names = [n for n in names if not re.search('["*:\n]', n)]
        for i, n in enumerate(names):
            self.write(n, b"\x00\xff\r\nraw %d\r\n" % i, "wb")
        self.roundtrip("git clean -fdq", names)
        for n in names:
            with self.subTest(n):
                import shlex
                self.roundtrip("rm -- %s" % shlex.quote(n), [n])

    def test_unusual_names_alone(self):
        for name in ('q"r.txt', "tab\there.txt", "数 据.txt", "back\\slash.txt") if os.name != "nt" else ("数 据.txt",):
            with self.subTest(name):
                self.write(name, "x\n")
                self.roundtrip("git clean -fd", [name])
                os.unlink(self.path(name))

    def test_dangling_symlink_in_place_of_a_file(self):
        os.unlink(self.path("a.txt"))
        os.symlink("nowhere", self.path("a.txt"))
        result = self.denied(self.bash("git checkout ."), "lost-work")
        self.sh("git checkout .")
        self.sh(self.restore_commands(result)[0])
        self.assertEqual(os.readlink(self.path("a.txt")), "nowhere")

    def test_line_endings_and_filters_survive(self):
        self.write(".gitattributes", "*.txt text=auto eol=crlf\n*.id ident\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "attrs")
        self.write("crlf.txt", b"one\r\ntwo\r\n", "wb")
        self.write("mixed.txt", b"one\r\ntwo\nthree\r\n", "wb")
        self.write("lf.txt", b"one\ntwo\n", "wb")
        self.write("k.id", b"$Id$ and text\n", "wb")
        self.roundtrip("git clean -fd", ["crlf.txt", "mixed.txt", "lf.txt", "k.id"])

    def test_autocrlf(self):
        self.git("config", "core.autocrlf", "true")
        self.write("lf.txt", b"one\ntwo\n", "wb")
        self.write("a.txt", b"mixed\r\nfile\n", "wb")
        self.roundtrip("git reset --hard && git clean -fd", ["lf.txt", "a.txt"])

    def test_executable_bit_and_symlink(self):
        self.write("run.sh", "#!/bin/sh\n")
        os.chmod(self.path("run.sh"), 0o755)
        os.symlink("a.txt", self.path("link"))
        result = self.denied(self.bash("git clean -fd"), "lost-work")
        self.sh("git clean -fd")
        for cmd in self.restore_commands(result):
            self.sh(cmd)
        self.assertTrue(os.access(self.path("run.sh"), os.X_OK))
        self.assertEqual(os.readlink(self.path("link")), "a.txt")

    def test_repository_without_commits(self):
        os.rename(self.path(".git"), os.path.join(self.tmp, "old-git"))
        self.git("init", "-q")
        self.git("add", "a.txt")
        self.write("a.txt", "newer\n")
        self.roundtrip("git clean -fd", ["b.txt"])
        self.roundtrip("rm -f a.txt", ["a.txt"])

    def test_during_a_conflicted_merge(self):
        self.git("checkout", "-qb", "side")
        self.write("a.txt", "side\n")
        self.git("commit", "-qam", "side")
        self.git("checkout", "-q", "main")
        self.write("a.txt", "main\n")
        self.git("commit", "-qam", "main")
        self.git("merge", "side", check=False)
        self.write("a.txt", "half resolved\n")
        self.roundtrip("git reset --hard", ["a.txt"])

    def test_file_replaced_by_directory(self):
        os.unlink(self.path("a.txt"))
        self.write("a.txt/inner.txt", "now a directory\n")
        self.assertEqual(self.bash("git clean -fd"), {})  # git clean leaves it alone; these do not:
        for command in ("git reset --hard", "git checkout .", "git restore a.txt", "git checkout HEAD -- a.txt", "git checkout -f"):
            with self.subTest(command):
                result = self.denied(self.bash(command), "lost-work")
                self.assertIn("a.txt/inner.txt", result["systemMessage"])
                self.sh(command)
                self.sh(self.restore_commands(result)[0])
                self.assertEqual(self.read("a.txt/inner.txt"), b"now a directory\n")

    def test_checkout_of_a_file_from_another_branch_over_an_untracked_one(self):
        self.git("checkout", "-qb", "other")
        self.write("n.txt", "from other\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "n")
        self.git("checkout", "-q", "main")
        self.write("n.txt", "my own\n")
        self.roundtrip("git checkout other -- n.txt", ["n.txt"])
        self.git("rm", "-qf", "--cached", "n.txt")
        self.roundtrip("git restore --source=other n.txt", ["n.txt"])

    def test_many_files_use_the_dot_form(self):
        names = ["many/%03d.txt" % i for i in range(300)]
        for n in names:
            self.write(n, n)
        self.roundtrip("rm -rf many", names)

    def test_linked_worktree(self):
        self.git("worktree", "add", "-q", os.path.join(self.tmp, "wt"))
        path = os.path.join(self.tmp, "wt", "a.txt")
        with open(path, "w") as f:
            f.write("in worktree\n")
        command = "git -C %s reset --hard" % os.path.join(self.tmp, "wt")
        result = self.denied(self.bash(command), "lost-work")
        self.sh(command)
        self.sh(self.restore_commands(result)[0])
        with open(path) as f:
            self.assertEqual(f.read(), "in worktree\n")
        self.denied(self.bash("git worktree remove --force ../wt"), "lost-work")

    def test_stash_drop_and_clear(self):
        for command in ("git stash drop", "git stash clear"):
            with self.subTest(command):
                self.write("a.txt", "stashed\n")
                self.write("u.txt", "untracked stashed\n")
                self.git("stash", "-u")
                result = self.denied(self.bash(command), "lost-work")
                self.sh(command)
                self.assertEqual(self.git("stash", "list"), "")
                self.sh(self.restore_commands(result)[0])
                self.sh("git stash pop")
                self.assertEqual(self.read("a.txt"), b"stashed\n")
                self.assertEqual(self.read("u.txt"), b"untracked stashed\n")
                self.sh("git checkout a.txt; rm u.txt")

    def test_branch_delete(self):
        self.git("checkout", "-qb", "feature/x")
        self.write("c.txt", "c\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "only here")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        result = self.denied(self.bash("git branch -D feature/x"), "lost-work")
        self.sh("git branch -D feature/x")
        self.sh(self.restore_commands(result)[0])
        self.assertEqual(self.git("rev-parse", "feature/x"), tip)

    def test_nested_repository_is_reported_as_unsaved(self):
        os.makedirs(self.path("inner"))
        self.git("init", "-q", cwd=self.path("inner"))
        self.write("inner/x.txt", "x")
        self.write("plain.txt", "x")
        result = self.denied(self.bash("git clean -ffd"), "lost-work")
        self.assertRegex(result["systemMessage"], r"NOT in the snapshot.*inner/")

    def test_same_state_is_saved_once(self):
        self.write("a.txt", "changed\n")
        self.bash("git reset --hard")
        self.bash("git checkout .")
        self.assertEqual(len(self.git("for-each-ref", "refs/ferule").splitlines()), 1)
        self.write("a.txt", "changed again\n")
        self.bash("git reset --hard")
        self.assertEqual(len(self.git("for-each-ref", "refs/ferule").splitlines()), 2)

    def test_user_allowance_still_saves(self):
        self.write("a.txt", "changed\n")
        self.prompt("ferule allow lost-work")
        result = self.allowed(self.bash("git reset --hard"))
        self.sh("git reset --hard")
        self.sh(self.restore_commands(result)[0])
        self.assertEqual(self.read("a.txt"), b"changed\n")
        self.denied(self.bash("git reset --hard"), "lost-work")

    @unittest.skipIf(os.name == "nt", "folders cannot be made read-only")
    def test_failing_snapshot_still_stops(self):
        self.write("a.txt", "changed\n")
        objects = self.path(".git", "objects")
        os.chmod(objects, 0o500)
        try:
            for d in os.listdir(objects):
                os.chmod(os.path.join(objects, d), 0o500)
            result = self.denied(self.bash("git reset --hard"), "lost-work")
        finally:
            for d in [""] + os.listdir(objects):
                os.chmod(os.path.join(objects, d), 0o700)
        self.assertIn("could not take a snapshot", result["systemMessage"])

    # must pass

    def test_clean_tree_passes(self):
        for command in ("git reset --hard", "git reset --hard HEAD~0", "git checkout .", "git restore .", "git clean -fd", "rm a.txt",
                        "git stash drop", "git stash clear", "git branch -D nothing", "git checkout -f main"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})

    def test_harmless_commands_pass_in_a_dirty_tree(self):
        self.write("a.txt", "changed\n")
        self.write("u.txt", "untracked\n")
        self.git("branch", "merged")
        for command in ("git status", "git reset", "git reset HEAD a.txt", "git reset --soft HEAD", "git restore --staged .", "git checkout -b new",
                        "git checkout merged", "git clean -n", "git clean -nfd", "git stash", "git stash pop", "git stash list", "git checkout -- b.txt",
                        "git restore b.txt", "git branch -d merged", "git branch -D merged", "rm b.txt", "rm -f missing.txt", "rm sub",
                        "echo 'git reset --hard'", "echo \"rm -rf .\"", "git commit -m 'undo git reset --hard; rm -rf .'",
                        "git commit -m \"$(cat <<'EOF'\ndon't run git checkout . here (ever\nEOF\n)\"", "grep -r 'rm -rf' .",
                        "cat <<EOF\ngit reset --hard\nEOF", "git stash && git reset --hard", "git stash -u && git checkout .", "# git reset --hard",
                        "git log -- a.txt", "git checkout", "git rm --cached b.txt"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})

    def test_stash_must_really_come_first(self):
        self.write("a.txt", "changed\n")
        self.denied(self.bash("git stash list && git reset --hard"), "lost-work")
        self.denied(self.bash("git stash && git stash pop; git reset --hard"), "lost-work")

    def test_ignored_and_generated_files_pass(self):
        self.write("build/out.bin", "x")
        self.write("pkg/__pycache__/m.pyc", "x")
        self.write("node_modules/p/index.js", "x")
        for command in ("rm -rf build", "rm -rf pkg/__pycache__", "rm -rf node_modules", "git clean -fdX"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})

    def test_deleted_files_can_be_brought_back(self):
        os.unlink(self.path("a.txt"))
        self.assertEqual(self.bash("git checkout -- a.txt"), {})
        self.assertEqual(self.bash("git restore a.txt"), {})

    def test_staged_only_changes_survive_checkout(self):
        self.write("a.txt", "staged\n")
        self.git("add", "a.txt")
        self.assertEqual(self.bash("git checkout -- a.txt"), {})
        self.assertEqual(self.bash("rm a.txt"), {})

    def test_squash_merged_branch_passes(self):
        self.git("checkout", "-qb", "topic")
        self.write("c.txt", "c\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "topic")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--squash", "topic")
        self.git("commit", "-qm", "squashed")
        self.assertEqual(self.bash("git branch -D topic"), {})

    def test_outside_any_repository_passes(self):
        other = os.path.join(self.tmp, "plain")
        os.makedirs(other)
        with open(os.path.join(other, "f"), "w") as f:
            f.write("x")
        self.assertEqual(self.bash("rm -rf " + other), {})


if __name__ == "__main__":
    unittest.main()
