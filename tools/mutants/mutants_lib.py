#!/usr/bin/env python3
"""Breaks a script on purpose, one small change at a time, and checks that its test notices.

A break ("mutant") is a tuple: (name, pattern, replacement, check). The pattern has to occur exactly once in the
script. The mutant counts as killed only when the check of exactly that name fails against the broken copy. A failure
somewhere else doesn't count.

    from mutants_lib import main
    sys.exit(main('greet.py', 'greet.test.py', MUTANTS))

    python3 greet.mutants.py [-j N] [name...]    N at once; with names, only those
    python3 greet.mutants.py --static            runs nothing, only looks whether each pattern occurs once

The test gets the path of the script as its first argument. It prints one line per check, "ok   NAME" or "FAIL NAME",
and ends with a status other than 0 when one failed. Every name is there once.

What it says about each one:
    killed       the check failed and the test ran to its end
    SURVIVED     the check still passes: the test has a hole
    BROKEN       the pattern doesn't occur exactly once, or no check has that name
    INCOMPLETE   the check failed, but the test stopped early
    NO VERDICT   the test stopped before it got there
    HUNG         the test didn't finish in time

Only "killed" is good. Look for the last line, "== N killed, N survived, N broken". Without it the run was cut off.

Tests can be Python (.py), Node (.mjs), shell (.sh) or PHP (.php). To run one of them another way, in a container for
example, set MUT_PY, MUT_NODE, MUT_BASH or MUT_PHP to the command. The broken copies are then made in a folder beside
the test, and the test gets its path relative to that.
"""
import concurrent.futures
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

TIMEOUT = 1800
KINDS = {'.py': 'MUT_PY', '.mjs': 'MUT_NODE', '.sh': 'MUT_BASH', '.php': 'MUT_PHP'}


def _kind(test):
    return os.path.splitext(test)[1]


def _command(folder, test):
    own = os.environ.get(KINDS.get(_kind(test), ''), '')
    if own:
        return shlex.split(own) + [test]
    path = os.path.join(folder, test)
    # -B: no bytecode. Python takes a cached .pyc when size and second match, so two mutants could run as one.
    return {'.mjs': ['node'], '.sh': ['bash'], '.php': ['php']}.get(_kind(test), [sys.executable, '-B']) + [path]


def _run(folder, test, script_arg, timeout):
    try:
        p = subprocess.run(_command(folder, test) + [script_arg], cwd=folder, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout)
        return p.returncode, p.stdout + p.stderr
    except subprocess.TimeoutExpired:
        return None, ''


def _checks(out):
    return [line for line in out.splitlines() if line.startswith('ok   ') or line.startswith('FAIL ')]


def _static(mutants, src):
    bad = 0
    for name, old, _, _ in mutants:
        n = src.count(old)
        if n != 1:
            bad += 1
            print(f'BROKEN   {name} (the pattern occurs {n} times)')
        else:
            print(f'ready    {name}')
    print(f'== {len(mutants) - bad} ready, {bad} broken (static: nothing ran)')
    return 1 if bad else 0


def main(script, test, mutants, folder=None, args=None, timeout=TIMEOUT):
    """script and test: names relative to folder, which is where the calling file is unless you say otherwise."""
    folder = os.path.abspath(folder or os.path.dirname(os.path.abspath(sys.argv[0])))
    args = list(sys.argv[1:] if args is None else args)
    jobs = 1
    if len(args) >= 2 and args[0] == '-j':
        jobs, args = int(args[1]), args[2:]
    static = '--static' in args
    only = {a for a in args if a != '--static'}
    with open(os.path.join(folder, script), encoding='utf-8', newline='') as f:
        src = f.read()
    crlf = '\r\n' in src

    def adapt(s):
        return s.replace('\r\n', '\n').replace('\n', '\r\n') if crlf else s

    unknown = only - {m[0] for m in mutants}
    if unknown:
        print('NO SUCH MUTANT: ' + ', '.join(sorted(unknown)))
        return 1
    mutants = [(n, adapt(old), adapt(new), check) for n, old, new, check in mutants if not only or n in only]
    names = [m[0] for m in mutants]
    if len(set(names)) != len(names):
        print('TWO MUTANTS WITH ONE NAME')
        return 1
    if static:
        return _static(mutants, src)

    rc, out = _run(folder, test, script, timeout)
    base = _checks(out)
    if rc != 0 or not base or any(line.startswith('FAIL') for line in base):
        print('THE TEST FAILS WITHOUT ANY CHANGE: fix that first')
        print('\n'.join(line for line in out.splitlines() if line.startswith('FAIL')) or out[-3000:])
        return 1
    passed = [line[5:] for line in base]
    if len(set(passed)) != len(passed):
        print('TWO CHECKS WITH ONE NAME: a kill could be credited to the wrong one')
        return 1
    print(f'the test passes as it is ({len(base)} checks)')
    remote = bool(os.environ.get(KINDS.get(_kind(test), ''), ''))
    work = tempfile.mkdtemp(prefix='.mutants-', dir=folder) if remote else tempfile.mkdtemp(prefix='mutants-')

    def one(mutant):
        name, old, new, check = mutant
        if check not in passed:
            return 'broken', f'BROKEN   {name} (no check is named "{check}")'
        if src.count(old) != 1:
            return 'broken', f'BROKEN   {name} (the pattern occurs {src.count(old)} times)'
        d = os.path.join(work, re.sub(r'[^A-Za-z0-9_.-]', '_', name))
        os.makedirs(d)
        path = os.path.join(d, os.path.basename(script))
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write(src.replace(old, new))
        rc, out = _run(folder, test, os.path.relpath(path, folder) if remote else path, timeout)
        if rc is None:
            return 'survived', f'HUNG     {name} (not finished after {timeout} s)'
        checks = _checks(out)
        fails = [line for line in checks if line.startswith('FAIL')]
        short = len(checks) < len(base)
        if f'FAIL {check}' not in fails:
            if short:
                return 'survived', f'NO VERDICT {name} ({len(checks)} of {len(base)} checks ran, status {rc})'
            return 'survived', f'SURVIVED {name} ("{check}" did not fail; {len(fails)} others did)'
        if short:
            return 'survived', f'INCOMPLETE {name} ("{check}" failed, but {len(checks)} of {len(base)} checks ran)'
        return 'killed', f'killed   {name} ("{check}"; {len(fails)} failed in all)'

    tally = {'killed': 0, 'survived': 0, 'broken': 0}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            for kind, line in pool.map(one, mutants):
                tally[kind] += 1
                print(line, flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"== {tally['killed']} killed, {tally['survived']} survived, {tally['broken']} broken")
    return 0 if tally['killed'] == len(mutants) else 1
