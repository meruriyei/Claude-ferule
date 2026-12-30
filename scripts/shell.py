"""Split a shell command line into simple commands. Best effort: it never raises on odd input."""
import copy
import fnmatch
import glob as _glob
import os
import re

import system

KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "fi", "done", "time"}
# wrapper -> options that take a value
WRAPPERS = {"sudo": "ugpCDhRrTU", "env": "uCS", "command": "", "nohup": "", "exec": "a", "builtin": "", "nice": "n",
            "timeout": "ks", "caffeinate": "tw", "stdbuf": "ioe", "time": "fo", "xargs": "IndPLsaE", "noglob": ""}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
HEREDOC = re.compile(r"(?<!<)<<-?(?!<)\s*['\"\\]?([\w.-]+)['\"]?")
ASSIGN = re.compile(r"^([A-Za-z_]\w*)=(.*)$", re.S)


class Word(str):
    globby = False


class Cmd:
    """argv, writes [(op, path)], body (heredoc / here-string), cwd, op (operator before it), env, inside (wrappers)."""

    def __init__(self, cwd, op):
        self.argv, self.writes, self.body = [], [], None
        self.cwd, self.op, self.env, self.inside = cwd, op, {}, []
        self.fed = None  # the command whose output is piped into this one

    @property
    def prog(self):
        name = os.path.basename(self.argv[0]) if self.argv else ""
        return re.sub(r"\.exe$", "", name, flags=re.I) if system.WINDOWS else name

    def path(self, word):
        """Absolute path of a word, or None when it depends on something we cannot resolve."""
        if "$" in word or "`" in word:
            return None
        word = system.native(os.path.expanduser(word))
        if not os.path.isabs(word):
            if not self.cwd:
                return None
            word = os.path.join(self.cwd, word)
        return os.path.normpath(word)

    def paths(self, words):
        out = []
        for word in words:
            for alt in _braces(word) if getattr(word, "globby", False) else [word]:
                full = self.path(alt)
                if full is None:
                    continue
                hits = sorted(_glob.glob(full, recursive=True)) if "\0" not in full and getattr(word, "globby", False) and re.search(r"[*?\[]", alt) else []
                out.extend(hits or [full])
        return out


def _braces(word):
    m = re.search(r"\{([^{}]*,[^{}]*)\}", word)
    if not m:
        return [str(word)]
    return [x for alt in m.group(1).split(",") for x in _braces(word[:m.start()] + alt + word[m.end():])]


def _trim(value, op):
    """${name%pattern} and friends."""
    if not op:
        return value
    kind, pattern = re.match(r"(%%?|##?)(.*)", op, re.S).groups()
    cuts = range(len(value) + 1)
    if kind[0] == "%":
        hits = [value[:i] for i in cuts if fnmatch.fnmatchcase(value[i:], pattern)]
        return (hits[0] if len(kind) == 2 else hits[-1]) if hits else value
    hits = [value[i:] for i in cuts if fnmatch.fnmatchcase(value[:i], pattern)]
    return (hits[-1] if len(kind) == 2 else hits[0]) if hits else value


def _balanced(text, i):
    """text[i] is just past an opening '('. Return the index of the matching ')'."""
    depth, quote = 1, ""
    while i < len(text):
        c = text[i]
        heredoc = HEREDOC.match(text, i) if c == "<" and not quote else None
        if heredoc:  # its body may hold stray quotes and brackets
            end = re.compile(r"\n\s*" + re.escape(heredoc.group(1)) + r"(?=\s|\)|$)").search(text, heredoc.end())
            i = end.end() if end else len(text)
            continue
        if c == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    return len(text)


class _Parser:
    def __init__(self, text, cwd, env, depth):
        self.t, self.cwd, self.env, self.depth = text, cwd, env, depth
        self.out, self.stack, self.heredocs = [], [], []
        self.cmd, self.op, self.at, self.budget = Cmd(cwd, ""), "", 0, 5000

    def nested(self, text):
        if self.depth < 6:
            self.out.extend(parse(text, self.cwd, self.env, self.depth + 1))

    def var(self, i):
        """Expand $NAME at t[i] == '$'. Return (value, next index); a loop variable gives a marker."""
        t = self.t
        if t.startswith("$((", i):
            end = t.find("))", i)
            return "$((", (end + 2 if end >= 0 else len(t))
        if t.startswith("$(", i):
            end = _balanced(t, i + 2)
            self.nested(t[i + 2:end])
            return "$()", end + 1
        m = re.compile(r"\$(?:\{(\w+)((?:%%?|##?)[^{}]*)?\}|([A-Za-z_]\w*))").match(t, i)
        if not m:
            return "$", i + 1
        name, trim = m.group(1) or m.group(3), m.group(2) or ""
        value = self.env.get(name)
        if value is None and name in ("HOME", "TMPDIR", "USER"):
            value = os.environ.get(name)
        if value is None and name == "PWD":
            value = self.cwd
        if value is None:
            return m.group(0), m.end()
        return ("\0%s\1%s\0" % (name, trim) if isinstance(value, list) else _trim(value, trim)), m.end()

    def word(self, i):
        t, buf, globby, seen = self.t, "", False, False
        while i < len(t):
            c = t[i]
            if c in " \t\n;&|<>()":
                if not (c in "()" and buf.endswith("$")):
                    break
            seen = True
            if c == "\\":
                buf += t[i + 1:i + 2].replace("\n", "")
                i += 2
            elif c == "'":
                end = t.find("'", i + 1)
                end = len(t) if end < 0 else end
                buf += t[i + 1:end]
                i = end + 1
            elif c == '"':
                i += 1
                while i < len(t) and t[i] != '"':
                    if t[i] == "\\" and t[i + 1:i + 2] in ('"', "\\", "$", "`", "\n"):
                        buf += t[i + 1].replace("\n", "")
                        i += 2
                    elif t[i] == "$":
                        value, i = self.var(i)
                        buf += value
                    elif t[i] == "`":
                        i = self.backtick(i)
                        buf += "$()"
                    else:
                        buf += t[i]
                        i += 1
                i += 1
            elif c == "`":
                i = self.backtick(i)
                buf += "$()"
            elif c == "$":
                if t[i + 1:i + 2] == "'":
                    i += 1
                    continue
                value, i = self.var(i)
                buf += value
            else:
                globby = globby or c in "*?[{"
                buf += c
                i += 1
        w = Word(buf)
        w.globby = globby
        return ([w] if seen else []), i

    def backtick(self, i):
        end = self.t.find("`", i + 1)
        end = len(self.t) if end < 0 else end
        self.nested(self.t[i + 1:end])
        return end + 1

    def finish(self, op):
        cmd, argv = self.cmd, self.cmd.argv
        while argv and (argv[0] in KEYWORDS or ASSIGN.match(argv[0])):
            m = ASSIGN.match(argv.pop(0)) if argv[0] not in KEYWORDS else argv.pop(0) and None
            if m:
                cmd.env[m.group(1)] = m.group(2)
        if not argv and cmd.env:
            self.env.update(cmd.env)
        if argv[:1] == ["export"]:
            self.env.update(m.groups() for m in map(ASSIGN.match, argv[1:]) if m)
        if argv[:1] == ["for"] and argv[2:3] == ["in"]:
            outer = copy.copy(cmd)
            outer.argv = argv[3:]
            self.env[argv[1]] = [p for one in self.each(outer) for w in one.argv for p in ([w] if "$" in w else self._loop_values(w))]
        elif argv or cmd.writes:
            for one in self.each(cmd):
                self.unwrap(one)
        self.op = op
        self.cmd = Cmd(self.cwd, op)

    def each(self, cmd):
        """One command per value of the loop variable it uses."""
        text = "".join(cmd.argv + [w for _, w in cmd.writes])
        names = re.findall("\0(\\w+)\1", text)
        if not names:
            return [cmd]
        found = []
        for value in self.env[names[0]][:200]:
            self.budget -= 1
            if self.budget < 0:
                break
            def fill(w):
                new = Word(re.sub("\0%s\1([^\0]*)\0" % names[0], lambda m: _trim(value, m.group(1)), w))
                new.globby = getattr(w, "globby", False)
                return new
            one = copy.copy(cmd)
            one.argv, one.writes = [fill(w) for w in cmd.argv], [(op, fill(w)) for op, w in cmd.writes]
            found += self.each(one)
        return found

    def _loop_values(self, word):
        if self.cwd and word.globby and re.search(r"[*?\[]", word):
            return self.cmd.paths([word])
        return _braces(word) if word.globby else [str(word)]

    def unwrap(self, cmd):
        argv = cmd.argv
        while argv and cmd.prog in WRAPPERS:
            name, takes = cmd.prog, WRAPPERS[cmd.prog]
            argv.pop(0)
            cmd.inside.append(name)
            while argv and (argv[0].startswith("-") and len(argv[0]) > 1 or ASSIGN.match(argv[0])):
                opt = argv.pop(0)
                m = ASSIGN.match(opt)
                if m and not opt.startswith("-"):
                    cmd.env[m.group(1)] = m.group(2)
                elif len(opt) == 2 and opt[1] in takes and argv:
                    argv.pop(0)
            if name == "timeout" and argv:
                argv.pop(0)
        if cmd.prog in SHELLS:
            flag = next((k for k, a in enumerate(argv[1:], 1) if re.match(r"^-[a-z]*c$", a)), None)
            if flag and len(argv) > flag + 1:
                self.nested(argv[flag + 1])
            elif cmd.body and len([a for a in argv[1:] if not a.startswith("-")]) == 0:
                self.nested(cmd.body)
        elif cmd.prog == "eval":
            self.nested(" ".join(argv[1:]))
        elif cmd.prog in ("cd", "pushd"):
            args = [a for a in argv[1:] if not re.match(r"^-[LPe@]+$|^--$", a)]
            self.cwd = None if args[:1] == ["-"] else cmd.path(args[0] if args else "~")
        if cmd.op == "|" and self.out:
            cmd.fed = self.out[-1]
        self.out.append(cmd)

    def redirect(self, m, i):
        op = m.group(0).lstrip("0123456789")
        while self.t[i:i + 1] in (" ", "\t"):
            i += 1
        if op in ("<<", "<<-"):
            quoted = self.t[i:i + 1] in ("'", '"', "\\")
            words, i = self.word(i)
            if words:
                self.heredocs.append((str(words[0]), op == "<<-", self.cmd, quoted))
            return i
        words, i = self.word(i)
        target = words[0] if words else ""
        if op == "<<<":
            self.cmd.body = str(target)
        elif ">" in op and target and not (op.endswith("&") and re.match(r"^\d+$|^-$", target)):
            if not target.startswith("/dev/"):
                self.cmd.writes.append((">>" if ">>" in op else ">", target))
        return i

    def read_heredocs(self, i):
        for delim, tabs, cmd, _ in self.heredocs:
            lines = []
            while i < len(self.t):
                end = self.t.find("\n", i)
                end = len(self.t) if end < 0 else end
                line = self.t[i:end]
                i = end + 1
                line = line.lstrip("\t") if tabs else line
                if line == delim:
                    break
                lines.append(line)
            cmd.body = "\n".join(lines) + ("\n" if lines else "")
            if cmd.prog in SHELLS and cmd in self.out and not [a for a in cmd.argv[1:] if not a.startswith("-")]:  # bash <<E && more
                self.nested(cmd.body)
        self.heredocs = []
        return i

    def run(self):
        t, i = self.t, 0
        redir = re.compile(r"\d*(?:&>>|&>|<<<|<<-|<<|>>|>\||>&|<&|<>|>|<)")
        ops = re.compile(r"&&|\|\||\|&|;;|[;|&\n]")
        while i < len(t):
            c, self.at = t[i], i
            if c in " \t\r":
                i += 1
            elif c == "\\" and t[i + 1:i + 2] == "\n":
                i += 2
            elif c == "#":
                end = t.find("\n", i)
                i = len(t) if end < 0 else end
            elif t[i:i + 2] in ("<(", ">("):
                end = _balanced(t, i + 2)
                self.nested(t[i + 2:end])
                self.cmd.argv.append(Word("$()"))
                i = end + 1
            elif self.cmd.argv[:1] != ["[["] and redir.match(t, i):
                m = redir.match(t, i)
                i = self.redirect(m, m.end())
            elif ops.match(t, i):
                op = ops.match(t, i).group(0)
                i += len(op)
                if op == "\n" and self.heredocs:
                    i = self.read_heredocs(i)
                self.finish(op)
            elif c == "(":
                self.finish(self.op)
                self.stack.append(self.cwd)
                i += 1
            elif c == ")":
                self.finish(";")
                if self.stack:
                    self.cwd = self.stack.pop()
                    self.cmd.cwd = self.cwd
                i += 1
            else:
                words, j = self.word(i)
                self.cmd.argv.extend(words)
                i = max(j, i + 1)
        self.finish("")
        return self.out


def parse(text, cwd, env=None, depth=0):
    """Return the simple commands in execution order, with bash -c, eval, $(...) and subshells opened up."""
    parser = _Parser(text, cwd, dict(env or {}), depth)
    try:
        return parser.run()
    except (ValueError, IndexError, KeyError, OSError):  # what follows is read without variables rather than not at all
        rest = text[parser.at:].split("\n", 1)[1:] if depth < 6 else []
        return parser.out + [c for t in rest for c in parse(t, parser.cwd, {}, depth + 1)]
