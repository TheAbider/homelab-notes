#!/bin/bash
# Installs the updater on one machine, from the folder this script is in, then runs its --check. As root:
#   ./install.sh LISTEN ONCALENDAR SOAK_DAYS "CHECK_NAMES"
#   ./install.sh 192.0.2.53 'Tue *-*-* 11:20:00' 7 'nas.home.example.com grafana.home.example.com'
# It puts AdGuard's release key into a keyring of its own (checked against the pinned fingerprint first), the script into
# /usr/local/sbin/agh-autoupdate, the settings into /etc/default/agh-autoupdate and the units into /etc/systemd/system,
# and switches the timer on. Missing Debian packages are installed.
# To undo it: systemctl disable --now agh-autoupdate.timer agh-autoupdate-recover.service, then remove those files.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd)
FPR=28645AC9776EC4C00BCE2AFC0FE641E7235E2EC6
[ "$(id -u)" = 0 ] || { echo "STOP: run as root"; exit 1; }
[ $# -eq 4 ] || { echo "usage: $0 LISTEN ONCALENDAR SOAK_DAYS CHECK_NAMES"; exit 1; }
LISTEN=$1 CAL=$2 SOAK=$3 NAMES=$4
[[ "$LISTEN" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "STOP: LISTEN must be an IPv4 address"; exit 1; }
[[ "$SOAK" =~ ^[0-9]+$ ]] || { echo "STOP: SOAK_DAYS must be a number"; exit 1; }
systemd-analyze calendar "$CAL" >/dev/null || { echo "STOP: '$CAL' is not a systemd calendar time"; exit 1; }
# LISTEN must be one of AdGuard Home's own addresses (dns.bind_hosts), not just any address in the YAML: a local Unbound's
# would pass every check and test the wrong server
binds=$(awk '/^  bind_hosts:/ {f = 1; next} f && /^    - / {print $2; next} f {exit}' /opt/AdGuardHome/AdGuardHome.yaml)
printf '%s\n' "$binds" | grep -qxF "$LISTEN" || { echo "STOP: $LISTEN is not one of AdGuard Home's bind_hosts: $(echo $binds)"; exit 1; }

missing=
for p in curl:curl jq:jq gpgv:gpgv gpg:gpg dig:bind9-dnsutils flock:util-linux ionice:util-linux; do
	command -v "${p%%:*}" >/dev/null || missing="$missing ${p#*:}"
done
if [ -n "$missing" ]; then
	echo "installing:$missing"
	# shellcheck disable=SC2086
	DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends $missing
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export GNUPGHOME=$tmp
k=$(gpg --show-keys --with-colons "$D/adguard-release-key.asc" 2>/dev/null | awk -F: '$1 == "fpr" {print $10; exit}')
[ "$k" = "$FPR" ] || { echo "STOP: adguard-release-key.asc is not AdGuard's release key ($k)"; exit 1; }
gpg --dearmor <"$D/adguard-release-key.asc" >"$tmp/adguard-release.gpg"
install -d -m 755 /usr/local/share/agh-autoupdate
install -m 644 "$tmp/adguard-release.gpg" /usr/local/share/agh-autoupdate/adguard-release.gpg
bash -n "$D/agh_autoupdate.sh"
install -m 755 "$D/agh_autoupdate.sh" /usr/local/sbin/agh-autoupdate
cat >/etc/default/agh-autoupdate <<EOF
# settings of /usr/local/sbin/agh-autoupdate, written by its install.sh
LISTEN=$LISTEN
SOAK_DAYS=$SOAK
CHECK_NAMES="$NAMES"
EOF
chmod 644 /etc/default/agh-autoupdate
install -m 644 "$D/agh-autoupdate.service" /etc/systemd/system/agh-autoupdate.service
install -m 644 "$D/agh-autoupdate-recover.service" /etc/systemd/system/agh-autoupdate-recover.service
sed "s|^OnCalendar=.*|OnCalendar=$CAL|" "$D/agh-autoupdate.timer" >"$tmp/agh-autoupdate.timer"
install -m 644 "$tmp/agh-autoupdate.timer" /etc/systemd/system/agh-autoupdate.timer
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/agh-autoupdate.service /etc/systemd/system/agh-autoupdate.timer \
	/etc/systemd/system/agh-autoupdate-recover.service
systemctl enable --now agh-autoupdate.timer
systemctl enable agh-autoupdate-recover.service   # runs at boot, only when a swap was left unfinished
systemctl list-timers --no-pager agh-autoupdate.timer | sed -n '1,2p'   # not head: under pipefail its SIGPIPE stops the script
echo "== agh-autoupdate --check"
/usr/local/sbin/agh-autoupdate --check
