#!/usr/bin/env python3
"""The test of the runner itself: python3 mutants_lib.test.py [path of mutants_lib.py]

Every case is a tiny script with a tiny test in a temporary folder, and what the runner says about it."""
import atexit
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
path = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, 'mutants_lib.py')
spec = importlib.util.spec_from_file_location('mutants_lib', path)
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)
WORK = tempfile.mkdtemp(prefix='mutants-test-')
atexit.register(shutil.rmtree, WORK, True)
failed = 0


def ok(name, test):
    global failed
    try:
        good = bool(test())
    except Exception as e:
        good = False
        print(f'     {type(e).__name__}: {e}')
    failed += not good
    print(('ok   ' if good else 'FAIL ') + name)


SCRIPT = 'def f(x):\n    return x + 1\n\n\ndef g(x):\n    return x * 2\n'
HEAD = ('import importlib.util, os, sys, time\n'
        's = importlib.util.spec_from_file_location("m", os.path.abspath(sys.argv[1]))\n'
        'm = importlib.util.module_from_spec(s)\n'
        's.loader.exec_module(m)\n'
        'bad = 0\n'
        'def ok(name, good):\n'
        '    global bad\n'
        '    bad += not good\n'
        '    print(("ok   " if good else "FAIL ") + name, flush=True)\n')
TEST = HEAD + 'ok("one more", m.f(1) == 2)\nok("twice", m.g(4) == 8)\nsys.exit(1 if bad else 0)\n'
count = 0


def run(mutants, *args, script=SCRIPT, test=TEST, timeout=60, env=None):
    """A folder of its own, one run of the runner in it: its status, what it printed, what's left in the folder."""
    global count
    count += 1
    d = os.path.join(WORK, str(count))
    os.makedirs(d)
    for name, text in (('s.py', script), ('s.test.py', test)):
        with open(os.path.join(d, name), 'w', encoding='utf-8', newline='') as f:
            f.write(text)
    out = io.StringIO()
    before = dict(os.environ)
    os.environ.pop('MUT_PY', None)
    os.environ.update(env or {})
    try:
        with contextlib.redirect_stdout(out):
            status = L.main('s.py', 's.test.py', mutants, folder=d, args=list(args), timeout=timeout)
    except Exception as e:      # a broken runner may end in an error: that fails its check, not the whole test
        status = type(e).__name__
    finally:
        os.environ.clear()
        os.environ.update(before)
    with open(os.path.join(d, 's.py'), encoding='utf-8', newline='') as f:
        same = f.read() == script
    left = sorted(n for n in os.listdir(d) if n not in ('s.py', 's.test.py', '__pycache__'))
    return status, out.getvalue(), same, left


PLUS = ('plus', 'x + 1', 'x + 2', 'one more')
TIMES = ('times', 'x * 2', 'x * 3', 'twice')

st, out, same, left = run([PLUS, TIMES])
ok('a break that the right check notices is killed', lambda: 'killed   plus ("one more"; 1 failed in all)' in out)
ok('all killed: status 0 and the totals', lambda: st == 0 and out.endswith('== 2 killed, 0 survived, 0 broken\n'))
ok('the script itself is never touched', lambda: same)
ok('nothing is left behind', lambda: left == [])

st, out, _, _ = run([('plus', 'x + 1', '1 + x', 'one more')])
ok('a break that changes nothing survives', lambda: st == 1 and 'SURVIVED plus' in out and '== 0 killed, 1 survived, 0 broken' in out)
st, out, _, _ = run([('plus', 'x + 1', 'x + 2', 'twice')])
ok('another check failing does not count', lambda: st == 1 and 'SURVIVED plus ("twice" did not fail; 1 others did)' in out)
st, out, _, _ = run([('gone', 'x + 7', 'x', 'one more')])
ok('a pattern that is not there is broken', lambda: st == 1 and 'BROKEN   gone (the pattern occurs 0 times)' in out)
st, out, _, _ = run([('many', 'return x', 'return 1', 'one more')])
ok('a pattern that is there twice is broken', lambda: st == 1 and 'BROKEN   many (the pattern occurs 2 times)' in out)
st, out, _, _ = run([('plus', 'x + 1', 'x + 2', 'one mroe')])
ok('a check nobody has is broken', lambda: st == 1 and 'BROKEN   plus (no check is named "one mroe")' in out)

STOPS = HEAD + 'ok("one more", m.f(1) == 2)\nif bad: sys.exit(1)\nok("twice", m.g(4) == 8)\nsys.exit(1 if bad else 0)\n'
st, out, _, _ = run([PLUS], test=STOPS)
ok('noticed, but the test stopped early: incomplete', lambda: st == 1 and 'INCOMPLETE plus ("one more" failed, but 1 of 2 checks ran)' in out)
st, out, _, _ = run([('dies', 'x + 1', 'x + [1]', 'twice')])
ok('the test died before the check: no verdict', lambda: st == 1 and 'NO VERDICT dies (0 of 2 checks ran, status 1)' in out)
st, out, _, _ = run([('sleeps', 'x + 1', '__import__("time").sleep(60) or 2', 'one more')], timeout=5)
ok('a test that never ends is hung', lambda: st == 1 and 'HUNG     sleeps (not finished after 5 s)' in out)

st, out, _, _ = run([PLUS], script=SCRIPT.replace('x + 1', 'x + 3'))
ok('a test that fails without a change ends the run', lambda: st == 1 and 'THE TEST FAILS WITHOUT ANY CHANGE' in out and 'FAIL one more' in out and 'killed' not in out)
st, out, _, _ = run([PLUS], test='import sys\nsys.exit(0)\n')
ok('a test without a single check ends the run', lambda: st == 1 and 'THE TEST FAILS WITHOUT ANY CHANGE' in out)
st, out, _, _ = run([PLUS], test=TEST.replace('"twice"', '"one more"'))
ok('two checks with one name end the run', lambda: st == 1 and 'TWO CHECKS WITH ONE NAME' in out and 'killed' not in out)
st, out, _, _ = run([PLUS, PLUS])
ok('two mutants with one name end the run', lambda: st == 1 and 'TWO MUTANTS WITH ONE NAME' in out)

st, out, _, _ = run([PLUS, TIMES], 'times')
ok('with a name only that one runs', lambda: st == 0 and '== 1 killed' in out and 'plus' not in out)
st, out, _, _ = run([PLUS, TIMES], 'tmies')
ok('a name nobody has is said, not skipped', lambda: st == 1 and 'NO SUCH MUTANT: tmies' in out)
st, out, _, _ = run([PLUS, ('gone', 'x + 7', 'x', 'one more')], '--static')
ok('static looks at the patterns and runs nothing', lambda: st == 1 and 'ready    plus' in out and 'BROKEN   gone' in out and 'the test passes' not in out)
st, out, _, _ = run([PLUS, TIMES], '-j', '2', '--static')
ok('static with nothing broken: status 0', lambda: st == 0 and '== 2 ready, 0 broken' in out)

st, out, _, _ = run([('two-lines', 'def f(x):\n    return x + 1', 'def f(x):\n    return x', 'one more')], script=SCRIPT.replace('\n', '\r\n'))
ok('a pattern over two lines fits a script with Windows line ends', lambda: st == 0 and '== 1 killed' in out)

# The same length, one right after the other: with bytecode on, the second would run as the first one.
SAME = [(f'n{i}', 'x + 1', f'x + {i}', 'one more') for i in (2, 3, 4)] + [('right', 'x + 1', '1 + x', 'one more')]
st, out, _, _ = run(SAME, '-j', '4')
ok('each one runs its own code', lambda: '== 3 killed, 1 survived, 0 broken' in out and 'SURVIVED right' in out)

OWN = {'MUT_PY': f'"{sys.executable}" -B'.replace('\\', '/')}
st, out, _, left = run([PLUS, TIMES], env=OWN)
ok('a command of your own runs the test, and its folder goes afterwards', lambda: st == 0 and '== 2 killed' in out and left == [])
SAW = HEAD + 'print("path", sys.argv[1])\nok("one more", m.f(1) == 2 and not os.path.isabs(sys.argv[1]))\nsys.exit(1 if bad else 0)\n'
st, out, _, _ = run([('same', 'x + 1', '1 + x', 'one more')], test=SAW, env=OWN)
ok('with a command of your own the path is relative', lambda: 'SURVIVED same' in out)
sys.exit(1 if failed else 0)
