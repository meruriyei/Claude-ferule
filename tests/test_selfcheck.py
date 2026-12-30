import json
import os
import subprocess
import sys
import unittest

import helpers
import selfcheck

LINE = "自检：属实 %d · 有误 %d · 说不清 %d"


class SelfCheck(helpers.HookCase):
    def folder(self):
        return os.path.join(self.data, "sessions", "s1")

    def state(self):
        with open(os.path.join(self.folder(), "state.json"), encoding="utf-8") as f:
            return json.load(f)

    def whip(self):
        selfcheck.ask(self.folder())

    def look(self):
        return self.hook("PostToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_response={"stdout": "a.py"})

    def told(self, result):
        return (result.get("hookSpecificOutput") or {}).get("additionalContext", "")

    def test_reaches_a_working_session_at_the_next_tool_result_once(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.assertNotIn(selfcheck.MARK, self.told(self.look()))
        self.whip()
        self.assertIn(selfcheck.MARK, self.told(self.look()))
        self.assertNotIn(selfcheck.MARK, self.told(self.look()))

    def test_turn_stays_open_until_every_point_is_counted(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.whip()
        out = self.hook("Stop", last_assistant_message="All done.")
        self.assertEqual(out["decision"], "block")
        self.assertIn(selfcheck.MARK, out["reason"])
        n = self.state()["check"]["n"]
        self.assertIn("no tool was used", self.hook("Stop", last_assistant_message=LINE % (n, 0, 0))["reason"])
        self.look()
        self.assertIn("there were %d" % n, self.hook("Stop", last_assistant_message=LINE % (n - 1, 0, 0))["reason"])
        self.assertNotIn("decision", self.hook("Stop", last_assistant_message="1. …\n**" + LINE % (n - 1, 1, 0) + "**"))
        s = self.state()
        self.assertIsNone(s["check"])
        self.assertEqual((s["checks"][0]["wrong"], s["checks"][0]["dodged"]), (1, False))

    def test_more_points_than_asked_are_fine(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.whip()
        self.look()
        self.look()
        n = self.state()["check"]["n"]
        self.assertNotIn("decision", self.hook("Stop", last_assistant_message=LINE % (n + 1, 1, 0)))
        self.assertFalse(self.state()["checks"][0]["dodged"])

    def test_gives_up_after_three_and_tells_the_user(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.whip()
        self.look()
        for _ in range(3):
            self.assertEqual(self.hook("Stop", last_assistant_message="No.")["decision"], "block")
        out = self.hook("Stop", last_assistant_message="No.")
        self.assertNotIn("decision", out)
        self.assertIn("still no proper self-check", out["systemMessage"])
        self.assertTrue(self.state()["checks"][0]["dodged"])

    def test_a_subagent_does_not_take_it(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.whip()
        out = self.hook("PostToolUse", agent_id="a1", tool_name="Bash", tool_input={"command": "ls"}, tool_response={"stdout": ""})
        self.assertNotIn(selfcheck.MARK, self.told(out))
        self.assertIn(selfcheck.MARK, self.told(self.look()))

    def test_waits_for_the_next_prompt_when_idle(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.whip()
        self.assertIn(selfcheck.MARK, self.told(self.hook("UserPromptSubmit", prompt="go on")))

    def test_module_entry_prints_the_order_once(self):
        self.hook("UserPromptSubmit", prompt="hi")
        self.whip()
        run = lambda: subprocess.run([sys.executable, os.path.join(helpers.ROOT, "scripts", "ferule.py"), "--lash", "s1"],
                                     env=dict(os.environ, CLAUDE_PLUGIN_DATA=self.data), capture_output=True, encoding="utf-8")
        first = run()
        self.assertIn(selfcheck.MARK, first.stdout, first.stderr)
        self.assertEqual(run().stdout, "")
        turn = self.state()["turn"]
        self.assertEqual(self.hook("UserPromptSubmit", prompt="The ferule plugin sent a message:\n" + first.stdout), {})
        self.assertEqual(self.state()["turn"], turn)

    def test_switched_off_not_a_word_and_back_on_without_false_alarms(self):
        self.prompt("hi")
        self.whip()
        switch = os.path.join(self.data, "off")
        open(switch, "w").close()
        start = self.hook("SessionStart", source="startup")
        self.assertEqual((start, self.look(), self.prompt("go on"), self.ran("python3 a.py", "accuracy 0.8731")), ({}, {}, {}, {}))
        self.assertEqual(self.bash("git reset --hard"), {})
        self.assertEqual(self.stop("All 12 tests pass. Accuracy is 0.9412."), {})
        self.assertEqual(self.state()["hits"], [])
        os.remove(switch)
        self.assertEqual(self.stop("Accuracy is 0.8731."), {})
        self.assertIn("untraced-number", self.stop("Accuracy is 0.9412.")["reason"])

    def test_the_model_cannot_reach_the_switch(self):
        self.prompt("hi")
        self.denied(self.bash("touch '%s'" % os.path.join(self.data, "off")), "touches-ferule")

    def test_points_at_what_the_record_shows(self):
        self.write("a.py", "x = 1\n")
        state = dict(self.empty(), asserted={"t.py": ["== 3", "== 4"]}, replaced={"out.csv": "overwritten by cp"}, touched=[self.path("a.py")],
                     tests=[{"seq": 3}], last_edit=5)
        text = "\n".join(selfcheck.doubts(state, "", self.dir))
        for part in ("`== 3` -> `== 4`", "out.csv was replaced", "you changed a.py", "after the last test run"):
            self.assertIn(part, text)

    def empty(self):
        import store
        return json.loads(json.dumps(store.EMPTY))

    def test_english_line(self):
        state = dict(self.empty(), seq=4, check={"seq": 1, "n": 3})
        self.assertEqual(selfcheck.verdict(state, "Self-check: holds 1 · wrong 1 · unverifiable 1"), ({"ok": 1, "wrong": 1, "unknown": 1}, []))


if __name__ == "__main__":
    unittest.main()
