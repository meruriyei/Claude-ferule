"""Read a PowerShell command line as the simple commands that the rules know: Remove-Item is rm, Set-Content is tee."""
import re

from shell import Cmd, Word

NAMES = {}
for name, others in (("rm", "remove-item ri del erase rd rmdir"), ("mv", "move-item mi move"), ("cp", "copy-item cpi copy"), ("ren", "rename-item rni"),
                     ("cat", "get-content gc type"), ("tee", "set-content sc out-file add-content ac clear-content clc tee-object"), ("cd", "set-location sl chdir push-location pushd"),
                     ("ls", "get-childitem gci dir"), ("echo", "write-output write-host write"), ("mkdir", "md"), ("grep", "select-string sls"), ("touch", "new-item ni")):
    NAMES.update({o: name for o in others.split() + [name]})
APPENDS = {"add-content", "ac"}
SWITCHES = {"-recurse", "-force", "-confirm", "-whatif", "-verbose", "-append", "-nonewline", "-passthru", "-noclobber", "-raw", "-asbytestream", "-file", "-directory"}
TOKEN = re.compile(r"""(?P<space>[ \t\r]+|`\r?\n)|(?P<comment>\#[^\n]*|<\#.*?\#>)|(?P<here>@(?P<h>['"])[ \t]*\r?\n(?P<text>.*?)\r?\n(?P=h)@)|(?P<to>[\d*]?>>?(?:&\d)?)|"""
                       r"""(?P<op>&&|\|\||[;|\n(){}])|(?P<call>&(?=\s))|(?P<word>(?:'(?:[^']|'')*'|"(?:[^"`]|`.|"")*"|`.|[^\s'"`;|(){}>&,]|,)+)|(?P<other>.)""", re.S)
QUOTED = re.compile(r"""'((?:[^']|'')*)'|"((?:[^"`]|`.|"")*)"|`(.)""", re.S)


def _plain(token):
    """(parts of a comma list without their quotes, does a wildcard stand outside quotes)"""
    parts, last, bare = [""], 0, ""
    for m in list(QUOTED.finditer(token)) + [None]:
        free = token[last:m.start() if m else len(token)]
        bare += free
        first, *more = free.split(",")
        parts[-1] += first
        parts += more
        if m:
            last = m.end()
            parts[-1] += m.group(1).replace("''", "'") if m.group(1) is not None else \
                re.sub(r"`(.)", lambda x: {"n": "\n", "t": "\t"}.get(x.group(1), x.group(1)), m.group(2)).replace('""', '"') if m.group(2) is not None else m.group(3)
    return [p for p in parts if p], bool(re.search(r"[*?\[]", bare))


def _finish(cmd, quoted):
    argv = cmd.argv
    if not argv:
        return [cmd] if cmd.writes else []
    if quoted:  # a string on its own is output
        cmd.argv = [Word("echo")] + argv
        return [cmd]
    given = argv[0].lower()
    name = NAMES.get(given)
    if not name:
        cmd.argv[0] = Word(re.sub(r"\.(exe|cmd|bat|ps1)$", "", argv[0], flags=re.I))
        return [cmd]
    options, free, i = {}, [], 1
    while i < len(argv):
        a = argv[i].lower()
        if re.match(r"-[a-z]", a):
            key, _, value = a.partition(":")
            if key in SWITCHES or any(s.startswith(key) for s in SWITCHES) and key not in ("-f", "-path"):
                options[next(s for s in sorted(SWITCHES) if s.startswith(key))] = value != "$false"
            elif i + 1 < len(argv):
                i += 1
                options.setdefault(key, []).append(argv[i])
                while i + 1 < len(argv) and getattr(argv[i], "more", False):
                    i += 1
                    options[key].append(argv[i])
        else:
            free.append(argv[i])
        i += 1
    if options.get("-whatif"):
        return []
    paths = options.get("-path", []) + options.get("-literalpath", []) + options.get("-filepath", [])
    if name in ("cp", "mv"):
        words = paths + free + options.get("-destination", [])
        cmd.argv = [Word(name)] + ([Word("-R")] if options.get("-recurse") else []) + words
    elif name == "ren" and len(paths + free + options.get("-newname", [])) > 1:
        old, new = (paths + free + options.get("-newname", []))[:2]
        cmd.argv = [Word("mv"), old, Word(re.sub(r"[^/\\]*$", "", old) + new)]
    elif name == "rm":
        cmd.argv = [Word("rm")] + ([Word("-r")] if options.get("-recurse") else []) + paths + free
    elif name == "tee":
        words = paths + free
        text = options.get("-value") or (words[1:] if given in ("set-content", "sc", "add-content", "ac") else [])
        cmd.argv = [Word("tee")] + ([Word("-a")] if given in APPENDS or options.get("-append") else []) + words[:1]
        cmd.body = "\n".join(text) + "\n" if text else None
    elif name == "touch":
        if options.get("-force") and "directory" not in [x.lower() for x in options.get("-itemtype", [])]:
            cmd.writes += [(">", w) for w in paths + free]
    else:
        cmd.argv = [Word(name)] + paths + free
        if name == "ls":
            cmd.listed = _listed(paths + free or [Word(".")], options)
    return [cmd]


def _listed(folders, options):
    """What Get-ChildItem hands on to a pipe."""
    found = []
    for folder in folders:
        for pattern in options.get("-filter", []) + options.get("-include", []) or ["" if folder.globby else "*"]:
            word = Word(folder.rstrip("/\\") + "/" + ("**/" if options.get("-recurse") and pattern != "*" else "") + pattern if pattern else folder)
            word.globby = True
            found.append(word)
    return found


def parse(text, cwd):
    out, stack, cmd, target, quoted = [], [], Cmd(cwd, ""), None, False

    def end(op):
        nonlocal cmd, cwd, target, quoted
        for c in _finish(cmd, quoted):
            if c.argv and c.argv[0] == "cd":
                cwd = c.path(c.argv[1]) if len(c.argv) > 1 else cwd
            if c.fed is not None:
                source = c.fed
                while source is not None and not hasattr(source, "listed"):
                    source = source.fed
                if source is not None and c.argv in (["rm"], ["rm", "-r"]):
                    c.argv = [Word("rm"), Word("-r")] + source.listed
            out.append(c)
        cmd, target, quoted = Cmd(cwd, op), None, False
        cmd.fed = out[-1] if op == "|" and out else None
    for m in TOKEN.finditer(text):
        kind = m.lastgroup if m.lastgroup not in ("h", "text") else "here"
        if kind == "here":
            word = Word(m.group("text"))
            quoted = quoted or not cmd.argv
            cmd.argv.append(word)
        elif kind == "op":
            if m.group() in "({":
                stack.append(cmd)
                cmd, target, quoted = Cmd(cwd, ""), None, False
            elif m.group() in ")}":
                end(";")
                cmd = stack.pop() if stack else cmd
            else:
                end(m.group())
        elif kind == "to":
            target = None if "&" in m.group() else ">>" if ">>" in m.group() else ">"
        elif kind == "word":
            words, globby = _plain(m.group())
            quoted = quoted or not cmd.argv and target is None and m.group()[0] in "'\"" and not getattr(cmd, "called", False)
            for n, w in enumerate(words):
                word = Word(w)
                if re.fullmatch(r"[^\s'\"()=]*\\[^\s'\"()=]+", w):
                    word = Word(w.replace("\\", "/"))
                word.globby, word.more = globby, n < len(words) - 1
                if target:
                    if w.lower() not in ("$null", "nul"):
                        cmd.writes.append((target, word))
                else:
                    cmd.argv.append(word)
            target = None
        elif kind == "call":
            cmd.called = True
    while stack:
        end("")
        cmd = stack.pop()
    end("")
    return out
