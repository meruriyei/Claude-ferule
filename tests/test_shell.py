import os
import unittest

import helpers  # noqa: F401  (puts scripts/ on the path)
import shell


def argvs(text, cwd="/w"):
    return [[str(a) for a in c.argv] for c in shell.parse(text, cwd)]


class Shell(unittest.TestCase):
    def test_splitting(self):
        self.assertEqual(argvs("a 1 && b '2 && 3'; c | d & e\nf || g"), [["a", "1"], ["b", "2 && 3"], ["c"], ["d"], ["e"], ["f"], ["g"]])
        self.assertEqual(argvs("if x; then y; else z; fi"), [["x"], ["y"], ["z"]])
        self.assertEqual(argvs("a # b; c\nd \\\n e"), [["a"], ["d", "e"]])

    def test_wrappers(self):
        for text in ("sudo -u root rm x", "env A=1 rm x", "A=1 rm x", "nohup rm x", "timeout -k 5 10 rm x", "bash -c 'rm x'", "sh -ec \"rm x\"",
                     "eval 'rm x'", "time rm x", "bash <<EOF\nrm x\nEOF", "{ rm x; }", "! rm x"):
            self.assertIn(["rm", "x"], argvs(text), text)

    def test_substitution(self):
        self.assertIn(["rm", "x"], argvs("echo \"$(rm x)\""))
        self.assertIn(["rm", "x"], argvs("echo `rm x`"))
        self.assertEqual(argvs("echo '$(rm x)'"), [["echo", "$(rm x)"]])
        text = "git commit -m \"$(cat <<'EOF'\nit's (odd\nEOF\n)\" && git push -f"
        self.assertEqual(argvs(text)[-1], ["git", "push", "-f"])

    def test_directories(self):
        cwds = [c.cwd for c in shell.parse("cd a && x; (cd b; y); z; cd /opt; w; cd $NOPE; v", "/w") if c.prog in "xyzwv"]
        self.assertEqual(cwds, [p and os.path.normpath(p) for p in ("/w/a", "/w/a/b", "/w/a", "/opt", None)])

    def test_variables_and_loops(self):
        self.assertEqual(argvs("D=a/b; rm $D \"${D}/c\" '$D'")[-1], ["rm", "a/b", "a/b/c", "$D"])
        self.assertEqual(argvs("for f in a b; do rm $f.txt; done"), [["rm", "a.txt"], ["rm", "b.txt"]])
        self.assertEqual(argvs("for f in x/a.md b.md; do mv \"$f\" \"${f%.md}.txt\"; echo ${f##*/}; done"),
                         [["mv", "x/a.md", "x/a.txt"], ["mv", "b.md", "b.txt"], ["echo", "a.md"], ["echo", "b.md"]])

    def test_redirects_and_heredocs(self):
        cmds = shell.parse("cat > a.csv <<'E' && x 2>&1 >>log 2>/dev/null\n1,2\nE\ny", "/w")
        self.assertEqual(cmds[0].writes, [(">", "a.csv")])
        self.assertEqual(cmds[0].body, "1,2\n")
        self.assertEqual(cmds[1].writes, [(">>", "log")])
        self.assertEqual(cmds[2].argv, ["y"])
        self.assertEqual(shell.parse("[[ a > b ]]", "/w")[0].writes, [])

    def test_odd_input_never_raises(self):
        for text in ("'", '"', "$(", "`", "a <<", "a <<E", "((", "))", "${", "$", "\\", "case x in a) b;; esac", "", "a | | b", "<<<", ">", "$'x"):
            shell.parse(text, "/w")
            shell.parse(text, None)


if __name__ == "__main__":
    unittest.main()
