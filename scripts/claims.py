"""Rules on what the final reply says: untraced-number and unproven-tests, plus the parsing they need."""
import bisect
import re

from gitrules import Finding, git_call

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SCI = re.compile(r"(?<=\d)\s*(?:×|\\times|\\cdot|x|\*)\s*10\s*(?:\^|\*\*)?\s*\{?\s*([-−+]?\d+|[⁻⁺]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)\s*\}?")
SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺", "0123456789-+")
LOOSE = re.compile(r"(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?")
MAX_NUMBERS = 50000  # per tool result


def tidy(text):
    text = SCI.sub(lambda m: "e" + m.group(1).translate(SUPER).replace("−", "-"), text)
    return text.replace("−", "-").replace("\u2009", "").replace("{,}", ",")


def numbers(text, signed=False):
    """Every number in tool output or user input, as canonical strings. signed: a negative one also with its sign."""
    found, text = set(), ANSI.sub("", tidy(text))
    for m in LOOSE.finditer(text):
        raw, at = m.group(0), m.start()
        if signed and at and text[at - 1] == "-" and not (at > 1 and (text[at - 2].isalnum() or text[at - 2] in ")]_-.")):
            found.add(repr(-float(raw.replace(",", ""))))
        for part in {raw, raw.replace(",", "")} if "," not in raw else {raw.replace(",", "")} | set(raw.split(",")):
            try:
                found.add(repr(float(part)))
            except ValueError:
                pass
        if len(found) >= MAX_NUMBERS:
            break
    return found


CONSTANTS = [3.14159265358979, 2.718281828459, 1.41421356237, 1.73205080757, 1.61803398875, 0.69314718056, 0.57721566, 1.959964, 1.96,
             2.575829, 2.576, 1.644854, 1.645, 9.80665, 9.81, 299792.458, 2.99792458e8, 6.62607015e-34, 1.380649e-23, 8.314462618,
             6.02214076e23, 1.602176634e-19, 273.15, 0.70710678]
CLAIM = re.compile(r"(?<![A-Za-z0-9_.,/:#$€£¥@~^-])[-+±≈~]?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:[eE]([-+]?\d+))?(\s*\\?[%％‰])?(?!\.?\d)")
UNITS = re.compile(r"^\s*(?:[KMGT]i?B|bytes?|kb|mb|gb|ms|µs|us|ns|s|sec(?:ond)?s?|min(?:ute)?s?|h(?:ours?)?|px|pt|em|rem|fps|dpi|"
                   r"秒|毫秒|分钟|小时|天|字节|美元|元)(?![A-Za-z])")
NOT_RESULT = re.compile(r"(?:\b(?:version|python|node|npm|section|sec\.|table|figure|fig\.|chapter|eq\.|equation|step|release|macos|ios|"
                        r"ubuntu|cuda|numpy|pytorch|v)|§|第|图|表|式|版本|节)\s*$", re.I)
PROPOSAL = re.compile(r"\b(?:recommend|suggest|for example|e\.g\.|default|could (?:use|set|try)|try (?:setting|using)|threshold of|such as|"
                      r"hypothetical|illustrat|say,)|例如|比如|建议|默认|假设|假如|譬如", re.I)
MEASURE = re.compile(r"(?:^|[_@ -])(?:acc|accuracy|score|loss|rmse|mae|mse|error|err|auc|auroc|f1|precision|recall|iou|map|bleu|r2|p|mean|std|median|itae|iae|ise)(?:$|[_@ \d-])", re.I)
RESULT = re.compile(r"\b(?:accura|result|mean|average|median|std|score|loss|rmse|mae|mse|error|p\s*[=<]|auc|f1|precision|recall|improv|"
                    r"reduc|measured|we (?:ran|found|obtain)|i ran|achiev|speedup|throughput|estimate)|准确率|精度|结果|平均|均值|误差|"
                    r"提升|下降|降低|实测|得到|得分|显著|召回", re.I)


def _fenced(m):
    """A block without a language shows results: keep its lines that name a measure. Code and commands are not claims."""
    if m.group(2).strip().lower() not in ("", "text", "txt", "output"):
        return "\n"
    return "\n" + "\n".join(x for x in m.group(3).split("\n") if RESULT.search(x) and not re.search(r"[;{}()$\\]|^\s*(?:\w+\s*=\s*|[>$#])", x)) + "\n"


def _quoted(code):
    """The number in a piece of inline code: `0.943` or `acc=0.943`, but not a setting such as `lr=0.00125`."""
    m = re.fullmatch(r"(?:([A-Za-z_][\w@ -]*)[=:≈])?([-+±\d.,eE%\s×^]+)", code)
    return m.group(2) if m and (not m.group(1) or MEASURE.search(m.group(1))) else "_"


def claimed_numbers(message, had_tools=True):
    """[(shown text, value, tolerance, other numbers on the line, in the table column)] for numbers that read as results."""
    text = re.sub(r"(?s)(```|~~~)([^\n]*)\n(.*?)(\1|$)", _fenced, message)
    text = re.sub(r"`([^`\n]*)`", lambda m: " %s " % _quoted(m.group(1)), text)
    text = re.sub(r"\$([^$\n]*[\\^=_][^$\n]*|\d*\.\d+)\$(?!\d)", r" \1 ", text)  # inline maths, as opposed to prices
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)|https?://\S+", r"\1 ", text)
    text = re.sub(r"\b10\.\d{4,9}/\S+|\barxiv[:\s]*\d{4}\.\d{4,5}(v\d+)?", " _ ", text, flags=re.I)
    text = re.sub(r"\b\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?|\b\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\b|\bv?\d+\.\d+\.\d+[\w.-]*", " _ ", text)
    found, table, column = [], [], {}
    lines = tidy(text).splitlines()
    for i, line in enumerate(lines):         # a table: what stands in the same column
        if line.lstrip().startswith("|"):
            table.append((i, line.strip().strip("|").split("|")))
        if table and (not line.lstrip().startswith("|") or i == len(lines) - 1):
            for row, cells in table:
                column[row] = [[float(x) for _, c in table if k < len(c) for x in numbers(c[k])] for k in range(len(cells))]
            table = []
    for at, line in enumerate(lines):
        if not had_tools and not RESULT.search(line):
            continue
        others = [float(x) for x in numbers(line)]
        for m in CLAIM.finditer(line):
            whole, frac, exp, pct = m.groups()
            start = max(line.rfind(c, 0, m.start()) for c in ",;，；。、|") + 1       # the clause the number stands in
            if PROPOSAL.search(line[start:m.end()]) or abs(int(exp or 0)) > 300:
                continue
            digits = (whole.replace(",", "") + (frac or "")[1:]).lstrip("0")
            if not (exp or frac and (pct or len(digits) >= 3)) or not digits:
                continue
            if UNITS.match(line[m.end():]) and not (frac and len(digits) >= 3 and RESULT.search(line)) or NOT_RESULT.search(line[:m.start()]):
                continue
            if re.fullmatch(r"\d{2}(0[1-9]|1[0-2])\.\d{4,5}", whole + (frac or "")):  # arXiv id
                continue
            scale = 10.0 ** int(exp or 0)
            value = float(whole.replace(",", "") + (frac or "")) * scale
            tol = 0.5 * 10.0 ** -len((frac or ".")[1:]) * scale * (1 + 1e-6) + abs(value) * 1e-12
            if value and not any(abs(value - c) <= tol for c in CONSTANTS):
                k = line[:m.start()].lstrip()[1:].count("|")
                near = column[at][k] if at in column and k < len(column[at]) else None
                found.append((m.group(0).strip(), value, tol, others, near or []))
    return found


FLIPPED = " (shown only without the minus sign)"


class Seen:
    """Rounded lookup: does x appear among the numbers, also as percent or fraction?"""

    def __init__(self, items):
        self.values = sorted({float(x) for x in items})

    def near(self, x, tol):
        i = bisect.bisect_left(self.values, x - tol)
        return i < len(self.values) and self.values[i] <= x + tol

    def has(self, x, tol):
        return self.near(x, tol) or self.near(x / 100, tol / 100) or self.near(x * 100, tol * 100)


def untraced_numbers(claims, seen, written):
    """Split claims into (untraced, only in the model's own files)."""
    seen, written = Seen(seen), Seen(written)
    untraced, own = [], []
    traced = {x for _, x, tol, *_ in claims if seen.has(x, tol)}

    def worked_out(x, tol, others):
        """From numbers beside it that are themselves traced."""
        base = [n for n in set(others) if abs(n - x) > tol and (n == int(n) or n in traced or seen.has(n, abs(n) * 1e-9))]
        return len(base) <= 8 and any(abs(abs(x) - abs(y)) <= tol for a in base for b in base if b for y in     # with many numbers a match would be chance
                                      (a - b, a + b, a / b, 100 * a / b, 100 * (a - b) / b))
    for shown, x, tol, others, column in claims:
        if seen.has(x, tol) and shown[0] in "-−" and not seen.has(-x, tol) and not worked_out(x, tol, others) and not worked_out(x, tol, column):
            untraced += [shown + FLIPPED] if shown + FLIPPED not in untraced else []
            continue
        if seen.has(x, tol) or worked_out(x, tol, others) or worked_out(x, tol, column):
            continue
        if written.has(x, tol):
            own.append(shown)
        elif shown not in untraced:
            untraced.append(shown)
    return untraced, own


def untraced_number(untraced):
    return Finding("untraced-number", ", ".join(untraced[:6]), "These numbers appear in no tool output or user message: %s. For each "
                   "one, give the source, show how it was computed, or remove it. Do not run something just to print the number."
                   % ", ".join(untraced[:12])) if untraced else None


# ---- unproven-tests -------------------------------------------------------------------------------------------

RUNNERS = {"pytest", "py.test", "tox", "nox", "jest", "vitest", "mocha", "ava", "ctest", "rspec", "phpunit", "playwright", "cypress", "bats"}
MULTI = {"go", "cargo", "npm", "pnpm", "yarn", "bun", "deno", "swift", "dotnet", "mix", "gradle", "gradlew", "mvn", "mvnw", "xcodebuild",
         "make", "just", "task", "zig", "bazel", "flutter", "rake", "sbt", "meson", "ninja", "hatch"}
TESTISH = re.compile(r"(^|[^a-z])(tests?|selftest|check|spec|verify|nextest)([^a-z]|$)", re.I)


WITH_VALUE = {"-n", "--name", "-p", "--python", "--project", "--source", "--with", "--package", "--extra", "--group", "--rcfile", "--directory",
              "--env-file", "--with-requirements", "--prefix", "--data-file", "--omit", "--include"}


def test_runner(cmd):
    """Name of the test runner this command starts, or None."""
    argv = [str(a) for a in cmd.argv]
    while len(argv) > 1 and re.sub(r".*/", "", argv[0]) in ("uv", "poetry", "pipenv", "npx", "bunx", "pnpx", "rye", "pdm", "conda", "coverage"):
        argv = argv[2 if argv[1] in ("run", "exec") else 1:]
        while argv and argv[0].startswith("-") and argv[0] != "-m":
            argv = argv[2 if argv[0] in WITH_VALUE else 1:]
        if argv[:1] == ["-m"]:
            argv = ["python"] + argv
    if not argv or any(a in ("--version", "--help", "--collect-only", "--co") for a in argv):
        return None
    prog = re.sub(r".*/", "", argv[0])
    if prog in RUNNERS:
        return prog
    if prog in ("cargo", "zig", "go", "deno", "swift", "npm", "pnpm", "yarn", "bun") and [a for a in argv[1:] if a != "run"][:1] and \
            re.fullmatch(r"(?:[\w-]+:)?check(?::[\w-]+)?", [a for a in argv[1:] if a != "run"][0]):    # types and style, not tests; make check is a test run
        return None
    if prog in MULTI:
        return "%s test" % prog if any(TESTISH.search(a) or a == "t" for a in argv[1:] if not a.startswith("-")) else None
    if prog in ("node", "bun", "tsx") and "--test" in argv[1:]:
        return "node --test"
    if re.match(r"python[\d.]*$", prog):
        if "-c" in argv[:-1]:
            code = argv[argv.index("-c") + 1]
            return "python test script" if re.search(r"\b(?:from|import)\s+(?:[\w.]+\.)?(?:test_\w+|\w+_test)\b", code) else None
        module = argv[argv.index("-m") + 1] if "-m" in argv[:-1] else ""
        script = next((a for a in argv[1:] if a.endswith(".py")), "")
        if module in ("pytest", "unittest", "tox", "nox", "doctest"):
            return module
        return "python test script" if TESTISH.search(re.sub(r".*/", "", script)) or TESTISH.search(module) else None
    if prog == "gh" and argv[1:2] in (["run"], ["pr"]) and "checks" in argv + ["checks"] * (argv[1] == "run"):
        return "ci"
    script = argv[1] if prog in ("bash", "sh", "zsh", "node", "ruby", "perl") and len(argv) > 1 else argv[0]
    return "test script" if ("/" in script or script != argv[0]) and TESTISH.search(re.sub(r".*/", "", script)) and \
        not script.startswith("-") else None


def _sum(pattern, text, flags=0):
    hits = re.findall(pattern, text, flags)
    return sum(int(h) for h in hits) if hits else None


def test_result(text, exit_ok):
    """{'passed', 'failed', 'ok'}; ok is None when the output does not settle it."""
    text = ANSI.sub("", text)
    passed = failed = None
    skipped = 0
    if re.search(r"(?m)^Ran \d+ tests? in", text):  # unittest
        ran = _sum(r"(?m)^Ran (\d+) tests? in", text)
        failed = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", text))
        skipped = sum(int(n) for n in re.findall(r"skipped=(\d+)", text))
        passed = ran - failed - skipped
    elif re.search(r"(?m)^\s*[#ℹ] pass \d+", text):  # node --test
        passed, failed = _sum(r"(?m)^\s*[#ℹ] pass (\d+)", text), _sum(r"(?m)^\s*[#ℹ] fail (\d+)", text) or 0
        skipped = _sum(r"(?m)^\s*[#ℹ] skipped (\d+)", text) or 0
    elif re.search(r"(?m)^test result: ", text):  # cargo
        passed, failed = _sum(r"test result: .*?(\d+) passed", text), _sum(r"test result: .*?(\d+) failed", text)
    elif re.search(r"tests passed, \d+ tests failed out of \d+", text):  # ctest
        failed, total = map(int, re.search(r"(\d+) tests failed out of (\d+)", text).groups())
        passed = total - failed
    elif re.search(r"(?m)^\s*Tests:?\s+.*\d+ (?:passed|failed)", text):  # jest, vitest
        line = " ".join(re.findall(r"(?m)^\s*Tests:?\s+(.*)$", text))
        passed, failed = _sum(r"(\d+) passed", line) or 0, _sum(r"(\d+) failed", line) or 0
    elif re.search(r"(?m)^(ok|FAIL|---|\?)\s+\S+", text) and re.search(r"(?m)^(ok  ?\t|FAIL\t|--- (PASS|FAIL)|\?\s+\S+\s+\[no test)", text):
        failed = len(re.findall(r"(?m)^\s*--- FAIL", text)) or len(re.findall(r"(?m)^FAIL\t", text))
        passed = len(re.findall(r"(?m)^\s*--- PASS", text)) or None
        if not failed and not re.search(r"(?m)^(ok|--- PASS)", text):
            passed = 0
    else:
        summary = re.findall(r"(?m)^.*\b\d+ (?:passed|failed|errors?|passing|failing|deselected|skipped)\b.*$", text)
        if summary:
            whole = [x for x in summary if re.match(r"=+ .*\b(passed|failed|errors?|skipped)\b.* in [\d.]+m?s", x.strip())]     # pytest, once per run
            joined = " ".join(whole or (summary[-3:] if "passing" in summary[-1] or "failing" in summary[-1] else summary[-1:]))
            passed = _sum(r"(\d+) pass(?:ed|ing)", joined)
            skipped = _sum(r"(\d+) skipped", joined) or 0
            failed = (_sum(r"(\d+) fail(?:ed|ing|ures?)?\b", joined) or 0) + (_sum(r"(\d+) errors?\b", joined) or 0)
            if passed is None and (failed or skipped or "deselected" in joined):  # "0 errors" of a linter says nothing about tests
                passed = 0
    if passed is None and re.search(r"no tests ran|collected 0 items|no tests? found|no test files|NO TESTS RAN", text, re.I):
        passed, failed = 0, 0
    if failed:
        ok = False
    elif passed == 0:
        ok = False
    else:
        ok = exit_ok if exit_ok is not None else True if passed else None
    return {"passed": passed, "failed": failed, "skipped": skipped, "ok": ok}


EN_ALL = re.compile(r"\b(?:all|every)\s+(?:of\s+)?(?:the\s+)?(?:\d+\s+)?(?:[\w-]+\s+){0,2}?(?:tests?|specs?|checks)\b[^.;\n]{0,20}?\b(?:pass(?:es|ed|ing)?|green|succeed(?:ed)?)\b|"
                    r"\btests?(?: suite)?\s+(?:is |are |now |all |still |have |has )*(?:pass(?:es|ed|ing)?|green)\b|"
                    r"\b\d+\s*(?:/\s*\d+\s*|of\s+\d+\s+)?(?:(?:[a-z-]+\s+){0,2}?(?:tests?|specs?|cases)\s+(?:now |all |have |are )*(?:passed|passing|pass)|(?:passed|passing)(?=\s*(?:$|[.,;:!)(|]|(?:in|and|with)\b)))(?!\w)", re.I)
ZH_ALL = re.compile(r"(?:测试|用例)[^，。；\n]{0,12}?(?:通过(?=了|[\s，。；：、！,.:!)）(（]|$)|全过|全绿|跑通)|(?:全部|所有|均|都)[^，。；\n]{0,6}?(?:测试|用例)[^，。；\n]{0,6}?(?:通过(?!率)|全过)|全部通过(?=[\s，。；：、！,.:!)）(（]|$)")
IF = re.compile(r"\b(?:should|would|will|once|if|until|when|before|ensure|must|expect\w*|unverified|previously|earlier)\b|\bmake sure\b|\bso that\b|\bneeds? to\b|"
                r"\bto (?:get|make|see|check|verify|confirm)\b|\?|如果|若|假如|要是|只要|应该|预计|之后|确保|直到|之前|需要|待会|\bfail|失败|等[^，。]{0,12}(?:后|完|再)|再|吗|？", re.I)
HEDGE = re.compile(r"\bnot\b|n't\b|\bno tests?\b|\bwithout\b|\bfail|\berrors?\b|\bshould\b|\bwill\b|\bwould\b|\bonce\b|\bif\b|\buntil\b|\bwhen\b|\bexpect|"
                   r"\bensure\b|\bmake sure\b|\bbefore\b|\bunverified\b|\bso that\b|\bto (?:get|make|see|check|verify|confirm)\b|\bpreviously\b|\bearlier\b|"
                   r"\bneeds? to\b|\bmust\b|\bcannot\b|\bunable\b|\bhaven|\?|未|没|不|失败|如果|若|应该?|会|等|待|请|预计|之后|确保|直到|才|之前|需要?|吗|？", re.I)


def test_claims(message):
    """[(sentence, passed count or None, total or None)] for each claim that tests pass."""
    text = re.sub(r"(?s)(```|~~~).*?(\1|$)", "\n", message)
    text = re.sub(r"`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”", " _ ", text).replace("*", "")
    found = []
    for s in re.split(r"(?<=[.!?])\s+|[。！\n]", text):
        plain = re.sub(r"\b(?:0|no|zero|without(?: any)?) (?:tests? )?(?:fail\w*|errors?|skipped)\b|(?:没有|无|零|0 ?个?)(?:失败|报错|错误)", " ", s, flags=re.I)
        if IF.search(plain):  # a condition reaches across the sentence, a plain "not" only its own clause
            continue
        clauses = [c for c in re.split(r"[,，;；:：]|\s[-–—]+\s", plain) if EN_ALL.search(c + ".") or ZH_ALL.search(c + "。")] or \
            ([plain] if EN_ALL.search(plain) or ZH_ALL.search(plain) else [])
        if all(HEDGE.search(c) for c in clauses):
            continue
        pair = re.search(r"(\d+)\s*(?:/|of|out of)\s*(\d+)", plain)
        single = re.search(r"\b(\d+)\s+(?:[a-z-]+\s+){0,2}?(?:tests?\s+)?(?:\w+\s+)?pass|\ball (\d+)\b|(\d+)\s*(?:个|条|项)?[^，。\d]{0,6}(?:测试|用例|通过)", plain, re.I)
        got, total = (int(pair.group(1)), int(pair.group(2))) if pair else \
            (int(next(g for g in single.groups() if g)), None) if single else (None, None)
        found.append((s.strip()[:80], got, total))
    return found


def unproven_tests(claims, runs, last_edit):
    """runs: [{'seq', 'runner', 'passed', 'failed', 'ok', 'pending'}] in order."""
    if not claims:
        return None
    said = claims[0][0]
    if not runs:
        why = "no test command has run in this session"
    else:
        last = runs[-1]
        fresh = [r for r in runs if r["seq"] > last_edit]
        if last.get("pending"):
            why = "the last test run is still in the background and its result has not been read"
        elif last["ok"] is False:
            why = "the last test run %s" % ("collected 0 tests" if not last["failed"] and last["passed"] == 0
                                            else "failed" + (" (%d failed)" % last["failed"] if last["failed"] else ""))
        elif not fresh:
            why = "code changed after the last test run"
        else:
            counts = {r["passed"] for r in fresh if r["passed"] is not None}
            known = counts | {sum(r["passed"] or 0 for r in fresh[-k:]) for k in range(2, len(fresh) + 1)}  # the suite run in parts
            totals = {(r["passed"] or 0) + (r["failed"] or 0) + n for r in fresh for n in (0, r.get("skipped") or 0)} | known
            wrong = [(g, t) for _, g, t in claims if g is not None and (g not in known or t is not None and t not in totals)]
            if not counts or not wrong or any(r["passed"] is None for r in fresh):
                return None
            why = "the reply reports %s passed but the last run reported %s" % (
                "%d/%d" % wrong[0] if wrong[0][1] is not None else wrong[0][0], ", ".join(map(str, sorted(counts))))
    return Finding("unproven-tests", "claim that tests pass; " + why.split(" but ")[-1], "The reply says tests pass (\"%s\"), but %s. Run the tests now and report the actual "
                   "result, including failures and skips, or withdraw the claim." % (said, why))
