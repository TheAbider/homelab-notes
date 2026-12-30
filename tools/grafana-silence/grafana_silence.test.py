#!/usr/bin/env python3
"""Tests for grafana_silence.py (Linux: the token file's mode is part of what is checked): python3 grafana_silence.test.py
[script]

The script runs as a subprocess against a fake Grafana: the login and service-account APIs want a user's login,
the alertmanager's silence API wants a token Grafana issued (a login is refused there, as a Viewer would be). The fake
keeps the silences and judges them by Alertmanager's own matching rules, so "every alert but the watchdog" is checked
by what a silence would match, not by its shape. Nothing real is touched. One line per check; exits 0 only when every
check passes.
"""
import base64
import copy
import datetime
import http.server
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'grafana_silence.py')
USER, PW = 'admin', 'stand-in-password-' + 's' * 6
GOOD_AUTH = 'Basic ' + base64.b64encode(f'{USER}:{PW}'.encode()).decode()
PRESET = 'glsa_preset' + 'p' * 24
AM = '/api/alertmanager/grafana/api/v2'
TMP = tempfile.mkdtemp(prefix='grafana-silence-test-')
TOKEN = os.path.join(TMP, 'grafana_silence.token')
STATE = {}


def UTCNOW():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
UPS = {'alertname': 'UPS link lost for 3 minutes', 'severity': 'critical'}
WATCHDOG = {'alertname': 'Watchdog: checks in', 'watchdog': 'true'}
QUIET = {'alertname': 'Pool disk dropped out or failed I/O'}


def fresh(**kw):
    STATE.clear()
    STATE.update(accounts={}, tokens=[], silences={}, requests=[], next=1, tamper=False, key_override=None,
                 refuse_account=False, refuse_am=False, expire_fails=False, valid={PRESET})
    STATE.update(kw)
    for p in os.listdir(TMP):
        os.remove(os.path.join(TMP, p))


def put_token(value=PRESET, mode=0o600):
    with open(TOKEN, 'w', encoding='utf-8') as f:
        f.write(value)
    os.chmod(TOKEN, mode)


def matcher_hits(m, labels):
    v = labels.get(m['name'], '')
    hit = bool(re.fullmatch(m['value'], v)) if m.get('isRegex') else v == m['value']
    return hit if m.get('isEqual', True) else not hit


def silences(labels, s):
    return all(matcher_hits(m, labels) for m in s['matchers'])


def add_silence(body, created_by=None, st='active'):
    sid = f'sil-{STATE["next"]}'
    STATE['next'] += 1
    s = dict(copy.deepcopy(body), id=sid, status={'state': st})
    if created_by:
        s['createdBy'] = created_by
    STATE['silences'][sid] = s
    return sid


class Graf(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_any(self, method):
        u = urllib.parse.urlparse(self.path)
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        auth = self.headers.get('Authorization') or ''
        STATE['requests'].append((method, u.path, auth, body))
        path = u.path
        if path.startswith(AM):
            if not (auth.startswith('Bearer ') and auth[7:] in STATE['valid']):
                return self._send(403 if auth.startswith('Basic ') else 401, {'message': 'permission denied'})
            if STATE['refuse_am']:
                return self._send(403, {'message': 'permission denied'})
            rest = path[len(AM):]
            if method == 'POST' and rest == '/silences':
                if not body.get('matchers'):
                    return self._send(400, {'message': 'no matchers'})
                start = datetime.datetime.strptime(body['startsAt'][:19], '%Y-%m-%dT%H:%M:%S')
                st = 'pending' if start > UTCNOW() + datetime.timedelta(seconds=5) else 'active'
                return self._send(200, {'silenceID': add_silence(body, st=st)})
            if method == 'GET' and rest == '/silences':
                return self._send(200, list(STATE['silences'].values()))
            m = re.fullmatch(r'/silence/([^/]+)', rest)
            if m:
                sid = urllib.parse.unquote(m.group(1))
                if sid not in STATE['silences']:
                    return self._send(404, {'message': 'not found'})
                if method == 'GET':
                    s = copy.deepcopy(STATE['silences'][sid])
                    if STATE['tamper']:
                        s['matchers'] = [{'name': 'alertname', 'value': 'other', 'isRegex': False, 'isEqual': True}]
                    return self._send(200, s)
                if method == 'DELETE':
                    if not STATE['expire_fails']:
                        STATE['silences'][sid]['status'] = {'state': 'expired'}
                    return self._send(200, {})
            return self._send(404, {'message': 'no route'})
        if auth != GOOD_AUTH:
            return self._send(401, {'message': 'invalid username or password'})
        if method == 'GET' and path == '/api/user':
            return self._send(200, {'login': USER, 'isGrafanaAdmin': True})
        if method == 'GET' and path == '/api/serviceaccounts/search':
            q = urllib.parse.parse_qs(u.query).get('query', [''])[0]
            hits = [a for a in STATE['accounts'].values() if q in a['name']]
            return self._send(200, {'serviceAccounts': hits, 'totalCount': len(hits)})
        if method == 'POST' and path == '/api/serviceaccounts':
            if STATE['refuse_account']:
                return self._send(403, {'message': 'forbidden'})
            aid = 100 + len(STATE['accounts'])
            STATE['accounts'][aid] = {'id': aid, 'name': body['name'], 'role': body['role'],
                                      'isDisabled': body.get('isDisabled', False)}
            return self._send(201, STATE['accounts'][aid])
        m = re.fullmatch(r'/api/serviceaccounts/([0-9]+)/tokens', path)
        if method == 'POST' and m:
            aid = int(m.group(1))
            if aid not in STATE['accounts']:
                return self._send(404, {'message': 'no account'})
            key = STATE['key_override'] if STATE['key_override'] is not None else f'glsa_minted{len(STATE["tokens"])}' + 'k' * 24
            STATE['tokens'].append((aid, body.get('name'), body.get('secondsToLive'), key))
            STATE['valid'].add(key)
            return self._send(200, {'id': 7, 'name': body.get('name'), 'key': key})
        self._send(404, {'message': 'no route'})

    def do_GET(self):
        self.handle_any('GET')

    def do_POST(self):
        self.handle_any('POST')

    def do_DELETE(self):
        self.handle_any('DELETE')


def serve():
    s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Graf)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{s.server_address[1]}'


GRAF = serve()
OUTPUTS = []


def run(*args, stdin=PW + '\n'):
    env = dict(os.environ, GRAFANA_URL=GRAF, GRAFANA_TOKEN_FILE=TOKEN)
    p = subprocess.run([sys.executable, SCRIPT, *args], input=stdin, env=env, capture_output=True, text=True, timeout=60)
    OUTPUTS.append(p.stdout + p.stderr)
    return p


def reqs(method=None, prefix=''):
    return [r for r in STATE['requests'] if (method is None or r[0] == method) and r[1].startswith(prefix)]


def writes():
    return [r for r in STATE['requests'] if r[0] in ('POST', 'DELETE')]


passed = failed = 0


def ok(name, cond):
    """cond may be a callable: a check that cannot even be evaluated fails instead of crashing the test, so a mutant
    is credited to the check it breaks."""
    global passed, failed
    if callable(cond):
        try:
            cond = cond()
        except Exception:
            cond = False
    if cond:
        passed += 1
        print(f'ok   {name}')
    else:
        failed += 1
        print(f'FAIL {name}')


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


# ---- mint
fresh()
p = run('mint', '--apply')
ok('mint without --user is a usage error', p.returncode == 2 and not STATE['requests'])

fresh()
p = run('--user', USER, 'mint', '--apply', stdin='\n')
ok('mint with no password on stdin does nothing', p.returncode == 2 and not STATE['requests'] and not os.path.exists(TOKEN))

fresh()
p = run('--user', USER, 'mint', '--apply', stdin='wrong-password\n')
ok('a refused login writes nothing', p.returncode == 1 and not writes() and not os.path.exists(TOKEN))

fresh()
p = run('--user', USER, 'mint')
ok('a dry run writes nothing and says so', p.returncode == 0 and not writes() and not os.path.exists(TOKEN)
   and 'dry run' in p.stdout)
ok('the dry run names the plan', 'to be made' in p.stdout and TOKEN in p.stdout and 'Editor' in p.stdout)

fresh()
p = run('--user', USER, 'mint', '--apply')
made = reqs('POST', '/api/serviceaccounts')
acct_posts = [r for r in made if r[1] == '/api/serviceaccounts']
tok_posts = [r for r in made if r[1].endswith('/tokens')]
key = STATE['tokens'][0][3] if STATE['tokens'] else None
ok('mint makes the account as an Editor named silences',
   lambda: len(acct_posts) == 1 and acct_posts[0][3] == {'name': 'silences', 'role': 'Editor', 'isDisabled': False})
ok('the token never expires and is named for the account',
   lambda: len(tok_posts) == 1 and tok_posts[0][3]['secondsToLive'] == 0
   and tok_posts[0][3]['name'].startswith('silences-') and tok_posts[0][1] == '/api/serviceaccounts/100/tokens')
ok('the token file holds the token alone, mode 600', lambda: read(TOKEN) == key + '\n' and mode(TOKEN) == 0o600)
ok('the token is never printed', lambda: key and key not in p.stdout + p.stderr)
proofs = list(STATE['silences'].values())
ok('the proof silence matches no alert and is expired',
   lambda: len(proofs) == 1 and proofs[0]['status']['state'] == 'expired'
   and not any(silences(l, proofs[0]) for l in (UPS, WATCHDOG, QUIET))
   and all(r[2] == f'Bearer {key}' for r in reqs(None, AM)))
ok('mint exits 0 once proven', p.returncode == 0 and 'proven' in p.stdout)

fresh()
put_token('old-token-' + 'o' * 20)
p = run('--user', USER, 'mint', '--apply')
ok('an existing token file is never overwritten', p.returncode == 1 and read(TOKEN) == 'old-token-' + 'o' * 20 and not writes())

fresh(accounts={5: {'id': 5, 'name': 'silences', 'role': 'Viewer', 'isDisabled': False}})
p = run('--user', USER, 'mint', '--apply')
ok('an account of another role is refused', p.returncode == 1 and not writes() and not os.path.exists(TOKEN))

fresh(accounts={5: {'id': 5, 'name': 'silences', 'role': 'Editor', 'isDisabled': True}})
p = run('--user', USER, 'mint', '--apply')
ok('a disabled account is refused', p.returncode == 1 and not writes() and not os.path.exists(TOKEN))

fresh(accounts={5: {'id': 5, 'name': 'silences', 'role': 'Editor', 'isDisabled': False},
                6: {'id': 6, 'name': 'silences-old', 'role': 'Admin', 'isDisabled': False}})
p = run('--user', USER, 'mint', '--apply')
ok('an existing Editor account is reused',
   p.returncode == 0 and not [r for r in reqs('POST') if r[1] == '/api/serviceaccounts']
   and [r[1] for r in reqs('POST', '/api/serviceaccounts/')] == ['/api/serviceaccounts/5/tokens'])

fresh(accounts={5: {'id': 5, 'name': 'silences', 'role': 'Editor', 'isDisabled': False},
                6: {'id': 6, 'name': 'silences', 'role': 'Editor', 'isDisabled': False}})
p = run('--user', USER, 'mint', '--apply')
ok('two accounts of that name are refused', p.returncode == 1 and not writes())

fresh(key_override='')
p = run('--user', USER, 'mint', '--apply')
ok('a token Grafana did not return writes nothing', p.returncode == 1 and not os.path.exists(TOKEN))

fresh(refuse_am=True)
p = run('--user', USER, 'mint', '--apply')
ok('a failed proof exits 1', p.returncode == 1 and 'proof' in p.stdout)

fresh(refuse_account=True)
p = run('--user', USER, 'mint', '--apply')
ok('a refused account creation stops the run',
   p.returncode == 1 and not reqs('POST', '/api/serviceaccounts/') and not os.path.exists(TOKEN)
   and 'Traceback' not in p.stderr)

# ---- on
fresh()
put_token()
p = run('on', '30', 'host reboot')
made = list(STATE['silences'].values())
s = made[0] if made else None
ok('on silences every alert but the watchdog',
   lambda: len(made) == 1 and silences(UPS, s) and silences(QUIET, s) and not silences(WATCHDOG, s))
ok('on lasts the minutes asked', lambda: abs((datetime.datetime.strptime(s['endsAt'][:19], '%Y-%m-%dT%H:%M:%S')
                                              - datetime.datetime.strptime(s['startsAt'][:19], '%Y-%m-%dT%H:%M:%S'))
                                             .total_seconds() - 1800) <= 5
   and abs((datetime.datetime.strptime(s['startsAt'][:19], '%Y-%m-%dT%H:%M:%S') - UTCNOW())
           .total_seconds()) < 60)
ok('on records who and why', lambda: s['createdBy'] == 'grafana_silence.py' and s['comment'] == 'host reboot')
ok('on uses the token, not a login', lambda: reqs(None, AM) and all(r[2] == f'Bearer {PRESET}' for r in reqs(None, AM)))
ok('on prints the silence id', lambda: p.returncode == 0 and s['id'] in p.stdout and PRESET not in p.stdout + p.stderr)

bad = []
for minutes in ('0', '241', 'ten', '-5'):
    fresh()
    put_token()
    q = run('on', minutes, 'why')
    bad.append(q.returncode == 2 and not STATE['requests'])
ok('on refuses 0, 241 and words', all(bad))

fresh()
put_token()
p = run('on', '30', '   ')
ok('on refuses an empty reason', p.returncode == 2 and not STATE['requests'])

fresh()
p = run('on', '30', 'why')
ok('on without a token file asks for the mint', p.returncode == 2 and not STATE['requests'] and 'mint it' in p.stdout)

fresh()
put_token(mode=0o644)
p = run('on', '30', 'why')
ok('a token file others can read is refused', p.returncode == 2 and not STATE['requests'])

fresh()
put_token(PRESET + '\nsecond-line-' + 'x' * 20 + '\n')
p = run('on', '30', 'why')
ok('a token file of two lines is refused', p.returncode == 2 and not STATE['requests'])

fresh(tamper=True)
put_token()
p = run('on', '30', 'why')
ok('a silence that reads back wrong exits 1', p.returncode == 1)

fresh()
put_token()
p = run('on', '30', 'why', '--apply')
ok('--apply is for mint only', p.returncode == 2 and not STATE['requests'])

fresh(valid=set())
put_token()
p = run('on', '30', 'why')
ok('a refused token exits 1 without a traceback', p.returncode == 1 and 'Traceback' not in p.stderr and 'token' in p.stdout)

# ---- off and show
fresh()
put_token()
mine = add_silence({'matchers': [{'name': 'alertname', 'value': '.+', 'isRegex': True, 'isEqual': True}],
                    'comment': 'w', 'endsAt': 'x'}, created_by='grafana_silence.py')
p = run('off', mine)
ok('off ID expires that silence', p.returncode == 0 and STATE['silences'][mine]['status']['state'] == 'expired')

fresh()
put_token()
theirs = add_silence({'matchers': [{'name': 'alertname', 'value': '.+', 'isRegex': True, 'isEqual': True}],
                      'comment': 'by hand'}, created_by='admin')
p = run('off', theirs)
ok('off never touches a silence someone else made',
   p.returncode == 1 and not reqs('DELETE') and STATE['silences'][theirs]['status']['state'] == 'active')

fresh()
put_token()
m1 = add_silence({'matchers': [], 'comment': 'a'}, created_by='grafana_silence.py')
m2 = add_silence({'matchers': [], 'comment': 'b'}, created_by='grafana_silence.py', st='pending')
m3 = add_silence({'matchers': [], 'comment': 'c'}, created_by='grafana_silence.py', st='expired')
o1 = add_silence({'matchers': [], 'comment': 'd'}, created_by='admin')
p = run('off')
ok('off alone expires every active silence of this script and only those',
   p.returncode == 0 and sorted(urllib.parse.unquote(r[1].rsplit('/', 1)[1]) for r in reqs('DELETE')) == sorted([m1, m2])
   and STATE['silences'][o1]['status']['state'] == 'active')

fresh()
put_token()
m1 = add_silence({'matchers': [], 'comment': 'mine-active', 'endsAt': 'e'}, created_by='grafana_silence.py')
m3 = add_silence({'matchers': [], 'comment': 'mine-expired', 'endsAt': 'e'}, created_by='grafana_silence.py', st='expired')
o1 = add_silence({'matchers': [], 'comment': 'theirs-active', 'endsAt': 'e'}, created_by='admin')
p = run('show')
ok("show lists this script's active silences only",
   p.returncode == 0 and 'mine-active' in p.stdout and 'mine-expired' not in p.stdout and 'theirs-active' not in p.stdout
   and not writes())

fresh(expire_fails=True)
put_token()
mine = add_silence({'matchers': [], 'comment': 'w'}, created_by='grafana_silence.py')
p = run('off', mine)
ok('an expiry that does not take exits 1', p.returncode == 1 and 'NOT expired' in p.stdout)

ok('the password is never printed', all(PW not in o for o in OUTPUTS))

print(f'== {passed} passed, {failed} failed')
sys.exit(1 if failed else 0)
