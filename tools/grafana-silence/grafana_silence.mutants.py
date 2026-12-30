#!/usr/bin/env python3
"""Breaks grafana_silence.py on purpose, one line at a time: python3 grafana_silence.mutants.py [-j N] [name...]
--static: nothing runs, every pattern has to match exactly once."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'mutants'))
import mutants_lib  # noqa: E402

WATCHDOG = 'on silences every alert but the watchdog'
PROOF = 'the proof silence matches no alert and is expired'
MUTANTS = [
    ('role-viewer', "ROLE = 'Editor'", "ROLE = 'Viewer'", 'mint makes the account as an Editor named silences'),
    ('token-expires', "'secondsToLive': 0}", "'secondsToLive': 86400}", 'the token never expires and is named for the account'),
    ('file-mode-644', 'os.O_EXCL, 0o600)', 'os.O_EXCL, 0o644)', 'the token file holds the token alone, mode 600'),
    ('existing-file-not-checked', '    if os.path.lexists(TOKEN_FILE):', '    if False:', 'an existing token file is never overwritten'),
    ('key-printed', '    del key\n', '    print(key)\n', 'the token is never printed'),
    ('watchdog-silenced', '    want = [EVERY, NOT_WATCHDOG]', '    want = [EVERY]', WATCHDOG),
    ('negation-lost', "'value': 'true', 'isRegex': False, 'isEqual': False}", "'value': 'true', 'isRegex': False, 'isEqual': True}",
     WATCHDOG),
    ('every-alert-lost', "EVERY = {'name': 'alertname', 'value': '.+', 'isRegex': True",
     "EVERY = {'name': 'alertname', 'value': 'UPS.*', 'isRegex': True", WATCHDOG),
    ('minutes-doubled', 'end = now + datetime.timedelta(minutes=minutes)', 'end = now + datetime.timedelta(minutes=minutes * 2)',
     'on lasts the minutes asked'),
    ('max-minutes-999', 'MAX_MINUTES = 240', 'MAX_MINUTES = 999', 'on refuses 0, 241 and words'),
    ('reason-not-checked', '        if not rest[1].strip():', '        if False:', 'on refuses an empty reason'),
    ('created-by-other', "CREATED_BY = 'grafana_silence.py'", "CREATED_BY = 'somebody'", 'on records who and why'),
    ('comment-dropped', "'createdBy': CREATED_BY, 'comment': why}", "'createdBy': CREATED_BY, 'comment': 'window'}",
     'on records who and why'),
    ('file-mode-not-checked', '    if st.st_mode & 0o077:', '    if False:', 'a token file others can read is refused'),
    ('two-lines-pass', '    if len(lines) != 1 or', '    if len(lines) < 1 or', 'a token file of two lines is refused'),
    ('readback-ignored', "    if state(back) not in ('active', 'pending') or norm(back.get('matchers')) != norm(want):",
     '    if False:', 'a silence that reads back wrong exits 1'),
    ('others-expired', "        if one.get('createdBy') != CREATED_BY:", '        if False:',
     'off never touches a silence someone else made'),
    ('off-takes-everyone', "ids = [s['id'] for s in ours(b, auth) if state(s) in ('active', 'pending')]",
     "ids = [s['id'] for s in call(b, auth, 'GET', AM + '/silences')]",
     'off alone expires every active silence of this script and only those'),
    ('show-everyone', "live = [s for s in ours(b, auth) if state(s) in ('active', 'pending')]",
     "live = call(b, auth, 'GET', AM + '/silences')", "show lists this script's active silences only"),
    ('expiry-unchecked', "    return state(call(b, auth, 'GET', AM + f'/silence/{q}')) == 'expired'", '    return True',
     'an expiry that does not take exits 1'),
    ('proof-skipped', '    if not prove(b, token):', '    if False:', 'a failed proof exits 1'),
    ('proof-matches-alerts', "PROOF = {'name': 'alertname', 'value': 'grafana-silence-proof', 'isRegex': False",
     "PROOF = {'name': 'alertname', 'value': '.+', 'isRegex': True", PROOF),
    ('proof-left-standing', '        return bool(sid) and expire(b, auth, sid)', '        return bool(sid)', PROOF),
    ('role-not-checked', "    if acct and (acct.get('role') != ROLE or acct.get('isDisabled')):", "    if acct and acct.get('isDisabled'):",
     'an account of another role is refused'),
    ('disabled-ok', "    if acct and (acct.get('role') != ROLE or acct.get('isDisabled')):", "    if acct and acct.get('role') != ROLE:",
     'a disabled account is refused'),
    ('duplicates-ok', '    if len(accounts) > 1:', '    if False:', 'two accounts of that name are refused'),
    ('account-not-reused', '    acct = accounts[0] if accounts else None', '    acct = None', 'an existing Editor account is reused'),
    ('dry-run-applies', "    if not apply:\n        print('dry run", "    if False:\n        print('dry run",
     'a dry run writes nothing and says so'),
    ('password-printed', '    del password\n', '    print(password)\n', 'the password is never printed'),
    ('empty-key-written', '    if not TOKEN_RE.fullmatch(key):', '    if False:', 'a token Grafana did not return writes nothing'),
    ('apply-anywhere', "    if apply:\n        print('--apply is for mint only')", "    if False:\n        print('--apply is for mint only')",
     '--apply is for mint only'),
    ('user-optional', '        if rest or not user:', '        if rest:', 'mint without --user is a usage error'),
    ('empty-password-tried', "        if not password:\n            print('no password", "        if False:\n            print('no password",
     'mint with no password on stdin does nothing'),
    ('login-for-silences', "    b, auth = base(), f'Bearer {token}'", "    b, auth = base(), f'Basic {token}'",
     'on uses the token, not a login'),
    ('step-refusal-crashes', "    except urllib.error.HTTPError as e:\n        print(f'Grafana refused a step ({e.code}): stopped there')\n        return 1\n",
     '', 'a refused account creation stops the run'),
    ('token-refusal-vague', "        print(f'Grafana refused ({e.code}): {\"the token\" if e.code in (401, 403) else \"the request\"}')",
     "        print(f'Grafana refused ({e.code})')", 'a refused token exits 1 without a traceback'),
]

if __name__ == '__main__':
    sys.exit(mutants_lib.main('grafana_silence.py', 'grafana_silence.test.py', MUTANTS, HERE))
