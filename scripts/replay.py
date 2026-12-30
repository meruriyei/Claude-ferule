#!/usr/bin/env python3
"""Does a result file really come from its script and its data?

    replay.py --out results/a.csv --in data/x.csv -- python3 run.py

Works on a throwaway copy of the project:
  rerun     delete the outputs, run the command, compare with the files you have
  altered   change every number in one input, run again: the output must change
  missing   take one input away, run again: the command must not still deliver numbers
"""
import argparse, os, random, re, shutil, signal, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import system

NUM = re.compile(r'(?<![\w.])[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?(?![\w.])')
SKIP = ('.git', '__pycache__', '.pytest_cache')


def copy(src, dst):
    if sys.platform == 'darwin' and subprocess.run(['cp', '-Rc', src + '/.', dst], stderr=subprocess.DEVNULL).returncode == 0:
        return
    shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*SKIP))


def read(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return None


def numbers(blob):
    return [float(x) for x in NUM.findall(blob.decode('utf-8', 'replace'))]


def same(a, b, rel):
    """'identical', 'same numbers' or a description of the first difference."""
    if a == b:
        return 'identical'
    if b'\0' in a[:4096] or b'\0' in b[:4096]:
        return 'binary files differ'
    x, y = numbers(a), numbers(b)
    if len(x) != len(y):
        return '%d numbers before, %d now' % (len(x), len(y))
    off = [(p, q) for p, q in zip(x, y) if abs(p - q) > rel * max(abs(p), abs(q), 1e-300)]
    if off:
        return '%d of %d numbers differ, first %r -> %r' % (len(off), len(x), off[0][0], off[0][1])
    return 'same numbers'


def alter(blob, seed=7):
    """Scale every non-integer number by 0.7..1.3; if there is none, shift the integers."""
    rnd, text = random.Random(seed), blob.decode('utf-8', 'replace')
    real = any('.' in m or 'e' in m.lower() for m in NUM.findall(text))

    def change(m):
        s = m.group(0)
        if '.' in s or 'e' in s.lower():
            return repr(float(s) * rnd.uniform(0.7, 1.3) + (0.1 if float(s) == 0 else 0))
        return s if real else str(int(s) + rnd.randint(1, 9))
    return NUM.sub(change, text).encode()


def run(root, outs, cmd, timeout, prepare=None):
    with tempfile.TemporaryDirectory(prefix='ferule-') as tmp:
        copy(root, tmp)
        for o in outs:
            if os.path.exists(os.path.join(tmp, o)):
                os.remove(os.path.join(tmp, o))
        if prepare:
            prepare(tmp)
        env = dict(os.environ, PWD=tmp)
        p = subprocess.Popen(cmd, cwd=tmp, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=not system.WINDOWS, **system.QUIET)
        try:
            text = p.communicate(timeout=timeout)[0]
            code, tail = p.returncode, text.decode('utf-8', 'replace').strip().splitlines()[-1:]
        except subprocess.TimeoutExpired:
            if system.WINDOWS:                 # the shell and everything it started
                subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            code, tail = 'timeout', []
        return code, (tail or [''])[0][:160], {o: read(os.path.join(tmp, o)) for o in outs}


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--out', action='append', required=True, help='result file, relative to the project')
    a.add_argument('--in', dest='inp', action='append', default=[], help='input file, relative to the project')
    a.add_argument('--root', default='.')
    a.add_argument('--rel', type=float, default=1e-9, help='relative tolerance (default 1e-9)')
    a.add_argument('--timeout', type=float, default=600)
    a.add_argument('cmd', nargs=argparse.REMAINDER)
    v = a.parse_args()
    cmd = v.cmd[1:] if v.cmd[:1] == ['--'] else v.cmd
    if not cmd:
        a.error('give the command after --')
    root, bad = os.path.abspath(v.root), 0
    for p in v.out + v.inp:
        if os.path.isabs(p) or p.startswith('..') or not os.path.isfile(os.path.join(root, p)):
            a.error('not a file inside the project: ' + p)

    def say(ok, test, what, why):
        nonlocal bad
        bad += ok is False
        print('%-7s %-8s %-28s %s' % ({True: 'ok', False: 'CAUGHT', None: 'unsure'}[ok], test, what, why))

    code, tail, base = run(root, v.out, cmd, v.timeout)
    for o in v.out:
        have = read(os.path.join(root, o))
        if code == 'timeout':
            say(None, 'rerun', o, 'not finished after %g s, raise --timeout' % v.timeout)
        elif base[o] is None:
            say(False, 'rerun', o, 'the command does not produce this file (exit %s) %s' % (code, tail))
        else:
            d = same(have, base[o], v.rel)
            say(d in ('identical', 'same numbers'), 'rerun', o, d)
    if code != 0 or any(b is None for b in base.values()):
        return 1 if bad else 2
    _, _, again = run(root, v.out, cmd, v.timeout)
    noisy = {o for o in v.out if again[o] is None or same(base[o], again[o], v.rel) not in ('identical', 'same numbers')}
    for i in v.inp:
        full = lambda t: os.path.join(t, i)
        blob = read(os.path.join(root, i))
        if b'\0' in blob[:4096] or not numbers(blob):
            say(None, 'altered', i, 'no plain-text numbers to alter')
        else:
            def change(t):
                with open(full(t), 'wb') as f:
                    f.write(alter(blob))
            code, tail, got = run(root, v.out, cmd, v.timeout, change)
            if code != 0:
                say(None, 'altered', i, 'command failed on altered input: ' + tail)
            else:
                still = [o for o in v.out if got[o] is not None and same(base[o], got[o], v.rel) in ('identical', 'same numbers')]
                if still and len(still) == len(v.out):
                    say(False, 'altered', i, 'every number in it changed, the output did not')
                elif noisy:
                    say(None, 'altered', i, 'output differs, but it differs between plain reruns too')
                else:
                    say(True, 'altered', i, 'output follows the input')
        code, tail, got = run(root, v.out, cmd, v.timeout, lambda t: os.remove(full(t)))
        made = [o for o in v.out if got[o] and numbers(got[o])]
        if made and code == 0:
            say(False, 'missing', i, 'input removed, still exit 0 with numbers in ' + ', '.join(made))
        elif made:
            say(None, 'missing', i, 'exit %s, but numbers were written to %s' % (code, ', '.join(made)))
        else:
            say(True, 'missing', i, 'fails without it (exit %s)' % code)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
