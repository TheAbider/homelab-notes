#!/usr/bin/env python3
"""Silences in Grafana for planned restarts, from the shell or from the script that does the restart, so that nobody
gets a burst of alerts for something you did on purpose.

  mint [--apply]   Once, with your own login (--user NAME, the password on stdin): makes the
                   service account "silences" with the role Editor (Grafana OSS lets no lesser role write
                   silences) and one token for it, which goes into TOKEN_FILE (made with O_EXCL and mode 600, so an
                   existing file is never overwritten), never printed. Then the proof: with the new token, a silence
                   that matches no alert is made and expired. Without --apply: the login, the file and the account are
                   read and the plan printed; nothing is written.
  on MINUTES WHY   A silence from now for MINUTES (1 to 240) on every alert but those with the label watchdog=true, so
                   that a dead man's switch outside keeps getting its check-ins. WHY becomes its comment. It's read
                   back before its ID is printed. A silence ends by itself.
  off [ID]         Expires the silence ID, or every active or pending silence this script made. A silence someone else
                   made is never touched.
  show             This script's active and pending silences.

Exit status: 0. 1 when Grafana refuses, a read-back is wrong or a proof fails. 2 for bad usage or no usable token file.
Settings, in the environment: GRAFANA_URL (default http://127.0.0.1:3000), GRAFANA_TOKEN_FILE (default
~/.grafana-silence.token).
"""
import base64
import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN_FILE = os.environ.get('GRAFANA_TOKEN_FILE', os.path.expanduser('~/.grafana-silence.token'))
ACCOUNT = 'silences'
ROLE = 'Editor'
CREATED_BY = 'grafana_silence.py'
MAX_MINUTES = 240
AM = '/api/alertmanager/grafana/api/v2'
EVERY = {'name': 'alertname', 'value': '.+', 'isRegex': True, 'isEqual': True}
NOT_WATCHDOG = {'name': 'watchdog', 'value': 'true', 'isRegex': False, 'isEqual': False}
PROOF = {'name': 'alertname', 'value': 'grafana-silence-proof', 'isRegex': False, 'isEqual': True}
TOKEN_RE = re.compile(r'[!-~]{20,200}')
USAGE = ('usage: grafana_silence.py --user NAME mint [--apply] < password | on MINUTES WHY | off [ID] | show')


def base():
    return os.environ.get('GRAFANA_URL', 'http://127.0.0.1:3000').rstrip('/')


def call(b, auth, method, path, body=None):
    headers = {'Accept': 'application/json', 'Authorization': auth}
    data = None
    if body is not None:
        headers['Content-Type'] = 'application/json'
        data = json.dumps(body).encode()
    req = urllib.request.Request(b + path, method=method, headers=headers, data=data)
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw.strip() else {}


def iso(t):
    return t.strftime('%Y-%m-%dT%H:%M:%S.000Z')


def local(t):
    return t.astimezone().strftime('%Y-%m-%d %H:%M %Z')


def read_token():
    """The token: one line, in a file only its owner can read. Returns (it, None) or (None, why)."""
    try:
        st = os.stat(TOKEN_FILE)
        with open(TOKEN_FILE, encoding='utf-8') as f:
            lines = f.read().splitlines()
    except OSError as e:
        return None, f'cannot read {TOKEN_FILE} ({type(e).__name__}): mint it once'
    if st.st_mode & 0o077:
        return None, f'{TOKEN_FILE} is readable by others: chmod 600 it'
    if len(lines) != 1 or not TOKEN_RE.fullmatch(lines[0]):
        return None, f'{TOKEN_FILE} must hold one token on one line'
    return lines[0], None


def norm(matchers):
    return sorted((m.get('name'), m.get('value'), bool(m.get('isRegex')), m.get('isEqual', True) is not False)
                  for m in matchers or [])


def state(s):
    return (s.get('status') or {}).get('state')


def ours(b, auth):
    return [s for s in call(b, auth, 'GET', AM + '/silences') if s.get('createdBy') == CREATED_BY]


def expire(b, auth, sid):
    """Expires one silence and reads it back; True when Grafana says expired."""
    q = urllib.parse.quote(sid, safe='')
    call(b, auth, 'DELETE', AM + f'/silence/{q}')
    return state(call(b, auth, 'GET', AM + f'/silence/{q}')) == 'expired'


def prove(b, token):
    """A silence that matches no alert, made and expired with the new token: proves it may write silences."""
    auth = f'Bearer {token}'
    now = datetime.datetime.now(datetime.timezone.utc)
    body = {'matchers': [PROOF], 'startsAt': iso(now), 'endsAt': iso(now + datetime.timedelta(minutes=1)),
            'createdBy': CREATED_BY, 'comment': 'grafana_silence.py mint: proof of the token, matches no alert'}
    try:
        sid = call(b, auth, 'POST', AM + '/silences', body).get('silenceID')
        return bool(sid) and expire(b, auth, sid)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def mint(b, user, password, apply):
    auth = 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()
    del password
    try:
        me = call(b, auth, 'GET', '/api/user')
    except urllib.error.HTTPError as e:
        print(f'Grafana refused the login ({e.code}): nothing done')
        return 1
    try:
        return mint_as(b, auth, me, apply)
    except urllib.error.HTTPError as e:
        print(f'Grafana refused a step ({e.code}): stopped there')
        return 1
    except FileExistsError:
        print(f'{TOKEN_FILE} appeared meanwhile: nothing written')
        return 1


def mint_as(b, auth, me, apply):
    if os.path.lexists(TOKEN_FILE):
        print(f'{TOKEN_FILE} exists: nothing done. For a new token, move it away first')
        return 1
    found = call(b, auth, 'GET', '/api/serviceaccounts/search?' + urllib.parse.urlencode({'query': ACCOUNT, 'perpage': 100}))
    accounts = [a for a in found.get('serviceAccounts') or [] if a.get('name') == ACCOUNT]
    if len(accounts) > 1:
        print(f'{len(accounts)} service accounts are named {ACCOUNT}: nothing done')
        return 1
    acct = accounts[0] if accounts else None
    if acct and (acct.get('role') != ROLE or acct.get('isDisabled')):
        print(f'the service account {ACCOUNT} exists with role {acct.get("role")}'
              f'{", disabled" if acct.get("isDisabled") else ""}, not {ROLE}: nothing done')
        return 1
    print(f'login: {me.get("login")}')
    print(f'service account: {ACCOUNT}, role {ROLE}: ' + (f'exists (id {acct["id"]}), kept' if acct else 'to be made'))
    print(f'token: a new one with no expiry, into {TOKEN_FILE} (mode 600), never shown')
    if not apply:
        print('dry run: nothing written (add --apply)')
        return 0
    if not acct:
        acct = call(b, auth, 'POST', '/api/serviceaccounts', {'name': ACCOUNT, 'role': ROLE, 'isDisabled': False})
        if acct.get('name') != ACCOUNT or acct.get('role') != ROLE or 'id' not in acct:
            print('Grafana did not make the account as asked: no token made')
            return 1
        print(f'service account made (id {acct["id"]})')
    name = f'{ACCOUNT}-{time.strftime("%Y%m%d-%H%M%S")}'
    key = call(b, auth, 'POST', f'/api/serviceaccounts/{acct["id"]}/tokens', {'name': name, 'secondsToLive': 0}).get('key') or ''
    if not TOKEN_RE.fullmatch(key):
        print('Grafana returned no usable token: nothing written')
        return 1
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(key + '\n')
    del key
    token, why = read_token()
    if not token:
        print(why)
        return 1
    if not prove(b, token):
        print(f'token {name} written to {TOKEN_FILE}, but its proof silence failed')
        return 1
    print(f'token {name} written to {TOKEN_FILE} and proven: a silence made and expired with it')
    return 0


def on(b, auth, minutes, why):
    now = datetime.datetime.now(datetime.timezone.utc)
    end = now + datetime.timedelta(minutes=minutes)
    want = [EVERY, NOT_WATCHDOG]
    body = {'matchers': want, 'startsAt': iso(now), 'endsAt': iso(end), 'createdBy': CREATED_BY, 'comment': why}
    sid = call(b, auth, 'POST', AM + '/silences', body).get('silenceID')
    if not sid:
        print('Grafana gave no silence id')
        return 1
    back = call(b, auth, 'GET', AM + f'/silence/{urllib.parse.quote(sid, safe="")}')
    if state(back) not in ('active', 'pending') or norm(back.get('matchers')) != norm(want):
        print(f'silence {sid} does not read back as made (state {state(back)}): check it in Grafana')
        return 1
    print(f'silence {sid} until {local(end)} ({minutes} min): every alert but the watchdog; {why}')
    return 0


def off(b, auth, sid):
    if sid:
        one = call(b, auth, 'GET', AM + f'/silence/{urllib.parse.quote(sid, safe="")}')
        if one.get('createdBy') != CREATED_BY:
            print(f'silence {sid} was made by {one.get("createdBy")!r}, not this script: left alone')
            return 1
        ids = [sid]
    else:
        ids = [s['id'] for s in ours(b, auth) if state(s) in ('active', 'pending')]
    bad = [i for i in ids if not expire(b, auth, i)]
    for i in ids:
        print(f'silence {i}: ' + ('NOT expired' if i in bad else 'expired'))
    if not ids:
        print('no active silence of this script')
    return 1 if bad else 0


def show(b, auth):
    live = [s for s in ours(b, auth) if state(s) in ('active', 'pending')]
    for s in live:
        print(f'{s["id"]} {state(s)} until {s.get("endsAt")}: {s.get("comment")}')
    if not live:
        print('no active silence of this script')
    return 0


def main(argv):
    args = list(argv)
    user = None
    if '--user' in args:
        i = args.index('--user')
        if i + 1 >= len(args):
            print(USAGE)
            return 2
        user = args[i + 1]
        del args[i:i + 2]
    apply = '--apply' in args
    args = [a for a in args if a != '--apply']
    if not args:
        print(USAGE)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == 'mint':
        if rest or not user:
            print(USAGE)
            return 2
        password = sys.stdin.readline().rstrip('\r\n')
        if not password:
            print('no password on stdin: nothing done')
            return 2
        return mint(base(), user, password, apply)
    if apply:
        print('--apply is for mint only')
        return 2
    ok_usage = (cmd == 'on' and len(rest) == 2) or (cmd == 'off' and len(rest) <= 1) or (cmd == 'show' and not rest)
    if not ok_usage:
        print(USAGE)
        return 2
    if cmd == 'on':
        if not re.fullmatch(r'[0-9]{1,3}', rest[0]) or not 1 <= int(rest[0]) <= MAX_MINUTES:
            print(f'MINUTES must be 1 to {MAX_MINUTES}')
            return 2
        if not rest[1].strip():
            print('WHY must say why (it is the comment Grafana shows)')
            return 2
    token, why = read_token()
    if not token:
        print(why)
        return 2
    b, auth = base(), f'Bearer {token}'
    del token
    try:
        if cmd == 'on':
            return on(b, auth, int(rest[0]), rest[1].strip())
        if cmd == 'off':
            return off(b, auth, rest[0] if rest else None)
        return show(b, auth)
    except urllib.error.HTTPError as e:
        print(f'Grafana refused ({e.code}): {"the token" if e.code in (401, 403) else "the request"}')
        return 1
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f'Grafana did not answer ({type(e).__name__})')
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
