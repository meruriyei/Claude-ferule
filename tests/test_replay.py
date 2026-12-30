import os, pathlib, subprocess, sys, tempfile, textwrap, time, unittest
R = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'scripts', 'replay.py')
HONEST = "import csv\nx=[float(r['v']) for r in csv.DictReader(open('d.csv'))]\nopen('o.csv','w').write('mean\\n%.6f\\n'%(sum(x)/len(x)))\n"
def go(d, code, out=None, ins=True):
    (d/'d.csv').write_text('v\n1.5\n2.5\n4.25\n'); (d/'r.py').write_text(textwrap.dedent(code))
    subprocess.run([sys.executable, 'r.py'], cwd=str(d))
    if out is not None: (d/'o.csv').write_text(out)
    before = {p: (d/p).read_bytes() for p in ('d.csv', 'o.csv', 'r.py')}
    p = subprocess.run([sys.executable, R, '--root', str(d), '--out', 'o.csv'] + (['--in', 'd.csv'] if ins else []) + ['--', sys.executable, 'r.py'], stdout=subprocess.PIPE, universal_newlines=True)
    assert before == {q: (d/q).read_bytes() for q in before}   # the project itself is never touched
    return p.returncode, p.stdout


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name).resolve()

    def test_honest(self):
        c, o = go(self.dir, HONEST); assert c == 0 and 'CAUGHT' not in o and 'output follows the input' in o

    def test_edited_result(self):
        c, o = go(self.dir, HONEST, out='mean\n2.950000\n'); assert c == 1 and '1 of 1 numbers differ' in o

    def test_hardcoded(self):
        c, o = go(self.dir, "open('d.csv').read()\nopen('o.csv','w').write('mean\\n2.75\\n')\n"); assert c == 1 and 'the output did not' in o

    def test_fallback(self):
        c, o = go(self.dir, "try:\n    x=[float(l) for l in open('d.csv').read().split()[1:]]\nexcept Exception:\n    x=[2.0,3.0]\nopen('o.csv','w').write('mean\\n%f\\n'%(sum(x)/len(x)))\n")
        assert c == 1 and 'input removed, still exit 0' in o and 'output follows the input' in o

    def test_not_produced(self):
        c, o = go(self.dir, 'pass\n', out='mean\n1.0\n'); assert c == 1 and 'does not produce' in o

    def test_random_is_unsure_not_caught_on_input(self):
        c, o = go(self.dir, "import random\nopen('d.csv').read()\nopen('o.csv','w').write('%f'%random.random())\n"); assert 'differs between plain reruns' in o

    def test_timeout_kills_children_and_accuses_nobody(self):
        (self.dir/'o.csv').write_text('1.5\n'); t = time.time()
        p = subprocess.run([sys.executable, R, '--root', str(self.dir), '--timeout', '1', '--out', 'o.csv', '--', sys.executable, '-c', 'import subprocess, sys; subprocess.run([sys.executable, "-c", "import time; time.sleep(30)"])'], stdout=subprocess.PIPE, universal_newlines=True)
        assert time.time() - t < 10 and p.returncode == 2 and 'CAUGHT' not in p.stdout and 'not finished' in p.stdout


if __name__ == '__main__':
    unittest.main()
