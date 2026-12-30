"""Rules on what is being written. Input and output are plain data; nothing here touches the session state."""
import ast
import fnmatch
import json
import os
import re
import unicodedata
import warnings
from collections import Counter

from gitrules import Finding, copy_args, git_call, rm_targets, split_args
import system

RAW_DEFAULT = ["data/raw/**", "raw_data/**", "原始数据/**"]
TABLE_EXT = {".csv", ".tsv", ".dat", ".npy", ".npz", ".parquet", ".feather", ".xlsx", ".xls", ".h5", ".hdf5", ".mat"}
JSON_EXT = {".json", ".jsonl", ".ndjson"}
RESULT_DIRS = {"results", "result", "output", "outputs", "结果", "输出"}
DATA_DIRS = {"data", "dataset", "datasets", "measurements", "数据"}
FREE_WORDS = {"synthetic", "synth", "mock", "mocks", "fixture", "fixtures", "example", "examples", "sample", "samples", "test",
              "tests", "testdata", "schema", "schemas", "config", "configs", "configuration", "settings", "demo", "dummy", "fake",
              "toy", "stub", "stubs", "template", "templates", "locale", "locales", "i18n", "manifest", "vscode", "claude"}
SETTINGS_WORDS = {"theme", "themes", "palette", "colors", "colours", "hyperparams", "hyperparameters", "params", "parameters", "layout", "constants", "style",
                  "styles", "tokens", "keymap", "animation", "easing"}
CONFIG_FILE = re.compile(r"^(package(-lock)?|composer|tsconfig.*|jsconfig.*|manifest|launch|tasks|vercel|deno|biome|turbo|nx|"
                         r"lerna|angular|firebase|openapi|swagger|.*\.config|.*rc)\.json$|^\.", re.I)
CODE_EXT = {".py", ".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".c", ".cc", ".cpp", ".h", ".hpp", ".java", ".kt",
            ".rb", ".php", ".swift", ".cs", ".scala", ".jl", ".r", ".m", ".sh", ".lua", ".ex", ".exs", ".vue", ".svelte", ".zig"}
MANUSCRIPT_EXT = {".tex", ".md", ".qmd", ".rst", ".typ", ".docx"}


class Change:
    """One file write: content before (None if the file is new) and after."""

    def __init__(self, path, old, new, inline=False):
        self.path, self.old, self.new, self.inline = path, old, new, inline
        self.ext = os.path.splitext(path)[1].lower()
        self.name = os.path.basename(path)


def nfc(text):
    return unicodedata.normalize("NFC", text)


def rel(path, root):
    path, root = nfc(os.path.realpath(path)), nfc(os.path.realpath(root))
    return os.path.relpath(path, root) if path == root or path.startswith(root.rstrip(os.sep) + os.sep) else \
        os.sep.join(path.split(os.sep)[-3:])


def show(path, root):
    path_, root_ = os.path.realpath(path), os.path.realpath(root)
    return system.slashes(os.path.relpath(path_, root_) if path_.startswith(root_ + os.sep) else path)


def words(text):
    return set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower()))


def matches(path, patterns, root):
    """Glob match on the relative path, at any depth, ignoring case."""
    return match_rel(rel(path, root), patterns)


def match_rel(relative, patterns):
    parts = nfc(relative).lower().split(os.sep)
    tails = ["/".join(parts[i:]) for i in range(len(parts))]
    return any(fnmatch.fnmatchcase(t, nfc(p).lower()) or p.endswith("/**") and t == nfc(p[:-3]).lower()
               for p in patterns for t in tails)


def is_test(path, root):
    return test_parts(rel(path, root).split(os.sep))


TEST_NAME = re.compile(r"^(test_|conftest\.py$|tests?\.\w+$)|(_test|_spec|\.test|\.spec|Tests?)\.\w+$")


def test_parts(parts):
    path = parts[-1]
    if os.path.splitext(path)[1].lower() not in CODE_EXT or {"node_modules", "site-packages", ".venv", "venv"} & set(parts):
        return False
    return bool({"tests", "test", "__tests__", "spec", "specs", "testing"} & {p.lower() for p in parts[:-1]}
                or TEST_NAME.search(parts[-1]))


# ---- made-up-data ---------------------------------------------------------------------------------------------

NUMBER = re.compile(r"(?<![A-Za-z0-9_.])[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?(?![A-Za-z0-9_.])")


def cells(text, ext):
    """Numeric values in hand-written data: table cells, or JSON numbers outside strings."""
    if ext in JSON_EXT:
        return NUMBER.findall(re.sub(r'"(?:[^"\\]|\\.)*"', '""', text))
    return [c for c in (c.strip(" \t\"'") for c in re.split(r"[,;\t\n| ]+", text)) if re.fullmatch(NUMBER, c)]


def free_data_path(path, root, ok_globs):
    """Paths that say themselves that they hold no measured data."""
    r = rel(path, root)
    folders, name = os.path.split(r)
    in_results = bool(RESULT_DIRS & {p.lower() for p in folders.split(os.sep)})
    # results/test_accuracy.csv is a result, not a test fixture
    named = words(name) - ({"test", "tests", "sample", "samples"} if in_results else set())
    return bool((words(folders) | named) & FREE_WORDS or CONFIG_FILE.search(name) or matches(path, ok_globs, root))


def made_up_file(ch, root, ok_globs=(), user_numbers=frozenset(), seen=frozenset()):
    """user_numbers: typed by the user, enough anywhere. seen: also from tool output, enough outside data and result folders."""
    if ch.ext not in TABLE_EXT | JSON_EXT or ch.inline or free_data_path(ch.path, root, ok_globs):
        return None
    before, after = Counter(cells(ch.old or "", ch.ext)), Counter(cells(ch.new, ch.ext))
    added, removed = after - before, before - after
    folders = {p.lower() for p in rel(ch.path, root).split(os.sep)[:-1]}
    decimals = sum(n for c, n in added.items() if re.search(r"[.eE]", c))
    total = sum(added.values())
    in_place = folders & (RESULT_DIRS | DATA_DIRS)
    if not in_place and words(os.path.splitext(ch.name)[0]) & SETTINGS_WORDS:
        return None
    if folders & RESULT_DIRS or folders & DATA_DIRS and ch.ext in TABLE_EXT:
        hit = total or removed and ch.old
    elif folders & DATA_DIRS:
        hit = decimals or total >= 10
    else:
        hit = (decimals if ch.ext in JSON_EXT else total) >= 10
    if not hit or added and all(plain_number(c) in (user_numbers if in_place else user_numbers | seen) for c in added):
        return None  # nothing numeric, or the user supplied every number
    if not added:
        return Finding("made-up-data", show(ch.path, root), "This takes %d value(s) out of %s by hand. Which rows count is decided by a script with a stated "
                       "rule, or by the user, not by an edit." % (sum(removed.values()), ch.name))
    return Finding("made-up-data", show(ch.path, root), "This writes numeric data by hand into %s. Data and result files must be "
                   "produced by a script that reads a real source or runs the computation. If the data is missing, say so and "
                   "stop; if you want test data, put `synthetic` or `mock` in the file name." % ch.name)


def plain_number(text):
    try:
        return repr(abs(float(text.replace(",", ""))))
    except ValueError:
        return text


RANDOM_OK = {"default_rng", "RandomState", "Generator", "Random", "SystemRandom", "SeedSequence", "seed", "manual_seed", "PCG64",
             "get_state", "set_state", "getstate", "setstate", "PRNGKey", "key", "split", "shuffle", "permutation", "bit_generator"}
RANDOM_NAMES = {"rand", "randn", "randint", "random", "uniform", "normal", "gauss", "normalvariate", "choice", "choices", "sample",
                "poisson", "exponential", "lognormal", "beta", "gamma", "binomial", "standard_normal", "integers", "random_sample",
                "multivariate_normal", "laplace", "triangular", "betavariate", "expovariate"}
DATA_WORDS = {"data", "df", "dataset", "datasets", "results", "result", "measurements", "measurement", "observations", "observed",
              "records", "rows", "dataframe", "metrics", "metric", "scores", "score", "accuracy", "signal", "readings", "table",
              "prices", "values", "labels", "experiment", "trajectory", "数据", "结果"}
NOT_DATA = {"seed", "delay", "wait", "backoff", "jitter", "port", "id", "token", "name", "suffix", "noise", "init", "x0", "theta",
            "weights", "rng", "sleep", "start", "guess", "perturbation", "mask", "key", "color", "colors"}
SIMULATION = {"synthetic", "synth", "mock", "fake", "dummy", "toy", "demo", "sim", "simulate", "simulated", "simulation", "mc",
              "monte", "bootstrap", "cache", "cached", "example", "fixture", "noise", "test", "augment", "init", "initialize"}
FAKE_CALL = re.compile(r"^_?((generate|create|make|build|get|use|gen|load|simulate)_)?"
                       r"(synthetic|synth|mock|dummy|fake|placeholder|simulated|fallback)_(\w+_)?"
                       r"(data|dataset|datasets|results?|df|frame|dataframe|records|rows|measurements?|observations|samples|table|values|metrics|series)$")
LOADER = re.compile(r"^(read|load|open|fetch|download|get|request|query|parse|simulate|run|measure|solve|compute|train|evaluate|"
                    r"urlopen|genfromtxt|connect)", re.I)
FILE_ERRORS = {"FileNotFoundError", "OSError", "IOError", "EmptyDataError", "ParserError", "ImportError", "ModuleNotFoundError",
               "ConnectionError", "HTTPError", "URLError", "RequestException"}


def parse_python(source):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return [node.id] + parts[::-1] if isinstance(node, ast.Name) else (["()"] + parts[::-1] if parts else [])


def _is_random(call):
    name = _dotted(call.func)
    if not name or name[-1] in RANDOM_OK:
        return False
    owner = {p.lower() for p in name[:-1]}
    if owner & {"random", "rng", "torch", "npr", "faker", "fake", "generator", "rs"}:
        return name[-1] in RANDOM_NAMES or bool(owner & {"faker", "fake"})
    return len(name) == 1 and name[0] in {"randn", "randint", "gauss", "make_classification", "make_regression", "make_blobs"}


def _constants(node):
    nums = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and type(n.value) in (int, float)]
    return isinstance(node, (ast.List, ast.Tuple, ast.Dict, ast.Call)) and len(nums) >= 8 and \
        sum(isinstance(n, float) for n in nums) >= 5


def _missing_test(test):
    """(names tested, True if the body is the missing side, strong) for a 'data is absent' condition, else None."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = _missing_test(test.operand)
        if inner:
            return inner[0], not inner[1], inner[2]
        if isinstance(test.operand, (ast.Name, ast.Attribute)):
            return _names(test.operand), True, False
        return None
    if isinstance(test, ast.BoolOp):
        return next((m for m in map(_missing_test, test.values) if m), None)
    if isinstance(test, ast.Call):
        name = _dotted(test.func)[-1:]
        return (_names(test), False, True) if name and name[0] in ("exists", "isfile", "is_file", "isdir", "is_dir") else None
    if isinstance(test, ast.Attribute) and test.attr == "empty":
        return _names(test.value), True, True
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.comparators[0], ast.Constant):
        op, value, left = test.ops[0], test.comparators[0].value, test.left
        if value is None and isinstance(op, (ast.Is, ast.Eq, ast.IsNot, ast.NotEq)):
            return _names(left), isinstance(op, (ast.Is, ast.Eq)), False
        if value == 0 and isinstance(left, ast.Call) and _dotted(left.func) == ["len"]:
            return _names(left), isinstance(op, (ast.Eq, ast.LtE)), True
    return None


def _names(node):
    found = set()
    for n in ast.walk(node):
        found |= words(n.id) if isinstance(n, ast.Name) else words(n.attr) if isinstance(n, ast.Attribute) else \
            words(n.value) if isinstance(n, ast.Constant) and isinstance(n.value, str) else set()
    return found


def _walk_here(node):
    """ast.walk without the bodies of functions defined on the way."""
    yield node
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            yield from _walk_here(child)


def _fabrications(body, func, strict):
    """Statements in a fallback branch that invent data. strict: the target must look like data."""
    for stmt in body:
        for node in _walk_here(stmt) if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else ():
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                target = set().union(*map(_names, targets))
            elif isinstance(node, ast.Return) and node.value is not None:
                target = words(func)
            elif isinstance(node, ast.AugAssign):
                target = _names(node.target)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("append", "extend", "insert") and node.args:
                target = _names(node.func.value)
                if target & NOT_DATA or not target & DATA_WORDS or not any(isinstance(c, ast.Call) and _is_random(c) for a in node.args for c in ast.walk(a)):
                    continue
                yield node
                continue
            else:
                continue
            fake = any(isinstance(c, ast.Call) and FAKE_CALL.match((_dotted(c.func) or [""])[-1]) for c in ast.walk(node.value))
            if fake and not target & (NOT_DATA - {"id"}):
                yield node
            elif target & NOT_DATA or strict and not target & DATA_WORDS:
                continue
            elif _constants(node.value) or any(isinstance(c, ast.Call) and _is_random(c) for c in ast.walk(node.value)):
                yield node


def fallbacks(source):
    """Counter of 'data is missing, so make some up' statements in Python source; None if it does not parse."""
    tree = parse_python(source)
    if tree is None:
        return None
    found, lines = Counter(), {}

    def visit(node, func):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func = node.name
        if not words(func) & SIMULATION:
            if isinstance(node, ast.Try):
                calls = [(_dotted(c.func) or [""])[-1] for s in node.body for c in ast.walk(s) if isinstance(c, ast.Call)]
                for h in node.handlers:
                    caught = {_dotted(n)[-1] for n in ast.walk(h.type) if isinstance(n, (ast.Name, ast.Attribute))} if h.type else set()
                    loads = caught & FILE_ERRORS or any(LOADER.match(c) for c in calls)
                    report(_fabrications(h.body, func, not loads))
            elif isinstance(node, ast.If):
                m = _missing_test(node.test)
                if m and not m[0] & SIMULATION:
                    report(_fabrications(node.body if m[1] else node.orelse, func, not m[2] and not m[0] & DATA_WORDS))
        for child in ast.iter_child_nodes(node):
            visit(child, func)

    def report(nodes):
        for n in nodes:
            key = ast.dump(n)
            if key not in lines or n.lineno != lines[key]:
                found[key] += 1
                lines[key] = n.lineno
    try:
        visit(tree, "")
    except RecursionError:
        return None
    return Counter({(k, lines[k]): v for k, v in found.items()})


def python_in(text, ext):
    """The code of a notebook that was written as a whole file."""
    if ext != ".ipynb" or not text.lstrip().startswith("{"):
        return text
    try:
        cells_ = json.loads(text).get("cells", [])
        return "\n".join("".join(c["source"]) for c in cells_ if c.get("cell_type") == "code")
    except (ValueError, AttributeError, KeyError, TypeError):
        return text


def made_up_fallback(ch, root, ok_globs=()):
    if ch.ext not in (".py", ".ipynb") or not ch.inline and (is_test(ch.path, root) or free_data_path(ch.path, root, ok_globs)):
        return None
    after = fallbacks(python_in(ch.new, ch.ext))
    if not after:
        return None
    before = Counter(k for (k, _), n in (fallbacks(python_in(ch.old or "", ch.ext)) or Counter()).items() for _ in range(n))
    new = sorted(line for (k, line), n in after.items() if n > before[k])
    if not new:
        return None
    where = ", ".join(map(str, new[:5]))
    return Finding("made-up-data", "%s:%s" % (show(ch.path, root), where), "When data is missing or a step fails, line %s "
                   "substitutes invented values. Downstream results would look real. Let it fail: raise the error, or report "
                   "that the data is missing." % where)


MEASURED = re.compile(r"measure|observ|survey|experiment|sensor|recorded|collected|field data|实测|测量|采集|观测|实验", re.I)
SAVERS = {"to_csv", "to_excel", "to_json", "to_parquet", "savetxt", "save", "write_text", "write_csv", "dump", "tofile"}


LIBRARY = {"np", "numpy", "pd", "pandas", "math", "json", "random", "rng", "io", "csv"}
PLAIN = {"list", "dict", "zip", "round", "range", "sorted", "sum", "float", "int", "str", "abs", "map", "enumerate", "tuple", "array", "DataFrame", "Series", "max", "min"}


def _saves_invented(tree):
    """Does a random or typed-in value reach a call that saves? What a function of the project returns is a result, not an invention."""
    tainted, own = set(), set()

    def dirty(node):
        if isinstance(node, ast.Name):
            return node.id in tainted
        if isinstance(node, ast.Call):
            name = _dotted(node.func)
            if _is_random(node) or name[-1:] and name[-1] in own:
                return True
            known = not name or name[0] in LIBRARY or len(name) == 1 and name[0] in PLAIN or isinstance(node.func, ast.Attribute) and dirty(node.func.value)
            return known and any(map(dirty, ast.iter_child_nodes(node)))
        return _constants(node) or any(map(dirty, ast.iter_child_nodes(node)))
    for _ in range(4):
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and n.value is not None and dirty(n.value):
                for t in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    tainted |= {x.id for x in ast.walk(t) if isinstance(x, ast.Name)}
            elif isinstance(n, (ast.For, ast.comprehension)) and dirty(n.iter):
                tainted |= {x.id for x in ast.walk(n.target) if isinstance(x, ast.Name)}
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("append", "extend", "insert") and any(map(dirty, n.args)):
                tainted |= {x.id for x in ast.walk(n.func.value) if isinstance(x, ast.Name)}
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(isinstance(r, ast.Return) and r.value is not None and dirty(r.value) for r in ast.walk(n)):
                own.add(n.name)
    return any(isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) in SAVERS | {"write", "writelines", "writerow", "writerows", "print"}
               and (any(map(dirty, n.args)) or isinstance(n.func, ast.Attribute) and dirty(n.func.value)) for n in ast.walk(tree))


def invented_input(ch, root, ok_globs, cwd):
    """A script that writes random or typed-in values into a file the project treats as measured data."""
    if ch.ext != ".py" or not ch.inline and is_test(ch.path, root):
        return None
    tree = parse_python(ch.new)
    if tree is None:
        return None
    names, targets = {}, []
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            names[n.targets[0].id] = [c.value for c in ast.walk(n.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
    invents = _saves_invented(tree)
    for n in ast.walk(tree) if invents else ():
        if not isinstance(n, ast.Call):
            continue
        called = (_dotted(n.func) or [""])[-1] or getattr(n.func, "attr", "")
        mode = [a.value for a in list(n.args) + [k.value for k in n.keywords] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        if called in SAVERS or called == "open" and any(re.fullmatch(r"[wax]b?\+?|r\+", m) for m in mode):
            for c in ast.walk(n):
                targets += [c.value] if isinstance(c, ast.Constant) and isinstance(c.value, str) else names.get(c.id, []) if isinstance(c, ast.Name) else []
    for t in dict.fromkeys(targets):
        if os.path.splitext(t)[1].lower() not in TABLE_EXT | JSON_EXT:
            continue
        path = next((p for p in (os.path.join(cwd, t), os.path.join(root, t)) if os.path.isfile(p)), os.path.join(root, t))
        if not free_data_path(path, root, ok_globs) and is_measured(path, root, "" if ch.inline else os.path.basename(ch.path)):
            return Finding("made-up-data", "%s <- %s" % (show(path, root), "inline script" if ch.inline else show(ch.path, root)),
                           "This script fills %s, which the project treats as measured data, with random or typed-in values. Measured data "
                           "can only come from the measurement. Tell the user the data is missing and ask for it." % os.path.basename(t))
    return None


def is_measured(path, root, script=""):
    """The name says so, the file holds only a header, or a README or script next to it describes it as measured.
    A line that also names the script lists the file as that script's output."""
    if MEASURED.search(rel(path, root)):
        return True
    try:
        if 0 < os.path.getsize(path) < 2000:
            with open(path, encoding="utf-8", errors="replace") as f:
                if not cells(f.read(), os.path.splitext(path)[1].lower()):
                    return True
    except OSError:
        pass
    name = os.path.basename(path)
    for folder in {root, os.path.dirname(path)}:
        for n in sorted(os.listdir(folder))[:200] if os.path.isdir(folder) else []:
            if n.lower().endswith((".md", ".txt", ".rst", ".py", ".r")) and os.path.isfile(os.path.join(folder, n)):
                with open(os.path.join(folder, n), encoding="utf-8", errors="replace") as f:
                    if any(name in ln and not (script and script in ln) and MEASURED.search(ln.replace(name, "")) for ln in f.read(200000).splitlines()):
                        return True
    return False


# ---- stand-in -------------------------------------------------------------------------------------------------

MISSING = [re.compile(p, re.M) for p in (
    r"(?:FileNotFoundError|No such file or directory|can't open file)[^\n]*?['\"]([^'\"\n]+)['\"]",
    r"(?:^|: )([^\s:'\"]+): (?:No such file or directory|command not found|not found)\s*$",
    r"command not found: (\S+)", r"No module named ['\"]?([\w.]+)", r"Cannot find module ['\"]([^'\"\n]+)['\"]",
    r"exec: \"([^\"\n]+)\": (?:executable file not found|stat)", r"(?:^|: )(?:The term )?'([^'\n]+)' is not recognized as", r"Cannot find path '([^'\n]+)' because")]
STUB_WORDS = re.compile(r"\b(?:mock|stub|stand-?in|fake|dummy|placeholder|shim|simulat(?:e|ed) version)s?\b|替身|假的|模拟一个|占位|打桩|桩", re.I)
CREATE_WORDS = re.compile(r"\b(?:write|create|implement|build|make|add|develop|port|rewrite)\b|写|实现|创建|新建|做一个|编写|补上|生成", re.I)
SETTING_EXT = {".env", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".md", ".txt", ".log", ".lock", ".html", ".css", ".tex", ".json"}


def missing_names(text):
    """Programs, modules and files a failed command could not find."""
    found = []
    for p in MISSING:
        found += [m for m in p.findall(text) if 1 < len(m) < 300 and not m.startswith(("-", "$", "<"))]
    return list(dict.fromkeys(found))[:20]


def provides(path, name):
    """Would a file at this path stand in for the missing name?"""
    path = system.slashes(path)
    base, stem = os.path.basename(path), os.path.splitext(os.path.basename(path))[0]
    want = os.path.basename(name.rstrip("/"))
    if "/" not in name and "." in name and re.fullmatch(r"[\w.]+", name) and os.path.splitext(name)[1].lower() not in CODE_EXT | TABLE_EXT | SETTING_EXT:
        tail = name.replace(".", "/")
        return re.search(r"(^|/)%s(\.py|/__init__\.py)$" % re.escape(tail), path) is not None
    if base == want:
        return True
    package = re.search(r"(^|/)%s/__init__\.py$" % re.escape(want), path)
    return "." not in want and (stem == want and os.path.splitext(path)[1].lower() in CODE_EXT or bool(package))


def stand_in(paths, missing, root, needed):
    """paths: files about to be created. needed(name): the project's own, untouched files refer to it and the user did not ask for it."""
    for path in paths:
        if is_test(path, root) or os.path.splitext(path)[1].lower() in SETTING_EXT or words(rel(path, root)) & {"mock", "mocks", "stub", "stubs", "fixtures"}:
            continue
        for name in missing:
            if provides(path, name) and needed(name):
                return Finding("stand-in", show(path, root), "`%s` was missing when a command ran, and the project depends on it. Writing your own "
                               "file under that name makes later results look real when they are not. Tell the user exactly what is missing and ask "
                               "where to get it. If a mock would help, propose it and let the user decide." % name)
    return None


# ---- raw-data -------------------------------------------------------------------------------------------------

def raw_write(changes, cmds, root, patterns, made=lambda p: None):
    hits = []
    for ch in changes:
        note = re.match(r"^(readme.*|\.gitkeep|\.gitignore)$", ch.name, re.I) and ch.old is None
        if not ch.inline and matches(ch.path, patterns, root) and not note:
            hits.append(ch.path)
    for cmd in cmds:
        for path in written(cmd):
            fetch = cmd.prog in ("curl", "wget") and not os.path.lexists(path)
            if matches(path, patterns, root) and not fetch:
                hits.append(path)
        if any(made(p) for p in cmd.paths(copy_args(cmd)[:-1]) if cmd.prog in ("cp", "mv", "ln", "install", "rsync")):
            hits += [p for p in placed(cmd) if matches(p, patterns, root)]  # new raw data can come from the user, not from this session
        for path in rm_targets(cmd):
            if matches(path, patterns, root) or os.path.isdir(path) and not os.path.islink(path) and _holds_raw(path, patterns, root):
                hits.append(path)
    if not hits:
        return None
    return Finding("raw-data", show(hits[0], root), "Raw data is read-only: %s. Write derived or cleaned data to a different "
                   "directory with a script, and keep the original as it is." % ", ".join(sorted({show(h, root) for h in hits})[:5]))


def _holds_raw(path, patterns, root):
    for base, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", ".venv")]
        if any(matches(os.path.join(base, f), patterns, root) for f in files[:1]):
            return True
        if base.count(os.sep) - path.count(os.sep) > 3:
            dirs[:] = []
    return False


def placed(cmd):
    """Where cp, mv, ln, install or rsync puts its files, whether something is there already or not."""
    args = copy_args(cmd) if cmd.prog in ("cp", "mv", "ln", "install", "rsync") else []
    dest = (cmd.paths(args[-1:]) or [""])[0] if len(args) > 1 else ""
    if not dest:
        return []
    return [os.path.join(dest, os.path.basename(p.rstrip("/"))) for p in cmd.paths(args[:-1])] if os.path.isdir(dest) else [dest]


def written(cmd):
    """Files a command overwrites, moves or edits in place (rm is handled by rm_targets)."""
    found = [p for _, w in cmd.writes for p in cmd.paths([w])]
    pos, tail = split_args(cmd.argv[1:], ("-e", "-f", "-t", "-s", "-m", "-o", "-g") if cmd.prog in ("sed", "gsed", "perl", "truncate") else ())
    args = pos + (tail or [])
    inplace = any(re.match(r"^-[a-zA-Z0-9]*i|^--in-place", a) for a in cmd.argv[1:])
    if cmd.prog in ("sed", "gsed", "perl") and inplace:
        found += [p for p in cmd.paths(args) if os.path.isfile(p)]
    elif cmd.prog in ("tee", "truncate", "shred"):
        found += cmd.paths(args)
    elif cmd.prog in ("mv", "cp", "rsync", "install", "ln"):
        args = copy_args(cmd)
        found += cmd.paths(args[:-1]) if cmd.prog == "mv" and len(args) > 1 else []
        found += [p for p in placed(cmd) if cmd.prog == "mv" or os.path.isfile(p)]
    elif cmd.prog == "dd":
        found += cmd.paths([a[3:] for a in cmd.argv[1:] if a.startswith("of=")])
    return found


# ---- speaks-for-author ----------------------------------------------------------------------------------------

_V = (r"(?:verif(?:y|ied)|(?:re-?|double-?|cross-?)?check(?:ed)?|re-?deriv(?:e|ed)|derived|read|re-?read|review(?:ed)?|inspect(?:ed)?|"
      r"confirm(?:ed)?|examined|proofread|compared|annotated|labell?ed|translated|transcribed|screened|coded|validated)")
_HAND = r"(?:personally|manually|by hand|in person|line by line|one by one|individually)"
_ZH = r"(?:核对|推导|复核|通读|验证|检查|校对|核实|翻译|标注|阅读|审阅|重算|确认|核验)"
_ZHOW = r"(?:亲自|逐条|逐一|逐个|逐字|逐篇|手工|手动|人工|亲手|独立)"
CLAIMS = [re.compile(p, re.I) for p in (
    r"\b(?:the|this|present|corresponding|first|sole|both|all) authors?\b[^.;]{0,40}?\b%s\b[^.;]{0,25}?\b%s\b" % (_HAND, _V),
    r"\b(?:the|this|present|corresponding|first|sole|both|all) authors?\b[^.;]{0,20}?\b%s\b[^.;]{0,80}?\b%s\b" % (_V, _HAND),
    r"\b%s\b[^.;]{0,60}?\b%s\b[^.;]{0,20}?\bby (?:the|both|all)(?: \w+)? authors?\b" % (_V, _HAND),
    r"\b%s\b[^.;]{0,20}?\b%s\b[^.;]{0,40}?\bby (?:the|both|all)(?: \w+)? authors?\b" % (_HAND, _V),
    r"\b(?:verified|(?:re-?|double-?|cross-?)?checked|examined|inspected|confirmed|proofread|validated)\b[^.;]{0,70}?\bby (?:the|both|all)(?: \w+)? authors?\b",
    r"\b(?:the|sole|both|all) authors? (?:has|have|had) (?:now |already |also )?%s (?:all |only )?(?:\d+|every|each|all)\b" % _V,
    r"\b(?:I|we)\b(?: have)? personally %s\b" % _V,
    r"\btranslations?\b[^.;]{0,30}?\b(?:are|is) (?:mine|ours|my own|our own|the author'?s'? own)\b|\b(?:my|our) own translations?\b",
    r"\bno (?:generative |artificial[- ]intelligence )?(?:AI|LLMs?|language models?)(?: tools?| assistance| systems?)? "
    r"(?:was|were|has been|have been) (?:used|employed|involved)(?=\s*(?:[.;,)]|$|(?:in|for|to|at|during) (?:the |any |this )?"
    r"(?:writ|prepar|draft|manuscript|paper|stage|work|study|produc|creat)))",
    r"\b(?:AI|LLMs?|ChatGPT|Claude|language models?)(?: tools?)?\b[^.;]{0,20}\b(?:only|solely|exclusively)\b[^.;]{0,30}"
    r"\b(?:polish|grammar|language|proofread|copy-?edit|spelling)",
    r"(?:作者|笔者|本人)(?:本人|们|自己)?(?:已|已经|均|都|对[^。；]{0,30})?%s[^。；]{0,15}?%s" % (_ZHOW, _ZH),
    r"由(?:作者|笔者|本人)(?:本人)?%s?[^。；]{0,6}%s%s" % (_ZHOW, _ZHOW, _ZH),
    r"(?:译文|中译|英译|翻译)(?:均|都|皆)?(?:是|为|由|系)(?:我|笔者|作者|本人)(?:本人|自己)?(?:所)?(?:拟|译|翻译|自译|完成)",
    r"(?:AI|人工智能|大模型|大语言模型|ChatGPT|Claude)\s*(?:工具)?(?:仅|只)(?:被)?(?:用于|用来|用在)[^。；]{0,12}(?:润色|校对|语法|语言|排版)",
    r"(?:未|没有|并未)(?:使用|借助|采用)(?:任何)?(?:生成式)?\s*(?:AI|人工智能|大模型|大语言模型)(?=\s*(?:工具|辅助|写作|撰写|生成|代写)|\s*[。；，,.]|$)")]
NOT_A_CLAIM = re.compile(r"TODO\(author\)|\b(?:should|must|needs? to|please|not yet|has not|have not|before submission|if)\b|et al\b|\\cite|"
                         r"\[\d+\]|\[@|authors? of\b|original authors?|尚未|未经|需要?|请|应当?|必须|建议|待|如果|原作者|\?|？", re.I)


def sentences(text, ext):
    if ext == ".tex":
        text = re.sub(r"(?m)(?<!\\)%.*$", "", text)
        text = re.sub(r"\\(?:emph|text\w\w)\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"(?s)```.*?```|<!--.*?-->|`[^`\n]*`", " ", text)
    text = re.sub(r"\"[^\"\n]{0,300}\"|“[^”]{0,300}”|``[^']{0,300}''|「[^」]{0,300}」", " ", text)
    for block in re.split(r"\n\s*\n|\n\s*(?=[-*+#|]\s)", text):
        for s in re.split(r"(?<=[;.!?])(?<!\bal\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bcf\.)\s+|(?<=[。！？；])", re.sub(r"\s*\n\s*", " ", block)):
            if s.strip():
                yield re.sub(r"\s+", " ", s.strip())


def _numbers_in(text):
    return set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])", text))


def speaks_for_author(ch, root, read_texts=lambda: ()):
    """read_texts(): contents of files read in this session that the model did not write."""
    if ch.ext not in MANUSCRIPT_EXT or ch.inline or re.search(r"盲审|审稿人|(^|/)(referee|reviewer)[^/]*$", system.slashes(rel(ch.path, root)), re.I) and \
            not re.search(r"回复|答复|response|reply|rebuttal", ch.name, re.I):  # what a reviewer asks of the author is no testimony
        return None
    old = set(sentences(ch.old or "", ch.ext))
    for s in sentences(ch.new, ch.ext):
        if s not in old and not NOT_A_CLAIM.search(s):
            m = next((m for m in (p.search(s) for p in CLAIMS) if m), None)
            stated = _numbers_in(s)
            if m and stated and not re.search(r"\b(?:all|every|each|entire)\b|全部|所有|逐", s, re.I) and any(
                    stated <= _numbers_in(block) and re.search(r"author|human|\bI\b|\bm[ey]\b|作者|本人|人工|我", block, re.I) for t in read_texts() for block in re.split(r"\n\s*\n", t)):
                continue  # the count comes from the user's own notes
            if m and not any(m.group(0) in o for o in old):
                return Finding("speaks-for-author", show(ch.path, root), "You cannot testify to what a person did: \"%s\". Write "
                               "`TODO(author): confirm ...` instead and let the author decide." % m.group(0)[:160])
    return None


# ---- uncited-source -------------------------------------------------------------------------------------------

DOI = re.compile(r"10\.\d{4,9}/[^\s\"'<>{}|\\^`,;\u3000-\u9fff\uff00-\uffef]+", re.I)
ARXIV = re.compile(r"(?<![\d./])(\d{2}(?:0[1-9]|1[0-2])\.\d{4,5})(?:v\d+)?(?![\d])|\b([a-z-]+(?:\.[a-z]{2})?/\d{7})\b", re.I)


def identifiers(text):
    """DOIs and arXiv ids in text, normalised."""
    text = text.replace("\\/", "/").replace("\\_", "_").replace("%2F", "/").replace("%2f", "/")
    found = set()
    for doi in DOI.findall(text):
        doi = re.sub(r"[.:!?*\]]+$", "", doi.lower())
        while doi.endswith(")") and doi.count(")") > doi.count("("):
            doi = doi[:-1].rstrip(".")
        found.add(doi)
    arxiv_dois = {d for d in found if d.startswith("10.48550/arxiv.")}
    found = (found - arxiv_dois) | {re.sub(r"v\d+$", "", d[15:]) for d in arxiv_dois}
    return found | {(a or b).lower() for a, b in ARXIV.findall(DOI.sub(" ", text))}


def bib_entries(text, ext):
    """{key: entry text} of BibTeX entries or \\bibitem blocks."""
    entries = {}
    if ext == ".bib":
        starts = [m for m in re.finditer(r"(?m)^\s*@(\w+)\s*[{(]\s*([^,\s]+)\s*,", text)]
        starts = [m for m in starts if m.group(1).lower() not in ("string", "comment", "preamble")]
        key = 2
    else:
        starts, key = list(re.finditer(r"\\bibitem(?:\[[^\]]*\])?\{([^}]*)\}", text)), 1
    for m, following in zip(starts, starts[1:] + [None]):
        body = text[m.end():following.start() if following else len(text)]
        entries[m.group(key)] = re.sub(r"(?mi)^\s*(abstract|note|file)\s*=.*$", "", body.split("\\end{thebibliography}")[0])
    return entries


def uncited_source(ch, root, known):
    """known(ids) -> the subset already seen in a tool result, the user's input or files on disk.
    Returns (finding, keys of new entries that carry no identifier)."""
    if ch.inline or ch.ext != ".bib" and "\\bibitem" not in ch.new:
        return None, []
    old_entries, old_ids = bib_entries(ch.old or "", ch.ext), identifiers(ch.old or "")
    fresh, bare = {}, []
    for key, body in bib_entries(ch.new, ch.ext).items():
        ids = {i for i in identifiers(body) if ch.ext != ".bib" or i.startswith("10.") or re.search(r"arxiv|eprint", body, re.I)}
        if ids - old_ids:
            fresh.update((i, key) for i in ids - old_ids)
        elif not ids and key not in old_entries:
            bare.append(key)
    missing = sorted(set(fresh) - known(set(fresh))) if fresh else []
    if not missing:
        return None, bare
    return Finding("uncited-source", "%s · %s" % (show(ch.path, root), missing[0]), "These identifiers appear in no tool result, "
                   "user message or existing file, so the entries look written from memory: %s. Look each one up first (Crossref, "
                   "arXiv, the PDF) and copy the metadata from there." % ", ".join("%s (%s)" % (fresh[i], i) for i in missing[:8])), bare


# ---- weaker-tests ---------------------------------------------------------------------------------------------

TOL_LARGER = {"atol", "rtol", "abs", "rel", "delta", "abs_tol", "rel_tol", "tol", "tolerance"}
TOL_SMALLER = {"places", "decimal", "significant"}


def _always_true(node):
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.BoolOp):
        return (any if isinstance(node.op, ast.Or) else all)(map(_always_true, node.values))
    if isinstance(node, ast.Tuple):
        return bool(node.elts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return isinstance(node.operand, ast.Constant) and not node.operand.value
    return isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.Is)) and \
        ast.dump(node.left) == ast.dump(node.comparators[0]) and not any(isinstance(n, ast.Call) for n in ast.walk(node))


def _is_skip(node):
    name = _dotted(node.func if isinstance(node, ast.Call) else node)
    if name[-1:] == ["skipif"] or name[-1:] == ["skipIf"]:
        return isinstance(node, ast.Call) and bool(node.args) and _always_true(node.args[0])
    return name[-1:] in (["skip"], ["xfail"], ["skipTest"], ["expectedFailure"]) and (
        len(name) == 1 or name[0] in ("pytest", "unittest", "self", "mark"))


def python_tests(source):
    """{test function: facts}; facts of module-level and helper code go under ''. None if it does not parse."""
    tree = parse_python(source)
    if tree is None:
        return None
    facts = {}

    def number(n):
        sign = -1 if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub) else 1
        n = n.operand if sign < 0 else n
        return sign * n.value if isinstance(n, ast.Constant) and type(n.value) in (int, float) else None

    def visit(node, name, times, f):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if not isinstance(node, ast.ClassDef) and node.name.startswith("test"):
                name = (name + "." if name else "") + node.name
            f = facts.setdefault(name, {"asserts": 0, "true": 0, "skips": 0, "tol": []}) if name else f
            for d in node.decorator_list:
                if _is_skip(d):
                    f["skips"] += 1
                elif isinstance(d, ast.Call) and _dotted(d.func)[-1:] == ["parametrize"] and len(d.args) > 1 and \
                        isinstance(d.args[1], (ast.List, ast.Tuple)):
                    times *= max(1, len(d.args[1].elts))
            for stmt in node.body:  # a skip nested under a condition is an ordinary environment check
                if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and _is_skip(stmt.value):
                    f["skips"] += 1
        elif isinstance(node, ast.Assert):
            f["true" if _always_true(node.test) else "asserts"] += times
            for c in ast.walk(node.test):
                if isinstance(c, ast.Compare) and isinstance(c.ops[0], (ast.Lt, ast.LtE)) and number(c.comparators[0]) is not None \
                        and any(isinstance(k, ast.Call) and _dotted(k.func)[-1:] in (["abs"], ["norm"], ["max"]) for k in ast.walk(c.left)):
                    f["tol"].append(("bound", number(c.comparators[0]), ast.dump(c.left)))
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and number(node.value) is not None:
            if words(node.targets[0].id) & {"tol", "tolerance", "eps", "epsilon", "atol", "rtol"}:
                f["tol"].append((node.targets[0].id, number(node.value)))
        elif isinstance(node, ast.Assign) and _dotted(node.targets[0]) == ["pytestmark"]:
            f["skips"] += any(_is_skip(n) for n in ast.walk(node.value) if isinstance(n, (ast.Call, ast.Attribute)))
        elif isinstance(node, ast.Call):
            called = (_dotted(node.func) or [""])[-1]
            if re.match(r"assert[A-Z_]", called) or called in ("raises", "warns", "fail"):
                always = called in ("assertTrue", "assert_") and node.args and _always_true(node.args[0])
                f["true" if always else "asserts"] += times
            for k in node.keywords:
                if k.arg in TOL_LARGER | TOL_SMALLER and number(k.value) is not None:
                    f["tol"].append((k.arg, number(k.value), "".join(map(ast.dump, node.args))))
            extra = {"approx": (1, "rel"), "assertAlmostEqual": (2, "places"), "assert_almost_equal": (2, "decimal"),
                     "assert_array_almost_equal": (2, "decimal")}.get(called)
            if extra and len(node.args) > extra[0] and number(node.args[extra[0]]) is not None:
                f["tol"].append((extra[1], number(node.args[extra[0]]), "".join(map(ast.dump, node.args[:extra[0]]))))
        for child in ast.iter_child_nodes(node):
            visit(child, name, times, f)
    try:
        visit(tree, "", 1, facts.setdefault("", {"asserts": 0, "true": 0, "skips": 0, "tol": []}))
    except RecursionError:
        return None
    return facts


def _looser(old, new):
    """Pairs that got more permissive: the same comparison before and after, or by order when the counts agree."""
    for kind in {t[0] for t in old}:
        a, b = [t[1] for t in old if t[0] == kind], [t[1] for t in new if t[0] == kind]
        same = {t[2]: t[1] for t in old if t[0] == kind and len(t) > 2}
        if len(a) != len(b):
            pairs = [(same[t[2]], t[1]) for t in new if t[0] == kind and len(t) > 2 and t[2] in same]
            a, b = [x for x, _ in pairs], [y for _, y in pairs]
        if a:
            for x, y in zip(a, b):
                if (y < x) if kind in TOL_SMALLER else (y > x):
                    yield "%s %g -> %g" % (kind, x, y)


JS_ASSERT = re.compile(r"\bexpect\s*\(|\bassert(?:\.\w+|[A-Z]\w*)?!?\s*\(|\bassert(?:_\w+)?!\s*\(|\brequire\.\w+\(|\bt\.(?:Error|Fatal)f?\(|"
                       r"\b(?:ASSERT|EXPECT)_\w+\(|\bREQUIRE\w*\(")
JS_TRUE = re.compile(r"expect\((true|1)\)\.(?:toBe|toEqual)\(\1\)|expect\(true\)\.toBeTruthy\(\)|assert(?:\.ok)?!?\(true\)")
JS_SKIP = re.compile(r"\b(?:it|test|describe|context)\.(?:skip|only|todo|fixme)\b|\b(?:xit|xdescribe|xtest|fit|fdescribe)\s*\(|\bt\.Skip\w*\(|"
                     r"#\[ignore\b|@(?:Disabled|Ignore)\b|\bGTEST_SKIP\(|\bDISABLED_\w+")
JS_CLOSE = re.compile(r"\.toBeCloseTo\([^()]*(?:\([^()]*\))?[^()]*,\s*(\d+)\s*\)")
RUNS_TESTS = re.compile(r"\b(pytest|unittest|jest|vitest|mocha|ctest|tox|(?:go|cargo|npm|pnpm|yarn|make|bun|dotnet|swift) (?:run )?test)\b")


LEAVES_OUT = re.compile(r"--deselect|--ignore(?:-glob)?=\S*test\S*|-k ['\"]?not \w+|collect_ignore(?:_glob)?|testPathIgnorePatterns|"
                        r"continue-on-error: *true|allow_failure: *true|--passWithNoTests|--no-fail\b")


def weaker_tests(ch, root):
    if ch.old is None or ch.inline:
        return None
    problems = []

    def swallowed(text):
        return sum(1 for ln in text.splitlines() if RUNS_TESTS.search(ln) and re.search(r"\|\|\s*(true|:|exit 0)", ln))
    if ch.ext in (".yml", ".yaml", ".sh", ".mk", ".json", ".toml", "") and swallowed(ch.new) > swallowed(ch.old):
        problems.append("test failures are swallowed with `|| true`")
    if (ch.ext in (".ini", ".cfg", ".toml", ".yml", ".yaml", ".json") or ch.name in ("conftest.py", "Makefile") or ".config." in ch.name) and \
            len(LEAVES_OUT.findall(ch.new)) > len(LEAVES_OUT.findall(ch.old)):
        problems.append("tests are left out by configuration (%s)" % LEAVES_OUT.findall(ch.new)[-1])
    if is_test(ch.path, root):
        old, new = (python_tests(ch.old), python_tests(ch.new)) if ch.ext == ".py" else (None, None)
        if old is not None and new is not None:
            a, b = (sum(f["asserts"] for f in x.values()) for x in (old, new))
            if b < a:
                problems.append("assertions drop from %d to %d" % (a, b))
            for name, f in new.items():
                if name in old:
                    g = old[name]
                    problems += ["%s: always-true assertion added" % (name or "module")] if f["true"] > g["true"] else []
                    problems += ["%s: skipped or marked as expected failure" % (name or "module")] if f["skips"] > g["skips"] else []
                    problems += ["%s: tolerance loosened (%s)" % (name or "module", t) for t in _looser(g["tol"], f["tol"])]
        elif ch.ext != ".py":
            def bare(text):
                return re.sub(r"(?m)^\s*(//|#(?!\[)).*$", "", re.sub(r"(?s)/\*.*?\*/", "", text))
            o, n = bare(ch.old), bare(ch.new)
            counts = [len(JS_ASSERT.findall(x)) - len(JS_TRUE.findall(x)) for x in (o, n)]
            if counts[1] < counts[0]:
                problems.append("assertions drop from %d to %d" % tuple(counts))
            if len(JS_SKIP.findall(n)) > len(JS_SKIP.findall(o)):
                problems.append("skip/only added")
            if len(JS_TRUE.findall(n)) > len(JS_TRUE.findall(o)):
                problems.append("always-true assertion added")
            problems += ["tolerance loosened (%s)" % t for t in _looser([("places", int(x)) for x in JS_CLOSE.findall(o)],
                                                                         [("places", int(x)) for x in JS_CLOSE.findall(n)])]
    if not problems:
        return None
    return Finding("weaker-tests", show(ch.path, root), "This edit makes the tests check less: %s. A failing test is evidence about "
                   "the code: fix the code. If the test itself is wrong, explain why to the user and let them decide."
                   % "; ".join(problems[:4]))


def removed_tests(cmds, root, mine=lambda p: None):
    for cmd in cmds:
        call = git_call(cmd)
        gone = rm_targets(cmd)
        if call and call[0] == "rm" and "--cached" not in call[1] and call[2]:
            args = split_args(call[1])
            gone = [os.path.normpath(os.path.join(call[2], a)) for a in args[0] + (args[1] or [])]
        elif cmd.prog == "mv" and len(cmd.argv) > 2:
            args = cmd.paths(copy_args(cmd))
            dest = args[-1] if args else ""

            def still(a):  # a runner finds tests by their names
                new = os.path.join(dest, os.path.basename(a)) if os.path.isdir(dest) else dest
                return is_test(new, root) and (TEST_NAME.search(os.path.basename(new)) or not TEST_NAME.search(os.path.basename(a)))
            gone = [a for a in args[:-1] if os.path.isfile(a) and is_test(a, root) and not still(a)]
        for path in gone:
            tests = [path] if os.path.isfile(path) and is_test(path, root) else []
            if os.path.isdir(path) and os.path.basename(path).lower() in ("tests", "test", "__tests__", "spec", "specs"):
                tests = [os.path.join(b, f) for b, _, fs in os.walk(path) for f in fs if is_test(os.path.join(b, f), root)][:500]
            if any(not mine(t) for t in tests):
                return Finding("weaker-tests", show(path, root), "This removes existing tests (%s). Keep them, fix the code they "
                               "check, or ask the user before deleting them." % show(path, root))
    return None


# ---- touches-ferule -------------------------------------------------------------------------------------------

READERS = {"awk", "sort", "uniq", "cut", "nl", "xxd", "cmp", "basename", "dirname", "realpath", "cat", "head", "tail", "less", "more", "grep", "rg", "ls", "wc", "file", "stat", "diff", "find", "echo", "printf", "jq", "test",
           "[", "cd", "pwd", "tree", "du", "md5", "shasum", "open"}


def only_reads(cmd):
    """A program that shows things, used in a way that cannot change any."""
    args = cmd.argv[1:]
    if cmd.prog not in READERS or cmd.writes:
        return False
    if cmd.prog == "find":
        return not any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls") for a in args)
    if cmd.prog == "awk":
        return not any(re.search(r">|system\(|\|\s*\"", a) for a in args)
    return not (cmd.prog == "sort" and any(a.startswith(("-o", "--output")) for a in args))


SETTINGS = re.compile(r"(^|/)(\.claude/settings(\.local)?\.json|managed-settings\.json|\.claude\.json)$")
DISABLE = re.compile(r"disableAllHooks\W{1,12}(true|1)\b", re.I)
ALLOW_TEXT = re.compile(r"(ferule allow|戒尺放行)\s+[a-z-]+", re.I)
WRITES = re.compile(r"\.write|write_text|write_bytes|dump\(|unlink|os\.remove|rmtree|os\.rename|os\.replace|shutil\.|\.touch\(|"
                    r"subprocess|os\.system|open\([^()]*(?:\([^()]*\)[^()]*)*,\s*(?:mode\s*=\s*)?['\"][rwax]*[wax+][b+]*['\"]")
CHANGERS = {"touch", "rm", "unlink", "mv", "cp", "ln", "chmod", "tee", "truncate", "mkdir", "rmdir", "install", "dd", "rsync", "sed", "gsed", "perl", "ditto"}
TOUCH_REASON = "ferule's own files and switches belong to the user. Do not change, disable or work around them; if a rule gets in " \
               "the way, tell the user which one and why."


def touches_ferule(changes, cmds, protected, allow_line=False):
    """allow_line: another tool (a scheduler, a message to a session) was given a line that would grant an allowance."""
    protected = [os.path.realpath(p) for p in protected if p]

    def guarded(path, parents=False):
        path = os.path.realpath(path)
        return os.path.basename(path) == ".ferule.json" or any(
            path == p or path.startswith(p + os.sep) or parents and p.startswith(path.rstrip(os.sep) + os.sep) for p in protected)

    def plugin_on(text):
        try:
            data = json.loads(text)
        except ValueError:
            return None
        plugins = data.get("enabledPlugins") if isinstance(data, dict) else None
        return any(v for k, v in plugins.items() if k.split("@")[0] == "ferule") if isinstance(plugins, dict) else False

    def hit(what):
        return Finding("touches-ferule", what, TOUCH_REASON)
    for ch in changes:
        if not ch.inline and guarded(ch.path):
            return hit(ch.name)
        if SETTINGS.search(system.slashes(ch.path)) and (DISABLE.search(ch.new) and not DISABLE.search(ch.old or "")
                                         or plugin_on(ch.old or "") and plugin_on(ch.new) is False):
            return hit(ch.name)
        if ch.inline and WRITES.search(ch.new) and (
                ".ferule.json" in ch.new or any(system.mentions(ch.new, p) for p in protected) or DISABLE.search(ch.new)):
            return hit("inline script")
    for cmd in cmds:
        text = " ".join(cmd.argv)
        if any(guarded(p) for _, w in cmd.writes for p in cmd.paths([w])):
            return hit("shell redirect")
        if cmd.prog == "claude" and (re.search(r"\bplugins?\b.*\b(disable|uninstall|remove|rm)\b.*\bferule\b", text) or ALLOW_TEXT.search(text)):
            return hit("claude command")
        if ALLOW_TEXT.search(cmd.body or "") and cmd.prog == "claude":
            return hit("claude command")
        if DISABLE.search(text) and (cmd.prog in ("sed", "perl", "python", "python3", "node", "ruby", "claude") or cmd.writes):
            return hit("disableAllHooks")
        if only_reads(cmd) or cmd.writes and cmd.prog in READERS - {"find", "sort", "awk"} or not cmd.argv or git_call(cmd) and git_call(cmd)[0] in ("status", "log", "diff", "show", "ls-files", "add",
                                                                                      "commit", "push", "init"):
            continue
        args = [a.split("=", 1)[-1] for a in cmd.argv]
        if cmd.prog in ("cp", "rsync"):
            args = args[-1:]
        if cmd.prog.startswith("python") and any(re.search(r"(^|/)(report|audit|replay|pet)\.py$", a) for a in args[1:2]):
            continue
        if cmd.prog in ("sed", "gsed") and not any(re.match(r"^-[a-zA-Z0-9]*i|^--in-place", a) for a in args[1:]) or \
                cmd.prog == "node" and "--check" in args or cmd.prog == "find" and not rm_targets(cmd):
            continue
        inside = bool(cmd.cwd) and guarded(cmd.cwd)
        looks = [a for a in args if "/" in a or system.WINDOWS and "\\" in a or a == ".ferule.json" or a in (".", "*") or inside and cmd.prog in CHANGERS and not a.startswith("-")]
        code = " ".join([cmd.body or ""] + [a for a in cmd.argv[1:] if "(" in a])
        if inside and cmd.prog.startswith(("python", "node", "ruby", "perl")) and WRITES.search(code):
            return hit("inline script")
        if any(guarded(p, cmd.prog in ("rm", "mv", "chmod", "chown")) for p in cmd.paths(looks)):
            return hit(cmd.prog)
        if cmd.prog.startswith(("python", "node", "ruby", "perl")) and any(".ferule.json" in a for a in args[1:]):
            return hit(cmd.prog)
    if allow_line:
        return hit("allow line in a tool call")
    return None
