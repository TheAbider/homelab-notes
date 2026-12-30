#!/bin/bash
# Looks at a Debian or Ubuntu server and says what's missing from the list in standards.md. Changes nothing.
#
#   ssh HOST 'sudo bash -s' < baseline_check.sh
#   ssh HOST 'sudo LOG_HOST=192.0.2.20 SKIP="metrics apparmor" bash -s' < baseline_check.sh
#
# One line per item: PASS, WARN or FAIL, the item, what it saw. The exit status is the number of FAILs. WARN is for
# something a host may go without if you've written down why.
#
#   LOG_HOST        address of your syslog receiver. rsyslog sending there counts for the "logs" item.
#   REBOOT_TIMERS   names of your own systemd timers that restart the host when an update needs it
#   SKIP            items to leave out, separated by spaces
#   BASELINE_ROOT   only for the test: a folder to read files from instead of /
R=${BASELINE_ROOT-}
[ "$(id -u)" = 0 ] || { echo "run it as root"; exit 99; }
fails=0; warns=0
say() {
  case " ${SKIP-} " in *" $2 "*) return ;; esac
  printf '%-4s %-20s %s\n' "$1" "$2" "$3"
  case $1 in FAIL) fails=$((fails + 1)) ;; WARN) warns=$((warns + 1)) ;; esac
}
age_days() { [ -e "$1" ] && echo $(( ($(date +%s) - $(stat -c %Y "$1")) / 86400 )) || echo none; }
echo "== $(hostname): $(. "$R/etc/os-release"; echo "$PRETTY_NAME"), kernel $(uname -r), $(date -Is)"

# --- Who gets in
cfg=$(sshd -T 2>/dev/null)
v() { awk -v k="$1" '$1 == k { $1 = ""; sub(/^ /, ""); print; exit }' <<<"$cfg"; }
if [ -z "$cfg" ]; then say FAIL ssh "sshd -T gave nothing. Is sshd installed, and is its config valid?"; else
  if [ "$(v passwordauthentication)" = no ] && [ "$(v kbdinteractiveauthentication)" = no ]; then
    say PASS ssh.keys-only "password and keyboard-interactive logins are off"
  else say FAIL ssh.keys-only "passwordauthentication $(v passwordauthentication), kbdinteractiveauthentication $(v kbdinteractiveauthentication)"; fi
  if [ "$(v permitrootlogin)" = no ]; then say PASS ssh.no-root "permitrootlogin no"; else say FAIL ssh.no-root "permitrootlogin $(v permitrootlogin)"; fi
  au=$(awk '$1 == "allowusers" { printf "%s ", $2 }' <<<"$cfg")
  if [ -n "$au" ]; then say PASS ssh.who "allowusers $au"; else say WARN ssh.who "no AllowUsers: any account with a key may log in"; fi
  if [ "$(v disableforwarding)" = yes ] || [ "$(v allowtcpforwarding)" = no ]; then say PASS ssh.no-forwarding "forwarding is off"
  else say WARN ssh.no-forwarding "disableforwarding $(v disableforwarding), allowtcpforwarding $(v allowtcpforwarding)"; fi
fi
rs=$(passwd -S root 2>/dev/null | awk '{print $2}')
if [ "$rs" = L ]; then say PASS accounts.root "root has no usable password"; else say WARN accounts.root "root's password status is '$rs' (L = locked)"; fi

# --- Firewall
if command -v ufw >/dev/null && ufw status verbose 2>/dev/null | grep -q '^Status: active'; then
  d=$(ufw status verbose | awk -F': ' '/^Default:/ {print $2}')
  if [[ $d == deny\ \(incoming\)* || $d == reject\ \(incoming\)* ]]; then say PASS firewall "UFW: $d, $(ufw status numbered | grep -c '^\[') rules"
  else say FAIL firewall "UFW is on, but its default is: $d"; fi
elif nft list ruleset 2>/dev/null | grep -qE 'hook input .*policy drop'; then say PASS firewall "nftables: input is dropped by default"
else say FAIL firewall "no firewall that's closed by default"; fi
if command -v docker >/dev/null && docker ps -q >/dev/null 2>&1; then
  open=$(docker ps --format '{{.Ports}}' | grep -oE '(0\.0\.0\.0|\[::\]|[0-9.]+):[0-9]+' | grep -v '^127\.' | sort -u | wc -l)
  rules=$(iptables -S DOCKER-USER 2>/dev/null | grep -c '^-A.* -j DROP\|^-A.* -j REJECT')
  if [ "$open" = 0 ]; then say PASS firewall.docker "no container publishes a port"
  elif [ "$rules" -gt 0 ]; then say PASS firewall.docker "$open published, and DOCKER-USER turns something away. Look at its rules yourself"
  else say WARN firewall.docker "$open published around the firewall, and DOCKER-USER lets everything through"; fi
fi
if fail2ban-client status sshd >/dev/null 2>&1; then say PASS fail2ban "a jail for sshd, $(fail2ban-client status sshd | awk -F': *' '/Currently banned/ {print $2}') banned now"
else say FAIL fail2ban "no jail for sshd"; fi

# --- Kernel
bad=""
for kv in kernel.kptr_restrict=2 kernel.dmesg_restrict=1 kernel.yama.ptrace_scope=1 kernel.panic=10 \
          net.ipv4.conf.all.accept_redirects=0 net.ipv4.conf.all.send_redirects=0 net.ipv4.conf.all.accept_source_route=0 \
          net.ipv4.conf.all.log_martians=1 net.ipv6.conf.all.accept_redirects=0 fs.protected_regular=2 fs.suid_dumpable=0; do
  [[ $kv == net.ipv6.* ]] && [ ! -d "$R/proc/sys/net/ipv6" ] && continue   # IPv6 is off altogether
  cur=$(sysctl -n "${kv%%=*}" 2>/dev/null); [ "$cur" = "${kv#*=}" ] || bad="$bad ${kv%%=*}=${cur:-unset}"
done
# 1 and 2 both mean that only root may load BPF programs.
ub=$(sysctl -n kernel.unprivileged_bpf_disabled 2>/dev/null); [ "$ub" = 1 ] || [ "$ub" = 2 ] || bad="$bad kernel.unprivileged_bpf_disabled=${ub:-unset}"
# 2, but 1 where containers use an NVIDIA card: at 2 the toolkit can't give a new container its card.
jw=2; command -v nvidia-container-cli >/dev/null && jw=1
jh=$(sysctl -n net.core.bpf_jit_harden 2>/dev/null); [ "$jh" = "$jw" ] || bad="$bad net.core.bpf_jit_harden=${jh:-unset}(want $jw)"
# The larger of "all" and the interface's own value counts. 1 is strict. Docker hosts and VPN routers need 2.
IF=$(ip -o route show default | awk '{print $5; exit}')
ra=$(sysctl -n net.ipv4.conf.all.rp_filter 2>/dev/null); ri=$(sysctl -n "net.ipv4.conf.$IF.rp_filter" 2>/dev/null)
rp=$(( ${ra:-0} > ${ri:-0} ? ${ra:-0} : ${ri:-0} ))
if pgrep -x dockerd >/dev/null || pgrep -x tailscaled >/dev/null; then want="1 or 2"; [ "$rp" -ge 1 ] || bad="$bad rp_filter($IF)=$rp"
else want=1; [ "$rp" = 1 ] || bad="$bad rp_filter($IF)=$rp"; fi
if [ -z "$bad" ]; then say PASS kernel.sysctl "all set (rp_filter $rp on $IF, $want wanted)"; else say WARN kernel.sysctl "not as wanted:$bad"; fi
if [ "$(cat "$R/sys/module/apparmor/parameters/enabled" 2>/dev/null)" = Y ]; then say PASS apparmor "on"; else say WARN apparmor "off"; fi

# --- Updates
ad=$(apt-config dump 2>/dev/null)
if grep -q '^APT::Periodic::Unattended-Upgrade "1"' <<<"$ad" && grep -q '^APT::Periodic::Update-Package-Lists "1"' <<<"$ad"; then
  say PASS updates.auto "unattended-upgrades is on"
else say FAIL updates.auto "unattended-upgrades isn't switched on (APT::Periodic)"; fi
# "On" isn't enough. apt's daily job touches these two files only after a run that worked. A run by hand doesn't.
born=$(stat -c %W "$R/" 2>/dev/null); host_days=$(( ${born:-0} > 0 ? ($(date +%s) - born) / 86400 : 999 ))
for s in update-stamp:updates.lists:"package lists refreshed" upgrade-stamp:updates.ran:"updates installed"; do
  IFS=: read -r stamp item what <<<"$s"; a=$(age_days "$R/var/lib/apt/periodic/$stamp")
  if [ "$a" != none ] && [ "$a" -le 2 ]; then say PASS "$item" "$what by the daily job $a day(s) ago"
  elif [ "$a" = none ] && [ "$host_days" -lt 2 ]; then say WARN "$item" "the daily job hasn't run yet (the host is $host_days day(s) old)"
  else say FAIL "$item" "$what by the daily job: $([ "$a" = none ] && echo never || echo "$a day(s) ago")"; fi
done
timer=""
for t in ${REBOOT_TIMERS-}; do [ "$(systemctl is-enabled "$t" 2>/dev/null)" = enabled ] && timer=$t && break; done
if grep -q '^Unattended-Upgrade::Automatic-Reboot "true"' <<<"$ad"; then
  say PASS updates.reboot "restarts by itself at $(grep -oP '^Unattended-Upgrade::Automatic-Reboot-Time "\K[^"]+' <<<"$ad" || echo 'any time')"
elif [ -n "$timer" ]; then say PASS updates.reboot "$timer does it"
else say WARN updates.reboot "nothing restarts this host after a kernel update"; fi
if grep -qsE "^\s*\\\$nrconf\{restart\}\s*=\s*'a'" "$R"/etc/needrestart/needrestart.conf "$R"/etc/needrestart/conf.d/*.conf; then
  say PASS updates.restart "needrestart restarts services by itself"
else say WARN updates.restart "services keep old libraries until a restart (needrestart isn't automatic)"; fi
if [ -e "$R/run/reboot-required" ]; then
  say WARN reboot.pending "waiting for $(age_days "$R/run/reboot-required") day(s): $(tr '\n' ' ' < "$R/run/reboot-required.pkgs" 2>/dev/null | cut -c1-80)"
else say PASS reboot.pending "none"; fi
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then say PASS time "the clock is synchronized"; else say FAIL time "the clock isn't synchronized"; fi

# --- Watched
p=$(ss -Hltnp 2>/dev/null | awk '$4 ~ /:9100$/' | grep -oP 'users:\(\("\K[^"]+' | head -1)
c=$(command -v docker >/dev/null && docker ps --format '{{.Names}} {{.Image}}' 2>/dev/null | grep -iE 'node[-_]?exporter' | awk '{print $1}' | head -1)
if [ -n "$p" ]; then say PASS metrics "node exporter on 9100 ($p)"
elif [ -n "$c" ]; then say PASS metrics "node exporter in the container $c"
else say FAIL metrics "no node exporter"; fi
# The host's own log, not only its containers': rsyslog sending to LOG_HOST, or Promtail or Alloy reading the journal.
# Alloy says how far it has read, so a config that's right and a reader that's stuck are two different things.
sent=""
[ -n "${LOG_HOST-}" ] && grep -rqsF -- "$LOG_HOST" "$R/etc/rsyslog.conf" "$R/etc/rsyslog.d/" && sent=yes
dirs=$( { ls -d "$R/etc/promtail" "$R/etc/alloy" "$R/var/lib/alloy" 2>/dev/null
  command -v docker >/dev/null && docker ps -q 2>/dev/null | xargs -r docker inspect -f '{{range .Mounts}}{{.Source}}{{"\n"}}{{end}}' 2>/dev/null | grep -iE 'promtail|alloy'; } | sort -u)
jcfg=""; jpos=""; jage=""
if [ -n "$dirs" ]; then
  # shellcheck disable=SC2086  # one folder per line, on purpose
  jcfg=$(find $dirs -maxdepth 1 -type f \( -name '*.alloy' -o -name '*.yaml' -o -name '*.yml' \) ! -name 'positions.*' \
    -exec grep -lE '^[[:space:]]*(loki\.source\.journal[[:space:]]|journal:)' {} + 2>/dev/null | head -1)
  # shellcheck disable=SC2086
  jpos=$(find $dirs -maxdepth 3 -path '*/loki.source.journal.*/positions.yml' 2>/dev/null | head -1)
fi
jt=$([ -n "$jpos" ] && grep -oE 't=[0-9a-f]+' "$jpos" | head -1 | cut -d= -f2)
[ -n "$jt" ] && jage=$(( ($(date +%s%6N) - 0x$jt) / 60000000 ))    # t= is the time of the last line read, in hex
if [ -n "$sent" ]; then say PASS logs "rsyslog sends to $LOG_HOST"
elif [ -n "$jcfg" ] && [ -n "$jage" ] && [ "$jage" -le 15 ]; then say PASS logs "${jcfg#"$R"} reads the journal, last line $jage min ago"
elif [ -n "$jcfg" ]; then say FAIL logs "${jcfg#"$R"} reads the journal, but the last line it read is ${jage:-an unknown number of} min old"
elif [ -n "$dirs" ]; then say FAIL logs "a log agent is here, but it doesn't read this host's own journal"
else say FAIL logs "this host's own log goes nowhere"; fi

echo "== open to other machines"
ss -Hltnu 2>/dev/null | awk '{print $1, $5}' | grep -vE ' (127\.|\[::1\]|\[?::ffff:127\.)' | sort -u | tr '\n' ';' | sed 's/;/; /g'; echo
echo "== $fails FAIL, $warns WARN"
exit "$fails"
