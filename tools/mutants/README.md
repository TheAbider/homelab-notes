# mutants

Breaks a script on purpose, one small change at a time, and tells you whether its test notices.

A test that passes only shows that the script and the test agree. This shows whether the test would catch a mistake. I use it for scripts that change something at night while nobody looks.

You write the breaks yourself, as a list. Each one says what to change and which check has to fail:

```python
MUTANTS = [
    # name, what's in the script, what to put there, the check that has to notice
    ('noon-is-morning', 'hour < 12', 'hour <= 12', 'noon is afternoon'),
    ('name-as-it-came', 'name.strip()', 'name', 'spaces around a name go'),
]
sys.exit(main('greet.py', 'greet.test.py', MUTANTS))
```

Try the [example](example):

```
$ python3 example/greet.mutants.py
the test passes as it is (4 checks)
killed   noon-is-morning ("noon is afternoon"; 1 failed in all)
...
== 4 killed, 0 survived, 0 broken
```

It's one file without dependencies, for Python 3.9 or newer. The tests it runs can be Python, Node, shell or PHP. What they have to print is at the top of [mutants_lib.py](mutants_lib.py).

## Worth knowing

- A break only counts as killed if the right check failed and the test ran to its end. A crash halfway isn't a caught mistake.
- The original file is never touched. Every break is a copy in a temporary folder of its own, so a test that needs files beside the script has to find them from its own place, not from the script's.
- Read the last line. If the totals are missing, something cut the run off.
- The breaks run real code. Only use it with scripts whose test keeps them away from anything real.

## For developers

The runner has a test and breaks of its own: `python3 mutants_lib.test.py` and `python3 mutants_lib.mutants.py -j 8`.
