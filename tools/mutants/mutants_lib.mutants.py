#!/usr/bin/env python3
"""The runner, broken on purpose by itself: python3 mutants_lib.mutants.py [-j N] [name...] [--static]"""
import sys

from mutants_lib import main

MUTANTS = [
    ('any-failure-counts', "if f'FAIL {check}' not in fails:", 'if not fails:', 'another check failing does not count'),
    ('survivor-is-fine', "return 'survived', f'SURVIVED", "return 'killed', f'SURVIVED", 'a break that changes nothing survives'),
    ('pattern-any-count', "if src.count(old) != 1:\n            return 'broken'", "if src.count(old) < 1:\n            return 'broken'",
     'a pattern that is there twice is broken'),
    ('pattern-gone-is-fine', "if src.count(old) != 1:\n            return 'broken'", "if src.count(old) > 1:\n            return 'broken'",
     'a pattern that is not there is broken'),
    ('check-name-not-looked-at', 'if check not in passed:', 'if not check:', 'a check nobody has is broken'),
    ('early-stop-is-a-kill', "        if short:\n            return 'survived', f'INCOMPLETE", "        if False:\n            return 'survived', f'INCOMPLETE",
     'noticed, but the test stopped early: incomplete'),
    ('silence-is-a-survivor', "            if short:\n                return 'survived', f'NO VERDICT", "            if False:\n                return 'survived', f'NO VERDICT",
     'the test died before the check: no verdict'),
    ('hung-not-said', "return 'survived', f'HUNG", "return 'killed', f'hung", 'a test that never ends is hung'),
    ('failing-baseline-goes-on', "if rc != 0 or not base or any(line.startswith('FAIL') for line in base):", 'if not base:',
     'a test that fails without a change ends the run'),
    ('empty-baseline-goes-on', 'if rc != 0 or not base or any(', 'if rc != 0 or any(', 'a test without a single check ends the run'),
    ('twin-checks-go-on', 'if len(set(passed)) != len(passed):', 'if False:', 'two checks with one name end the run'),
    ('twin-mutants-go-on', 'if len(set(names)) != len(names):', 'if False:', 'two mutants with one name end the run'),
    ('name-ignored', 'if not only or n in only]', 'if True]', 'with a name only that one runs'),
    ('wrong-name-skipped', '    if unknown:', '    if False:', 'a name nobody has is said, not skipped'),
    ('static-runs', '    if static:', '    if False:', 'static looks at the patterns and runs nothing'),
    ('static-always-bad', 'return 1 if bad else 0', 'return 1', 'static with nothing broken: status 0'),
    ('line-ends-as-they-are', "crlf = '\\r\\n' in src", 'crlf = False', 'a pattern over two lines fits a script with Windows line ends'),
    ('one-file-for-all', "d = os.path.join(work, re.sub(r'[^A-Za-z0-9_.-]', '_', name))\n        os.makedirs(d)",
     "d = os.path.join(work, 'x')\n        os.makedirs(d, exist_ok=True)", 'each one runs its own code'),
    ('folder-stays', 'shutil.rmtree(work, ignore_errors=True)', 'pass', 'a command of your own runs the test, and its folder goes afterwards'),
    ('path-absolute', 'os.path.relpath(path, folder) if remote else path', 'path', 'with a command of your own the path is relative'),
    ('writes-to-the-script', 'path = os.path.join(d, os.path.basename(script))', 'path = os.path.join(folder, script)', 'the script itself is never touched'),
    ('status-by-survivors-missing', "return 0 if tally['killed'] == len(mutants) else 1", 'return 0', 'a break that changes nothing survives'),
    ('no-totals', "print(f\"== {tally['killed']} killed", "print(f\"-- {tally['killed']} killed", 'all killed: status 0 and the totals'),
]

if __name__ == '__main__':
    sys.exit(main('mutants_lib.py', 'mutants_lib.test.py', MUTANTS))
