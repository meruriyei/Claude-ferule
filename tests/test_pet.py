import json
import os
import sys
import unittest

from helpers import ROOT, HookCase

import pet


@unittest.skipUnless(sys.platform in ("darwin", "win32"), "she lives on macOS and Windows")
class Pet(HookCase):
    def test_compiles(self):
        before = os.environ.get("CLAUDE_PLUGIN_DATA")
        os.environ["CLAUDE_PLUGIN_DATA"] = self.data
        self.addCleanup(lambda: os.environ.pop("CLAUDE_PLUGIN_DATA") if before is None else os.environ.update(CLAUDE_PLUGIN_DATA=before))
        program = pet.built()
        self.assertGreater(os.path.getsize(program), 20000)
        self.assertEqual(pet.built(), program)


class Words(unittest.TestCase):
    def test_both_languages_say_the_same_things(self):
        """pet.cs reads the words out of text.js as JSON."""
        with open(os.path.join(ROOT, "web", "text.js"), encoding="utf-8") as f:
            js = f.read()
        words = json.loads(js.split("const TEXT = ", 1)[1].split("const fill", 1)[0].strip().rstrip(";"))
        shape = lambda x: {k: shape(v) for k, v in x.items()} if isinstance(x, dict) else len(x) if isinstance(x, list) and len(x) < 5 else type(x)
        self.assertEqual(shape(words["zh"]), shape(words["en"]))


if __name__ == "__main__":
    unittest.main()
