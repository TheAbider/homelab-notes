#!/usr/bin/env python3
"""Tests for agh_lists.py, run on Linux:

  python3 agh_lists.test.py [script]

The tool runs as a subprocess against a copy of a real-shaped AdGuardHome.yaml. Fakes on PATH stand in for systemctl
(its start loads the YAML the way AdGuard Home would: each list's file "downloaded" from a fixture into data/filters,
the blocklists, the allowlists, exception rules inside lists and the custom rules applied with AdGuard's parent-domain
matching), for dig (answers 0.0.0.0 for a blocked name, an address for a known one, nothing for an unknown one, and
"connection timed out" on stdout when the server is down, as dig does), for AdGuardHome --check-config and for logger.
Each case can make the fake server skip a download, ignore a list, the allowlist or the custom rules, stop answering,
or have the YAML changed under the tool. One line per check; exits 0 only when every check passes.
"""
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, 'agh_lists.py')
results = []


def ok(name, cond):
    detail = ''
    try:
        good = bool(cond() if callable(cond) else cond)
    except Exception as e:   # a check that cannot be evaluated fails; it never stops the test
        good = False
        detail = f'     (error: {type(e).__name__}: {e})'
    results.append(good)
    print(('ok   ' if good else 'FAIL ') + name)   # the name alone: the mutation runner matches it exactly
    if detail:
        print(detail)


A, B, C, R = ('https://lists.test/a.txt', 'https://lists.test/b.txt', 'https://lists.test/c.txt', 'https://lists.test/referral.txt')
TW = 'https://lists.test/twin.txt'       # all of it is on list A or B, too
DR = 'https://lists.test/rewrites.txt'   # every rule carries a modifier, as AdGuard's DNS Popup Hosts filter does
OLD1, OLDW = 'https://old.test/one.txt', 'https://old.test/allow.txt'
FIXTURES = {
    # A: its first domains are allowed by an exception inside A, or blocked by B through a parent domain; only a-only1
    # tells whether A itself is in force
    A: '! Title: list A\n||a-covered.example-parent.com^\n@@||a-excepted.test^\n||a-excepted.test^\n||a-only1.test^\n||shared1.test^\n',
    B: '! Title: list B\n||example-parent.com^\n||b-only.test^\n||shared1.test^\n',
    C: '! Title: list C\n||c-only.test^\n||bank.test^\n||ref-allowed.test^\n||local-only.test^\n',
    R: '! Title: referral\n@@||ref-allowed.test^\n@@||*-go.wild.test^\n',
    DR: '! Title: rewrites\n||popup-one.test^$dnsrewrite=ad-block.example\n||popup-two.test^$dnsrewrite=ad-block.example\n',
    TW: '! Title: twin\n||b-only.test^\n||sub.a-only1.test^\n',
    OLD1: '||old-only.test^\n||shared1.test^\n',
    OLDW: '@@||old-allowed.test^\n',
}
SET = {
    'about': 'test set',
    'filters_update_interval': 12,
    'blocklists': [{'name': "List A's ads", 'url': A, 'why': 'a'}, {'name': 'List B', 'url': B, 'why': 'b'},
                   {'name': 'List C: with a colon', 'url': C, 'why': 'c'}],
    'allowlists': [{'name': "HaGeZi's Allowlist Referral", 'url': R, 'why': 'r'}],
    'user_rules': [{'rule': '@@||messenger.test^'}, {'rule': '@@||t.co^$important'}, {'rule': '@@||bank.test^'},
                   {'rule': '@@||metrics.test^$client=192.0.2.91'}],
}
# A YAML as AdGuard Home v0.107 writes it (schema 34), shortened; the users block stands for the web login's hash
YAML = """http:
  pprof:
    port: 6060
    enabled: false
  address: 10.0.0.53:80
  session_ttl: 720h
users:
  - name: admin
    password: $2a$10$fakefakefakefakefakefakefakefakefakefakefakefakefake
auth_attempts: 5
block_auth_min: 15
dns:
  bind_hosts:
    - 10.0.0.53
  port: 53
  upstream_dns:
    - 127.0.0.1:5335
  upstream_mode: load_balance
  enable_dnssec: true
tls:
  enabled: false
querylog:
  interval: 90d
  enabled: true
statistics:
  interval: 1d
  enabled: true
filters:
  - enabled: true
    url: {A}
    name: list A old name
    id: 1
  - enabled: true
    url: {OLD1}
    name: old one
    id: 1674919511
whitelist_filters:
  - enabled: true
    url: {OLDW}
    name: whitelist.txt
    id: 1674919510
user_rules:
  - '@@||bank.test'
  - ''
dhcp:
  enabled: false
filtering:
  blocking_ipv4: ""
  blocking_ipv6: ""
  protection_disabled_until: null
  blocking_mode: default
  parental_block_host: family-block.dns.adguard.com
  rewrites:
    - domain: home.example.com
      answer: 192.0.2.20
  filters_update_interval: 24
  blocked_response_ttl: 10
  filtering_enabled: true
  protection_enabled: true
clients:
  runtime_sources:
    whois: true
  persistent: []
log:
  enabled: true
os:
  group: ""
schema_version: 34
""".replace('{A}', A).replace('{OLD1}', OLD1).replace('{OLDW}', OLDW)

SYSTEMCTL = r'''#!/usr/bin/env python3
import json, os, re, shutil, sys
st = os.environ['FAKE_STATE']
def p(n): return os.path.join(st, n)
def rd(n, d=''):
    try:
        return open(p(n)).read()
    except OSError:
        return d
open(p('calls'), 'a').write('systemctl ' + ' '.join(sys.argv[1:]) + '\n')
a = sys.argv[1:]
if a[0] == 'is-active':
    sys.exit(0 if rd('svc') == 'active' else 3)
if a[0] == 'stop':
    open(p('svc'), 'w').write('inactive')
    if os.path.exists(os.environ['AGH_LOCK']):
        import fcntl
        try:
            fcntl.flock(open(os.environ['AGH_LOCK']), fcntl.LOCK_EX | fcntl.LOCK_NB)
            open(p('calls'), 'a').write('the updater could start now\n')
        except OSError:
            open(p('calls'), 'a').write('the updater is locked out\n')
    sys.exit(0)
if a[0] != 'start':
    sys.exit(0)
y = open(os.environ['AGH_YAML']).read()
def block(key):
    m = re.search(r'^' + key + r':.*?(?=^[A-Za-z_]+:)', y, re.S | re.M)
    return m.group(0) if m else ''
def lists(key):
    return [(u.strip("'"), i) for e, u, i in re.findall(r"- enabled: (\w+)\n\s+url: ('?[^\n]*?'?)\n\s+name: [^\n]*\n\s+id: (\d+)", block(key)) if e == 'true']
fixtures = json.loads(rd('fixtures.json'))
skip = set(json.loads(rd('no_download', '[]')))
empty = set(json.loads(rd('empty_download', '[]')))
ignore = set(json.loads(rd('ignore', '[]')))
fdir = os.path.join(os.environ['AGH_DATA'], 'filters')
blocked, allowed = set(), set()
for key in ('filters', 'whitelist_filters'):
    for url, i in lists(key):
        dst = os.path.join(fdir, i + '.txt')
        if url in fixtures and url not in skip:
            open(dst, 'w').write('' if url in empty else fixtures[url])
        if url in ignore or (key == 'whitelist_filters' and 'allowlists' in ignore) or not os.path.exists(dst):
            continue
        for line in open(dst):
            m = re.match(r'^(@@)?\|\|([^\^/$|]+)\^', line.strip())
            if m:
                (allowed if m.group(1) else blocked).add(m.group(2))
if 'user_rules' not in ignore:
    for r in re.findall(r"^  - '(@@\|\|[^']*)'$", block('user_rules'), re.M):
        m = re.match(r'^@@\|\|([^\^/$|]+)\^(\$important)?$', r)
        if m:
            allowed.add(m.group(1))
open(p('rules.json'), 'w').write(json.dumps({'blocked': sorted(blocked), 'allowed': sorted(allowed)}))
new = 'https://lists.test/b.txt' in y
open(p('loaded'), 'a').write(('new' if new else 'old') + '\n')
if os.path.exists(p('nostart')):
    open(p('svc'), 'w').write('failed')
    sys.exit(1)
dead = os.path.exists(p('dead_always')) or (new and os.path.exists(p('dead_on_new')))
open(p('svc'), 'w').write('dead' if dead else 'active')
'''

DIG = r'''#!/usr/bin/env python3
import json, os, re, sys
st = os.environ['FAKE_STATE']
def rd(n, d=''):
    try:
        return open(os.path.join(st, n)).read()
    except OSError:
        return d
open(os.path.join(st, 'calls'), 'a').write('dig ' + ' '.join(sys.argv[1:]) + '\n')
a = sys.argv[1:]
server = next((x[1:] for x in a if x.startswith('@')), '')
name = next((x for x in a if not x.startswith(('@', '+')) and x != 'A'), '')
if rd('svc') != 'active' or server != rd('listen'):
    print(';; connection timed out; no servers could be reached')
    sys.exit(9)
r = json.loads(rd('rules.json', '{"blocked": [], "allowed": []}'))
def cov(n, s):
    parts = n.split('.')
    return any('.'.join(parts[i:]) in s for i in range(len(parts)))
blocked, allowed = set(r['blocked']), set(r['allowed'])
if cov(name, blocked) and not cov(name, allowed):
    print('0.0.0.0')
elif name in ('example.com', 'messenger.test', 't.co', 'bank.test', 'ref-allowed.test', 'old-allowed.test'):
    print('93.184.215.14')
'''

CHECKCONFIG = r'''#!/bin/sh
echo "AdGuardHome $*" >> "$FAKE_STATE/calls"
[ -e "$FAKE_STATE/touch_yaml" ] && echo "# changed in the UI" >> "$AGH_YAML"
[ -e "$FAKE_STATE/checkconfig_fail" ] && { echo "[fatal] bad config" >&2; exit 1; }
exit 0
'''


class Case:
    def __init__(self, yaml=YAML, sett=None, ignore=(), no_download=(), empty_download=(), flags=(), listen='10.0.0.53', updater=True,
                 local='# this host only\n\n@@||local-only.test^\n@@||bank.test^\n'):
        self.root = tempfile.mkdtemp(prefix='aghlists-')
        r = self.root
        self.bin, self.st, self.data, self.state = (os.path.join(r, x) for x in ('bin', 'fake', 'data', 'state'))
        self.lock = os.path.join(r, 'updater', 'lock')
        for d in (self.bin, self.st, os.path.join(self.data, 'filters'), *([os.path.dirname(self.lock)] if updater else [])):
            os.makedirs(d)
        for n, body in (('systemctl', SYSTEMCTL), ('dig', DIG), ('AdGuardHome', CHECKCONFIG),
                        ('logger', '#!/bin/sh\necho "logger $*" >> "$FAKE_STATE/calls"\n')):
            self.write(os.path.join(self.bin, n), body, 0o755)
        self.yaml = os.path.join(r, 'AdGuardHome.yaml')
        self.write(self.yaml, yaml, 0o600)
        self.local = os.path.join(r, 'agh-local-rules')
        if local is not None:
            self.write(self.local, local, 0o644)
        self.set = os.path.join(r, 'blocklists.json')
        self.write(self.set, json.dumps(SET if sett is None else sett), 0o644)
        for n, v in (('fixtures.json', json.dumps(FIXTURES)), ('listen', listen), ('ignore', '[]'), ('no_download', '[]')):
            self.write(os.path.join(self.st, n), v, 0o644)
        for f in ('1674919526.txt.old', '1680581036.txt.old'):
            self.write(os.path.join(self.data, 'filters', f), 'x' * 1000, 0o644)
        self.env = {**os.environ, 'PATH': self.bin + ':' + os.environ['PATH'], 'FAKE_STATE': self.st, 'AGH_YAML': self.yaml,
                    'AGH_DATA': self.data, 'AGH_BIN': os.path.join(self.bin, 'AdGuardHome'), 'AGH_STATE': self.state,
                    'LIST_WAIT': '2', 'DNS_WAIT': '2', 'AGH_TEST': '1', 'AGH_LOCAL': os.path.join(r, 'agh-local-rules'),
                    'AGH_LOCK': self.lock}
        subprocess.run([os.path.join(self.bin, 'systemctl'), 'start', 'AdGuardHome'], env=self.env, check=True)   # the host as it is
        self.write(os.path.join(self.st, 'ignore'), json.dumps(list(ignore)), 0o644)
        self.write(os.path.join(self.st, 'no_download'), json.dumps(list(no_download)), 0o644)
        self.write(os.path.join(self.st, 'empty_download'), json.dumps(list(empty_download)), 0o644)
        for f in flags:
            self.write(os.path.join(self.st, f), '', 0o644)
        self.before = open(self.yaml).read()

    @staticmethod
    def write(path, body, mode):
        with open(path, 'w') as f:
            f.write(body)
        os.chmod(path, mode)

    def run(self, *args, env=None):
        self.write(os.path.join(self.st, 'calls'), '', 0o644)
        try:
            p = subprocess.run([sys.executable, TOOL, '--set', self.set, *args], env=env or self.env, capture_output=True,
                               text=True, timeout=120)
            self.rc, self.out = p.returncode, p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            self.rc, self.out = 'timeout', ''
        self.calls = open(os.path.join(self.st, 'calls')).read().splitlines()
        self.now = open(self.yaml).read()
        return self

    def files(self):
        return sorted(os.listdir(os.path.join(self.data, 'filters')))

    def says(self, t):
        return t in self.out

    def has(self, prefix):
        return any(c.startswith(prefix) for c in self.calls)

    def svc(self):
        return open(os.path.join(self.st, 'svc')).read()

    def block(self, text, key):
        return next(lines for k, lines in blocks(text) if k == key)

    def done(self):
        shutil.rmtree(self.root, ignore_errors=True)


def blocks(text):
    out, key, cur = [], None, []
    for line in text.split('\n'):
        m = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):', line)
        if m:
            out.append((key, cur))
            key, cur = m.group(1), []
        cur.append(line)
    out.append((key, cur))
    return out


cases = []


def case(**kw):
    c = Case(**kw)
    cases.append(c)
    return c


if os.name != 'posix':
    print('FAIL the test runs on Linux only')
    sys.exit(1)

# --- --check ---
c = case().run('--check')
ok('check: exit 3 when the host differs', c.rc == 3)
ok('check: lists what goes and what comes', c.says(f'- blocklist old one ({OLD1})') and c.says(f'+ blocklist List B ({B})')
   and c.says(f'- allowlist whitelist.txt ({OLDW})') and c.says(f"+ allowlist HaGeZi's Allowlist Referral ({R})"))
ok('check: a kept list shows its new name', c.says("~ blocklist List A's ads"))
ok("check: the host's local rules count as wanted", c.says("+ rule '@@||local-only.test^'"))
ok('check: rules that change, the empty one included', c.says("- rule '@@||bank.test'") and c.says("- rule ''") and c.says("+ rule '@@||bank.test^'"))
ok('check: the update interval', c.says('~ filters_update_interval 24 to 12'))
ok('check: nothing changed, nothing stopped', c.now == c.before and not c.has('systemctl stop') and not os.path.exists(c.state))

# --- the apply ---
c = upd = case().run('--apply')
ok('apply: exit 0 and "applied"', c.rc == 0 and c.says('applied: 3 blocklists, 1 allowlists, 5 rules; every check passed'))
ok("apply: the host's local rules follow the set's, comments and repeats left out", lambda: [l for l in c.block(c.now, 'user_rules')][1:]
   == ["  - '@@||messenger.test^'", "  - '@@||t.co^$important'", "  - '@@||bank.test^'", "  - '@@||metrics.test^$client=192.0.2.91'",
       "  - '@@||local-only.test^'"])
ok("apply: a local rule is tested like the set's", c.has('dig +time=2 +tries=1 @10.0.0.53 local-only.test'))
ok('apply: stop then start, once each', [x for x in c.calls if x.startswith(('systemctl stop', 'systemctl start'))]
   == ['systemctl stop AdGuardHome', 'systemctl start AdGuardHome'])
ok('apply: everything outside the four parts stays byte for byte', lambda: [(k, l) for k, l in blocks(c.before) if k not in ('filters', 'whitelist_filters', 'user_rules', 'filtering')]
   == [(k, l) for k, l in blocks(c.now) if k not in ('filters', 'whitelist_filters', 'user_rules', 'filtering')])
ok('apply: in filtering only the interval changes', lambda: [l for l in c.block(c.now, 'filtering') if l not in c.block(c.before, 'filtering')]
   == ['  filters_update_interval: 12'] and len(c.block(c.now, 'filtering')) == len(c.block(c.before, 'filtering')))
ok('apply: the kept list keeps its id, the new ones get fresh unique ids', lambda: re.findall(r'id: (\d+)', '\n'.join(c.block(c.now, 'filters')))[0] == '1'
   and len(set(re.findall(r'id: (\d+)', '\n'.join(c.block(c.now, 'filters') + c.block(c.now, 'whitelist_filters'))))) == 4
   and not {'1674919511', '1674919510'} & set(re.findall(r'id: (\d+)', c.now)))
ok('apply: names and rules are quoted', "    name: 'List A''s ads'" in c.now and "    name: 'List C: with a colon'" in c.now
   and "  - '@@||t.co^$important'" in c.now and "  - '@@||metrics.test^$client=192.0.2.91'" in c.now)
ok('apply: the saved YAML is the one before, root only', lambda: open(os.path.join(c.state, 'AdGuardHome.yaml.before')).read() == c.before
   and stat.S_IMODE(os.stat(os.path.join(c.state, 'AdGuardHome.yaml.before')).st_mode) == 0o600
   and stat.S_IMODE(os.stat(c.state).st_mode) == 0o700)
ok('apply: the new YAML stays root only', stat.S_IMODE(os.stat(c.yaml).st_mode) == 0o600)
ok('apply: --check-config ran on a copy, the copy is gone', lambda: any(x.startswith(f'AdGuardHome --check-config -c {c.state}/check/AdGuardHome.yaml') for x in c.calls)
   and not os.path.exists(os.path.join(c.state, 'check', 'AdGuardHome.yaml')))
ok('apply: the old lists\' files and the .old leftovers are deleted, the new ones stay', lambda: c.files() == sorted(
   f'{i}.txt' for i in re.findall(r'id: (\d+)', '\n'.join(c.block(c.now, 'filters') + c.block(c.now, 'whitelist_filters')))))
ok('apply: a canary per blocklist, each answered 0.0.0.0', c.has('dig +time=2 +tries=1 @10.0.0.53 a-only1.test A +short')
   and c.has('dig +time=2 +tries=1 @10.0.0.53 b-only.test A +short') and c.has('dig +time=2 +tries=1 @10.0.0.53 c-only.test A +short'))
ok("apply: no canary another list covers through a parent, none an exception allows",
   not c.has('dig +time=2 +tries=1 @10.0.0.53 a-covered.example-parent.com') and not c.has('dig +time=2 +tries=1 @10.0.0.53 a-excepted.test'))
ok('apply: the allowlist and the custom rules are tested', c.has('dig +time=2 +tries=1 @10.0.0.53 ref-allowed.test')
   and c.has('dig +time=2 +tries=1 @10.0.0.53 bank.test') and c.has('dig +time=2 +tries=1 @10.0.0.53 messenger.test'))
ok('apply: a $client rule is not tested from the server itself', not c.has('dig +time=2 +tries=1 @10.0.0.53 metrics.test'))
ok('apply: the updater is locked out while AdGuard Home is stopped', 'the updater is locked out' in c.calls and 'the updater could start now' not in c.calls)
ok('apply: syslog tag agh-lists', c.has('logger -t agh-lists -- applied'))
try:
    import yaml as pyyaml
    ok('apply: the new YAML is valid YAML and says what the set says', lambda: (lambda d: [f['url'] for f in d['filters']] == [A, B, C]
       and [f['name'] for f in d['filters']] == ["List A's ads", 'List B', 'List C: with a colon']
       and [f['url'] for f in d['whitelist_filters']] == [R] and d['user_rules'] == [r['rule'] for r in SET['user_rules']] + ['@@||local-only.test^']
       and d['filtering']['filters_update_interval'] == 12 and d['schema_version'] == 34)(pyyaml.safe_load(c.now)))
except ImportError:
    print('note: PyYAML is not installed here; the YAML parse check is skipped')
c2 = case(local=None).run('--apply')
ok('no local rules file: the set alone', c2.rc == 0 and c2.says('applied: 3 blocklists, 1 allowlists, 4 rules'))
c2 = case(yaml=c.now).run('--check')
ok('check after the apply: exit 0, the same', c2.rc == 0 and c2.says('check: the same'))
c3 = case(yaml=c.now).run('--apply')
ok('apply when already the same: exit 0, nothing stopped', c3.rc == 0 and c3.says('nothing to change') and not c3.has('systemctl stop'))

c = case(sett={**SET, 'blocklists': SET['blocklists'] + [{'name': 'Rewrites only', 'url': DR, 'why': 'd'}]}).run('--apply')
ok('a list whose rules all carry a modifier: applied, with a note that it was not tested', c.rc == 0 and c.says('applied: 4 blocklists')
   and c.says('note: Rewrites only: not tested, it has no plain rule'))

c = case(sett={**SET, 'blocklists': SET['blocklists'] + [{'name': 'Twin', 'url': TW, 'why': 't'}]}).run('--apply')
ok('a list that the others cover: applied, with a note', c.rc == 0 and c.says('applied: 4 blocklists') and c.says('note: Twin: the other lists block all it has'))
ok('a list with a domain of its own: no such note', c.out.count('the other lists block all it has') == 1)
c = case(updater=False).run('--apply')
ok('a host without the updater: applied', c.rc == 0 and c.says('applied: 3 blocklists') and not os.path.exists(c.lock))

# --- refusals before anything changes ---
c = case()
with open(c.lock, 'w') as held:
    fcntl.flock(held, fcntl.LOCK_EX)
    c.run('--apply')
ok('the updater at work: STOP, nothing changed', c.rc == 1 and c.says('agh_autoupdate.sh is at work') and c.now == c.before and not c.has('systemctl stop'))
ok('after it: applied', lambda: c.run('--apply').rc == 0 and c.says('applied: 3 blocklists'))
c = case(yaml=YAML.replace('  blocking_mode: default', '  blocking_mode: nxdomain')).run('--apply')
ok('blocking_mode nxdomain: STOP, nothing changed', c.rc == 1 and c.says('blocking_mode is nxdomain') and c.now == c.before and not c.has('systemctl stop'))
c = case(listen='10.0.0.99').run('--apply')
ok('AdGuard Home not answering before: STOP, nothing changed', c.rc == 1 and c.says('not answering') and c.now == c.before and not c.has('systemctl stop'))
c = case(flags=('checkconfig_fail',)).run('--apply')
ok('--check-config rejecting the new YAML: STOP, nothing changed', c.rc == 1 and c.says('rejects the new YAML') and c.now == c.before
   and not c.has('systemctl stop'))
c = case(flags=('touch_yaml',)).run('--apply')
ok('the YAML changing while prepared: STOP, started again, the change kept', c.rc == 1 and c.says('the YAML changed') and c.now == c.before + '# changed in the UI\n'
   and c.svc() == 'active' and c.has('systemctl start'))
c = case(yaml=YAML.replace('    - 10.0.0.53\n  port: 53', '    - 0.0.0.0\n  port: 53')).run('--apply')
ok('bind_hosts 0.0.0.0 and no --listen: STOP', c.rc == 1 and c.says('give --listen') and c.now == c.before)
c = case(yaml=YAML.replace('    - 10.0.0.53\n  port: 53', '    - 0.0.0.0\n  port: 53')).run('--apply', '--listen', '10.0.0.53')
ok('--listen given: applied', c.rc == 0 and c.says('applied'))
env = {k: v for k, v in case().env.items() if k != 'AGH_TEST'}
c = cases[-1].run('--apply', env=env)
ok('not root: STOP, nothing changed', (os.geteuid() == 0) or (c.rc == 1 and c.says('run --apply as root') and c.now == c.before))
for bad, why in (({**SET, 'blocklists': [{'name': 'x', 'url': 'http://lists.test/x.txt'}]}, 'an http URL'),
                 ({**SET, 'blocklists': SET['blocklists'] + [SET['blocklists'][0]]}, 'a URL twice'),
                 ({**SET, 'blocklists': []}, 'no blocklists'),
                 ({**SET, 'filters_update_interval': 0}, 'an interval of 0'),
                 ({**SET, 'filters_update_interval': '12'}, 'an interval that is not a number'),
                 ({**SET, 'user_rules': [{'rule': '@@||a.test^\n||b.test^'}]}, 'a rule with a line break'),
                 ({**SET, 'blocklists': [{'name': 'two\nlines', 'url': A}]}, 'a name with a line break')):
    c = case(sett=bad).run('--apply')
    ok(f'a set with {why}: STOP, nothing changed', c.rc == 1 and c.says('STOP: ') and c.now == c.before and not c.has('systemctl'))

# --- failures after the start: the saved YAML goes back ---
for kw, text, label in (({'no_download': [C]}, 'not downloaded within 2 s: List C: with a colon', 'a list that does not download'),
                        ({'empty_download': [B]}, 'not downloaded within 2 s: List B', 'a list that downloads empty'),
                        ({'ignore': [A]}, "List A's ads: a-only1.test is answered", 'list A not in force'),
                        ({'ignore': [B]}, 'List B: b-only.test is answered', 'list B not in force'),
                        ({'ignore': ['allowlists']}, "HaGeZi's Allowlist Referral: ref-allowed.test is answered ['0.0.0.0']", 'the allowlist not in force'),
                        ({'ignore': ['user_rules']}, "bank.test is answered ['0.0.0.0']", 'the custom rules not in force'),
                        ({'flags': ('dead_on_new',)}, 'no DNS answer within 2 s of the start', 'no answer after the start')):
    c = case(**kw).run('--apply')
    ok(f'{label}: ROLLED BACK, exit 1, says why', c.rc == 1 and c.says('ROLLED BACK: ') and c.says(text))
    ok(f'{label}: the saved YAML is back and answers', c.now == c.before and c.svc() == 'active' and c.says('and AdGuard Home answers'))
    ok(f'{label}: two stops and two starts', sum(x.startswith('systemctl stop') for x in c.calls) == 2 and sum(x.startswith('systemctl start') for x in c.calls) == 2)
    ok(f'{label}: no list file deleted', all(f in c.files() for f in ('1.txt', '1674919511.txt', '1674919510.txt', '1674919526.txt.old')))
c = case(flags=('dead_always',)).run('--apply')
ok('the old YAML not answering either: ROLLED BACK, says so', c.rc == 1 and c.says('does not answer on 10.0.0.53: check by hand') and c.now == c.before)

# --- across every run ---
ok('no run timed out', all(x.rc != 'timeout' for x in cases))
ok('the YAML is never left half written', all(not os.path.exists(x.yaml + '.agh-lists') for x in cases))

# --- the real set ---
real = json.load(open(os.path.join(HERE, 'blocklists.json')))
urls = [x['url'] for x in real['blocklists'] + real['allowlists']]
ok('the set: every list from AdGuard\'s registry, over https, none twice', all(u.startswith('https://adguardteam.github.io/HostlistsRegistry/assets/filter_') for u in urls)
   and len(set(urls)) == len(urls))
ok('the set: every list and rule says why', all(x.get('why') for x in real['blocklists'] + real['allowlists'] + real['user_rules']))
ok('the set: every domain allow rule ends in ^ (no prefix matches)', all(re.match(r'^@@\|\|[a-z0-9.-]+\^(\$.*)?$', r['rule']) for r in real['user_rules']))
ok('the set: no list that blocks Tailscale (the encrypted-DNS/VPN bypass list, filter_52)', all(not u.endswith('/filter_52.txt') for u in urls))

for x in cases:
    x.done()
print(f'== {sum(results)} of {len(results)} checks pass')
sys.exit(0 if all(results) else 1)
