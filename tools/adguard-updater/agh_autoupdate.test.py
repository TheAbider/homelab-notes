#!/usr/bin/env python3
"""The test of agh_autoupdate.sh, on Linux with bash, GNU tar and jq: python3 agh_autoupdate.test.py [script]

The script runs as a subprocess, the way the timer runs it, with its settings in the environment. Release files are
built here: tarballs holding a fake AdGuardHome (a shell script that reports its version and passes or fails
--check-config) and a fake signature, plus checksums.txt and the GitHub API's JSON. Fakes on PATH stand in for curl
(GitHub, the downloads, Telegram, Kuma), gpgv (a signature is good when it names the binary's SHA-256 and the signer
is the one the case says), systemctl (the service, its main PID, a /proc of symlinks, restart counts), dig (a DNS
server whose behaviour each version's profile sets: dead, slow, no TCP, no DNSSEC, other rewrite answers, a restart
loop, or a different binary), df, flock, id, sleep, logger and ionice. Nothing is downloaded, installed or restarted
for real, and no time passes. One line per check; exits 0 only when every check passes.
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, 'agh_autoupdate.sh')
FPR = '28645AC9776EC4C00BCE2AFC0FE641E7235E2EC6'
TOKEN = 'TESTTOKEN123:fake'          # stand-in credentials, plainly not real ones
KUMA = 'http://kuma.test/api/push/kumafaketoken42'
OLD, NEW = 'v0.107.74', 'v0.107.80'
YAML = 'http:\n  address: 10.0.0.53:80\nschema_version: 34\n'
NAMES = {'nas.home.example.com': '192.0.2.20', 'grafana.home.example.com': '192.0.2.20'}
results = []
# how every download of a release file starts on the command line (the API call has its own limits)
DOWNLOAD = 'curl -fsSL --retry 3 --retry-delay 20 --retry-all-errors --retry-max-time 1200 '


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


BINARY = '''#!/bin/sh
V=__V__
case "$1" in
--version) echo "AdGuard Home, version $V" ;;
--check-config)
  if [ -e "$FAKE_STATE/checkconfig_fail_$V" ]; then echo "[fatal] parsing config: line 3: bad" >&2; exit 1; fi
  while [ $# -gt 0 ]; do [ "$1" = -c ] && echo "# checked by $V" >> "$2"; shift; done
  echo "configuration file is ok" ;;
esac
'''

FAKES = {
    'curl': r'''#!/bin/sh
echo "curl $*" >> "$FAKE_STATE/calls"
out=; url=; cfg=; w=; data=
while [ $# -gt 0 ]; do
  case "$1" in
    -o) shift; out=$1 ;;
    -K) shift; [ "$1" = - ] && cfg=$(cat) ;;
    -w) shift; w=$1 ;;
    -m|--retry|--retry-delay|--retry-max-time|--speed-limit|--speed-time|-H) shift ;;
    --data-urlencode) shift; data="$data|$1" ;;
    -*) ;;
    *) url=$1 ;;
  esac
  shift
done
[ -n "$cfg" ] && url=$(printf '%s\n' "$cfg" | sed -n 's/^url = "\(.*\)"$/\1/p')
case "$url" in
  https://api.github.com/repos/AdguardTeam/AdGuardHome/releases/latest)
    [ -e "$FAKE_STATE/api_fail" ] && exit 22
    cat "$FAKE_STATE/api.json" ;;
  'https://api.github.com/repos/AdguardTeam/AdGuardHome/releases?per_page=50')
    [ -e "$FAKE_STATE/list_fail" ] && exit 22
    cat "$FAKE_STATE/list.json" ;;
  https://api.github.com/repos/AdguardTeam/AdGuardHome/releases/tags/*)
    [ -e "$FAKE_STATE/api_fail" ] && exit 22
    # GitHub answers 404 for a tag it does not have; tag_other: it answers with another release
    grep -q "\"tag_name\": \"${url##*/}\"" "$FAKE_STATE/api.json" || [ -e "$FAKE_STATE/tag_other" ] || exit 22
    cat "$FAKE_STATE/api.json" ;;
  https://github.com/AdguardTeam/AdGuardHome/releases/download/*)
    src="$FAKE_STATE/rel/${url#https://github.com/AdguardTeam/AdGuardHome/releases/download/}"
    [ -f "$src" ] || exit 22
    cp "$src" "$out" ;;
  https://api.telegram.org/bot*/sendMessage)
    echo "TG $url$data" >> "$FAKE_STATE/telegram"
    [ -n "$w" ] && printf 200 ;;
  http://kuma.test/api/push/*)
    echo "KUMA $url$data" >> "$FAKE_STATE/kuma"
    if [ -e "$FAKE_STATE/kuma_reject" ]; then echo '{"ok":false,"msg":"Monitor not found or not active."}'; else echo '{"ok":true}'; fi ;;
  *) echo "unexpected url $url" >> "$FAKE_STATE/calls"; exit 6 ;;
esac
exit 0
''',
    'gpgv': r'''#!/bin/sh
echo "gpgv $*" >> "$FAKE_STATE/calls"
sig=; file=; kr=
while [ $# -gt 0 ]; do
  case "$1" in
    --status-fd) shift ;;
    --keyring) shift; kr=$1 ;;
    *) if [ -z "$sig" ]; then sig=$1; else file=$1; fi ;;
  esac
  shift
done
fpr=$(cat "$FAKE_STATE/signer")
if [ -s "$kr" ] && [ "$(cat "$sig")" = "SIG:$(sha256sum "$file" | cut -d' ' -f1)" ]; then
  echo "[GNUPG:] NEWSIG devteam@adguard.com"
  echo "[GNUPG:] GOODSIG 0FE641E7235E2EC6 AdGuard <devteam@adguard.com>"
  echo "[GNUPG:] VALIDSIG $fpr 2026-08-18 1787067488 0 4 0 1 10 00 $fpr"
  exit 0
fi
echo "[GNUPG:] BADSIG 0FE641E7235E2EC6 AdGuard <devteam@adguard.com>"
exit 1
''',
    'systemctl': r'''#!/bin/sh
echo "systemctl $*" >> "$FAKE_STATE/calls"
st=$FAKE_STATE
new_pid() {
  p=$(( $(cat "$st/pid") + 1 )); echo "$p" > "$st/pid"; mkdir -p "$AGH_PROC/$p"
  if [ "$(cat "$st/prof")" = wrongexe ]; then ln -sfn "$st/other-binary" "$AGH_PROC/$p/exe"; else ln -sfn "$AGH_DIR/AdGuardHome" "$AGH_PROC/$p/exe"; fi
}
case "$1" in
stop) echo inactive > "$st/svc" ;;
start)
  v=$("$AGH_DIR/AdGuardHome" --version | sed 's/.*version //')
  prof=$(cat "$st/profile_$v" 2>/dev/null || echo good)
  echo "$prof" > "$st/prof"
  echo "$v" >> "$st/started"
  cat "$st/slow_each" > "$st/slow"
  [ "$prof" = settling ] && echo 1 > "$st/settle_left"
  [ -e "$st/yaml_rewrite_$v" ] && echo "# rewritten by $v" >> "$AGH_DIR/AdGuardHome.yaml"
  # AdGuard Home's own log: a file: output that every start overwrites from the top, or the journal
  line="start of $v"
  case "$prof" in dead|nostart|crashstart) line="$line
[fatal] $v cannot start: $prof" ;; esac
  if [ "$(cat "$st/logmode")" = file ]; then printf '%s\n' "$line" > "$st/agh.err"; else printf '%s\n' "$line" >> "$st/journal"; fi
  # a stop request in the middle of the swap (the unit's time limit, a shutdown), or a kill that no trap stops
  [ -e "$st/term_new" ] && [ "$v" = "$(cat "$st/term_new")" ] && kill -TERM "$PPID"
  if [ -e "$st/kill_new" ] && [ "$v" = "$(cat "$st/kill_new")" ]; then rm -f "$st/kill_new"; kill -KILL "$PPID"; fi
  if [ "$prof" = nostart ]; then echo failed > "$st/svc"; exit 1; fi
  echo active > "$st/svc"
  new_pid ;;
is-active) cat "$st/svc"; [ "$(cat "$st/svc")" = active ] ;;
is-system-running) if [ -e "$st/stopping" ]; then echo stopping; else echo running; fi ;;
cat)
  printf '[Service]\nExecStart=/opt/AdGuardHome/AdGuardHome "-s" "run"\n'
  [ "$(cat "$st/logmode")" = file ] && printf 'StandardOutput=file:/var/log/AdGuardHome.out\nStandardError=file:%s\n' "$st/agh.err" ;;
show)
  case "$3" in
    MainPID)
      if [ "$(cat "$st/svc")" != active ]; then echo 0; exit 0; fi
      if [ "$(cat "$st/prof")" = crashloop ]; then new_pid; echo $(( $(cat "$st/nrestarts") + 1 )) > "$st/nrestarts"; fi
      cat "$st/pid" ;;
    NRestarts)
      # a binary that dies at once: systemd's Restart=always starts it again and again
      [ "$(cat "$st/prof")" = crashstart ] && echo $(( $(cat "$st/nrestarts") + 1 )) > "$st/nrestarts"
      cat "$st/nrestarts" ;;
  esac ;;
esac
exit 0
''',
    'dig': r'''#!/bin/sh
echo "dig $*" >> "$FAKE_STATE/calls"
st=$FAKE_STATE
server=; name=; short=; tcp=
for a in "$@"; do
  case "$a" in
    @*) server=${a#@} ;;
    +short) short=1 ;;
    +tcp) tcp=1 ;;
    +*|A) ;;
    *) name=$a ;;
  esac
done
silent() { echo ";; connection timed out; no servers could be reached"; exit 9; }
[ "$server" = "$(cat "$st/listen")" ] || silent
[ "$(cat "$st/svc")" = active ] || silent
n=$(cat "$st/slow"); if [ "$n" -gt 0 ]; then echo $((n - 1)) > "$st/slow"; silent; fi
prof=$(cat "$st/prof")
case "$prof" in dead|nostart|crashstart) silent ;; esac
[ -n "$tcp" ] && [ "$prof" = notcp ] && silent
flags="qr rd ra"
case "$name" in
  example.com) status=NOERROR; ans=93.184.215.14; [ "$prof" = noad ] || flags="$flags ad" ;;
  adnxs.com) status=NOERROR
    n=$(cat "$st/settle_left" 2>/dev/null || echo 0)
    if [ "$prof" = nofilter ]; then ans=192.0.2.80
    elif [ "$prof" = nocanary ]; then ans=; status=NXDOMAIN
    elif [ "$n" -gt 0 ]; then echo $((n - 1)) > "$st/settle_left"; ans=192.0.2.80
    else ans=0.0.0.0; fi ;;
  dnssec-failed.org) if [ "$prof" = nodnssec ]; then status=NOERROR; ans=96.99.227.255; else status=SERVFAIL; ans=; fi ;;
  *) ans=$(sed -n "s/^$name=//p" "$st/names")
     [ "$prof" = badrewrite ] && [ -n "$ans" ] && ans=10.9.9.9
     if [ -e "$st/flicker_at" ] && [ "$name" = nas.home.example.com ]; then
       k=$(( $(cat "$st/flicker_at") - 1 )); echo "$k" > "$st/flicker_at"; [ "$k" = 0 ] && ans=192.0.2.21
     fi
     if [ -e "$st/unsteady" ] && [ "$name" = nas.home.example.com ]; then
       if [ -e "$st/flip" ]; then rm "$st/flip"; ans=192.0.2.21; else : > "$st/flip"; fi
     fi
     if [ -n "$ans" ]; then status=NOERROR; else status=NXDOMAIN; fi ;;
esac
if [ -n "$short" ]; then [ -n "$ans" ] && echo "$ans"; exit 0; fi
printf '; <<>> DiG 9.20 <<>> @%s %s\n;; Got answer:\n;; ->>HEADER<<- opcode: QUERY, status: %s, id: 4242\n;; flags: %s; QUERY: 1, ANSWER: 1, AUTHORITY: 0, ADDITIONAL: 1\n' "$server" "$name" "$status" "$flags"
''',
    'df': '#!/bin/sh\necho "Filesystem 1024-blocks Used Available Capacity Mounted on"\necho "/dev/fake 100000000 1 $(cat "$FAKE_STATE/avail") 1% /"\n',
    'flock': '#!/bin/sh\necho "flock $*" >> "$FAKE_STATE/calls"\n[ -e "$FAKE_STATE/locked" ] && exit 1\nexit 0\n',
    'id': '#!/bin/sh\n[ "$1" = -u ] && cat "$FAKE_STATE/uid"\n',
    'sleep': '#!/bin/sh\necho "sleep $*" >> "$FAKE_STATE/calls"\n',
    'logger': '#!/bin/sh\necho "logger $*" >> "$FAKE_STATE/calls"\n',
    'hostname': '#!/bin/sh\necho testhost\n',
    'journalctl': '#!/bin/sh\necho "journalctl $*" >> "$FAKE_STATE/calls"\ncat "$FAKE_STATE/journal"\n',
    # nice runs ionice from PATH: this one records the call, runs the command, and can change the YAML right after
    # (tar_changed: that many copies end as GNU tar's "file changed as we read it", exit 1; tar_fail: a real failure, 2)
    'ionice': '#!/bin/sh\necho "ionice $*" >> "$FAKE_STATE/calls"\nwhile [ $# -gt 0 ]; do case "$1" in -*) shift ;; *) break ;; esac; done\n'
              '[ -e "$FAKE_STATE/tar_fail" ] && exit 2\n'
              '"$@"; rc=$?\n[ -e "$FAKE_STATE/touch_yaml" ] && echo "# changed in the UI" >> "$AGH_DIR/AdGuardHome.yaml"\n'
              'n=$(cat "$FAKE_STATE/tar_changed" 2>/dev/null || echo 0)\n'
              'if [ "$n" -gt 0 ]; then echo $((n - 1)) > "$FAKE_STATE/tar_changed"; exit 1; fi\nexit $rc\n',
}


def binary(v):
    return BINARY.replace('__V__', v).encode()


def sig_for(data):
    return ('SIG:' + hashlib.sha256(data).hexdigest()).encode()


def tarball(v, reported=None, sig_ok=True, extra=b''):
    """A release tarball as AdGuard ships it (./AdGuardHome/...), holding a fake binary that reports `reported`;
    `extra` makes the binary differ from the installed one while reporting the same version."""
    b = binary(reported or v) + extra
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        def add(name, data, mode):
            i = tarfile.TarInfo(name)
            i.size, i.mode, i.mtime = len(data), mode, 1787067488
            t.addfile(i, io.BytesIO(data))
        d = tarfile.TarInfo('./AdGuardHome')
        d.type, d.mode = tarfile.DIRTYPE, 0o755
        t.addfile(d)
        add('./AdGuardHome/AdGuardHome', b, 0o755)
        add('./AdGuardHome/AdGuardHome.sig', sig_for(b) if sig_ok else b'SIG:0000', 0o644)
        add('./AdGuardHome/CHANGELOG.md', b'# changes\n', 0o644)
    return buf.getvalue()


class Case:
    def __init__(self, installed=OLD, latest=NEW, age=10, reported=None, sig_ok=True, signer=FPR, tamper=False,
                 digest='match', prerelease=False, api_fail=False, checkconfig_fail=False, profiles=None, slow_each=0,
                 svc='active', initial='good', unsteady=False, avail=50000000, touch_yaml=False, locked=False, uid='0', tg=True,
                 kuma=True, failed=None, held=False, rewrite_new=True, installed_signed=True, listen=None,
                 logmode='journal', upload_age=None, term_new=False, started_ago=None, others=()):
        self.started_ago = started_ago
        self.root = tempfile.mkdtemp(prefix='aghtest-')
        r = self.root
        self.bin, self.st, self.agh, self.sd, self.proc = (os.path.join(r, x) for x in ('bin', 'state', 'agh', 'statedir', 'proc'))
        for d in (self.bin, self.st, os.path.join(self.agh, 'data', 'filters'), self.proc):
            os.makedirs(d)
        for name, body in FAKES.items():
            self.write(os.path.join(self.bin, name), body, 0o755)
        self.write(os.path.join(self.agh, 'AdGuardHome'), binary(installed), 0o755)
        self.write(os.path.join(self.agh, 'AdGuardHome.sig'), sig_for(binary(installed)), 0o644)
        self.write(os.path.join(self.agh, 'AdGuardHome.yaml'), YAML, 0o600)
        for f, body in (('data/filters/1.txt', 'list'), ('data/stats.db', 'stats'), ('data/sessions.db', 's'),
                        ('data/querylog.json', 'q' * 4000), ('data/querylog.json.1', 'q' * 4000)):
            self.write(os.path.join(self.agh, f), body, 0o600)
        self.write(os.path.join(self.st, 'other-binary'), binary('v9.9.9'), 0o755)
        # the release files
        f = 'AdGuardHome_linux_amd64.tar.gz'
        for v, data in ((latest, tarball(latest, reported, sig_ok)),
                        (installed, tarball(installed) if installed_signed else tarball(installed, extra=b'# rebuilt\n'))):
            d = os.path.join(self.st, 'rel', v)
            os.makedirs(d, exist_ok=True)
            sha = hashlib.sha256(data).hexdigest()
            self.write(os.path.join(d, f), data + (b'x' if tamper and v == latest else b''), 0o644)
            self.write(os.path.join(d, 'checksums.txt'), f'{"0" * 64}  ./AdGuardHome_linux_arm64.tar.gz\n{sha}  ./{f}\n', 0o644)
            if v == latest:
                self.latest_sha = sha
        def stamp(days):
            return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - days * 86400))
        pub = stamp(age)
        up = stamp(age if upload_age is None else upload_age)   # GitHub's updated_at: later when the file was replaced
        assets = [{'name': 'AdGuardHome_linux_arm64.tar.gz', 'digest': 'sha256:' + '1' * 64, 'updated_at': pub}]
        if digest != 'none':
            assets.append({'name': f, 'digest': 'sha256:' + (self.latest_sha if digest == 'match' else 'f' * 64), 'updated_at': up})
        api = {'tag_name': latest, 'published_at': pub, 'prerelease': prerelease, 'draft': False, 'assets': assets}
        # GitHub's list of releases: the latest, then the others: (version, days old, prerelease)
        rows = [api]
        for v, days, pre in others:
            data = tarball(v)
            d, sha = os.path.join(self.st, 'rel', v), hashlib.sha256(data).hexdigest()
            self.write(os.path.join(d, f), data, 0o644)
            self.write(os.path.join(d, 'checksums.txt'), f'{sha}  ./{f}\n', 0o644)
            rows.append({'tag_name': v, 'published_at': stamp(days), 'prerelease': pre, 'draft': False,
                         'assets': [{'name': f, 'digest': 'sha256:' + sha, 'updated_at': stamp(days)}]})
        state = {'api.json': json.dumps(api, indent=2), 'list.json': json.dumps(rows), 'signer': signer, 'svc': svc, 'prof': initial, 'pid': '100',
                 'nrestarts': '0', 'slow': '0', 'slow_each': str(slow_each), 'listen': listen or '10.0.0.53',
                 'names': ''.join(f'{k}={v}\n' for k, v in NAMES.items()), 'avail': str(avail), 'uid': uid,
                 'calls': '', 'telegram': '', 'kuma': '', 'started': '', 'logmode': logmode, 'journal': '', 'agh.err': ''}
        if term_new:
            state['term_new'] = latest
        for k, v in state.items():
            self.write(os.path.join(self.st, k), v, 0o644)
        for v, p in (profiles or {}).items():
            self.write(os.path.join(self.st, 'profile_' + v), p, 0o644)
        os.makedirs(os.path.join(self.proc, '100'))
        os.symlink(os.path.join(self.agh, 'AdGuardHome'), os.path.join(self.proc, '100', 'exe'))
        for flag, on in (('api_fail', api_fail), (f'checkconfig_fail_{latest}', checkconfig_fail), ('unsteady', unsteady),
                         ('touch_yaml', touch_yaml), ('locked', locked), (f'yaml_rewrite_{latest}', rewrite_new)):
            if on:
                self.write(os.path.join(self.st, flag), '', 0o644)
        os.makedirs(self.sd)
        if failed is not None:
            self.write(os.path.join(self.sd, f'failed-{latest}'), f'{failed}\n', 0o600)
        if held:
            self.write(os.path.join(self.sd, f'held-{latest}'), '', 0o600)
        self.keyring = os.path.join(r, 'adguard-release.gpg')
        self.write(self.keyring, 'keyring', 0o644)
        self.tg_env = os.path.join(r, 'telegram.env')
        if tg:
            self.write(self.tg_env, f'TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID=-100\n', 0o600)
        self.kuma_file = os.path.join(r, 'kuma.url')
        if kuma:
            self.write(self.kuma_file, KUMA + '\n', 0o600)
        self.latest, self.installed = latest, installed

    @staticmethod
    def write(path, body, mode):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(body if isinstance(body, bytes) else body.encode())
        os.chmod(path, mode)

    def set(self, name, body):
        self.write(os.path.join(self.st, name), body, 0o644)

    def run(self, *args):
        for k in ('calls', 'telegram', 'kuma', 'started'):
            self.set(k, '')
        env = {k: v for k, v in os.environ.items() if k not in ('LISTEN', 'CHECK_NAMES')}
        env.update({'PATH': self.bin + ':' + os.environ['PATH'], 'AGH_CONF': os.path.join(self.root, 'no-such.conf'),
                    'LISTEN': '10.0.0.53', 'CHECK_NAMES': ' '.join(NAMES), 'SOAK_DAYS': '7', 'AGH_DIR': self.agh,
                    'STATE_DIR': self.sd, 'TG_ENV': self.tg_env, 'KUMA_URL_FILE': self.kuma_file, 'KEYRING': self.keyring,
                    'AGH_PROC': self.proc, 'AGH_ARCH': 'amd64', 'SETTLE': '20', 'ANSWER_WAIT': '3', 'FAKE_STATE': self.st})
        if self.started_ago is not None:
            env['AGH_STARTED'] = str(int(time.time()) - self.started_ago)
        try:
            p = subprocess.run(['bash', SCRIPT] + list(args), env=env, capture_output=True, text=True, timeout=120)
            self.rc, self.out = p.returncode, p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            self.rc, self.out = 'timeout', ''
        self.calls = self.read('calls').splitlines()
        self.tg = self.read('telegram').splitlines()
        self.tg_all = getattr(self, 'tg_all', []) + self.tg
        self.kuma = self.read('kuma').splitlines()
        self.started = self.read('started').split()
        return self

    def read(self, name):
        with open(os.path.join(self.st, name), encoding='utf-8', errors='replace') as f:
            return f.read()

    def version(self):
        out = subprocess.run([os.path.join(self.agh, 'AdGuardHome'), '--version'], capture_output=True, text=True).stdout
        return out.strip().rsplit(' ', 1)[-1]

    def yaml(self):
        with open(os.path.join(self.agh, 'AdGuardHome.yaml')) as f:
            return f.read()

    def failed(self):   # the skip list's count for the latest version, or None
        p = os.path.join(self.sd, f'failed-{self.latest}')
        return open(p).read().strip() if os.path.exists(p) else None

    def rb(self, name):
        return os.path.join(self.sd, 'rollback', name)

    def has(self, prefix):
        return any(c.startswith(prefix) for c in self.calls)

    def downloaded(self):   # any release file fetched, whatever the options
        return any('releases/download/' in c for c in self.calls if c.startswith('curl'))

    def index(self, prefix):   # -1 when there is no such call, so a check fails instead of raising
        return next((i for i, c in enumerate(self.calls) if c.startswith(prefix)), -1)

    def says(self, text):
        return text in self.out

    def kuma_status(self):
        return [k.split('|status=')[1].split('|')[0] for k in self.kuma if '|status=' in k]

    def untouched(self):
        """Nothing changed: no stop, the old binary and YAML in place, no rollback set, the stage gone."""
        return (not self.has('systemctl stop') and self.version() == self.installed and self.yaml() == YAML
                and not os.path.exists(os.path.join(self.sd, 'rollback')) and not os.path.exists(os.path.join(self.sd, 'stage')))

    def done(self):
        shutil.rmtree(self.root, ignore_errors=True)


cases = []


def case(**kw):
    c = Case(**kw)
    cases.append(c)
    return c


if os.name != 'posix':
    print('FAIL the test runs on Linux only')
    sys.exit(1)

# --- nothing to do ---
c = case(installed=NEW).run()
ok('current: exit 0, up to date', c.rc == 0 and c.says(f'up to date: {NEW}'))
ok('current: no download, nothing touched', not c.downloaded() and c.untouched())
ok('current: Kuma up, no Telegram', c.kuma_status() == ['up'] and not c.tg)
ok('syslog tag agh-autoupdate', c.has('logger -t agh-autoupdate -- up to date'))
ok('the lock is taken before anything else', c.has('flock -n 9') and c.index('flock') < c.index('curl'))

c = case(installed='v0.107.81', latest='v0.107.79').run()
ok('installed newer than the latest: exit 0, nothing done', c.rc == 0 and c.says('is newer than v0.107.79') and c.untouched())

c = case(age=3).run()
ok('a release younger than SOAK_DAYS: waiting, exit 0, no download', c.rc == 0 and c.says(f'waiting: {NEW} is 3 days old')
   and not c.downloaded() and c.untouched())
c = case(age=7).run()
ok('a release exactly SOAK_DAYS old is taken', c.rc == 0 and c.says('updated'))

c = case(latest='v0.108.0').run()
ok('a new series: held, exit 0, nothing touched', c.rc == 0 and c.says('held: v0.108.0 starts a new series') and c.untouched())
ok('a new series: one silent Telegram message', len(c.tg) == 1 and 'held' in c.tg[0])
c.run()
ok('a new series, the next run: no second message', c.rc == 0 and c.says('held') and not c.tg)

# a new series waits, the installed one goes on. Beside the release to take: a prerelease, a beta's tag without the
# prerelease mark, a series whose name starts the same, and v0.107.9, which only as text comes after v0.107.80
MIXED = [('v0.107.81', 10, True), ('v0.107.90-b.1', 10, False), ('v0.1079.1', 10, False), ('v0.107.79', 40, False), (NEW, 10, False),
         ('v0.107.9', 900, False), (OLD, 90, False)]
c = case(latest='v0.108.0', others=MIXED).run()
ok('a new series out: the newest stable release of the installed one is still taken', c.rc == 0 and c.says(f'updated: {OLD} to {NEW}; DNS gap')
   and c.version() == NEW)
ok('a new series out, an update taken: the hold told once, then the update', len(c.tg) == 2 and 'held: v0.108.0' in c.tg[0] and 'updated' in c.tg[1])
ok('a new series out, an update taken: one push to Kuma, which names both', c.kuma_status() == ['up'] and 'updated' in c.kuma[0]
   and 'v0.108.0 starts a new series and waits' in c.kuma[0])
c.run()
ok('a new series out, the next run: held, no message, nothing stopped', c.rc == 0 and c.says('held: v0.108.0') and not c.tg and not c.has('systemctl stop')
   and c.version() == NEW)
c = case(latest='v0.108.0', others=[(NEW, 3, False), (OLD, 90, False)]).run()
ok('a new series out: the installed one keeps its soak days', c.rc == 0 and c.says(f'waiting: {NEW} is 3 days old') and c.untouched()
   and 'v0.108.0 starts a new series' in c.kuma[0])
c = case(latest='v0.108.0', others=[('v0.107.81', 10, True), ('v0.1079.1', 10, False), (OLD, 90, False)]).run()
ok('a new series out, only a prerelease and other series beside it: held, nothing touched', c.rc == 0 and c.says('held: v0.108.0')
   and not c.says('looks wrong') and c.untouched())
c = case(latest='v0.108.0', others=MIXED)
c.set('list_fail', '')
c.run()
ok('a new series out and the list unreadable: FAILED, nothing touched', c.rc == 1 and c.says('cannot read the list of releases') and c.untouched())
c = case(latest='v0.108.0', others=MIXED).run('--check')
ok('a new series out, --check: says what it would take, no alerts, no mark left', c.rc == 0 and c.says(f'would update {OLD} to {NEW}') and c.untouched()
   and not c.tg and not c.kuma and not os.path.exists(os.path.join(c.sd, 'held-v0.108.0')))

c = case(failed=2).run()
ok('rolled back twice before: skipped, exit 0, no download', c.rc == 0 and c.says(f'skipping {NEW}')
   and not c.downloaded() and c.untouched())

c = case(locked=True).run()
ok('another run holds the lock: exit 0, nothing else', c.rc == 0 and c.says('another run holds') and not c.has('curl') and c.untouched())
c = case(uid='1000').run()
ok('not root: exit 1, nothing else', c.rc == 1 and c.says('run it as root') and not c.has('curl'))

# --- a release named by hand: --to ---
BIG = 'v1.0.3'
c = case(latest=BIG, age=0).run('--to', BIG)
ok('--to a new series, out today: updated', c.rc == 0 and c.says(f'updated: {OLD} to {BIG}; DNS gap') and c.says('answers as before')
   and c.version() == BIG and not c.says('held') and not c.says('waiting'))
ok('--to asks GitHub for that release, not for the latest', any(x.endswith(f'/releases/tags/{BIG}') for x in c.calls)
   and not any('releases/latest' in x for x in c.calls))
ok('--to keeps the way back like any run', lambda: open(c.rb('AdGuardHome'), 'rb').read() == binary(OLD) and open(c.rb('AdGuardHome.yaml')).read() == YAML)
ok('--to: Kuma up and one silent Telegram message', c.kuma_status() == ['up'] and len(c.tg) == 1 and 'updated' in c.tg[0])
c.run()
ok('the timer, after it: up to date', c.rc == 0 and c.says(f'up to date: {BIG}'))
c = case(installed=BIG, latest='v1.0.4', age=8).run()
ok('the timer goes on inside the new series', c.rc == 0 and c.says(f'updated: {BIG} to v1.0.4'))
c = case(latest=BIG, age=0).run('--check', '--to', BIG)
ok('--check --to: says it would update, nothing touched, no alerts', c.rc == 0 and c.says(f'would update {OLD} to {BIG}') and c.untouched()
   and not c.tg and not c.kuma)
c = case(latest=BIG, age=0).run('--to', BIG, '--check')
ok('--to before --check: still only a check', c.rc == 0 and c.says(f'would update {OLD} to {BIG}') and c.untouched() and not c.kuma)
c = case(latest=BIG).run('--to', 'v1.0.9')
ok('--to a release GitHub does not have: FAILED, nothing touched', c.rc == 1 and c.says('cannot read the named release v1.0.9') and c.untouched())
c = case(latest=BIG)
c.set('tag_other', '')
c.run('--to', 'v1.0.2')
ok('--to answered with another release: FAILED, nothing touched', c.rc == 1 and c.says('the named release v1.0.2 looks wrong') and c.untouched())
c = case(latest=BIG, prerelease=True).run('--to', BIG)
ok('--to a prerelease: FAILED, nothing touched', c.rc == 1 and c.says('looks wrong') and c.untouched())
c = case(latest=BIG, sig_ok=False).run('--to', BIG)
ok('--to a bad signature: FAILED, nothing touched', c.rc == 1 and c.says('does not verify') and c.untouched())
c = case(latest=BIG, checkconfig_fail=True).run('--to', BIG)
ok('--to a release that rejects the YAML: FAILED, nothing touched', c.rc == 1 and c.says('--check-config rejects') and c.untouched())
c = case(latest=BIG, profiles={BIG: 'dead'}).run('--to', BIG)
ok('--to a version that does not answer: ROLLED BACK', c.rc == 1 and c.says(f'ROLLED BACK: {BIG} failed here') and c.version() == OLD and c.yaml() == YAML)
c.run('--to', BIG)
ok('--to a version rolled back here: skipped, as in any run', c.rc == 0 and c.says(f'skipping {BIG}') and c.started == [])
c = case(installed='v0.107.81', latest='v0.107.79').run('--to', 'v0.107.79')
ok('--to an older release: nothing done', c.rc == 0 and c.says('is newer than v0.107.79') and c.untouched())
for args in (('--to',), ('--to', '1.0.3'), ('--to', 'v1.1.0-b.3'), ('--to', 'latest'), ('--too', BIG), (BIG,), ('--recover', '--to', BIG),
             ('--to', BIG, '--recover'), ('--check', '--recover'), ('--recover', '--check'), ('--to', BIG, '--to', 'v1.0.2'), ('',)):
    c = case(latest=BIG).run(*args)
    ok(f'usage: {" ".join(args) or "an empty argument"}: exit 2, nothing done, no alert', c.rc == 2 and c.says('usage: agh-autoupdate') and not c.calls and not c.kuma and not c.tg
       and c.untouched())

# --- refusals before anything changes ---
c = case(api_fail=True).run()
ok('GitHub unreadable: FAILED, nothing touched', c.rc == 1 and c.says('cannot read the latest release') and c.untouched())
ok('a failure: Kuma down and one silent Telegram message', c.kuma_status() == ['down'] and len(c.tg) == 1)
c = case(prerelease=True).run()
ok('a prerelease as latest: FAILED, nothing touched', c.rc == 1 and c.says('looks wrong') and c.untouched())
c = case(latest='v0.107.80-b.1').run()
ok('a tag that is not vX.Y.Z: FAILED, nothing touched', c.rc == 1 and c.says('looks wrong') and c.untouched())
c = case(tamper=True).run()
ok('a tarball that does not match checksums.txt: FAILED, nothing touched', c.rc == 1 and c.says('checksums.txt says') and c.untouched())
c = case(digest='mismatch').run()
ok("a tarball that does not match GitHub's digest: FAILED, nothing touched", c.rc == 1 and c.says("GitHub's digest") and c.untouched())
c = case(digest='none').run()
ok('no digest from GitHub: checksums.txt and the signature suffice', c.rc == 0 and c.says('updated'))
c = case(sig_ok=False).run()
ok('a bad signature: FAILED, nothing touched', c.rc == 1 and c.says('does not verify') and c.untouched())
c = case(signer='0' * 40).run()
ok("a good signature by another key: FAILED, nothing touched", c.rc == 1 and c.says('does not verify') and c.untouched())
c = case(reported='v0.107.81').run()
ok('a binary that reports another version: FAILED, nothing touched', c.rc == 1 and c.says('does not report') and c.untouched())
c = case(checkconfig_fail=True).run()
ok('--check-config rejecting the YAML: FAILED, nothing touched', c.rc == 1 and c.says('--check-config rejects') and c.untouched())
c = case(svc='inactive').run()
ok('DNS not working before: FAILED, nothing touched', c.rc == 1 and c.says('does not work before the update') and c.untouched())
c = case(initial='notcp').run()
ok('DNS without TCP before: FAILED, nothing touched', c.rc == 1 and c.says('does not work before the update') and c.untouched())
c = case(unsteady=True).run()
ok('DNS answering differently from one look to the next: FAILED, nothing touched', c.rc == 1
   and c.says('differently from one look to the next') and c.untouched())
c = case(avail=1000).run()
ok('no room for the way back: FAILED, nothing touched', c.rc == 1 and c.says('KB needed') and c.untouched())
c = case(touch_yaml=True).run()
ok('the YAML changing during the preparation: FAILED, no stop', c.rc == 1 and c.says('the YAML changed') and not c.has('systemctl stop')
   and c.version() == OLD)

# --- the update ---
c = upd = case().run()
ok('update: exit 0 and "updated"', c.rc == 0 and c.says(f'updated: {OLD} to {NEW}; DNS gap') and c.says('answers as before'))
ok('update: the new binary and its signature are installed', lambda: c.version() == NEW
   and open(os.path.join(c.agh, 'AdGuardHome.sig'), 'rb').read() == sig_for(binary(NEW)))
ok('update: the binary keeps mode 755', lambda: oct(os.stat(os.path.join(c.agh, 'AdGuardHome')).st_mode & 0o777) == '0o755')
ok('update: the way back holds the old binary, its signature, the YAML and the version',
   lambda: open(c.rb('AdGuardHome'), 'rb').read() == binary(OLD) and open(c.rb('AdGuardHome.sig'), 'rb').read() == sig_for(binary(OLD))
   and open(c.rb('AdGuardHome.yaml')).read() == YAML and open(c.rb('version')).read().strip() == OLD)
ok('update: data.tar holds data/ without the query log', lambda: {'data/filters/1.txt', 'data/stats.db', 'data/sessions.db'}
   <= set(tarfile.open(c.rb('data.tar')).getnames()) and not any('querylog' in m for m in tarfile.open(c.rb('data.tar')).getnames()))
ok('update: the way back is saved before the stop', 0 <= c.index('ionice') < c.index('systemctl stop'))
ok('update: stop, then start, once each', [x for x in c.calls if x.startswith(('systemctl stop', 'systemctl start'))]
   == ['systemctl stop AdGuardHome', 'systemctl start AdGuardHome'])
ok('update: the YAML is not replaced by the check copy', c.yaml() == YAML + f'# rewritten by {NEW}\n')
ok('update: one silent Telegram message, Kuma up', len(c.tg) == 1 and 'updated' in c.tg[0] and c.kuma_status() == ['up'])
ok('update: the stage is removed', not os.path.exists(os.path.join(c.sd, 'stage')))
ok('update: verified against the pinned keyring', c.has(f'gpgv --status-fd 1 --keyring {c.keyring} '))
ok('update: waits SETTLE before the last look', c.has('sleep 20'))
ok('the release is downloaded for the machine type', any(x.startswith('curl -fsSL') and x.endswith(f'-o {c.sd}/stage/new/AdGuardHome_linux_amd64.tar.gz '
   'https://github.com/AdguardTeam/AdGuardHome/releases/download/v0.107.80/AdGuardHome_linux_amd64.tar.gz') for x in c.calls))
ok('the download has a stall limit and a limit on its retries', c.has('curl -fsSL --retry 3 --retry-delay 20 --retry-all-errors --retry-max-time 1200 '
   '--speed-limit 1024 --speed-time 60 -m 600 -o '))
c2 = case(slow_each=12).run()
ok('a slow start (12 lookups unanswered): still updated', c2.rc == 0 and c2.says('updated'))
c2 = case(term_new=True).run()
ok('a stop request in the middle of the swap is ignored: still updated', c2.rc == 0 and c2.says('updated') and c2.version() == NEW)
c2 = case(started_ago=3700).run()
ok('the downloads took over an hour: FAILED, no swap', c2.rc == 1 and c2.says('took over an hour') and not c2.has('systemctl stop')
   and c2.version() == OLD)
c2 = case(age=10, upload_age=2).run()
ok("a file uploaded again after the release: its own soak", c2.rc == 0 and c2.says(f'waiting: {NEW} is 2 days old') and c2.untouched())

# --- failures after the swap: the way back ---
# fatal: it did not start, died, kept restarting or ran another file (skipped at once); else one more try next week
for prof, text, name, fatal in (('dead', 'no DNS answer within 3 s of the start', 'dead', True),
                                ('nostart', 'the stop, the install or the start failed', 'not starting', True),
                                ('crashstart', 'it died at the start (systemd restarted it)', 'dying at the start', True),
                                ('crashloop', 'restarted within', 'a restart loop', True),
                                ('wrongexe', 'the service does not run', 'another binary', True),
                                ('badrewrite', 'the answers differ from before', 'other rewrite answers', False),
                                ('notcp', 'the answers differ from before', 'no TCP', False),
                                ('noad', 'the answers differ from before', 'no ad flag', False),
                                ('nodnssec', 'the answers differ from before', 'no DNSSEC validation', False),
                                ('nofilter', f'filtering adnxs.com 0.0.0.0', 'no filtering', False)):
    c = case(profiles={NEW: prof}).run()
    ok(f'new version {name}: ROLLED BACK, exit 1, says why', c.rc == 1 and c.says(f'ROLLED BACK: {NEW} failed here') and c.says(text))
    ok(f'new version {name}: the old binary and the saved YAML are back', c.version() == OLD and c.yaml() == YAML)
    ok(f'new version {name}: Kuma down, one silent Telegram message', c.kuma_status() == ['down'] and len(c.tg) == 1 and 'ROLLED BACK' in c.tg[0])
    ok(f'new version {name}: ' + ('skipped from now on' if fatal else 'one more try next run'),
       lambda: c.failed() == ('2' if fatal else '1') and c.says('skipped from now on' if fatal else 'tried once more by the next run'))
    ok(f'new version {name}: the old version runs and answers as before', c.started[-1:] == [OLD] and c.says('answering as before'))
    ok(f'new version {name}: its log kept, the path in the message', lambda: open(os.path.join(c.sd, f'failed-{NEW}.log')).read()
       .startswith(f'start of {NEW}') and c.says(f'its log: {c.sd}/failed-{NEW}.log'))

c = case(profiles={NEW: 'crashstart'}, logmode='file').run()
ok("with StandardError=file: the failed start's [fatal] line is kept before the old version's start overwrites it",
   lambda: f'[fatal] {NEW} cannot start' in open(os.path.join(c.sd, f'failed-{NEW}.log')).read()
   and open(os.path.join(c.st, 'agh.err')).read().startswith(f'start of {OLD}'))
c = case(profiles={NEW: 'crashstart'}).run()
ok('a release that dies at the start: the DNS gap ends at once, not after the whole wait',
   lambda: sum(1 for x in c.calls if x.startswith('dig +time=1 +tries=1')) <= 3)
c = case(profiles={NEW: 'badrewrite'}).run()
c.run()
ok('a second failure counts 2', lambda: c.rc == 1 and c.failed() == '2' and c.says('skipped from now on'))
c.run()
ok('after two failures the version is skipped', c.rc == 0 and c.says('skipping') and c.started == [])
c = case(profiles={NEW: 'badrewrite'}).run()
c.set(f'profile_{NEW}', 'good')
c.run()
ok('after one failure the next run tries again and clears the count', c.rc == 0 and c.says('updated')
   and not os.path.exists(os.path.join(c.sd, f'failed-{NEW}')))

c = case(profiles={NEW: 'dead', OLD: 'dead'}).run()
ok('the way back failing too: FAILED, exit 1, says DNS is not back', c.rc == 1 and c.says('the way back did not bring DNS back'))
ok('the way back failing too: Kuma down, Telegram, and the old files are in place anyway', c.kuma_status() == ['down']
   and len(c.tg) == 1 and c.version() == OLD and c.yaml() == YAML)
ok('the swap marker is gone after an update and after a rollback', not os.path.exists(os.path.join(upd.sd, 'swapping'))
   and not any(os.path.exists(os.path.join(x.sd, 'swapping')) for x in cases if x.says('ROLLED BACK')))

# --- the copy of data/ while AdGuard Home writes to it ---
c = case()
c.set('tar_changed', '2')
c.run()
ok('data/ changing during two copies: the third is clean, updated, no note', c.rc == 0 and c.says('updated')
   and not c.says('note: data/ changed') and sum(1 for x in c.calls if x.startswith('ionice')) == 3)
c = case()
c.set('tar_changed', '3')
c.run()
ok('data/ changing during all three copies: the last kept with a note, updated', c.rc == 0
   and c.says('note: data/ changed during each of three copies') and c.says('updated'))
c = case()
c.set('tar_fail', '')
c.run()
ok('tar failing outright: FAILED, no stop', c.rc == 1 and c.says('the way back could not be saved') and not c.has('systemctl stop')
   and c.version() == OLD)

# --- a run stopped in the middle of its swap (SIGKILL, a power cut): the next run looks first ---
def interrupted(initial='good', rollback=True):
    c = case(installed=NEW, latest=NEW, initial=initial)
    Case.write(os.path.join(c.sd, 'swapping'), f'{OLD} {NEW}\n', 0o600)
    if rollback:
        rb = os.path.join(c.sd, 'rollback')
        Case.write(os.path.join(rb, 'AdGuardHome'), binary(OLD), 0o755)
        Case.write(os.path.join(rb, 'AdGuardHome.sig'), sig_for(binary(OLD)), 0o644)
        Case.write(os.path.join(rb, 'AdGuardHome.yaml'), YAML, 0o600)
        Case.write(os.path.join(rb, 'version'), OLD + '\n', 0o600)
    return c


c = interrupted().run()
ok('stopped mid-swap, the server answers: it stays, exit 0, said once', c.rc == 0 and c.says('a run stopped during the swap')
   and c.says(f'runs {NEW} and answers (the marker held no answers to compare), so it stays') and not c.has('systemctl stop') and len(c.tg) == 1
   and not os.path.exists(os.path.join(c.sd, 'swapping')))
c = interrupted(initial='dead').run()
ok('stopped mid-swap, no answer: ROLLED BACK to the saved version', c.rc == 1 and c.says('ROLLED BACK: a run stopped')
   and c.version() == OLD and c.yaml() == YAML and c.started == [OLD] and not os.path.exists(os.path.join(c.sd, 'swapping')))
ok('stopped mid-swap, no answer: the new version is skipped from now on', lambda: c.failed() == '2')
c = interrupted(initial='dead', rollback=False).run()
ok('stopped mid-swap, no answer, no way back saved: FAILED, the marker kept for the next run', c.rc == 1
   and c.says('the way back did not help') and os.path.exists(os.path.join(c.sd, 'swapping')))
c = case()
c.set('kill_new', NEW)
c.run()
ok('killed mid-swap (SIGKILL): the marker names what was in flight, and the answers before', lambda: c.rc == -9
   and open(os.path.join(c.sd, 'swapping')).read().startswith(f'{OLD} {NEW}\nexample.com NOERROR ad\n'))
c.run()
ok('killed mid-swap: the next run checks first, and keeps a server that answers', c.rc == 0 and c.says(f'a run stopped during the swap from {OLD} to {NEW}')
   and not os.path.exists(os.path.join(c.sd, 'swapping')))
c = interrupted().run('--check')
ok('check after a stopped swap: exit 1, says so, changes nothing', c.rc == 1 and c.says('a run stopped during a swap')
   and os.path.exists(os.path.join(c.sd, 'swapping')) and not c.has('systemctl'))

# --- Kuma's push ---
c = case()
Case.write(c.kuma_file, KUMA + '?status=up&msg=OK&ping=\n', 0o600)
c.run()
ok("a push URL copied from Kuma's page, query and all: pushed without its query", c.rc == 0 and c.kuma
   and all('?' not in k.split('|')[0] for k in c.kuma) and c.kuma_status() == ['up'])
c = case(installed=NEW)
c.set('kuma_reject', '')
c.run()
ok('Kuma not taking the push: a note', c.rc == 0 and c.says('note: Kuma did not take the push'))

# --- --check ---
c = case().run('--check')
ok('check: says what a run would do, exit 0', c.rc == 0 and c.says(f'would update {OLD} to {NEW}'))
ok('check: the installed binary is checked against its signed release', c.says(f'the installed binary is the signed release {OLD}'))
ok('check: nothing touched, no alerts', c.untouched() and not c.tg and not c.kuma)
c = case(installed_signed=False).run('--check')
ok('check: an installed binary that is not the signed release: exit 1, WARNING', c.rc == 1 and c.says('WARNING'))
c = case(installed=NEW).run('--check')
ok('check when current: exit 0, up to date, verified', c.rc == 0 and c.says('up to date') and c.says('is the signed release'))
c = case(sig_ok=False).run('--check')
ok('check with a bad signature: exit 1, no alerts', c.rc == 1 and c.says('does not verify') and not c.tg and not c.kuma)

# --- where the alerts go ---
c = case(tg=False).run()
ok('no Telegram file: no Telegram call, Kuma still pushed', c.rc == 0 and not c.tg and c.kuma_status() == ['up'])
c = case(kuma=False, api_fail=True).run()
ok('no Kuma file: no Kuma call, Telegram still sent', c.rc == 1 and not c.kuma and len(c.tg) == 1)
ok('LISTEN is the address asked', lambda: [x for x in upd.calls if x.startswith('dig')]
   and all('@10.0.0.53' in x for x in upd.calls if x.startswith('dig')))
c = case(listen='10.0.0.99').run()
ok('a LISTEN that does not answer: FAILED, nothing touched', c.rc == 1 and c.says('does not work before') and c.untouched())

# --- across every run ---
ok('Telegram messages are silent and go to the chat', all('|disable_notification=true' in t and '|chat_id=-100' in t
                                                            for x in cases for t in x.tg_all))
ok('no token or push URL on any command line', all(TOKEN not in line and 'kumafaketoken42' not in line for x in cases for line in x.calls))
ok('no stage left by any run', all(not os.path.exists(os.path.join(x.sd, 'stage')) for x in cases))
ok('no run timed out', all(x.rc != 'timeout' for x in cases))

# --- the check before the swap, and the looks after it ---
c = case()
c.set('names', 'nas.home.example.com=192.0.2.20\n')
c.run()
ok('a check name that gets no answer before the update: FAILED, nothing touched', c.rc == 1 and c.says('does not work before the update')
   and c.untouched())
c = case(initial='nocanary').run()
ok('the ad domain unanswered before the update: FAILED, nothing touched', c.rc == 1 and c.says('does not work before the update') and c.untouched())
c = case()
c.set('flicker_at', '2')
c.run()
ok('one look before the update that differs, then two that agree: updated', c.rc == 0 and c.says('updated'))
c = case(profiles={NEW: 'settling'}).run()
ok("a new version whose filtering takes a moment to load: updated after a second look", c.rc == 0 and c.says('updated'))
ok('the wait for the first answer asks a rewrite, not an upstream name', lambda: any(x.startswith('dig +time=1 +tries=1 @10.0.0.53 nas.home.example.com A +short') for x in upd.calls)
   and not any(x.startswith('dig +time=1 +tries=1 @10.0.0.53 example.com') for x in upd.calls))

# --- a shutdown in the middle of the swap, and the check at the next boot ---
c = case(term_new=True)
c.set('stopping', '')
c.run()
ok('shutting down mid-swap: the run ends at once and leaves the marker for the next boot', c.rc == 143
   and os.path.exists(os.path.join(c.sd, 'swapping')))
os.remove(os.path.join(c.st, 'stopping'))
c.run('--recover')
ok('--recover after it: checks the server against the saved answers, keeps it, alerts once', c.rc == 0
   and c.says('answers as before, so it stays') and not os.path.exists(os.path.join(c.sd, 'swapping')) and len(c.tg) == 1)
c = case()
c.set('kill_new', NEW)
c.run()
c.set('names', 'nas.home.example.com=192.0.2.20\ngrafana.home.example.com=192.0.2.99\n')
c.run('--recover')
ok('--recover when the answers differ from the saved ones: ROLLED BACK', c.rc == 1 and c.says('ROLLED BACK: a run stopped during the swap')
   and c.says('the answers differ') and c.version() == OLD)
c = case(installed=NEW, latest=NEW).run('--recover')
ok('--recover with no stopped swap: nothing to do, no alert', c.rc == 0 and c.says('nothing to do') and not c.tg and not c.kuma
   and not c.has('curl'))

# --- the units and the installer ---
svc = open(os.path.join(HERE, 'agh-autoupdate.service')).read()
tmr = open(os.path.join(HERE, 'agh-autoupdate.timer')).read()
inst = open(os.path.join(HERE, 'install.sh')).read()
script = open(SCRIPT).read()
ok('service: oneshot, the installed script, a time limit', all(x in svc.splitlines() for x in
   ('Type=oneshot', 'ExecStart=/usr/local/sbin/agh-autoupdate', 'TimeoutStartSec=2h')))
ok('service: sandboxed', all(x in svc.splitlines() for x in ('ProtectSystem=full', 'ProtectHome=read-only', 'NoNewPrivileges=yes', 'PrivateTmp=yes')))
rec = open(os.path.join(HERE, 'agh-autoupdate-recover.service')).read()
ok('recover unit: only when a swap was left unfinished, after AdGuard Home, at boot', all(x in rec.splitlines() for x in
   ('ConditionPathExists=/var/lib/agh-autoupdate/swapping', 'ExecStart=/usr/local/sbin/agh-autoupdate --recover',
    'After=AdGuardHome.service network-online.target', 'WantedBy=multi-user.target')))
ok('service: not ordered after AdGuardHome.service, and room to finish a swap on a stop request',
   'AdGuardHome.service' not in [l for l in svc.splitlines() if l.startswith('After=')][0] and 'TimeoutStopSec=6min' in svc.splitlines())
ok('the installer checks LISTEN against bind_hosts and enables the recover unit', 'bind_hosts' in inst
   and 'systemctl enable agh-autoupdate-recover.service' in inst)
ok('timer: weekly OnCalendar, no catch-up', any(l.startswith('OnCalendar=') for l in tmr.splitlines()) and 'Persistent=false' in tmr.splitlines())
ok('the installer pins the same fingerprint as the script', f'FPR={FPR}' in inst and f'FPR={FPR} ' in script)
ok('the installer writes OnCalendar into the timer', 's|^OnCalendar=.*|OnCalendar=$CAL|' in inst)
key = os.path.join(HERE, 'adguard-release-key.asc')
if shutil.which('gpg'):
    g = tempfile.mkdtemp(prefix='aghgpg-')
    out = subprocess.run(['gpg', '--homedir', g, '--show-keys', '--with-colons', key], capture_output=True, text=True).stdout
    shutil.rmtree(g, ignore_errors=True)
    ok('the key in this folder is AdGuard\'s release key', f'fpr:::::::::{FPR}:' in out and 'AdGuard <devteam@adguard.com>' in out)

for x in cases:
    x.done()
print(f'== {sum(results)} of {len(results)} checks pass')
sys.exit(0 if all(results) else 1)
