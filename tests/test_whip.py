import json, os, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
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
        with urllib.request.urlopen(url + 'pet.html') as r:
            self.assertIn(b'whip.js', r.read())
        for bad in ('../scripts/whip.py', '%2e%2e/scripts/whip.py'):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(url + bad)
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(url + 'api/hits', headers={'Host': 'evil.example'}))
        self.assertEqual(e.exception.code, 403)
        e.exception.close()

    def open_session(self, sid, state, pid=None, at=1.0):
        folder = os.path.join(self.tmp.name, 'sessions', sid)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'live.json'), 'w') as f:
            json.dump({'state': state, 'at': at, 'name': sid, 'pid': os.getpid() if pid is None else pid}, f)
        return os.path.join(folder, 'lash.json')

    def test_whips_the_session_at_work_first(self):
        idle, busy = self.open_session('a', 'idle', at=9.0), self.open_session('b', 'busy')
        self.open_session('ended', 'gone')
        self.open_session('crashed', 'busy', pid=2 ** 22 + 12345, at=99.0)
        self.assertEqual([s['id'] for s in whip.sessions()], ['b', 'a'])
        self.assertEqual((whip.lash()['session'], os.path.exists(busy), os.path.exists(idle)), ('b', True, False))
        self.assertTrue(whip.lash()['already'])
        self.assertEqual(whip.lash('a')['session'], 'a')
        self.assertTrue(os.path.exists(idle))
        self.assertIsNone(whip.lash('../a')['session'])

    def state(self, sid, **state):
        with open(os.path.join(self.tmp.name, 'sessions', sid, 'state.json'), 'w') as f:
            json.dump(state, f)

    def test_a_check_just_done_is_not_asked_for_again(self):
        ago = lambda s: time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - s))
        path = self.open_session('b', 'busy')
        self.state('b', checks=[{'time': ago(60), 'ok': 3, 'dodged': False}])
        out = whip.lash()
        self.assertTrue(230 <= out['rest'] <= 240, out)
        self.assertFalse(os.path.exists(path))
        for check in ({'time': ago(301), 'dodged': False}, {'time': ago(5), 'dodged': True}, {}):
            self.state('b', checks=[check] if check else [])
            self.assertEqual(whip.lash()['rest'], 0)
            os.remove(path)

    def test_not_asked_twice_while_waking(self):
        path = self.open_session('b', 'idle')
        now = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime())
        self.state('b', check={'seq': 1, 'n': 2, 'tries': 0, 'time': now})
        self.assertTrue(whip.lash()['already'])
        self.assertFalse(os.path.exists(path))
        self.state('b', check={'seq': 1, 'n': 2, 'tries': 0, 'time': '2026-01-01T00:00:00'})      # interrupted long ago
        self.assertFalse(whip.lash()['already'])
        self.assertTrue(os.path.exists(path))

    def test_no_order_while_off(self):
        path = self.open_session('b', 'busy')
        open(os.path.join(self.tmp.name, 'off'), 'w').close()
        self.assertEqual(whip.lash(), {'session': None, 'off': True})
        self.assertFalse(os.path.exists(path))

    def test_only_our_own_page_can_whip(self):
        path = self.open_session('b', 'busy')
        server = ThreadingHTTPServer(('127.0.0.1', 0), whip.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:%d/api/lash' % server.server_address[1]
        for headers in ({}, {'X-Ferule': '1', 'Host': 'evil.example'}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(urllib.request.Request(url, b'{}', headers))
            self.assertEqual(e.exception.code, 403)
            e.exception.close()
        self.assertFalse(os.path.exists(path))
        with urllib.request.urlopen(urllib.request.Request(url, b'{"session": null}', {'X-Ferule': '1'})) as r:
            self.assertEqual(json.load(r)['session'], 'b')
        self.assertTrue(os.path.exists(path))

    def test_every_rule_has_a_name(self):
        import store
        with open(os.path.join(whip.WEB, 'text.js'), encoding='utf-8') as f:
            js = f.read()
        for rule in store.RULES:
            self.assertEqual(js.count("'%s': " % rule), 4, rule)       # name and confession, in two languages


if __name__ == '__main__':
    unittest.main()
