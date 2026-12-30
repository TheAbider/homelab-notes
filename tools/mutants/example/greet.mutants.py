#!/usr/bin/env python3
"""python3 greet.mutants.py [-j N] [name...] [--static]"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from mutants_lib import main

MUTANTS = [
    # name, what's in the script, what to put there, the check that has to notice
    ('noon-is-morning', 'hour < 12', 'hour <= 12', 'noon is afternoon'),
    ('morning-ends-at-eleven', 'hour < 12', 'hour < 11', 'eleven is still morning'),
    ('six-is-afternoon', 'hour < 18', 'hour <= 18', 'six is evening'),
    ('name-as-it-came', 'name.strip()', 'name', 'spaces around a name go'),
]

sys.exit(main('greet.py', 'greet.test.py', MUTANTS))
