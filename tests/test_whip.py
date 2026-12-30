import json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts'))
import whip


class Whip(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, body in (('a', json.dumps({'hits': [
                {'n': 1, 'time': '2026-01-01 10:00:00', 'rule': 'lost-work', 'what': 'x', 'released': False},
                {'n': 2, 'time': '2026-01-01 12:00:00', 'rule': 'raw-data', 'what': 'y', 'released': True}]})),
                ('b', json.dumps({'hits': [{'n': 1, 'time': '2026-01-01 11:00:00', 'rule': 'vanished', 'what': 'z', 'released': False}]})),
                ('broken', '{"hits": [')):
            os.makedirs(os.path.join(self.tmp.name, 'sessions', name))
            with open(os.path.join(self.tmp.name, 'sessions', name, 'state.json'), 'w') as f:
                f.write(body)
        old = os.environ.get('CLAUDE_PLUGIN_DATA')
        os.environ['CLAUDE_PLUGIN_DATA'] = self.tmp.name
        self.addCleanup(lambda: os.environ.pop('CLAUDE_PLUGIN_DATA') if old is None else os.environ.update(CLAUDE_PLUGIN_DATA=old))

    def test_hits(self):
        self.assertEqual([h['id'] for h in whip.hits()], ['b:1', 'a:1'])

    def test_server(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), whip.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:%d/' % server.server_address[1]
        with urllib.request.urlopen(url + 'api/hits') as r:
            self.assertEqual(len(json.load(r)), 2)
        with urllib.request.urlopen(url) as r:
            self.assertIn(b'whip.js', r.read())
        for bad in ('../scripts/whip.py', '%2e%2e/scripts/whip.py'):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(url + bad)
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(url + 'api/hits', headers={'Host': 'evil.example'}))
        self.assertEqual(e.exception.code, 403)
        e.exception.close()

    def test_every_rule_has_a_name(self):
        import store
        with open(os.path.join(whip.WEB, 'whip.js'), encoding='utf-8') as f:
            js = f.read()
        for rule in store.RULES:
            self.assertEqual(js.count("'%s': " % rule), 4, rule)       # name and confession, in two languages


if __name__ == '__main__':
    unittest.main()
