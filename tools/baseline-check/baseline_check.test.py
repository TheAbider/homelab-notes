#!/usr/bin/env python3
"""The test of baseline_check.sh: python3 baseline_check.test.py [path of the script]

Runs on Linux and doesn't need root. The script runs whole, but every program it asks is a stand-in that answers from
a list, and every file it reads comes from a folder made here. First a host where all is well, then one thing at a time
is wrong."""
import atexit
import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(HERE, 'baseline_check.sh')
WORK = tempfile.mkdtemp(prefix='baseline-test-')
atexit.register(shutil.rmtree, WORK, True)
failed = 0
count = 0


def ok(name, test):
    global failed
    try:
        good = bool(test())
    except Exception as e:
        good = False
        print(f'     {type(e).__name__}: {e}')
    failed += not good
    print(('ok   ' if good else 'FAIL ') + name)


SYSCTL = {
    'kernel.kptr_restrict': '2', 'kernel.dmesg_restrict': '1', 'kernel.yama.ptrace_scope': '1', 'kernel.panic': '10',
    'net.ipv4.conf.all.accept_redirects': '0', 'net.ipv4.conf.all.send_redirects': '0',
    'net.ipv4.conf.all.accept_source_route': '0', 'net.ipv4.conf.all.log_martians': '1',
    'net.ipv6.conf.all.accept_redirects': '0', 'fs.protected_regular': '2', 'fs.suid_dumpable': '0',
    'kernel.unprivileged_bpf_disabled': '1', 'net.core.bpf_jit_harden': '2',
    'net.ipv4.conf.all.rp_filter': '1', 'net.ipv4.conf.eth0.rp_filter': '1'}
SSHD = ['passwordauthentication no', 'kbdinteractiveauthentication no', 'permitrootlogin no', 'allowusers ada@192.0.2.0/24',
        'disableforwarding yes', 'allowtcpforwarding yes']
APT = ['APT::Periodic::Unattended-Upgrade "1";', 'APT::Periodic::Update-Package-Lists "1";',
       'Unattended-Upgrade::Automatic-Reboot "true";', 'Unattended-Upgrade::Automatic-Reboot-Time "04:30";']
JOURNAL = 'loki.source.journal "host" {\n  forward_to = []\n}\n'
# what each program answers: {program: {its arguments, or a part of them: (what it prints, its status)}}
GOOD = {
    'id': {'-u': ('0', 0)}, 'hostname': {'': ('srv', 0)},
    'sshd': {'-T': ('\n'.join(SSHD), 0)},
    'passwd': {'-S root': ('root L 2026-01-01 0 99999 7 -1', 0)},
    'ufw': {'verbose': ('Status: active\nDefault: deny (incoming), allow (outgoing), disabled (routed)', 0), 'numbered': ('[ 1] 22/tcp ALLOW IN\n[ 2] 80/tcp ALLOW IN', 0)},
    'nft': {'': ('', 0)},
    'fail2ban-client': {'status sshd': ('Status for the jail: sshd\n   |- Currently banned: 0', 0)},
    'sysctl': {'-n ' + k: (v, 0) for k, v in SYSCTL.items()},
    'ip': {'route': ('default via 192.0.2.1 dev eth0', 0)},
    'pgrep': {'': ('', 1)},
    'apt-config': {'dump': ('\n'.join(APT), 0)},
    'systemctl': {'': ('disabled', 1)},
    'timedatectl': {'': ('yes', 0)},
    'ss': {'-Hltnp': ('LISTEN 0 128 0.0.0.0:9100 0.0.0.0:* users:(("prometheus-node",pid=1,fd=3))', 0),
           '-Hltnu': ('tcp LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\ntcp LISTEN 0 128 127.0.0.1:631 0.0.0.0:*', 0)},
}
DOCKER = {'ps -q': ('abc', 0), '{{.Ports}}': ('0.0.0.0:8080->80/tcp, [::]:8080->80/tcp\n127.0.0.1:9000->9000/tcp', 0),
          '{{.Names}}': ('web nginx:1', 0), 'inspect': ('', 0)}


def write(path, text=''):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def look(change=None, files=None, gone=(), days=(0, 0), born_days=100, env=None):
    """One run. change: {program: {arguments: (text, status)}} on top of GOOD; files: {path: text}; gone: files to leave
    out; days: how old apt's two stamps are, None for no stamp. Returns {item: (level, text)}, the output, the status."""
    global count
    count += 1
    top = os.path.join(WORK, str(count))
    root, bins = os.path.join(top, 'root'), os.path.join(top, 'bin')
    have = {'/etc/os-release': 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n', '/sys/module/apparmor/parameters/enabled': 'Y\n',
            '/proc/sys/net/ipv6/here': '', '/etc/needrestart/conf.d/50.conf': "$nrconf{restart} = 'a';\n",
            '/etc/rsyslog.conf': '', '/etc/rsyslog.d/90.conf': '*.* action(type="omfwd" target="192.0.2.20" port="514")\n'}
    have.update(files or {})
    for p, text in have.items():
        if p not in gone:
            write(root + p, text)
    for name, age in zip(('update-stamp', 'upgrade-stamp'), days):
        if age is not None:
            p = f'{root}/var/lib/apt/periodic/{name}'
            write(p)
            os.utime(p, (time.time() - age * 86400 - 60,) * 2)
    asks = copy.deepcopy(GOOD)
    for prog, answers in (change or {}).items():
        asks[prog] = {**answers, **{k: v for k, v in asks.get(prog, {}).items() if k not in answers}}
    os.makedirs(bins)
    for prog, answers in asks.items():
        if answers.get('missing'):
            continue
        lines = ['#!/bin/bash', 'a="$*"']
        for n, (args, (text, status)) in enumerate(answers.items()):
            write(f'{bins}/.{prog}.{n}', text + ('\n' if text else ''))
            test = f'[[ "$a" == "{args}" ]]' if args.startswith('-n ') else f'[[ "$a" == *"{args}"* ]]'
            lines.append(f'{test} && {{ cat "{bins}/.{prog}.{n}"; exit {status}; }}')
        lines.append('exit 1')
        write(f'{bins}/{prog}', '\n'.join(lines) + '\n')
        os.chmod(f'{bins}/{prog}', 0o755)
    # a real stat, but for the question how old the file system is
    write(f'{bins}/stat', f'#!/bin/bash\n[ "$2" = %W ] && {{ echo {int(time.time()) - born_days * 86400}; exit; }}\nexec /usr/bin/stat "$@"\n')
    os.chmod(f'{bins}/stat', 0o755)
    for tool in ('awk', 'grep', 'sed', 'cut', 'head', 'sort', 'tr', 'cat', 'date', 'uname', 'wc', 'xargs', 'find', 'ls', 'bash'):
        os.symlink(shutil.which(tool), f'{bins}/{tool}')
    e = {'PATH': bins, 'BASELINE_ROOT': root, 'LOG_HOST': '192.0.2.20', **(env or {})}
    p = subprocess.run(['/bin/bash', SCRIPT], env=e, capture_output=True, text=True, timeout=60)
    items = {}
    for line in p.stdout.splitlines():
        m = re.match(r'(PASS|WARN|FAIL) +(\S+) +(.*)', line)
        if m:
            items[m.group(2)] = (m.group(1), m.group(3))
    return items, p.stdout + p.stderr, p.returncode


ALL = ['ssh.keys-only', 'ssh.no-root', 'ssh.who', 'ssh.no-forwarding', 'accounts.root', 'firewall', 'fail2ban',
       'kernel.sysctl', 'apparmor', 'updates.auto', 'updates.lists', 'updates.ran', 'updates.reboot', 'updates.restart',
       'reboot.pending', 'time', 'metrics', 'logs']
good, out, status = look()
ok('a host where all is well passes everywhere', lambda: list(good) == ALL and {v[0] for v in good.values()} == {'PASS'})
ok('  with status 0 and the totals', lambda: status == 0 and out.rstrip().endswith('== 0 FAIL, 0 WARN'))
ok('  and what is open to others, without loopback', lambda: 'tcp 0.0.0.0:22; ' in out and '631' not in out)


def only(name, item, level, says, **kw):
    """One thing is wrong: that item says so, and every other one still passes."""
    got, text, code = look(**kw)
    ok(name, lambda: got[item][0] == level and re.search(says, got[item][1])
       and all(v[0] == 'PASS' for k, v in got.items() if k != item)
       and code == (1 if level == 'FAIL' else 0) and len(got) == len(ALL))


def sshd(old, new):
    return {'sshd': {'-T': ('\n'.join(SSHD).replace(old, new), 0)}}


def sysctl(key, value):
    return {'sysctl': {'-n ' + key: (value, 0)}}


only('password logins on', 'ssh.keys-only', 'FAIL', 'passwordauthentication yes', change=sshd('passwordauthentication no', 'passwordauthentication yes'))
only('keyboard-interactive logins on', 'ssh.keys-only', 'FAIL', 'kbdinteractiveauthentication yes', change=sshd('kbdinteractiveauthentication no', 'kbdinteractiveauthentication yes'))
only('root may log in', 'ssh.no-root', 'FAIL', 'prohibit-password', change=sshd('permitrootlogin no', 'permitrootlogin prohibit-password'))
only('anybody may log in', 'ssh.who', 'WARN', 'no AllowUsers', change=sshd('allowusers ada@192.0.2.0/24', ''))
only('forwarding on', 'ssh.no-forwarding', 'WARN', 'disableforwarding no', change=sshd('disableforwarding yes', 'disableforwarding no'))
only('root has a password', 'accounts.root', 'WARN', "'P'", change={'passwd': {'-S root': ('root P 2026-01-01', 0)}})
got, _, code = look(change={'sshd': {'-T': ('', 1)}})
ok('sshd without a valid config is a FAIL, not silence', lambda: got['ssh'][0] == 'FAIL' and code == 1)

only('UFW open by default', 'firewall', 'FAIL', 'allow \\(incoming\\)', change={'ufw': {'verbose': ('Status: active\nDefault: allow (incoming), allow (outgoing)', 0)}})
NO_UFW = {'ufw': {'verbose': ('Status: inactive', 0)}}
only('no firewall at all', 'firewall', 'FAIL', 'closed by default', change=NO_UFW)
got, _, code = look(change={**NO_UFW, 'nft': {'list ruleset': ('chain input {\n type filter hook input priority filter; policy drop;\n}', 0)}})
ok('nftables that drops by default will do', lambda: got['firewall'][0] == 'PASS' and code == 0)
only('no jail for sshd', 'fail2ban', 'FAIL', 'no jail', change={'fail2ban-client': {'status sshd': ('', 255)}})

got, _, code = look(change={'docker': DOCKER, 'iptables': {'-S DOCKER-USER': ('-N DOCKER-USER\n-A DOCKER-USER -j RETURN', 0)}})
ok('published ports that nothing filters', lambda: got['firewall.docker'][0] == 'WARN' and got['firewall.docker'][1].startswith('2 published') and code == 0)
got, _, _ = look(change={'docker': DOCKER, 'iptables': {'-S DOCKER-USER': ('-A DOCKER-USER -s 192.0.2.0/24 -j RETURN\n-A DOCKER-USER -i eth0 -j DROP', 0)}})
ok('  and with a rule that drops', lambda: got['firewall.docker'][0] == 'PASS')
got, _, _ = look(change={'docker': {**DOCKER, '{{.Ports}}': ('127.0.0.1:9000->9000/tcp', 0)}, 'iptables': {'': ('', 0)}})
ok('  loopback only is nothing to worry about', lambda: got['firewall.docker'] == ('PASS', 'no container publishes a port'))

only('one kernel setting off', 'kernel.sysctl', 'WARN', r'not as wanted: kernel\.kptr_restrict=0$', change=sysctl('kernel.kptr_restrict', '0'))
only('anybody may load BPF programs', 'kernel.sysctl', 'WARN', r'unprivileged_bpf_disabled=0', change=sysctl('kernel.unprivileged_bpf_disabled', '0'))
got, _, _ = look(change=sysctl('kernel.unprivileged_bpf_disabled', '2'))
ok('  2 is as good as 1 there', lambda: got['kernel.sysctl'][0] == 'PASS')
only('BPF hardening 1 without a graphics card', 'kernel.sysctl', 'WARN', r'bpf_jit_harden=1\(want 2\)', change=sysctl('net.core.bpf_jit_harden', '1'))
got, _, _ = look(change={**sysctl('net.core.bpf_jit_harden', '1'), 'nvidia-container-cli': {'': ('', 0)}})
ok('  with the NVIDIA toolkit 1 is right', lambda: got['kernel.sysctl'][0] == 'PASS')
only('  and 2 is wrong', 'kernel.sysctl', 'WARN', r'bpf_jit_harden=2\(want 1\)', change={'nvidia-container-cli': {'': ('', 0)}})
only('loose rp_filter on the interface alone', 'kernel.sysctl', 'WARN', r'rp_filter\(eth0\)=2', change=sysctl('net.ipv4.conf.eth0.rp_filter', '2'))
got, _, _ = look(change={**sysctl('net.ipv4.conf.eth0.rp_filter', '2'), 'pgrep': {'dockerd': ('77', 0)}})
ok('  is right on a Docker host', lambda: got['kernel.sysctl'][0] == 'PASS')
OFF = {'sysctl': {'-n net.ipv4.conf.all.rp_filter': ('0', 0), '-n net.ipv4.conf.eth0.rp_filter': ('0', 0)}}
only('  off is wrong there too', 'kernel.sysctl', 'WARN', r'rp_filter\(eth0\)=0', change={**OFF, 'pgrep': {'dockerd': ('77', 0)}})
got, _, _ = look(change=sysctl('net.ipv6.conf.all.accept_redirects', '1'), gone=('/proc/sys/net/ipv6/here',))
ok('without IPv6 its setting is not asked for', lambda: got['kernel.sysctl'][0] == 'PASS')
only('no AppArmor', 'apparmor', 'WARN', 'off', files={'/sys/module/apparmor/parameters/enabled': 'N\n'})


def apt(old, new):
    return {'apt-config': {'dump': ('\n'.join(APT).replace(old, new), 0)}}


only('updates not switched on', 'updates.auto', 'FAIL', "isn't switched on", change=apt('Upgrade "1"', 'Upgrade "0"'))
only('lists not refreshed', 'updates.lists', 'FAIL', r'3 day\(s\) ago', days=(3, 0))
only('on, but nothing installed for weeks', 'updates.ran', 'FAIL', r'20 day\(s\) ago', days=(0, 20))
only('  two days are fine, a run that never was is not', 'updates.ran', 'FAIL', 'never', days=(2, None))
got, _, code = look(days=(None, None), born_days=0)
ok('  on a new host that is only a WARN', lambda: got['updates.ran'][0] == got['updates.lists'][0] == 'WARN' and code == 0)
NOBOOT = apt('Reboot "true"', 'Reboot "false"')
only('nothing restarts the host', 'updates.reboot', 'WARN', 'nothing restarts', change=NOBOOT)
got, _, _ = look(change={**NOBOOT, 'systemctl': {'is-enabled my-reboot.timer': ('enabled', 0)}}, env={'REBOOT_TIMERS': 'other.timer my-reboot.timer'})
ok('  a timer of your own counts', lambda: got['updates.reboot'] == ('PASS', 'my-reboot.timer does it'))
only('needrestart asks', 'updates.restart', 'WARN', "isn't automatic", files={'/etc/needrestart/conf.d/50.conf': "#$nrconf{restart} = 'a';\n"})
only('a restart is waiting', 'reboot.pending', 'WARN', r'0 day\(s\): linux-image-9 $', files={'/run/reboot-required': '', '/run/reboot-required.pkgs': 'linux-image-9\n'})
only('the clock runs free', 'time', 'FAIL', "isn't synchronized", change={'timedatectl': {'': ('no', 0)}})

NO9100 = {'ss': {'-Hltnp': ('LISTEN 0 128 0.0.0.0:19100 0.0.0.0:* users:(("other",pid=1,fd=3))', 0)}}
only('no node exporter', 'metrics', 'FAIL', 'no node exporter', change=NO9100)
got, _, _ = look(change={**NO9100, 'iptables': {'': ('', 0)}, 'docker': {**DOCKER, '{{.Names}}': ('web nginx:1\nnode quay.io/prometheus/node-exporter:v1', 0)}})
ok('  one in a container counts', lambda: got['metrics'] == ('PASS', 'node exporter in the container node'))

NOSYS = {'/etc/rsyslog.d/90.conf': '*.* action(type="omfwd" target="198.51.100.9" port="514")\n'}
only('the log goes to another address', 'logs', 'FAIL', 'goes nowhere', files=NOSYS)
got, _, _ = look(env={'LOG_HOST': ''})
ok('  without LOG_HOST rsyslog does not count', lambda: got['logs'][0] == 'FAIL')


def alloy(minutes, config=JOURNAL):
    files = {**NOSYS, '/etc/alloy/config.alloy': config}
    if minutes is not None:
        t = int(time.time() * 1e6) - minutes * 60_000_000
        files['/var/lib/alloy/data/loki.source.journal.host/positions.yml'] = f'positions:\n  : "s=01;i=1a;b=89;m=12;t={t:x};x=ff"\n'
    return files


got, _, _ = look(files=alloy(2))
ok('an agent that reads the journal counts', lambda: got['logs'][0] == 'PASS' and re.fullmatch(r'/etc/alloy/config\.alloy reads the journal, last line [23] min ago', got['logs'][1]))
only('  one that is stuck does not', 'logs', 'FAIL', r'2[01] min old', files=alloy(20))
only('  one that never read a line does not', 'logs', 'FAIL', 'unknown number', files=alloy(None))
only('  one that reads something else does not', 'logs', 'FAIL', "own journal", files=alloy(2, '// ' + JOURNAL))

got, out, code = look(change=NO9100, env={'SKIP': 'metrics apparmor'})
ok('SKIP leaves items out, and they do not count', lambda: 'metrics' not in got and 'apparmor' not in got and code == 0 and len(got) == len(ALL) - 2)
_, out, code = look(change={'id': {'-u': ('1000', 0)}})
ok('without root it says so and stops', lambda: code == 99 and out == 'run it as root\n')
_, out, code = look(change={**NO9100, 'timedatectl': {'': ('no', 0)}})
ok('the status is the number of FAILs', lambda: code == 2 and '== 2 FAIL, 0 WARN' in out)
sys.exit(1 if failed else 0)
