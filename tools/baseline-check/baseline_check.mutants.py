#!/usr/bin/env python3
"""python3 baseline_check.mutants.py [-j N] [name...] [--static]"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'mutants'))
from mutants_lib import main

MUTANTS = [
    ('password-not-looked-at', '[ "$(v passwordauthentication)" = no ] && ', '', 'password logins on'),
    ('keyboard-not-looked-at', ' && [ "$(v kbdinteractiveauthentication)" = no ]', '', 'keyboard-interactive logins on'),
    ('root-with-a-key-is-fine', 'if [ "$(v permitrootlogin)" = no ]', 'if [ "$(v permitrootlogin)" != yes ]', 'root may log in'),
    ('who-always-passes', 'if [ -n "$au" ]', 'if true', 'anybody may log in'),
    ('forwarding-always-passes', '[ "$(v disableforwarding)" = yes ] || ', 'true || ', 'forwarding on'),
    ('root-password-fine', 'if [ "$rs" = L ]', 'if [ "$rs" = L ] || [ "$rs" = P ]', 'root has a password'),
    ('no-sshd-is-silent', 'say FAIL ssh "sshd -T gave nothing', ': "sshd -T gave nothing', 'sshd without a valid config is a FAIL, not silence'),
    ('ufw-default-ignored', 'if [[ $d == deny\\ \\(incoming\\)* || $d == reject\\ \\(incoming\\)* ]]', 'if [ -n "$d" ]', 'UFW open by default'),
    ('no-firewall-passes', 'else say FAIL firewall "no firewall', 'else say PASS firewall "no firewall', 'no firewall at all'),
    ('nftables-unknown', "grep -qE 'hook input .*policy drop'", "grep -qE 'hook inputs .*policy drop'", 'nftables that drops by default will do'),
    ('jail-always-there', 'if fail2ban-client status sshd >/dev/null 2>&1', 'if true', 'no jail for sshd'),
    ('docker-user-any-rule', "grep -c '^-A.* -j DROP\\|^-A.* -j REJECT'", "grep -c '^-A'", 'published ports that nothing filters'),
    ('docker-loopback-counts', " | grep -v '^127\\.'", '', '  loopback only is nothing to worry about'),
    ('docker-drop-not-seen', 'elif [ "$rules" -gt 0 ]', 'elif [ "$rules" -gt 5 ]', '  and with a rule that drops'),
    ('kernel-values-ignored', '[ "$cur" = "${kv#*=}" ] || bad=', '[ -n "$cur" ] || bad=', 'one kernel setting off'),
    ('bpf-for-anybody', '[ "$ub" = 1 ] || [ "$ub" = 2 ] || bad', '[ -n "$ub" ] || bad', 'anybody may load BPF programs'),
    ('bpf-two-refused', '[ "$ub" = 1 ] || [ "$ub" = 2 ] || bad', '[ "$ub" = 1 ] || bad', '  2 is as good as 1 there'),
    ('jit-always-two', 'command -v nvidia-container-cli >/dev/null && jw=1', ':', '  with the NVIDIA toolkit 1 is right'),
    ('jit-always-one', 'jw=2; command', 'jw=1; command', 'BPF hardening 1 without a graphics card'),
    ('jit-anything', '[ "$jh" = "$jw" ] || bad', '[ -n "$jh" ] || bad', '  and 2 is wrong'),
    ('rp-only-all', 'rp=$(( ${ra:-0} > ${ri:-0} ? ${ra:-0} : ${ri:-0} ))', 'rp=${ra:-0}', 'loose rp_filter on the interface alone'),
    ('rp-docker-strict', 'if pgrep -x dockerd >/dev/null || pgrep -x tailscaled >/dev/null', 'if false', '  is right on a Docker host'),
    ('rp-docker-anything', '[ "$rp" -ge 1 ] || bad', 'true || bad', '  off is wrong there too'),
    ('ipv6-asked-anyway', '[[ $kv == net.ipv6.* ]] && ', '[[ $kv == net.ipv9.* ]] && ', 'without IPv6 its setting is not asked for'),
    ('apparmor-always', "= Y ]; then say PASS apparmor", "!= '' ]; then say PASS apparmor", 'no AppArmor'),
    ('auto-half', """if grep -q '^APT::Periodic::Unattended-Upgrade "1"' <<<"$ad" && """, 'if ', 'updates not switched on'),
    ('stamps-a-week', '[ "$a" -le 2 ]; then say PASS "$item"', '[ "$a" -le 7 ]; then say PASS "$item"', 'lists not refreshed'),
    ('stamps-only-the-lists', 'for s in update-stamp:updates.lists:"package lists refreshed" upgrade-stamp:updates.ran:"updates installed"',
     'for s in update-stamp:updates.lists:"package lists refreshed" update-stamp:updates.ran:"updates installed"', 'on, but nothing installed for weeks'),
    ('stamps-one-day', '[ "$a" -le 2 ]; then say PASS "$item"', '[ "$a" -le 1 ]; then say PASS "$item"', '  two days are fine, a run that never was is not'),
    ('new-host-fails', '[ "$a" = none ] && [ "$host_days" -lt 2 ]', '[ "$a" = none ] && [ "$host_days" -lt 0 ]', '  on a new host that is only a WARN'),
    ('never-is-new', '[ "$a" = none ] && [ "$host_days" -lt 2 ]', '[ "$a" = none ]', '  two days are fine, a run that never was is not'),
    ('reboot-any-value', 'Automatic-Reboot "true"\'', 'Automatic-Reboot "\'', 'nothing restarts the host'),
    ('first-timer-only', 'for t in ${REBOOT_TIMERS-}; do', 'for t in ${REBOOT_TIMERS%% *}; do', '  a timer of your own counts'),
    ('needrestart-comment-counts', 'grep -qsE "^\\s*\\\\\\$nrconf', 'grep -qsE "\\\\\\$nrconf', 'needrestart asks'),
    ('reboot-not-said', 'if [ -e "$R/run/reboot-required" ]', 'if [ -e "$R/run/reboot" ]', 'a restart is waiting'),
    ('clock-not-asked', '--value 2>/dev/null)" = yes ]', '--value 2>/dev/null)" ]', 'the clock runs free'),
    ('port-9100-anywhere', "'$4 ~ /:9100$/'", "'$4 ~ /9100$/'", 'no node exporter'),
    ('container-exporter-unknown', 'elif [ -n "$c" ]; then say PASS metrics', 'elif false; then say PASS metrics', '  one in a container counts'),
    ('any-rsyslog-target', 'grep -rqsF -- "$LOG_HOST"', 'grep -rqsF -- "omfwd"', 'the log goes to another address'),
    ('no-log-host-matches-all', '[ -n "${LOG_HOST-}" ] && grep', 'grep', '  without LOG_HOST rsyslog does not count'),
    ('stuck-reader-fine', '[ "$jage" -le 15 ]', '[ "$jage" -le 1500 ]', '  one that is stuck does not'),
    ('reader-without-a-line-fine', 'elif [ -n "$jcfg" ] && [ -n "$jage" ] && [ "$jage" -le 15 ]', 'elif [ -n "$jcfg" ] && [ "${jage:-0}" -le 15 ]', '  one that never read a line does not'),
    ('commented-config-counts', "'^[[:space:]]*(loki", "'(loki", '  one that reads something else does not'),
    ('hex-as-it-is', '0x$jt', '16#${jt%?}', 'an agent that reads the journal counts'),
    ('skip-ignored', 'in *" $2 "*) return ;; esac', 'in *" $2"*"$2 "*) return ;; esac', 'SKIP leaves items out, and they do not count'),
    ('root-not-needed', '[ "$(id -u)" = 0 ] || {', 'true || {', 'without root it says so and stops'),
    ('status-always-zero', 'exit "$fails"', 'exit 0', 'the status is the number of FAILs'),
    ('warns-not-counted-right', 'WARN) warns=$((warns + 1))', 'WARN) fails=$((fails + 1))', 'root has a password'),
    ('loopback-listed', "grep -vE ' (127\\.|", "grep -vE ' (128\\.|", '  and what is open to others, without loopback'),
]

if __name__ == '__main__':
    sys.exit(main('baseline_check.sh', 'baseline_check.test.py', MUTANTS))
