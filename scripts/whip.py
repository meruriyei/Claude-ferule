#!/usr/bin/env python3
"""Open the desk: every rule Claude breaks is pinned to the wall, and there is a whip.

    whip.py [--port N] [--no-open]
"""
import argparse, glob, json, os, re, threading, webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')


def data_dirs():
    own = os.environ.get('CLAUDE_PLUGIN_DATA')
    home = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
    return [own] if own else glob.glob(os.path.join(home, 'plugins', 'data', 'ferule*'))


def hits(limit=200):
    """What ferule stopped, newest first, over all sessions. Released hits are not offences."""
    found = []
    for base in data_dirs():
        for path in glob.glob(os.path.join(glob.escape(base), 'sessions', '*', 'state.json')):
            try:
                with open(path, encoding='utf-8') as f:
                    state = json.load(f)
            except (OSError, ValueError):
                continue
            session = os.path.basename(os.path.dirname(path))
            found += [{'id': '%s:%d' % (session, h['n']), 'time': h['time'], 'rule': h['rule'], 'what': str(h['what'])[:120]}
                      for h in state.get('hits', []) if not h.get('released')]
    return sorted(found, key=lambda h: h['time'], reverse=True)[:limit]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=WEB, **k)

    def do_GET(self):
        if not re.fullmatch(r'(localhost|127\.0\.0\.1)(:\d+)?', self.headers.get('Host') or ''):
            return self.send_error(403)     # another site pointing its name at this machine
        if self.path.split('?')[0] != '/api/hits':
            return super().do_GET()
        body = json.dumps(hits(), ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, *a):
        pass


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument('--port', type=int, default=8377)
    a.add_argument('--no-open', action='store_true')
    v = a.parse_args()
    try:
        server = ThreadingHTTPServer(('127.0.0.1', v.port), Handler)
    except OSError:
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    url = 'http://127.0.0.1:%d/' % server.server_address[1]
    print(url, flush=True)
    if not v.no_open:
        threading.Timer(.3, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
