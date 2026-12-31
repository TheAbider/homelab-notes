#!/usr/bin/env python3
"""The same DNS filtering on every AdGuard Home you have: writes the blocklists, allowlists and custom rules of
blocklists.json into AdGuardHome.yaml, then checks them on the running server. Run as root on the host:

  agh_lists.py --check     changes nothing: what differs between this host and the set; exit 0 when the same, 3 when not
  agh_lists.py --apply     makes them the same. Saves the YAML (STATE/AdGuardHome.yaml.before), has the installed binary
                           check the new one (--check-config, on a copy), stops AdGuard Home, puts the new YAML in place,
                           starts it, and checks: DNS answers; every list's file is there with rules in it; for each
                           blocklist, a domain only it blocks is answered 0.0.0.0; a domain that a blocklist blocks and
                           the allowlist lets through, the custom allow rules' domains and example.com are answered
                           normally. Any failure puts the saved YAML back and starts AdGuard Home again (exit 1).
                           After a success, the files of lists no longer used and AdGuard's *.old leftovers are deleted.
                           It holds the lock of agh_autoupdate.sh meanwhile, because both stop and start AdGuard Home:
                           while an update runs, it changes nothing and says so.

The custom rules are the set's, then this host's own from /etc/agh-lists/local-rules (AGH_LOCAL), one per line, # for
comments: rules for this host only, or ones you don't want in a repository.
Only four parts of the YAML change: filters, whitelist_filters, user_rules and filtering.filters_update_interval;
everything else stays as it is, byte for byte. A list already there keeps its id, so its file is reused; a new one gets
a fresh id. The DNS gap is one stop and start, a second or two; a new list blocks from when AdGuard Home has downloaded it.
Options: --set FILE (default: blocklists.json beside this file), --listen ADDRESS (default: the first bind host).
AGH_YAML, AGH_DATA, AGH_BIN, AGH_STATE, AGH_LOCK, LIST_WAIT and DNS_WAIT move the paths and the waits (the tests use them);
AGH_TEST lets --apply run without root, for the tests only.
"""
import fcntl
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
YAML = os.environ.get('AGH_YAML', '/opt/AdGuardHome/AdGuardHome.yaml')
DATA = os.environ.get('AGH_DATA', '/opt/AdGuardHome/data')
BIN = os.environ.get('AGH_BIN', '/opt/AdGuardHome/AdGuardHome')
STATE = os.environ.get('AGH_STATE', '/var/lib/agh-lists')
LOCAL = os.environ.get('AGH_LOCAL', '/etc/agh-lists/local-rules')
LOCK = os.environ.get('AGH_LOCK', '/var/lib/agh-autoupdate/lock')     # the updater's
LIST_WAIT = int(os.environ.get('LIST_WAIT', '600'))
DNS_WAIT = int(os.environ.get('DNS_WAIT', '60'))
UNIT = 'AdGuardHome'
TOP = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*):(.*)$')


def log(msg):
    print(msg, flush=True)
    subprocess.run(['logger', '-t', 'agh-lists', '--', msg], stderr=subprocess.DEVNULL)


def stop(msg, code=1):
    log(msg)
    sys.exit(code)


# --- the YAML, read and written as text ---------------------------------------------------------------------------

def blocks(text):
    """The YAML as [(key, [lines])]: each top-level key with the lines up to the next one (key None: lines before the
    first key)."""
    out, key, cur = [], None, []
    for line in text.split('\n'):
        m = TOP.match(line)
        if m:
            out.append((key, cur))
            key, cur = m.group(1), []
        cur.append(line)
    out.append((key, cur))
    return out


def unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return v[1:-1].replace('\\"', '"').replace('\\\\', '\\')
    return v


def quote(v):
    return "'" + str(v).replace("'", "''") + "'"


def items(lines):
    """A block's list of maps ('  - k: v' then '    k: v'); [] for 'key: []'."""
    res, cur = [], None
    for line in lines[1:]:
        m = re.match(r'^  - (\w+):\s*(.*)$', line)
        if m:
            cur = {m.group(1): unquote(m.group(2))}
            res.append(cur)
            continue
        m = re.match(r'^    (\w+):\s*(.*)$', line)
        if m and cur is not None:
            cur[m.group(1)] = unquote(m.group(2))
    return res


def scalars(lines):
    """A block's list of strings ('  - value')."""
    return [unquote(m.group(1)) for m in (re.match(r'^  - (.*)$', l) for l in lines[1:]) if m]


def read_live(text):
    b = dict((k, v) for k, v in blocks(text) if k)
    for need in ('filters', 'whitelist_filters', 'user_rules', 'filtering', 'dns'):
        if need not in b:
            stop(f'STOP: AdGuardHome.yaml has no {need} section')
    fl = b['filtering']
    interval = next((m.group(1) for m in (re.match(r'^  filters_update_interval:\s*(\d+)\s*$', l) for l in fl) if m), None)
    mode = next((m.group(1) for m in (re.match(r'^  blocking_mode:\s*(\S+)\s*$', l) for l in fl) if m), None)
    binds, on = [], False
    for l in b['dns']:
        if re.match(r'^  bind_hosts:', l):
            on = True
            continue
        if on:
            m = re.match(r'^    - (\S+)$', l)
            if not m:
                break
            binds.append(unquote(m.group(1)))
    return {'filters': items(b['filters']), 'whitelist_filters': items(b['whitelist_filters']),
            'user_rules': scalars(b['user_rules']), 'interval': interval, 'blocking_mode': mode, 'binds': binds}


def render_lists(key, lists):
    if not lists:
        return [f'{key}: []']
    out = [f'{key}:']
    for f in lists:
        out += ['  - enabled: true', f'    url: {quote(f["url"])}', f'    name: {quote(f["name"])}', f'    id: {f["id"]}']
    return out


def render(text, want):
    """The YAML with the four parts replaced and everything else as it was."""
    out = []
    for key, lines in blocks(text):
        if key == 'filters':
            lines = render_lists('filters', want['filters'])
        elif key == 'whitelist_filters':
            lines = render_lists('whitelist_filters', want['whitelist_filters'])
        elif key == 'user_rules':
            lines = ['user_rules: []'] if not want['user_rules'] else ['user_rules:'] + [f'  - {quote(r)}' for r in want['user_rules']]
        elif key == 'filtering':
            lines = [re.sub(r'^(  filters_update_interval:\s*)\d+\s*$', lambda m: m.group(1) + str(want['interval']), l) for l in lines]
        out += lines
    return '\n'.join(out)


# --- the set ----------------------------------------------------------------------------------------------------------

def load_set(path):
    try:
        s = json.load(open(path, encoding='utf-8'))
    except (OSError, ValueError) as e:
        stop(f'STOP: cannot read the set {path}: {e}')
    lists = s.get('blocklists', []) + s.get('allowlists', [])
    urls = [x.get('url', '') for x in lists]
    if not s.get('blocklists') or any(not re.match(r'^https://\S+$', u) for u in urls) or len(set(urls)) != len(urls):
        stop('STOP: the set needs blocklists, each list an https URL, no URL twice')
    if any(not x.get('name') or '\n' in x['name'] for x in lists):
        stop('STOP: every list in the set needs a one-line name')
    rules = [r.get('rule', '') for r in s.get('user_rules', [])]
    if any(not r or '\n' in r for r in rules):
        stop('STOP: every custom rule in the set must be one non-empty line')
    iv = s.get('filters_update_interval')
    if not isinstance(iv, int) or not 1 <= iv <= 168:
        stop('STOP: filters_update_interval must be a whole number of hours, 1 to 168')
    return s


def local_rules():
    """This host's own rules: one per line, blank lines and # comments skipped; [] when there is no such file."""
    try:
        lines = open(LOCAL, encoding='utf-8').read().splitlines()
    except FileNotFoundError:
        return []
    except OSError as e:
        stop(f'STOP: cannot read {LOCAL}: {e}')
    return [l.strip() for l in lines if l.strip() and not l.strip().startswith('#')]


def wanted(s, live):
    """The four parts as they should be: lists keep the id they have here (by URL), new ones get fresh ids."""
    rules = [r['rule'] for r in s.get('user_rules', [])]
    have = {f.get('url'): f.get('id') for f in live['filters'] + live['whitelist_filters']}
    used = {int(i) for i in have.values() if str(i).isdigit()}
    nxt = max([int(time.time())] + [i + 1 for i in used])

    def ids(lst):
        nonlocal nxt
        out = []
        for x in lst:
            i = have.get(x['url'])
            if not str(i).isdigit():
                i, nxt = nxt, nxt + 1
            out.append({'name': x['name'], 'url': x['url'], 'id': int(i)})
        return out
    return {'filters': ids(s['blocklists']), 'whitelist_filters': ids(s.get('allowlists', [])),
            'user_rules': rules + [r for r in local_rules() if r not in rules], 'interval': s['filters_update_interval']}


def as_read(live, want):
    """What read_live gives for the YAML once it holds `want`: the four parts from the set, the rest as it was."""
    def lst(fs):
        return [{'enabled': 'true', 'url': f['url'], 'name': f['name'], 'id': str(f['id'])} for f in fs]
    return {**live, 'filters': lst(want['filters']), 'whitelist_filters': lst(want['whitelist_filters']),
            'user_rules': want['user_rules'], 'interval': str(want['interval'])}


def differences(live, want):
    d = []
    for key, label in (('filters', 'blocklist'), ('whitelist_filters', 'allowlist')):
        now = {f.get('url'): f for f in live[key]}
        new = {f['url']: f for f in want[key]}
        d += [f'- {label} {now[u].get("name")} ({u})' for u in now if u not in new]
        d += [f'+ {label} {new[u]["name"]} ({u})' for u in new if u not in now]
        d += [f'~ {label} {new[u]["name"]}: enabled' for u in new if u in now and now[u].get('enabled') != 'true']
        d += [f'~ {label} {new[u]["name"]}: renamed from {now[u].get("name")!r} ({u})' for u in new if u in now and now[u].get('name') != new[u]['name']]
    d += [f'- rule {r!r}' for r in live['user_rules'] if r not in want['user_rules']]
    d += [f'+ rule {r!r}' for r in want['user_rules'] if r not in live['user_rules']]
    if set(live['user_rules']) == set(want['user_rules']) and live['user_rules'] != want['user_rules']:
        d.append('~ rules: the same rules in another order')
    if str(want['interval']) != str(live['interval']):
        d.append(f'~ filters_update_interval {live["interval"]} to {want["interval"]}')
    return d


# --- the running server ----------------------------------------------------------------------------------------------

def updater_kept_out():
    """The updater's lock, held as long as the file given back is open; None on a host without the updater."""
    if not os.path.isdir(os.path.dirname(LOCK)):
        return None
    f = open(LOCK, 'a')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        stop('STOP: agh_autoupdate.sh is at work right now; nothing changed, run it again in a few minutes')
    return f


def dig(listen, name, tcp=False):
    """dig's answers for name (errors are not answers), or None when nothing answered."""
    cmd = ['dig', '+time=2', '+tries=1', f'@{listen}', name, 'A', '+short'] + (['+tcp'] if tcp else [])
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return None
    ans = [l.strip() for l in p.stdout.splitlines() if l.strip() and not l.startswith(';')]
    if p.returncode != 0 or any('timed out' in l or 'no servers' in l for l in p.stdout.splitlines()):
        return None
    return ans


def systemctl(*args):
    return subprocess.run(['systemctl', *args], capture_output=True, text=True).returncode == 0


def wait_dns(listen, secs=None):
    end = time.time() + (DNS_WAIT if secs is None else secs)
    while time.time() < end:
        a = dig(listen, 'example.com')
        if a and '0.0.0.0' not in a:
            return True
        time.sleep(1)
    return False


def rules_of(path):
    """(blocked domains, allowed domains, allowed patterns, number of rules) of a list file in adblock syntax. Only plain
    rules (||domain^) count as blocked domains: a rule with a modifier ($dnsrewrite, $client...) answers otherwise."""
    block, allow, wild, n = set(), set(), [], 0
    try:
        lines = open(path, encoding='utf-8', errors='replace').read().splitlines()
    except OSError:
        return None
    for l in lines:
        l = l.strip()
        if not l or l[0] in '!#[':
            continue
        neg = l.startswith('@@')
        m = re.match(r'^(?:@@)?\|\|([^\^/$|]+)\^(\$.*)?$', l)
        if not m:
            continue
        n += 1
        d = m.group(1).lower()
        if neg:
            if '*' in d:
                wild.append(re.compile('^' + re.escape(d).replace('\\*', '.*') + '$'))
            else:
                allow.add(d)
        elif '*' not in d and not m.group(2):
            block.add(d)
    return block, allow, wild, n


def covered(name, domains, wild=()):
    parts = name.split('.')
    return any('.'.join(parts[i:]) in domains for i in range(len(parts))) or any(w.match(name) for w in wild)


def wait_files(want):
    """Every list's file present with rules in it, within LIST_WAIT seconds; the parsed rules per id."""
    end, got = time.time() + LIST_WAIT, {}
    ids = [f['id'] for f in want['filters'] + want['whitelist_filters']]
    while True:
        for i in ids:
            if i not in got:
                r = rules_of(os.path.join(DATA, 'filters', f'{i}.txt'))
                if r and r[3]:
                    got[i] = r
        if len(got) == len(ids) or time.time() >= end:
            return got
        time.sleep(min(5, LIST_WAIT))


def checks(listen, want, got):
    """([] when the server filters as the set says, else the failures; notes on what could not be tested)."""
    bad, notes = [], []
    allow, wild = set(), []
    for r in got.values():
        allow |= r[1]
        wild += r[2]
    user = {m.group(1).lower() for m in (re.match(r'^@@\|\|([^\^/$|]+)\^(\$important)?$', x) for x in want['user_rules']) if m}
    allow |= user
    blocked_by = {f['id']: got[f['id']][0] for f in want['filters']}
    for f in want['filters']:
        # a domain that no other list blocks, not even through a parent domain, and that nothing allows: if this list
        # is not in force, the domain is answered
        others = [v for k, v in blocked_by.items() if k != f['id']]
        mine = sorted(blocked_by[f['id']])
        canary = next((d for d in mine if not covered(d, allow, wild) and not any(covered(d, o) for o in others)), None)
        alone = canary is not None
        if not alone:
            canary = next((d for d in mine if not covered(d, allow, wild)), None)
        if canary is None:
            notes.append(f'{f["name"]}: not tested, it has no plain rule (each one carries a modifier)')
            continue
        a = dig(listen, canary)
        if a != ['0.0.0.0']:
            bad.append(f'{f["name"]}: {canary} is answered {a}, not 0.0.0.0')
        elif not alone:
            notes.append(f'{f["name"]}: the other lists block all it has, so nothing shows whether it works itself')
    for f in want['whitelist_filters']:
        canary = next((d for d in sorted(got[f['id']][1]) if d not in user and any(d in v for v in blocked_by.values())), None)
        if canary is None:
            continue   # nothing of it is blocked by the lists here: nothing to see
        a = dig(listen, canary)
        if a is None or '0.0.0.0' in a:
            bad.append(f'{f["name"]}: {canary} is answered {a}, but this allowlist lets it through')
    for d in sorted(user) + ['example.com']:
        a = dig(listen, d)
        if a is None or '0.0.0.0' in a:
            bad.append(f'{d} is answered {a}, but nothing should block it')
    return bad, notes


def main():
    args = sys.argv[1:]
    mode = '--apply' if '--apply' in args else '--check' if '--check' in args else None
    if not mode:
        print(__doc__)
        sys.exit(2)
    setfile = args[args.index('--set') + 1] if '--set' in args else os.path.join(HERE, 'blocklists.json')
    s = load_set(setfile)
    text = open(YAML, encoding='utf-8').read()
    live = read_live(text)
    want = wanted(s, live)
    listen = args[args.index('--listen') + 1] if '--listen' in args else (live['binds'] or [None])[0]
    if not listen or listen in ('0.0.0.0', '::'):
        stop('STOP: no address to ask: give --listen')
    diff = differences(live, want)
    for line in diff:
        print(line)
    if mode == '--check':
        log(f'check: {len(diff)} differences from {os.path.basename(setfile)}' if diff else f'check: the same as {os.path.basename(setfile)}')
        sys.exit(3 if diff else 0)

    if os.geteuid() != 0 and not os.environ.get('AGH_TEST'):
        stop('STOP: run --apply as root')
    if live['blocking_mode'] not in ('default', 'null_ip'):
        stop(f'STOP: blocking_mode is {live["blocking_mode"]}; the checks expect 0.0.0.0 answers (default or null_ip)')
    if not diff:
        log('apply: nothing to change')
        sys.exit(0)
    lock = updater_kept_out()   # noqa: F841 (open until this run ends)
    if not systemctl('is-active', '--quiet', UNIT) or not wait_dns(listen, 5):
        stop(f'STOP: AdGuard Home is not answering on {listen} before the change; nothing changed')
    new_text = render(text, want)
    if read_live(new_text) != as_read(live, want):
        stop('STOP: the new YAML does not read back as the set; nothing changed')
    os.makedirs(os.path.join(STATE, 'check'), mode=0o700, exist_ok=True)
    os.chmod(STATE, 0o700)
    before = os.path.join(STATE, 'AdGuardHome.yaml.before')
    with open(os.open(before, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
        f.write(text)
    chk = os.path.join(STATE, 'check', 'AdGuardHome.yaml')
    with open(os.open(chk, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
        f.write(new_text)
    p = subprocess.run([BIN, '--check-config', '-c', chk, '-w', os.path.join(STATE, 'check')], capture_output=True, text=True)
    os.remove(chk)
    if p.returncode != 0:
        stop(f'STOP: AdGuard Home rejects the new YAML ({(p.stdout + p.stderr).strip().splitlines()[-1:]}); nothing changed')

    log(f'apply: {len(diff)} changes; stopping AdGuard Home')
    t0 = time.time()
    systemctl('stop', UNIT)
    if open(YAML, encoding='utf-8').read() != text:
        systemctl('start', UNIT)
        stop('STOP: the YAML changed while the change was prepared; nothing changed, run it again')
    tmp = YAML + '.agh-lists'
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
        f.write(new_text)
    os.replace(tmp, YAML)
    systemctl('start', UNIT)
    why = None
    if not wait_dns(listen):
        why = f'no DNS answer within {DNS_WAIT} s of the start'
    else:
        log(f'apply: answering again after {time.time() - t0:.1f} s; waiting for the lists')
        got = wait_files(want)
        missing = [f['name'] for f in want['filters'] + want['whitelist_filters'] if f['id'] not in got]
        if missing:
            why = f'not downloaded within {LIST_WAIT} s: {", ".join(missing)}'
        else:
            bad, notes = checks(listen, want, got)
            for x in notes:
                log(f'note: {x}')
            if bad:
                why = '; '.join(bad)
    if why:
        systemctl('stop', UNIT)
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, YAML)
        systemctl('start', UNIT)
        back = wait_dns(listen)
        stop(f'ROLLED BACK: {why}. The saved YAML is back' + (' and AdGuard Home answers' if back else f', but AdGuard Home does not answer on {listen}: check by hand'))

    keep = {f'{f["id"]}.txt' for f in want['filters'] + want['whitelist_filters']}
    freed, gone = 0, 0
    fdir = os.path.join(DATA, 'filters')
    for n in sorted(os.listdir(fdir)):
        p = os.path.join(fdir, n)
        if os.path.isfile(p) and n not in keep and (re.match(r'^\d+\.txt$', n) or n.endswith('.txt.old')):
            freed += os.path.getsize(p)
            os.remove(p)
            gone += 1
    log(f'applied: {len(want["filters"])} blocklists, {len(want["whitelist_filters"])} allowlists, {len(want["user_rules"])} rules; '
        f'every check passed; {gone} old list files deleted ({freed / 1e6:.0f} MB)')


if __name__ == '__main__':
    main()
