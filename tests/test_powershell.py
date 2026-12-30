import unittest

from helpers import HookCase

import powershell


class Parse(unittest.TestCase):
    def argv(self, text):
        return [c.argv for c in powershell.parse(text, "/w")]

    def test_commands(self):
        for text, argv in (("Remove-Item -Recurse -Force 'my data', b.csv", [["rm", "-r", "my data", "b.csv"]]), ("ri a.csv -WhatIf", []), ("del a.csv; ls", [["rm", "a.csv"], ["ls"]]),
                           ("Move-Item -Path a.csv -Destination b.csv -Force", [["mv", "a.csv", "b.csv"]]), ("Rename-Item sub/a.csv b.csv", [["mv", "sub/a.csv", "sub/b.csv"]]),
                           ("Copy-Item new\\a.csv out", [["cp", "new/a.csv", "out"]]), ("if (Test-Path a.csv) { Remove-Item a.csv }", [["Test-Path", "a.csv"], ["rm", "a.csv"], ["if"]]),
                           ("& \"C:\\Program Files\\Git\\cmd\\git.exe\" reset --hard", [["C:\\Program Files\\Git\\cmd\\git", "reset", "--hard"]]),
                           ("Get-ChildItem *.csv | Remove-Item", [["ls", "*.csv"], ["rm", "-r", "*.csv"]]), ("dir out | ? { $_.Length -gt 3 } | del", [["ls", "out"], ["$_.Length", "-gt", "3"], ["?"], ["rm", "-r", "out/*"]]), ("python run.py `\n  --n 3 # note", [["python", "run.py", "--n", "3"]]), ("git commit -m \"it`\"s\"", [["git", "commit", "-m", "it\"s"]])):
            with self.subTest(text):
                self.assertEqual(self.argv(text), argv)

    def test_written_text(self):
        cmd, = powershell.parse("Set-Content -Path a.csv -Value 'x,y'", "/w")
        self.assertEqual((cmd.argv, cmd.body), (["tee", "a.csv"], "x,y\n"))
        first, second = powershell.parse("@'\na\nb\n'@ | Out-File a.csv", "/w")
        self.assertEqual((first.argv, second.argv, second.fed is first), (["echo", "a\nb"], ["tee", "a.csv"], True))
        self.assertEqual([c.writes for c in powershell.parse("python run.py > out.txt 2>&1; foo > $null", "/w")], [[(">", "out.txt")], []])


class Hooks(HookCase):
    def shell(self, command):
        return self.pre("PowerShell", command=command)

    def test_stops(self):
        self.write("results/a.csv", "a\n1\n")
        self.write("new.csv", "b\n")
        for command in ("Remove-Item results -Recurse -Force", "del results/a.csv", "Move-Item new.csv results/a.csv -Force", "Get-ChildItem results/*.csv | Remove-Item"):
            with self.subTest(command):
                self.denied(self.shell(command), "lost-work")
        self.allowed(self.shell("Remove-Item results -Recurse -WhatIf"))
        rows = "".join("%d,0.%d\n" % (n, 8731 + 13 * n) for n in range(12))
        self.denied(self.shell("@'\nid,accuracy\n%s'@ | Set-Content results/measured.csv" % rows), "made-up-data")
        self.denied(self.shell("Set-Content .ferule.json '{}'"), "touches-ferule")


if __name__ == "__main__":
    unittest.main()
