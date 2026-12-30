#!/usr/bin/env python3
"""python3 checkin.mutants.py [-j N] [name...] [--static]"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mutants'))
from mutants_lib import main

MUTANTS = [
    ('any-answer-counts', '| head -n 1)" != ok ]', '| head -n 1)" = "" ]', 'a page with a 200 is no check-in'),
    ('refusal-counts', 'if [ "$(printf \'%s\\n\' "$answer" | head -n 1)" != ok ]; then', 'if [ -z "$answer" ]; then', 'a refused key is said'),
    ('errors-swallowed', '"$URL" 2>&1)', '"$URL" 2>/dev/null)', 'nobody there is said'),
    ('over-several-lines', " | tr '\\n' ' '", '', 'a page with a 200 is no check-in'),
    ('no-key', '-H "@$HEADER" ', '', '  the key went along, and that Telegram works here'),
    ('not-encoded', '--data-urlencode "tg=', '--data "tg=', '  what it says of its own Telegram arrives as it is'),
    ('always-ok', 'tg=${TG:-ok}', 'tg=ok', '  what it says of its own Telegram arrives as it is'),
    ('age-ignored', '-le 1800 ]', '-le 180000 ]', 'a watcher that stopped is said'),
    ('age-too-strict', '-le 1800 ]', '-lt 1800 ]', '  half an hour is still fine'),
    ('no-age-is-fine', '${age:-9999}', '${age:-0}', '  an answer without that number is not'),
    ('telegram-ignored', 'if [ "$tg" != ok ]', 'if false', 'a watcher that cannot write is said, with its reason'),
    ('chatty', 'answer=$(curl', 'echo hello; answer=$(curl', 'all well: silent, status 0'),
]

if __name__ == '__main__':
    sys.exit(main('checkin.sh', 'checkin.test.py', MUTANTS))
