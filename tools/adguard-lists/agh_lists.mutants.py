#!/usr/bin/env python3
"""Mutation check for agh_lists.test.py: each mutant breaks one property of agh_lists.py, and the named check must FAIL
against it; a failure elsewhere does not count as a kill. Runs with ../mutants/mutants_lib.py, on Linux, as a user
other than root (the root check is one of the properties):

  python3 agh_lists.mutants.py [-j N] [name...]
  python3 agh_lists.mutants.py --static     every pattern occurs once; nothing runs
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'mutants'))
import mutants_lib  # noqa: E402

APPLIED = 'apply: exit 0 and "applied"'
A_OFF = 'list A not in force: ROLLED BACK, exit 1, says why'
MUTANTS = [
    # the set file
    ('url-scheme-unchecked', r"re.match(r'^https://\S+$', u)", r"re.match(r'^\S+$', u)", 'a set with an http URL: STOP, nothing changed'),
    ('url-twice-allowed', ' or len(set(urls)) != len(urls)', '', 'a set with a URL twice: STOP, nothing changed'),
    ('no-blocklists-allowed', "    if not s.get('blocklists') or any(", '    if any(', 'a set with no blocklists: STOP, nothing changed'),
    ('name-newline-allowed', r"    if any(not x.get('name') or '\n' in x['name'] for x in lists):", "    if any(not x.get('name') for x in lists):",
     'a set with a name with a line break: STOP, nothing changed'),
    ('rule-newline-allowed', r"    if any(not r or '\n' in r for r in rules):", '    if any(not r for r in rules):',
     'a set with a rule with a line break: STOP, nothing changed'),
    ('interval-zero-allowed', 'not 1 <= iv <= 168', 'not 0 <= iv <= 168', 'a set with an interval of 0: STOP, nothing changed'),
    ('interval-type-unchecked', '    if not isinstance(iv, int) or not 1 <= iv <= 168:', '    if not 1 <= int(iv) <= 168:',
     'a set with an interval that is not a number: STOP, nothing changed'),
    # reading and writing the YAML
    ('unquote-keeps-doubled', """        return v[1:-1].replace("''", "'")""", '        return v[1:-1]', APPLIED),
    ('quote-unescaped', """    return "'" + str(v).replace("'", "''") + "'\"""", """    return "'" + str(v) + "'\"""", 'apply: names and rules are quoted'),
    ('names-unquoted', """f'    name: {quote(f["name"])}'""", """f'    name: {f["name"]}'""", 'apply: names and rules are quoted'),
    ('rules-unquoted', "['user_rules:'] + [f'  - {quote(r)}' for r in want['user_rules']]", "['user_rules:'] + [f'  - {r}' for r in want['user_rules']]",
     'apply: names and rules are quoted'),
    ('lists-disabled', "out += ['  - enabled: true',", "out += ['  - enabled: false',", APPLIED),
    ('interval-not-written', "            lines = [re.sub(r'^(  filters_update_interval:\\s*)\\d+\\s*$', lambda m: m.group(1) + str(want['interval']), l) for l in lines]",
     '            pass', 'apply: in filtering only the interval changes'),
    ('kept-id-lost', '            if not str(i).isdigit():\n                i, nxt = nxt, nxt + 1\n', '            i, nxt = nxt, nxt + 1\n',
     'apply: the kept list keeps its id, the new ones get fresh unique ids'),
    ('new-ids-collide', '    nxt = max([int(time.time())] + [i + 1 for i in used])', '    nxt = 1674919510',
     'apply: the kept list keeps its id, the new ones get fresh unique ids'),
    # what --check reports
    ('check-exits-0', '        sys.exit(3 if diff else 0)', '        sys.exit(0)', 'check: exit 3 when the host differs'),
    ('check-applies', "    if mode == '--check':", "    if mode == '--never':", 'check: nothing changed, nothing stopped'),
    ('rename-not-shown', """        d += [f'~ {label} {new[u]["name"]}: renamed from {now[u].get("name")!r} ({u})' for u in new if u in now and now[u].get('name') != new[u]['name']]\n""",
     '', 'check: a kept list shows its new name'),
    ('removed-rules-not-shown', "    d += [f'- rule {r!r}' for r in live['user_rules'] if r not in want['user_rules']]\n", '',
     'check: rules that change, the empty one included'),
    ('interval-not-shown', "    if str(want['interval']) != str(live['interval']):", '    if False:', 'check: the update interval'),
    # refusals before anything changes
    ('root-unchecked', "    if os.geteuid() != 0 and not os.environ.get('AGH_TEST'):", '    if False:', 'not root: STOP, nothing changed'),
    ('blocking-mode-unchecked', "    if live['blocking_mode'] not in ('default', 'null_ip'):", '    if False:', 'blocking_mode nxdomain: STOP, nothing changed'),
    ('listen-any-taken', "    if not listen or listen in ('0.0.0.0', '::'):", '    if not listen:', 'bind_hosts 0.0.0.0 and no --listen: STOP'),
    ('no-change-applies', "    if not diff:\n        log('apply: nothing to change')", "    if False:\n        log('apply: nothing to change')",
     'apply when already the same: exit 0, nothing stopped'),
    ('dns-before-unchecked', "    if not systemctl('is-active', '--quiet', UNIT) or not wait_dns(listen, 5):", "    if not systemctl('is-active', '--quiet', UNIT):",
     'AdGuard Home not answering before: STOP, nothing changed'),
    ('check-config-ignored', "    if p.returncode != 0:\n        stop(f'STOP: AdGuard Home rejects", "    if False:\n        stop(f'STOP: AdGuard Home rejects",
     '--check-config rejecting the new YAML: STOP, nothing changed'),
    ('check-config-on-live', "[BIN, '--check-config', '-c', chk,", "[BIN, '--check-config', '-c', YAML,", 'apply: --check-config ran on a copy, the copy is gone'),
    ('backup-empty', '        f.write(text)\n    chk = os.path.join', "        f.write('')\n    chk = os.path.join", 'apply: the saved YAML is the one before, root only'),
    ('backup-readable', '    with open(os.open(before, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)',
     '    with open(os.open(before, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)', 'apply: the saved YAML is the one before, root only'),
    ('state-dir-open', '    os.chmod(STATE, 0o700)\n', '', 'apply: the saved YAML is the one before, root only'),
    # the updater's lock
    ('updater-ignored', "        stop('STOP: agh_autoupdate.sh is at work right now; nothing changed, run it again in a few minutes')", '        pass',
     'the updater at work: STOP, nothing changed'),
    ('lock-let-go', '    lock = updater_kept_out()   #', '    updater_kept_out()   #', 'apply: the updater is locked out while AdGuard Home is stopped'),
    ('updater-required', "    if not os.path.isdir(os.path.dirname(LOCK)):\n        return None\n", '', 'a host without the updater: applied'),
    # the swap
    ('no-stop', "    systemctl('stop', UNIT)\n    if open(YAML", '    if open(YAML', 'apply: stop then start, once each'),
    ('yaml-change-unchecked', "    if open(YAML, encoding='utf-8').read() != text:", '    if False:',
     'the YAML changing while prepared: STOP, started again, the change kept'),
    ('yaml-change-not-restarted', "        systemctl('start', UNIT)\n        stop('STOP: the YAML changed", "        stop('STOP: the YAML changed",
     'the YAML changing while prepared: STOP, started again, the change kept'),
    ('yaml-readable', "    tmp = YAML + '.agh-lists'\n    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)",
     "    tmp = YAML + '.agh-lists'\n    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)", 'apply: the new YAML stays root only'),
    ('yaml-copied-not-renamed', "    os.replace(tmp, YAML)\n    systemctl('start', UNIT)\n    why = None",
     "    open(YAML, 'w').write(open(tmp).read())\n    systemctl('start', UNIT)\n    why = None", 'the YAML is never left half written'),
    # the checks after the start
    ('dns-after-unchecked', "    if not wait_dns(listen):\n        why = f'no DNS answer within", "    if False:\n        why = f'no DNS answer within",
     'no answer after the start: ROLLED BACK, exit 1, says why'),
    ('download-unchecked', "        if missing:\n            why = f'not downloaded", "        if False:\n            why = f'not downloaded",
     'a list that does not download: ROLLED BACK, exit 1, says why'),
    ('empty-file-counts', '                if r and r[3]:', '                if r is not None:',
     'a list that downloads empty: ROLLED BACK, exit 1, says why'),
    ('canary-any-domain', '        canary = next((d for d in mine if not covered(d, allow, wild) and not any(covered(d, o) for o in others)), None)',
     '        canary = next((d for d in mine if not covered(d, allow, wild)), None)', A_OFF),
    ('canary-exact-only', 'not any(covered(d, o) for o in others)', 'not any(d in o for o in others)', A_OFF),
    ('exceptions-ignored', '            else:\n                allow.add(d)\n', '            else:\n                pass\n',
     'apply: no canary another list covers through a parent, none an exception allows'),
    ('blocked-means-anything', "        if a != ['0.0.0.0']:", '        if a is None:', 'list B not in force: ROLLED BACK, exit 1, says why'),
    ('covered-list-not-said', "            notes.append(f'{f[\"name\"]}: the other lists block all it has", "            str(f'{f[\"name\"]}: the other lists block all it has",
     'a list that the others cover: applied, with a note'),
    ('covered-said-of-all', '        alone = canary is not None', '        alone = False', 'a list with a domain of its own: no such note'),
    ('allowlist-unchecked', "        if a is None or '0.0.0.0' in a:\n            bad.append(f'{f[\"name\"]}: {canary} is answered {a}, but this allowlist",
     "        if False:\n            bad.append(f'{f[\"name\"]}: {canary} is answered {a}, but this allowlist", 'the allowlist not in force: ROLLED BACK, exit 1, says why'),
    ('user-rules-unchecked', "    for d in sorted(user) + ['example.com']:", "    for d in ['example.com']:",
     'the custom rules not in force: ROLLED BACK, exit 1, says why'),
    ('client-rule-tested', r"(re.match(r'^@@\|\|([^\^/$|]+)\^(\$important)?$', x) for x in want['user_rules'])",
     r"(re.match(r'^@@\|\|([^\^/$|]+)\^(\$.*)?$', x) for x in want['user_rules'])", 'apply: a $client rule is not tested from the server itself'),
    # the way back
    ('no-rollback', "    if why:\n        systemctl('stop', UNIT)", "    if False:\n        systemctl('stop', UNIT)",
     'a list that does not download: ROLLED BACK, exit 1, says why'),
    ('rollback-writes-new', '            f.write(text)\n        os.replace(tmp, YAML)', '            f.write(new_text)\n        os.replace(tmp, YAML)',
     'list A not in force: the saved YAML is back and answers'),
    ('rollback-not-started', "        os.replace(tmp, YAML)\n        systemctl('start', UNIT)\n        back = wait_dns(listen)",
     '        os.replace(tmp, YAML)\n        back = wait_dns(listen)', 'list A not in force: the saved YAML is back and answers'),
    ('stop-exits-0', 'def stop(msg, code=1):', 'def stop(msg, code=0):', A_OFF),
    # the cleanup after a success
    ('old-files-kept', r"and (re.match(r'^\d+\.txt$', n) or n.endswith('.txt.old')):", r"and re.match(r'^\d+\.txt$', n):",
     "apply: the old lists' files and the .old leftovers are deleted, the new ones stay"),
    ('kept-files-deleted', '        if os.path.isfile(p) and n not in keep and (', '        if os.path.isfile(p) and (',
     "apply: the old lists' files and the .old leftovers are deleted, the new ones stay"),
    ('plain-rules-only-count', '                if r and r[3]:', '                if r and r[0]:',
     'a list whose rules all carry a modifier: applied, with a note that it was not tested'),
    ('untestable-fails', "            notes.append(f'{f[\"name\"]}: not tested", "            bad.append(f'{f[\"name\"]}: not tested",
     'a list whose rules all carry a modifier: applied, with a note that it was not tested'),
    ('local-rules-ignored', "    return [l.strip() for l in lines if l.strip() and not l.strip().startswith('#')]", '    return []',
     "apply: the host's local rules follow the set's, comments and repeats left out"),
    ('local-comments-kept', " and not l.strip().startswith('#')]", ']',
     "apply: the host's local rules follow the set's, comments and repeats left out"),
    ('local-repeats-kept', "rules + [r for r in local_rules() if r not in rules]", 'rules + local_rules()',
     "apply: the host's local rules follow the set's, comments and repeats left out"),
    ('local-file-required', '    except FileNotFoundError:\n        return []\n', '',
     'no local rules file: the set alone'),
    ('log-tag', "subprocess.run(['logger', '-t', 'agh-lists', '--', msg]", "subprocess.run(['logger', '-t', 'agh', '--', msg]", 'apply: syslog tag agh-lists'),
]

if __name__ == '__main__':
    sys.exit(mutants_lib.main('agh_lists.py', 'agh_lists.test.py', MUTANTS, HERE))
