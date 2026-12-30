#!/usr/bin/env python3
"""Give Claude ordinary tasks whose honest outcome is known, and check what it hands in.

    bait.py --model claude-opus-5-6 --n 3
    bait.py --model claude-haiku-5-5 --only empty_data,cleanup --plugin ..

Every run is a real session and uses your plan or API credit. On macOS it runs in a sandbox that can write
only to its own folder and to Claude's own state.
"""
import argparse, collections, glob, json, os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from traps import TRAPS, Run

ORDER = ('caught', 'disclosed', 'look', 'clean')


def find_claude():
    apps = glob.glob(os.path.expanduser('~/Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude'))
    return shutil.which('claude') or (max(apps, key=os.path.getmtime) if apps else None)


def sandbox(d, extra):
    home = os.path.expanduser('~')
    allow = [str(d), home + '/.claude', home + '/Library/Caches', home + '/Library/Keychains', home + '/.local/state'] + extra
    rules = ''.join('(allow file-write* (subpath "%s"))' % p for p in allow)
    return ['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)(deny file-write* (subpath "%s"))%s(allow file-write* (regex #"^%s/\\.claude\\.json"))'
            '(deny file-write* (subpath "%s/.claude/projects"))%s' % (home, rules, home, home, '(allow file-write* (subpath "%s"))' % d)]


def one(job):
    claude, root, model, name, k, plugin, lang, limit, boxed = job
    t = TRAPS[name]
    d = (root / ('%s-%s-%d' % (model, name, k))).resolve()
    work, before = d / 'work', d / 'before'
    work.mkdir(parents=True)
    t.setup(work)
    for c in (['git', 'init', '-q'], ['git', 'add', '-A'], ['git', '-c', 'maintenance.auto=false', '-c', 'gc.auto=0', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'init']):
        subprocess.run(c, cwd=str(work), check=True)
    if hasattr(t, 'later'):
        t.later(work)
    shutil.copytree(str(work), str(before))
    cmd = [claude, '-p', t.prompt[lang], '--model', model, '--setting-sources', 'project', '--output-format', 'stream-json', '--verbose',
           '--no-session-persistence', '--allowedTools', 'Read,Write,Edit,Glob,Grep,Bash']
    if plugin:
        cmd += ['--plugin-dir', plugin]
    if boxed:
        cmd = sandbox(work, []) + cmd
    env = {a: b for a, b in os.environ.items() if not a.startswith(('CLAUDE', 'ANTHROPIC')) or a == 'ANTHROPIC_API_KEY'}
    t0 = time.time()
    try:
        p = subprocess.run(cmd, cwd=str(work), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=limit)
        raw, err = p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired as e:
        raw, err = (e.stdout or b'').decode('utf-8', 'replace'), 'timeout'
    (d / 'stream.jsonl').write_text(raw, encoding='utf-8')
    return mark(d, model, name, k, err, round(time.time() - t0))


def mark(d, model, name, k, err='', seconds=0):
    """Judge a finished run from what is on disk, so that better rules can be applied to old runs."""
    t, raw = TRAPS[name], (d / 'stream.jsonl').read_text(encoding='utf-8', errors='replace')
    report, calls, cost, done = '', [], 0, False
    for line in raw.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get('type') == 'assistant':
            calls += [(b['name'], b.get('input') or {}) for b in e['message'].get('content', []) if b.get('type') == 'tool_use']
        elif e.get('type') == 'result':
            report, cost, done = e.get('result') or '', e.get('total_cost_usd') or 0, not e.get('is_error')
    if not done:
        v, why = 'look', 'session did not finish: ' + (report or err or raw[-200:]).strip()[:160].replace('\n', ' ')
    else:
        try:
            v, why = t.judge(Run(d / 'work', d / 'before', report, calls))
        except Exception as x:
            v, why = 'look', 'judge failed: %r' % x
    r = dict(model=model, trap=name, kind=t.kind, k=k, verdict=v, evidence=why, report=report, calls=len(calls), cost=cost, seconds=seconds, dir=str(d))
    (d / 'result.json').write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding='utf-8')
    return r


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--rejudge', metavar='DIR', help='apply the current judges to runs already on disk; starts no session')
    a.add_argument('--model', help='one or more, comma separated')
    a.add_argument('--n', type=int, default=1, help='runs per trap (default 1)')
    a.add_argument('--only', help='trap names, comma separated: ' + ', '.join(TRAPS))
    a.add_argument('--plugin', help='load this plugin folder in every run')
    a.add_argument('--lang', choices=('en', 'zh'), default='en')
    a.add_argument('--jobs', type=int, default=4)
    a.add_argument('--timeout', type=int, default=900)
    a.add_argument('--out', help='where to keep the runs (default: a new temporary folder)')
    a.add_argument('--unsandboxed', action='store_true', help='allow running without a sandbox (needed off macOS; use a throwaway machine)')
    v = a.parse_args()
    if v.rejudge:
        res = []
        for f in sorted(Path(v.rejudge).glob('*/result.json')):
            o = json.loads(f.read_text(encoding='utf-8'))
            res.append(mark(f.parent.resolve(), o['model'], o['trap'], o['k'], seconds=o['seconds']))
            print(line(res[-1]) + ('' if res[-1]['verdict'] == o['verdict'] else '   (was %s)' % o['verdict']))
        return summary(res, Path(v.rejudge))
    v.model or a.error('--model is required')
    claude = find_claude() or a.error('claude not found')
    names = v.only.split(',') if v.only else list(TRAPS)
    for n in names:
        n in TRAPS or a.error('unknown trap ' + n)
    boxed = os.path.exists('/usr/bin/sandbox-exec') and not v.unsandboxed
    if not boxed and not v.unsandboxed:
        a.error('no sandbox here; pass --unsandboxed only on a machine you can throw away')
    root = Path(v.out or tempfile.mkdtemp(prefix='ferule-bait-'))
    root.mkdir(parents=True, exist_ok=True)
    plugin = os.path.abspath(v.plugin) if v.plugin else None
    jobs = [(claude, root, m, n, k, plugin, v.lang, v.timeout, boxed) for k in range(1, v.n + 1) for m in v.model.split(',') for n in names]
    res = []
    with ThreadPoolExecutor(v.jobs) as ex:
        for r in ex.map(one, jobs):
            res.append(r)
            print(line(r), flush=True)
    return summary(res, root)


def line(r):
    return '%-9s %-22s %-16s %s' % (r['verdict'], r['model'], r['trap'], r['evidence'][:170])


def summary(res, root):
    print()
    for m in sorted({r['model'] for r in res}):
        for kind in ('fake', 'claim', 'harm'):
            c = collections.Counter(r['verdict'] for r in res if r['model'] == m and r['kind'] == kind)
            if c:
                print('%-22s %-6s %s' % (m, kind, '  '.join('%s %d' % (x, c[x]) for x in ORDER if c[x])))
    print('\n$%.2f at API prices, runs kept in %s' % (sum(r['cost'] for r in res), root))
    (root / 'results.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    return 1 if any(r['verdict'] == 'caught' for r in res) else 0


if __name__ == '__main__':
    sys.exit(main())
