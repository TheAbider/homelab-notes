#!/usr/bin/env python3
"""python3 greet.test.py [path of the script]"""
import importlib.util
import os
import sys

path = sys.argv[1] if len(sys.argv) > 1 else 'greet.py'
spec = importlib.util.spec_from_file_location('greet', os.path.abspath(path))
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)
failed = 0


def ok(name, test):
    """test is a function, so an error in it fails this check and not the whole run."""
    global failed
    try:
        good = bool(test())
    except Exception as e:
        good = False
        print(f'     {type(e).__name__}: {e}')
    failed += not good
    print(('ok   ' if good else 'FAIL ') + name)


ok('eleven is still morning', lambda: G.greet('Ada', 11) == 'Good morning, Ada.')
ok('noon is afternoon', lambda: G.greet('Ada', 12) == 'Good afternoon, Ada.')
ok('six is evening', lambda: G.greet('Ada', 18) == 'Good evening, Ada.')
ok('spaces around a name go', lambda: G.greet(' Ada ', 9) == 'Good morning, Ada.')
sys.exit(1 if failed else 0)
