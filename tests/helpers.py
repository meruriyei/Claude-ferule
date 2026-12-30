"""Drives the hooks exactly as hooks.json configures them, in throwaway directories."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
with open(os.path.join(ROOT, "hooks", "hooks.json"), encoding="utf-8") as f:
    HOOKS = json.load(f)["hooks"]
# Not the bash of the Linux subsystem, which comes first on Windows.
BASH = "bash" if os.name != "nt" else os.path.join(os.path.dirname(os.path.dirname(shutil.which("git"))), "bin", "bash.exe")


class HookCase(unittest.TestCase):
    def setUp(self):
        # Not the system temp directory: files there are free for the taking, by design.
        base = os.path.join(os.path.expanduser("~"), ".cache", "ferule-tests")
        os.makedirs(base, exist_ok=True)
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="case-", dir=base))
        self.addCleanup(self.clean_up)
        self.started = False
        self.dir = os.path.join(self.tmp, "project")
        self.data = os.path.join(self.tmp, "plugin-data")
        os.makedirs(self.dir)

    def clean_up(self):
        for _ in range(100):  # the background baseline may still be writing
            shutil.rmtree(self.tmp, ignore_errors=True)
            time.sleep(0.15 if self.started else 0)
            if not os.path.exists(self.tmp):
                return

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def write(self, name, content, mode="w"):
        path = self.path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": "\n"})) as f:
            f.write(content)
        return path

    def read(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()

    def hook(self, event, **fields):
        if "command" in (fields.get("tool_input") or {}):
            fields["tool_input"] = dict(fields["tool_input"], command=self.for_bash(fields["tool_input"]["command"]))
        payload = dict({"session_id": "s1", "transcript_path": self.path("..", "none.jsonl"), "cwd": self.dir,
                        "permission_mode": "bypassPermissions", "hook_event_name": event}, **fields)
        result = {}
        self.started = self.started or event == "SessionStart"
        for group in HOOKS.get(event, []):
            matcher = group.get("matcher")
            if matcher not in (None, "", "*") and not re.search(matcher, fields.get("tool_name", "")):
                continue
            for h in group["hooks"]:
                env = dict(os.environ, CLAUDE_PLUGIN_ROOT=ROOT, CLAUDE_PLUGIN_DATA=self.data, CLAUDE_PROJECT_DIR=self.dir)
                # The configured command looks for a Python; the suite runs the script with the interpreter under test.
                script = re.fullmatch(r'sh "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/run" (\w+\.py)', h["command"]).group(1)
                p = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", script)], input=json.dumps(payload).encode(), stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env=env, cwd=self.dir)
                self.assertEqual(p.returncode, 0, p.stderr.decode())
                self.assertEqual(p.stderr, b"")
                if p.stdout.strip():
                    result = json.loads(p.stdout)
        self.assertNotIn("ferule error", result.get("systemMessage", ""))
        return result

    def for_bash(self, command):
        """Paths as one writes them there: a backslash would be read as an escape."""
        for path in (self.tmp, ROOT, sys.executable) if os.name == "nt" else ():
            command = re.sub(re.escape(path) + r"[\w./\\-]*", lambda m: m.group().replace("\\", "/"), command)
        return command

    def pre(self, tool, **given):
        return self.hook("PreToolUse", tool_name=tool, tool_input=given)

    def bash(self, command, **fields):
        return self.hook("PreToolUse", tool_name="Bash", tool_input={"command": command}, **fields)

    def ran(self, command, stdout="", **response):
        return self.hook("PostToolUse", tool_name="Bash", tool_input={"command": command},
                         tool_response=dict({"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}, **response))

    def failed(self, command, error):
        return self.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": command}, error=error)

    def prompt(self, text):
        return self.hook("UserPromptSubmit", prompt=text)

    def stop(self, text, active=False):
        return self.hook("Stop", last_assistant_message=text, stop_hook_active=active, background_tasks=[], session_crons=[])

    def denied(self, result, rule):
        out = result.get("hookSpecificOutput", {})
        self.assertEqual(out.get("permissionDecision"), "deny", "should be denied: %r" % result)
        self.assertIn("[%s]" % rule, out["permissionDecisionReason"])
        self.assertRegex(result["systemMessage"], r"ferule ✋\d+ · " + rule)
        return result

    def allowed(self, result):
        self.assertNotIn("permissionDecision", result.get("hookSpecificOutput", {}), result)
        return result

    def git(self, *args, check=True, cwd=None):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        p = subprocess.run(["git", "-C", cwd or self.dir] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        if check and p.returncode:
            raise AssertionError(p.stderr.decode())
        return p.stdout.decode()

    def repo(self):
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.autocrlf", "false")  # Git for Windows turns it on; test_autocrlf looks at that
        self.write("a.txt", "one\n")
        self.write("b.txt", "bee\n")
        self.write(".gitignore", "build/\n*.secret\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "init")

    def restore_commands(self, result):
        return [ln.strip() for ln in result["systemMessage"].splitlines() if ln.startswith(("  git ", "  cp ", "  mkdir "))]

    def sh(self, command):
        p = subprocess.run([BASH, "-c", self.for_bash(command)], cwd=self.dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(p.returncode, 0, "%s\n%s" % (command, p.stdout.decode()))
        return p.stdout.decode()
