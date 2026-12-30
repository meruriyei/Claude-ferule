#!/usr/bin/env python3
"""Open the desk: every rule Claude breaks is pinned to the wall, and there is a whip. A lash makes the session check itself.

    whip.py [--port N] [--no-open]
"""
import argparse, glob, json, os, re, sys, threading, time, webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import selfcheck

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')


def data_dirs():
    own = os.environ.get('CLAUDE_PLUGIN_DATA')
    home = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    return [own] if own else glob.glob(os.path.join(home, 'plugins', 'data', 'ferule*'))


def load(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def states(name='state.json'):
    for base in data_dirs():
        for path in glob.glob(os.path.join(glob.escape(base), 'sessions', '*', name)):
            state = load(path)
            if isinstance(state, dict):
                yield os.path.basename(os.path.dirname(path)), os.path.dirname(path), state


def alive(pid):
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def title(path):
    """The name the session goes by in the app, read when shown and stored nowhere."""
    try:
        with open(path, 'rb') as f:
            f.seek(max(0, os.path.getsize(path) - (1 << 20)))
            found = re.findall(r'"(?:customTitle|aiTitle)":("(?:[^"\\\\]|\\\\.)*")', f.read().decode('utf-8', 'replace'))
        return json.loads(found[-1])[:40] if found else ''
    except (OSError, TypeError, ValueError):
        return ''


def sessions():
    """Sessions that are open now, the one to whip first: at work before idle, then the latest."""
    found = []
    for sid, folder, now in states('live.json'):
        if now.get('state') not in ('busy', 'idle') or not (alive(now['pid']) if now.get('pid') else time.time() - now.get('at', 0) < 7200):
            continue
        state = load(os.path.join(folder, 'state.json')) or {}
        owed, last = state.get('check'), (state.get('checks') or [None])[-1]
        checking = os.path.exists(os.path.join(folder, 'lash.json')) or bool(owed) and now['state'] == 'busy'
        found.append({'id': sid, 'title': title(state.get('transcript')) or now.get('name', ''), 'busy': now['state'] == 'busy',
                      'at': now.get('at', 0), 'checking': checking, 'points': owed['n'] if owed else 0, 'last': last, 'folder': folder})
    return sorted(found, key=lambda s: (s['busy'], s['at']), reverse=True)


def lash(sid=None):
    """Whip one session, the first by default. A session already checking itself is not asked twice."""
    for s in sessions():
        if not sid or s['id'] == sid:
            if not s['checking']:
                selfcheck.ask(s['folder'])
            return {'session': s['id'], 'title': s['title'], 'already': s['checking']}
    return {'session': None}


def hits(limit=200):
    """What ferule stopped, newest first, over all sessions. Released hits are not offences."""
    found = []
    for session, _, state in states():
        found += [{'id': '%s:%d' % (session, h['n']), 'time': h['time'], 'rule': h['rule'], 'what': str(h['what'])[:120]}
                  for h in state.get('hits', []) if not h.get('released')]
    return sorted(found, key=lambda h: h['time'], reverse=True)[:limit]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def ours(self):
        if re.fullmatch(r'(localhost|127\.0\.0\.1)(:\d+)?', self.headers.get('Host') or ''):
            return True
        self.send_error(403)     # another site pointing its name at this machine
        return False

    def answer(self, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.ours():
            return None
        path = self.path.split('?')[0]
        if path == '/api/hits':
            return self.answer(hits())
        if path == '/api/sessions':
            return self.answer([{k: v for k, v in s.items() if k != 'folder'} for s in sessions()])
        return super().do_GET()

    def do_POST(self):
        if not self.ours():
            return None
        if self.path != '/api/lash' or self.headers.get('X-Ferule') != '1':     # a page elsewhere cannot send this header here
            return self.send_error(403)
        try:
            size = int(self.headers.get('Content-Length') or 0)
            given = json.loads(self.rfile.read(min(size, 4096)) or b'{}')
            return self.answer(lash(given.get('session')))
        except (ValueError, AttributeError):
            return self.send_error(400)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, *a):
        pass


def serve(port):
    try:
        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    except OSError:
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    return server, 'http://127.0.0.1:%d/' % server.server_address[1]


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--port', type=int, default=8377)
    a.add_argument('--no-open', action='store_true')
    v = a.parse_args()
    server, url = serve(v.port)
    print(url, flush=True)
    if not v.no_open:
        threading.Timer(.3, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
