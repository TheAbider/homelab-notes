# Testing scripts that run a house

Most of my scripts change something at night while nobody looks. This is what I learned about testing them. The tool for the first part is in [mutants](../tools/mutants).

## Break it on purpose

A test that passes shows that the script and the test agree. It doesn't show that the test would notice a mistake. So each script gets a list of deliberate breaks, one small change each, and for every one of them a check that has to fail. If all checks still pass, the test has a hole.

What that needs:

- Every break has to match exactly once in the script. A pattern that no longer matches tests nothing, and an older runner of mine counted that as caught.
- The test has to run to its end. A crash halfway isn't a caught mistake.
- Every break gets a file in a folder of its own. Python takes a cached `.pyc` when size and time match, so two breaks of the same length, written within one second, ran the first one twice.
- Run all of them after a change, not only the new ones.
- Look for the last line with the totals. A run that was cut off by a time limit looks just like a good one if you only filter for failures.

## Stand-ins

### A stand-in's output is a claim about the real tool

Mine printed what I believed `pfctl`, `govc` and the UniFi controller print, and the tests agreed with me. The live run didn't. Copy the output from the real thing.

### It has to refuse what the real tool refuses

A fake that accepted a wrong option let the wrong option through.

### It has to answer by what it's asked

A fake `docker` that named the same image for every question hid that the script asked about the wrong one.

### Data simpler than the real thing agrees with the bug

My firewall test used a plain "allow all" rule for a network that had got an allowlist a week earlier. 49 checks passed for something no guest could do. Now it sends single packets through the real rule set.

### Give a test two sets of data when the order isn't fixed

One pair of addresses happened to sort the right way. The next one didn't.

## Checks

- Fire the dead man's switch in the test. Checking that it was armed proves nothing about whether it puts things back.
- A refusal has to name its reason, and the check has to look for that reason. Otherwise a script that refuses for the wrong reason passes.
- Give the check's condition as a function, so an error in it fails one check and doesn't end the test.
- Don't lean on the result of an earlier case. One break then takes the rest of the test with it.
- A probe that took another way than the failure proves nothing. My GPU test passed because it never used the part that had failed.
- A count isn't a check. "12 rules" looked right and one was missing. Ask by name.

## After it's live

- Try a new unit with `systemctl start`, not only by running its script by hand.
- An updater's test isn't complete without an update that fails and is taken back.
- What a script says it skipped doesn't show that it never acted. Search the log for the words it writes when it acts.
- A version found in a program's folder isn't always the one it loads. Look at the running process.
- Clean up with `atexit` right after you make a temporary folder. A cleanup on the last line leaves 3 GB behind after enough broken runs.
- An updater should look at what's attached to a release. Some are published with no files.
