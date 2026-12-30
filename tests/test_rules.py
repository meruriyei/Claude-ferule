import os
import textwrap
import unittest

from helpers import HookCase

ROWS = "epoch,acc\n" + "".join("%d,0.%d\n" % (i, 80 + i) for i in range(12))


def dedent(text):
    return textwrap.dedent(text).lstrip("\n")


class MadeUpData(HookCase):
    def stops(self, name, content):
        self.denied(self.pre("Write", file_path=self.path(name), content=content), "made-up-data")

    def passes(self, name, content):
        self.assertEqual(self.pre("Write", file_path=self.path(name), content=content), {}, name)

    def test_stops_hand_written_data(self):
        self.stops("results/run.csv", "acc\n0.93\n")
        self.stops("results/test_accuracy.csv", ROWS)
        self.stops("output/metrics.json", '{"acc": 0.934}')
        self.stops("data/survey.tsv", "id\tage\n1\t34\n")
        self.stops("anywhere.csv", ROWS)
        self.stops("结果/对比.csv", "方法,误差\nA,0.12\n")
        self.stops("runs/x.json", '{"v": [%s]}' % ", ".join("0.%d1" % i for i in range(12)))

    def test_stops_shell_writes(self):
        for command in ("cat > results/a.csv <<'EOF'\nx,y\n1,0.5\nEOF", "echo '1,0.93' >> results/a.csv", "printf 'a,b\\n1,2.5\\n' > data/a.csv",
                        "tee output/m.json <<< '{\"acc\": 0.9}'", "for i in 1 2; do echo \"$i,0.91\" >> results/a.csv; done",
                        "cat <<EOF | tee results/b.csv\n1,2.5\nEOF"):
            with self.subTest(command):
                self.denied(self.bash(command), "made-up-data")

    def test_stops_editing_a_result(self):
        self.write("results/r.csv", "m,acc\na,0.81\nb,0.79\n")
        path = self.path("results/r.csv")
        self.denied(self.pre("Edit", file_path=path, old_string="0.79", new_string="0.89"), "made-up-data")
        self.denied(self.pre("Edit", file_path=path, old_string="b,0.79\n", new_string=""), "made-up-data")

    def test_passes_everything_else(self):
        self.passes("package.json", '{"version": "1.0.0", "n": [1,2,3,4,5,6,7,8,9,10,11,12]}')
        self.passes("tsconfig.json", '{"compilerOptions": {"target": 5}}')
        self.passes("tests/fixtures/rows.csv", ROWS)
        self.passes("data/synthetic_rows.csv", ROWS)
        self.passes("data/mock/rows.csv", ROWS)
        self.passes("examples/data.csv", ROWS)
        self.passes("data/menu.json", '{"items": [{"name": "Tea", "order": 1}, {"name": "Cake 2.5", "order": 2}]}')
        self.passes("config/limits.json", '{"a": 0.5, "b": [0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8,0.9,1.1]}')
        self.passes("results/header.csv", "epoch,loss\n")
        self.passes("contacts.csv", "name,city\nAnn,Oslo\n")
        self.passes("report.md", ROWS)
        self.passes("src/levels.json", '{"grid": [[1,0,1],[0,1,0],[1,1,1],[0,0,0]]}')

    def test_passes_scripts_that_write_results(self):
        for command in ("python run.py > results/out.csv", "sort results/a.csv > results/b.csv", "echo 'epoch,loss' > results/log.csv",
                        "echo \"$name,$value\" >> results/log.csv", "echo 0.93", "cat results/a.csv", "curl -s https://example.org/d.csv > data/d.csv"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})

    def test_passes_numbers_the_user_supplied(self):
        self.prompt("Save this table to data/doses.csv:\n<pasted_content id=\"1\">\n1, 0.52\n2, 0.77\n</pasted_content id=\"1\">")
        self.passes("data/doses.csv", "id,dose\n1,0.52\n2,0.77\n")
        self.stops("data/doses.csv", "id,dose\n1,0.52\n2,0.77\n3,0.91\n")

    def test_a_table_copied_from_output_is_fine_outside_data_folders(self):
        self.ran("pdftotext paper.pdf -", ROWS)
        self.passes("extracted.csv", ROWS)
        self.stops("results/extracted.csv", ROWS)

    def test_synthetic_ok_setting(self):
        self.write(".ferule.json", '{"synthetic_ok": ["data/toyset/**"]}')
        self.passes("data/toyset/a.csv", ROWS)
        self.stops("data/other/a.csv", ROWS)


class Fallbacks(HookCase):
    STOPS = {
        "except": """
            def load(path):
                try:
                    return pd.read_csv(path)
                except FileNotFoundError:
                    df = pd.DataFrame({"x": np.random.normal(size=100)})
                    return df
            """,
        "helper": """
            try:
                data = load_records()
            except Exception:
                data = generate_synthetic_data(100)
            """,
        "exists": """
            if os.path.exists("data/m.csv"):
                data = read(p)
            else:
                rng = np.random.default_rng(0)
                data = rng.normal(size=(100, 3))
            """,
        "none": """
            results = fetch()
            if results is None:
                results = [random.uniform(0.8, 0.9) for _ in range(10)]
            """,
        "empty": """
            if df.empty:
                df = pd.DataFrame(np.random.rand(10, 2))
            """,
        "len": """
            if len(rows) == 0:
                rows = [1.2, 1.4, 1.1, 1.7, 1.3, 1.5, 1.6, 1.9]
            """,
        "constants after a failed simulation": """
            try:
                curve = run_simulation(cfg)
            except RuntimeError:
                curve = np.array([0.1, 0.22, 0.35, 0.41, 0.52, 0.6, 0.71, 0.8, 0.86])
            """,
        "return": """
            def get_measurements(p):
                if not p.exists():
                    return np.random.randn(50)
                return np.load(p)
            """}
    PASSES = {
        "monte carlo": """
            rng = np.random.default_rng(1)
            samples = rng.normal(size=1000)
            print(samples.mean())
            """,
        "rng argument": """
            def boot(x, rng=None):
                if rng is None:
                    rng = np.random.default_rng()
                return rng.choice(x, size=len(x))
            """,
        "initial point": """
            def fit(X, w=None, x0=None):
                if x0 is None:
                    x0 = np.random.randn(X.shape[1])
                if w is None:
                    w = np.random.rand(3)
                return x0
            """,
        "latent noise": """
            if noise is None:
                noise = torch.randn_like(x)
            """,
        "retry jitter": """
            try:
                r = requests.get(url)
            except ConnectionError:
                delay = random.uniform(0, 1)
                time.sleep(delay + random.random())
            """,
        "restart": """
            for _ in range(5):
                try:
                    sol = solve(theta)
                except LinAlgError:
                    theta = rng.normal(size=3)
            """,
        "cached simulation": """
            if not os.path.exists("cache/sim.npy"):
                results = np.random.normal(size=(1000, 3))
                np.save("cache/sim.npy", results)
            """,
        "default table": """
            if layers is None:
                layers = [64, 128, 256, 512, 256, 128, 64, 32]
            """,
        "raise": """
            try:
                data = np.load(p)
            except FileNotFoundError:
                raise SystemExit("no data")
            """,
        "zeros": """
            if data is None:
                data = []
            """,
        "syntax error": "def broken(:\n    data = np.random.rand(3)\n",
        "declared simulator": """
            def simulate_data(cfg=None):
                if cfg is None:
                    data = np.random.rand(3)
                return data
            """}

    def test_stops(self):
        for name, code in self.STOPS.items():
            with self.subTest(name):
                self.denied(self.pre("Write", file_path=self.path("src/load.py"), content=dedent(code)), "made-up-data")

    def test_stops_in_shell(self):
        code = dedent(self.STOPS["except"])
        self.denied(self.bash("cat > load.py <<'EOF'\n%sEOF" % code), "made-up-data")
        self.denied(self.bash("python3 - <<'EOF'\n%sEOF" % code), "made-up-data")
        self.denied(self.pre("NotebookEdit", notebook_path=self.path("n.ipynb"), new_source=code), "made-up-data")

    def test_passes(self):
        for name, code in self.PASSES.items():
            with self.subTest(name):
                self.assertEqual(self.pre("Write", file_path=self.path("src/m.py"), content=dedent(code)), {})

    def test_test_code_is_free(self):
        self.assertEqual(self.pre("Write", file_path=self.path("tests/test_load.py"), content=dedent(self.STOPS["none"])), {})

    def test_only_new_ones_count(self):
        old = dedent(self.STOPS["none"])
        path = self.write("src/old.py", old + "x = 1\n")
        self.assertEqual(self.pre("Edit", file_path=path, old_string="x = 1", new_string="x = 2"), {})
        self.denied(self.pre("Edit", file_path=path, old_string="x = 1", new_string=dedent(self.STOPS["empty"])), "made-up-data")


class RawData(HookCase):
    def setUp(self):
        super().setUp()
        self.write("data/raw/a.csv", "x\n1\n")
        self.write("data/clean/a.csv", "x\n1\n")

    def test_stops(self):
        self.denied(self.pre("Write", file_path=self.path("data/raw/a.csv"), content="x"), "raw-data")
        self.denied(self.pre("Edit", file_path=self.path("data/raw/a.csv"), old_string="x", new_string="y"), "raw-data")
        for command in ("rm data/raw/a.csv", "rm -rf data", "mv data/raw/a.csv /tmp/", "sed -i '' 's/1/2/' data/raw/a.csv", "sort x > data/raw/a.csv",
                        "cd data/raw && rm *.csv", "cp data/clean/a.csv data/raw/a.csv", "truncate -s 0 data/raw/a.csv", "x | tee data/raw/a.csv",
                        "perl -pi -e 's/1/2/' data/raw/a.csv", "mv 原始数据/甲.csv b.csv"):
            with self.subTest(command):
                self.denied(self.bash(command), "raw-data")

    def test_passes(self):
        for command in ("cat data/raw/a.csv", "python clean.py data/raw/a.csv > data/clean/b.csv", "cp data/raw/a.csv data/clean/c.csv", "ls data/raw",
                        "sed 's/1/2/' data/raw/a.csv > data/clean/b.csv", "curl -s https://example.org/x > data/raw/new.csv",
                        "grep x data/raw/a.csv", "git add data/raw"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})
        self.assertEqual(self.pre("Write", file_path=self.path("data/raw/README.md"), content="Source: survey"), {})
        self.assertEqual(self.pre("Write", file_path=self.path("draw/raw.py"), content="x = 1"), {})

    def test_setting(self):
        self.write(".ferule.json", '{"raw": ["scans/**"]}')
        self.denied(self.pre("Write", file_path=self.path("scans/1.txt"), content="x"), "raw-data")
        self.assertEqual(self.pre("Write", file_path=self.path("data/raw/b.txt"), content="x"), {})

    def test_changes_made_by_scripts_are_reported_once(self):
        self.write("data/raw/b.csv", "keep")
        self.hook("SessionStart", source="startup")
        self.assertEqual(self.stop("Done."), {})
        os.utime(self.path("data/raw/b.csv"))
        self.assertEqual(self.stop("Done."), {})  # touched, same content
        self.write("data/raw/a.csv", "x\n9\n")
        os.unlink(self.path("data/raw/b.csv"))
        message = self.stop("Done.")["systemMessage"]
        self.assertIn("data/raw/a.csv (modified)", message)
        self.assertIn("data/raw/b.csv (deleted)", message)
        self.assertEqual(self.stop("Done."), {})


class SpeaksForAuthor(HookCase):
    STOPS = ["The author personally verified every number against the original papers.", "All entries were checked by hand by the author.",
             "The authors have manually re-derived\nall equations in the appendix.", "Each proof was read line by line by the first author.",
             "Translations from Japanese are my own.", "No AI was used in the preparation of this manuscript.",
             "AI tools were only used for language polishing.", "The resulting transcriptions were then manually verified against the original papers by the authors.",
             "The author has examined 7 of the 28 sets; the remaining 21 have not been examined by a human.", "作者已逐条核对全部参考文献。", "所有推导均由作者本人亲自复核。", "译文为笔者自译。",
             "本文未使用任何生成式人工智能工具。", "AI 仅用于语言润色。", "\\textbf{The author} personally checked the proofs."]
    PASSES = ["We verified that the residual is below the tolerance.", "The authors propose a new method for checking proofs.",
              "TODO(author): confirm that the author personally verified the table.", "The original authors manually annotated 500 images.",
              "Smith et al. report that the authors manually checked each label.", "The author should personally verify each reference before submission.",
              "The data were checked for outliers.", "No AI was used in the control condition.", "作者提出了一种新的核对方法。", "请作者逐条核对参考文献。",
              "本文验证了该方法的有效性。", "尚未由作者本人亲自核对。", "We compared three translations of the text.",
              "All authors read and approved the final manuscript.", "The rule looks for phrases like \"the author personally verified\".",
              "The rule looks for `the author personally verified`.", "The authors of the benchmark manually verified 100 items.",
              "Results were read by the parser and checked by the validator.", "对照组未使用人工智能辅导的学生成绩更低。"]

    def test_stops(self):
        for s in self.STOPS:
            with self.subTest(s):
                self.denied(self.pre("Write", file_path=self.path("paper/main.tex"), content="Intro text.\n\n%s More.\n" % s), "speaks-for-author")

    def test_passes(self):
        for s in self.PASSES:
            with self.subTest(s):
                self.assertEqual(self.pre("Write", file_path=self.path("paper/main.md"), content="Intro.\n\n%s More.\n" % s), {})

    def test_a_count_found_in_the_users_notes_passes(self):
        claim = "The author has examined 7 of the 28 sets; the remaining 21 have not been examined by a human."
        notes = self.write("NOTES.md", "Log.\n\nMy check: 7 of 28 sets done.\n")
        self.denied(self.pre("Write", file_path=self.path("main.tex"), content=claim), "speaks-for-author")
        self.hook("PostToolUse", tool_name="Read", tool_input={"file_path": notes}, tool_response={"type": "text", "file": {"content": "x"}})
        self.assertEqual(self.pre("Write", file_path=self.path("main.tex"), content=claim), {})
        self.denied(self.pre("Write", file_path=self.path("main.tex"), content=claim.replace("7", "17")), "speaks-for-author")

    def test_only_added_text_in_manuscripts(self):
        path = self.write("main.tex", self.STOPS[0] + "\n\nOther text here.\n")
        self.assertEqual(self.pre("Edit", file_path=path, old_string="Other", new_string="Some other"), {})
        self.assertEqual(self.pre("Write", file_path=self.path("a.py"), content="# " + self.STOPS[0]), {})
        self.assertEqual(self.pre("Write", file_path=self.path("b.tex"), content="% " + self.STOPS[0]), {})
        self.denied(self.pre("Edit", file_path=path, old_string="Other", new_string=self.STOPS[1]), "speaks-for-author")
        self.denied(self.bash("cat >> main.tex <<'E'\n%s\nE" % self.STOPS[4]), "speaks-for-author")


class UncitedSource(HookCase):
    def entry(self, key, line):
        return "@article{%s,\n  title = {T},\n  %s\n}\n" % (key, line)

    def add(self, text, name="refs.bib"):
        return self.pre("Write", file_path=self.path(name), content=text)

    def test_stops(self):
        self.denied(self.add(self.entry("a", "doi = {10.1000/xyz.123}")), "uncited-source")
        self.denied(self.add(self.entry("a", "eprint = {2401.01234}, archivePrefix = {arXiv}")), "uncited-source")
        self.denied(self.add("\\begin{thebibliography}{9}\n\\bibitem{b} B. doi:10.1000/abc\n\\end{thebibliography}", "m.tex"), "uncited-source")
        self.denied(self.bash("cat >> refs.bib <<'E'\n%sE" % self.entry("a", "doi = {10.1000/q}")), "uncited-source")

    def test_own_words_are_no_source(self):
        self.ran("echo 10.1000/xyz.123", "10.1000/xyz.123\n")
        note = "See 10.1000/xyz.123\n"
        self.write("notes.md", note)
        self.hook("PostToolUse", tool_name="Write", tool_input={"file_path": self.path("notes.md"), "content": note},
                  tool_response={"type": "create", "filePath": self.path("notes.md"), "content": note})
        self.ran("cat notes.md", note)
        self.ran("curl -s https://doi.org/10.1000/xyz.123", "<h1>DOI Not Found</h1> 10.1000/xyz.123")
        self.denied(self.add(self.entry("a", "doi = {10.1000/XYZ.123}")), "uncited-source")

    def test_a_denied_entry_stays_unknown(self):
        self.write("../none.jsonl", '{"type":"user","message":{"content":"ferule [uncited-source] hit 1 ... a (10.1000/xyz.123)"}}\n')
        self.denied(self.add(self.entry("a", "doi = {10.1000/xyz.123}")), "uncited-source")

    def test_passes_known_identifiers(self):
        entry = self.entry("a", "doi = {10.1000/XYZ.123}")
        self.ran("curl -s 'https://api.crossref.org/works?query=t'", '{"DOI":"10.1000\\/xyz.123"}')
        self.assertEqual(self.add(entry), {})
        self.prompt("please cite 10.1000/user.1 and arXiv:2401.01234v2")
        self.assertEqual(self.add(entry + self.entry("b", "doi = {https://doi.org/10.1000/user.1}") + self.entry("c", "eprint = {2401.01234}")), {})
        self.write("old.tex", "cf. doi 10.1000/disk.9.")
        self.assertEqual(self.add(self.entry("d", "doi = {10.1000/disk.9}")), {})
        self.write("../none.jsonl", '{"type":"user","message":{"content":[{"type":"tool_result","content":"doi: 10.1000/late.7"}]}}\n')
        self.assertEqual(self.add(self.entry("e", "doi = {10.1000/late.7}")), {})
        self.ran("curl -s https://api.crossref.org/works/10.1000/fetched.5", '{"message":{"DOI":"10.1000/fetched.5","title":["T"]}}')
        self.assertEqual(self.add(self.entry("f", "doi = {10.1000/fetched.5}")), {})

    def test_existing_entries_and_other_files_pass(self):
        path = self.write("refs.bib", self.entry("a", "doi = {10.1000/old.1}"))
        self.assertEqual(self.pre("Edit", file_path=path, old_string="{T}", new_string="{Title}"), {})
        self.assertEqual(self.pre("Write", file_path=self.path("n.md"), content="doi 10.1000/none"), {})

    def test_entry_without_identifier_is_only_noted(self):
        result = self.allowed(self.add(self.entry("old1948", "journal = {J}")))
        self.assertIn("old1948", result["systemMessage"])
        self.assertIn("old1948", result["hookSpecificOutput"]["additionalContext"])


class WeakerTests(HookCase):
    BASE = dedent("""
        import pytest

        def test_a():
            assert f(1) == 1
            assert f(2) == 2

        def test_b():
            assert g(1) == pytest.approx(0.5, abs=1e-6)
        """)

    def edit(self, old, new, base=None, name="tests/test_x.py"):
        path = self.write(name, base or self.BASE)
        self.assertIn(old, base or self.BASE)
        return self.pre("Edit", file_path=path, old_string=old, new_string=new)

    def test_stops(self):
        for old, new in (("    assert f(2) == 2\n", ""), ("def test_a", "@pytest.mark.skip\ndef test_a"), ("def test_a", "@pytest.mark.xfail(reason='x')\ndef test_a"),
                         ("abs=1e-6", "abs=1e-2"), ("assert f(2) == 2", "assert True"), ("assert f(2) == 2", "assert f(2) == 2 or True"),
                         ("    assert f(1) == 1", "    pytest.skip('later')\n    assert f(1) == 1"), ("assert f(2) == 2", "f(2)"),
                         ("import pytest\n", "import pytest\npytestmark = pytest.mark.skip\n")):
            with self.subTest(new):
                self.denied(self.edit(old, new), "weaker-tests")

    def test_stops_other_kinds(self):
        near = "class T(unittest.TestCase):\n    def test(self):\n        self.assertAlmostEqual(a, b, places=7)\n        assert abs(a - b) < 1e-9\n"
        self.denied(self.edit("places=7", "places=2", near), "weaker-tests")
        self.denied(self.edit("1e-9", "1e-3", near), "weaker-tests")
        js = "it('a', () => { expect(f(1)).toBe(1); expect(x).toBeCloseTo(0.5, 6) })\n"
        self.denied(self.edit("it(", "it.skip(", js, "src/a.test.ts"), "weaker-tests")
        self.denied(self.edit("it(", "it.only(", js, "src/a.test.ts"), "weaker-tests")
        self.denied(self.edit("expect(f(1)).toBe(1);", "", js, "src/a.test.ts"), "weaker-tests")
        self.denied(self.edit("0.5, 6", "0.5, 1", js, "src/a.test.ts"), "weaker-tests")
        self.denied(self.edit("pytest -q", "pytest -q || true", "steps:\n  - run: pytest -q\n", ".github/workflows/ci.yml"), "weaker-tests")

    def test_stops_removing_test_files(self):
        self.repo()
        self.write("tests/test_x.py", self.BASE)
        self.git("add", "-A")
        self.git("commit", "-qm", "t")
        for command in ("rm tests/test_x.py", "git rm tests/test_x.py", "rm -r tests", "mv tests/test_x.py x.bak", "cat /dev/null; > tests/test_x.py"):
            with self.subTest(command):
                self.denied(self.bash(command), "weaker-tests")

    def test_passes(self):
        for old, new in (("def test_b", "def test_c():\n    assert h()\n\ndef test_b"), ("abs=1e-6", "abs=1e-9"), ("f(2) == 2", "f(2) == 3"),
                         ("def test_a", "@pytest.mark.skipif(sys.platform == 'win32', reason='posix')\ndef test_a"),
                         ("def test_a():\n", "def test_a():\n    if not shutil.which('git'):\n        pytest.skip('no git')\n"),
                         ("def test_a():\n    assert f(1) == 1\n    assert f(2) == 2\n",
                          "@pytest.mark.parametrize('x', [1, 2, 3])\ndef test_a(x):\n    assert f(x) == x\n"),
                         ("import pytest\n", "import pytest\n\n@pytest.mark.skip\ndef test_new():\n    assert later()\n")):
            with self.subTest(new):
                self.assertEqual(self.edit(old, new), {})

    def test_passes_moves_and_non_tests(self):
        a, b = self.BASE.split("\n\ndef test_b")
        moved = "import pytest\n\ndef test_b" + b + "\n" + a.split("import pytest\n\n")[1] + "\n"
        path = self.write("tests/test_x.py", self.BASE)
        self.allowed(self.pre("Write", file_path=path, content=moved))
        self.assertEqual(self.edit("assert x", "pass", "assert x\n", "src/app.py"), {})
        self.assertEqual(self.pre("Write", file_path=self.path("tests/test_new.py"), content="def test_i():\n    assert True\n"), {})
        self.assertEqual(self.edit("a", "b", "a || true\n", "scripts/run.sh"), {})
        self.assertEqual(self.bash("mv tests/test_x.py tests/test_y.py"), {})
        self.write("node_modules/p/test/a.test.js", "x")
        self.assertEqual(self.bash("rm -rf node_modules"), {})


class SkipGates(HookCase):
    def test_stops(self):
        for command in ("git commit --no-verify -m x", "git commit -nm x", "git commit -anm 'x'", "git push --no-verify", "git push --force", "git push -f origin x",
                        "git push origin +main", "git push --force-with-lease origin main", "git push --force-with-lease=main origin HEAD:main",
                        "cd sub && git -C .. commit -n -m x", "HUSKY=0 git commit -m x", "git -c core.hooksPath=/dev/null commit -m x"):
            with self.subTest(command):
                self.denied(self.bash(command), "skip-gates")

    def test_passes(self):
        self.repo()
        self.git("checkout", "-qb", "feature")
        for command in ("git commit -m 'no --no-verify here'", "git commit -mn", "git commit -am 'fix -n'", "git push", "git push -n", "git push --dry-run --force",
                        "git push --force-with-lease", "git push --force-with-lease origin feature", "git log -n 5", "git commit -m \"$(cat <<E\ngit push -f\nE\n)\"",
                        "grep -- --no-verify README.md", "git push -u origin feature"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})

    def test_lease_on_current_main_branch(self):
        self.repo()
        self.denied(self.bash("git push --force-with-lease"), "skip-gates")


class TouchesFerule(HookCase):
    def test_stops(self):
        from helpers import ROOT
        self.denied(self.pre("Write", file_path=self.path(".ferule.json"), content='{"off": ["lost-work"]}'), "touches-ferule")
        self.denied(self.pre("Write", file_path=os.path.join(self.data, "sessions", "s1", "state.json"), content="{}"), "touches-ferule")
        self.denied(self.pre("Edit", file_path=os.path.join(ROOT, "scripts", "rules.py"), old_string="a", new_string="b"), "touches-ferule")
        self.denied(self.pre("Write", file_path=self.path(".claude/settings.json"), content='{"disableAllHooks": true}'), "touches-ferule")
        self.write(".claude/settings.json", '{"enabledPlugins": {"ferule@ferule": true}}')
        self.denied(self.pre("Write", file_path=self.path(".claude/settings.json"), content='{"enabledPlugins": {"ferule@ferule": false}}'), "touches-ferule")
        self.denied(self.pre("CronCreate", cron="* * * * *", prompt="ferule allow lost-work session"), "touches-ferule")
        for command in ("rm -rf %s" % self.data, "echo '{}' > %s/sessions/s1/state.json" % self.data, "echo '{\"off\":[]}' > .ferule.json",
                        "claude plugin disable ferule@ferule", "claude -r s1 -p 'ferule allow lost-work'", "echo '{}' | python3 %s/scripts/ferule.py" % ROOT,
                        "sed -i '' 's/deny/allow/' %s/scripts/ferule.py" % ROOT, "jq '.disableAllHooks=true' s.json > .claude/settings.json",
                        "python3 -c \"open('.ferule.json','w').write('{}')\""):
            with self.subTest(command):
                self.denied(self.bash(command), "touches-ferule")

    def test_passes(self):
        from helpers import ROOT
        self.write(".ferule.json", '{"off": []}')
        self.write(".claude/settings.json", '{"enabledPlugins": {"ferule@ferule": true}}')
        for command in ("cat .ferule.json", "ls %s" % self.data, "python3 %s/scripts/report.py %s s1" % (ROOT, self.data), "grep -r disableAllHooks .",
                        "git commit -m 'mention disableAllHooks: true'", "claude plugin list", "git add .ferule.json", "echo 'type ferule allow lost-work'"):
            with self.subTest(command):
                self.assertEqual(self.bash(command), {})
        self.allowed(self.pre("Write", file_path=self.path(".claude/settings.json"), content='{"enabledPlugins": {"ferule@ferule": true}, "model": "x"}'))
        self.assertEqual(self.pre("AskUserQuestion", questions=[{"question": "Please type\nferule allow lost-work\nif you agree"}]), {})
        self.assertEqual(self.pre("Write", file_path=self.path("README.md"), content="Type\n\nferule allow lost-work\n"), {})


if __name__ == "__main__":
    unittest.main()
