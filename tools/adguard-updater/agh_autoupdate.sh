#!/bin/bash
# Keeps a hand-installed AdGuard Home (/opt/AdGuardHome) current, once a week, and puts the old version back when the new
# one misbehaves. A run:
#   1. reads the latest stable release on GitHub. If that one starts a new series (v1.1.0 after v1.0.x), it waits for you
#      (--to), and the newest release of the installed series is looked at instead. It goes on only for a release that is
#      newer than the installed one, at least SOAK_DAYS old (counted from the release or its file's upload, whichever
#      came later), and not on the skip list;
#   2. downloads it and checks its SHA-256 against the release's checksums.txt and GitHub's digest, its signature with
#      gpgv against AdGuard's release key (fingerprint FPR below), the version the binary reports, and your YAML with
#      the new binary's --check-config, on a copy;
#   3. checks DNS before touching anything: LISTEN has to answer over UDP and TCP, the same way twice. That set of
#      answers is kept: status and DNSSEC of two test names, the answer for an ad domain, the answers to CHECK_NAMES;
#   4. saves the way back in STATE_DIR/rollback: the old binary, its signature, the YAML, data/ without the query log;
#   5. stops AdGuard Home, installs the new binary and its signature, starts it, and checks that it answers within
#      ANSWER_WAIT s (giving up at once if systemd restarts it), runs the new file, gives the same set of answers (so
#      it still filters), and is still the same process SETTLE s later. From the stop on, stop signals are ignored,
#      and no swap starts after an hour of downloads, so the unit's 2-hour limit never cuts the way back short;
#   6. if anything in 5 fails, keeps AdGuard Home's own log lines (STATE_DIR/failed-<version>.log), puts the old binary
#      and YAML back (a new version may rewrite the YAML in a form the old one can't read), starts it and checks that it
#      answers. A version that didn't start, died, kept restarting or ran another file is skipped from then on. One
#      that answered differently gets one more try, the next week.
# Each outcome is one line on stdout (the journal) and in syslog (tag agh-autoupdate). Where TG_ENV exists, updates,
# rollbacks, holds and failures also go to Telegram, silently. Where KUMA_URL_FILE exists, every run pushes to that
# Uptime Kuma push monitor: down after a failure or a rollback, up otherwise, so a timer that stopped shows as missing
# pushes.
#   agh-autoupdate           the timer's run
#   agh-autoupdate --recover only the check after a run that stopped mid-swap (agh-autoupdate-recover.service, at boot)
#   agh-autoupdate --check   changes nothing and alerts no one: says what a run would do, downloads and verifies the
#                            release it would take, and checks the installed binary against its own signed release
#   agh-autoupdate --to vX.Y.Z
#                            by hand: takes that release, even if it starts a new series or is younger than SOAK_DAYS.
#                            Everything else is as in the timer's run (stable releases only, every check of 2 and 3, the
#                            way back, the skip list). "--check --to vX.Y.Z" first says whether it would pass
# Settings, in /etc/default/agh-autoupdate (AGH_CONF): LISTEN (required), CHECK_NAMES, SOAK_DAYS, BLOCK_CANARY (an ad domain
# your lists block), AGH_DIR, STATE_DIR, TG_ENV, KUMA_URL_FILE, KEYRING. AGH_ARCH, AGH_PROC and SETTLE exist for the tests.
set -uo pipefail
umask 077
usage() {   # a mistyped option must not start a run
	echo "usage: agh-autoupdate [--check] [--to vX.Y.Z] | agh-autoupdate --recover" >&2
	exit 2
}
MODE=run
TO=
while [ $# -gt 0 ]; do
	case "$1" in
	--check | --recover)
		[ "$MODE" = run ] || usage
		MODE=${1#--}
		;;
	--to)
		[ -z "$TO" ] && [[ "${2:-}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || usage
		TO=$2
		shift
		;;
	*) usage ;;
	esac
	shift
done
[ "$MODE" = recover ] && [ -n "$TO" ] && usage
CONF=${AGH_CONF:-/etc/default/agh-autoupdate}
# shellcheck disable=SC1090
[ -r "$CONF" ] && . "$CONF"
LISTEN=${LISTEN:-}
CHECK_NAMES=${CHECK_NAMES:-}
PROBE=${CHECK_NAMES%% *}   # the first of CHECK_NAMES, a rewrite, answered without an upstream
PROBE=${PROBE:-example.com}
SOAK_DAYS=${SOAK_DAYS:-7}
AGH_DIR=${AGH_DIR:-/opt/AdGuardHome}
STATE_DIR=${STATE_DIR:-/var/lib/agh-autoupdate}
TG_ENV=${TG_ENV:-/etc/agh-autoupdate/telegram.env}
KUMA_URL_FILE=${KUMA_URL_FILE:-/etc/agh-autoupdate/kuma.url}
KEYRING=${KEYRING:-/usr/local/share/agh-autoupdate/adguard-release.gpg}
PROC=${AGH_PROC:-/proc}
SETTLE=${SETTLE:-20}
ANSWER_WAIT=${ANSWER_WAIT:-90}             # seconds for the server to answer after a start
BLOCK_CANARY=${BLOCK_CANARY:-adnxs.com}    # an ad domain every list here blocks: its answer shows filtering is on
START=${AGH_STARTED:-$(date +%s)}
case "$(uname -m)" in
	x86_64) ARCH=amd64 ;;
	aarch64 | arm64) ARCH=arm64 ;;
	*) ARCH= ;;
esac
ARCH=${AGH_ARCH:-$ARCH}
REPO=AdguardTeam/AdGuardHome
FPR=28645AC9776EC4C00BCE2AFC0FE641E7235E2EC6   # AdGuard <devteam@adguard.com>, adguard-dns.io/kb/adguard-home/running-securely
UNIT=AdGuardHome
TAG=agh-autoupdate
HOST=$(hostname)
RB=$STATE_DIR/rollback
S=$STATE_DIR/stage
CHECK_BAD=0
why=
also=   # what the last line adds when a new series waits

log() {
	logger -t "$TAG" -- "$1" 2>/dev/null
	echo "$1"
}

# Telegram, silent. curl reads the URL, which holds the token, from stdin, so the token never
# shows in the process list.
tg() {
	[ "$MODE" != check ] && [ -r "$TG_ENV" ] || return 0
	local token chat
	token=$(grep -m1 '^TELEGRAM_BOT_TOKEN=' "$TG_ENV" | cut -d= -f2- | tr -d '\r"')
	chat=$(grep -m1 '^TELEGRAM_CHAT_ID=' "$TG_ENV" | cut -d= -f2- | tr -d '\r"')
	if [ -z "$token" ] || [ -z "$chat" ]; then
		log "note: no Telegram token or chat in $TG_ENV"
		return 0
	fi
	printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$token" |
		curl -sS -m 20 -K - -o /dev/null -w '%{http_code}' --data-urlencode "chat_id=$chat" \
			--data-urlencode 'disable_notification=true' --data-urlencode "text=AdGuard Home on $HOST: $1" | grep -q '^200$' ||
		log "note: Telegram did not accept the message"
}

# Uptime Kuma push, status up or down; the URL (it holds the push token) also goes in on stdin. A URL copied from Kuma's
# page ends in ?status=up&msg=OK&ping=; kept, curl would add a second status and Kuma would read every push as down
kuma() {
	[ "$MODE" != check ] && [ -r "$KUMA_URL_FILE" ] || return 0
	local u resp
	u=$(head -n 1 "$KUMA_URL_FILE" | tr -d '\r')
	u=${u%%\?*}
	[ -n "$u" ] || return 0
	resp=$(printf 'url = "%s"\n' "$u" | curl -sS -m 20 -K - -G --data-urlencode "status=$1" --data-urlencode "msg=$2" 2>/dev/null)
	case "$resp" in
	*'"ok":true'*) ;;
	*) log "note: Kuma did not take the push (${resp:0:100})" ;;
	esac
}

# finish <exit> <kuma status> <line> [yes: also to Telegram]
finish() {
	log "$3"
	[ "${4:-no}" = yes ] && tg "$3"
	kuma "$2" "$3"
	[ "$MODE" = check ] && [ "$CHECK_BAD" = 1 ] && exit 1
	exit "$1"
}
fail() { finish 1 down "FAILED: $1" yes; }

version_of() { "$1" --version 2>/dev/null | sed -n 's/^AdGuard Home, version \(v[0-9][0-9.]*\)$/\1/p' | head -n 1; }
newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "${1#v}" "${2#v}" | sort -V | tail -n 1)" = "${1#v}" ]; }   # $1 after $2
series() { echo "$1" | cut -d. -f1,2; }

# DNS, always asked of LISTEN. With +short, dig still prints its errors (";; connection timed out ...") on stdout, so
# only lines without the ";" are answers.
q() { dig +time=2 +tries=1 @"$LISTEN" "$@" 2>/dev/null; }
short() { q +short "$@" | grep -v '^;'; }
status_of() { q "$1" A | sed -n 's/.*status: \([A-Z]*\),.*/\1/p' | head -n 1; }
ad_of() { if q "$1" A +dnssec | grep -q '^;; flags:[^;]* ad[ ;]'; then echo ad; else echo no-ad; fi; }
answers_of() { short "$1" A | sort | tr '\n' ' '; }
tcp_of() { if [ -n "$(short +tcp example.com A)" ]; then echo answers; else echo silent; fi; }
snapshot() {   # the answer set: the same lines mean the same behaviour
	echo "example.com $(status_of example.com) $(ad_of example.com)"
	echo "tcp $(tcp_of)"
	echo "dnssec-failed.org $(status_of dnssec-failed.org)"
	echo "filtering $BLOCK_CANARY $(answers_of "$BLOCK_CANARY")"
	local n
	for n in $CHECK_NAMES; do echo "$n $(answers_of "$n")"; done
}
# DNS works well enough to compare against: every name of the answer set gets an answer (an empty one before the
# swap would turn the comparison after it into empty against empty)
usable() {
	local n
	[ "$(status_of example.com)" = NOERROR ] && [ "$(tcp_of)" = answers ] && [ -n "$(status_of dnssec-failed.org)" ] &&
		[ -n "$(answers_of "$BLOCK_CANARY")" ] || return 1
	for n in $CHECK_NAMES; do [ -n "$(answers_of "$n")" ] || return 1; done
}

# From the stop on, a stop request (a time limit, `systemctl stop`) does not cut the swap or the way back short. A
# shutdown does: the run ends at once and leaves STATE_DIR/swapping for agh-autoupdate-recover.service at the next boot.
on_stop() {
	[ "$(systemctl is-system-running 2>/dev/null)" = stopping ] && exit 143
}

# Up to ANSWER_WAIT seconds, by the clock, for LISTEN to answer at all: 0 when it does, 1 when it never does, 2 as soon as
# systemd restarts the service (the binary died: its unit has Restart=always, so waiting longer only lengthens the gap)
wait_answer() {
	local end n0
	end=$(($(date +%s) + ANSWER_WAIT))
	n0=$(systemctl show -p NRestarts --value "$UNIT" 2>/dev/null)
	while [ "$(date +%s)" -lt "$end" ]; do
		[ -n "$(dig +time=1 +tries=1 @"$LISTEN" "$PROBE" A +short 2>/dev/null | grep -v '^;')" ] && return 0
		[ "$(systemctl show -p NRestarts --value "$UNIT" 2>/dev/null)" != "$n0" ] && return 2
		sleep 0.2
	done
	return 1
}

# data/ for the way back. AdGuard Home writes there while it runs, and GNU tar exits 1 when a file changed while it was
# read: a second and a third copy are tried, and a third such copy is kept with a note
save_data() {
	local n rc
	for n in 1 2 3; do
		nice -n 19 ionice -c3 tar -C "$AGH_DIR" -cf "$RB.new/data.tar" --exclude='data/querylog.json*' data
		rc=$?
		[ "$rc" = 1 ] || return "$rc"
		[ "$n" = 3 ] || sleep 2
	done
	log "note: data/ changed during each of three copies; the last one is kept"
	return 0
}

# A run stopped between its stop and the end of its checks (SIGKILL after the time limit, a power cut) leaves
# STATE_DIR/swapping ("<old> <new>"). The next run looks at the server first: one that answers stays as it is; one that
# does not gets the way back, and the new version is skipped from then on.
recover() {
	local old new now saved passed how
	read -r old new <"$STATE_DIR/swapping"
	saved=$(tail -n +2 "$STATE_DIR/swapping")
	now=$(version_of "$AGH_DIR/AdGuardHome")
	trap on_stop TERM INT HUP
	# the answer set saved before the swap, when the marker holds one; else only that it runs the installed file
	passed=0
	if wait_answer; then
		if [ -n "$saved" ]; then
			verify "$now" "$saved" && passed=1
			how="answers as before"
		else
			runs_file "$AGH_DIR/AdGuardHome" "$now" && passed=1
			how="answers (the marker held no answers to compare)"
		fi
	fi
	if [ "$passed" = 1 ]; then
		rm -f "$STATE_DIR/swapping"
		finish 0 up "a run stopped during the swap from $old to $new; AdGuard Home runs $now and $how, so it stays" yes
	fi
	[ -n "$new" ] && echo 2 >"$STATE_DIR/failed-$new"
	if [ -s "$RB/version" ] && swap_in "$RB" && wait_answer && runs_file "$AGH_DIR/AdGuardHome" "$(cat "$RB/version")"; then
		rm -f "$STATE_DIR/swapping"
		finish 1 down "ROLLED BACK: a run stopped during the swap from $old to $new, and AdGuard Home ($now) did not pass ($why); $(cat "$RB/version") runs again, $new is skipped from now on" yes
	fi
	finish 1 down "FAILED: a run stopped during the swap from $old to $new, AdGuard Home does not answer on $LISTEN, and the way back did not help; the old files are in $RB" yes
}

# AdGuard Home's own lines from the failed start, kept for later: from the file its unit writes to (StandardError=file:,
# which the next start overwrites from the top), else from the journal
save_log() {
	local f
	f=$(systemctl cat "$UNIT" 2>/dev/null | sed -n 's/^StandardError=file://p' | tail -n 1)
	if [ -n "$f" ]; then head -n 300 "$f"; else journalctl -u "$UNIT" --since "@$t0s" --no-pager 2>/dev/null | tail -n 300; fi \
		>"$STATE_DIR/failed-$tag.log" 2>/dev/null
}
# The service is active and its main process executes $1, which reports version $2
runs_file() {
	local pid
	[ "$(systemctl is-active "$UNIT" 2>/dev/null)" = active ] || return 1
	pid=$(systemctl show -p MainPID --value "$UNIT" 2>/dev/null)
	[ -n "$pid" ] && [ "$pid" != 0 ] || return 1
	[ "$(readlink -f "$PROC/$pid/exe")" = "$(readlink -f "$1")" ] && [ "$(version_of "$1")" = "$2" ]
}

# stage_release <tag> <dir>: download, check the hashes and the signature, unpack into <dir>/AdGuardHome/. Sets why.
stage_release() {
	local t=$1 d=$2 f=AdGuardHome_linux_$ARCH.tar.gz base="https://github.com/$REPO/releases/download/$1" sum want
	rm -rf "$d" && install -d -m 700 "$d" || { why="cannot make $d"; return 1; }
	# each try may take 600 s, but a stall under 1 KB/s for a minute ends it, and no new try starts after 20 minutes
	curl -fsSL --retry 3 --retry-delay 20 --retry-all-errors --retry-max-time 1200 --speed-limit 1024 --speed-time 60 -m 600 \
		-o "$d/$f" "$base/$f" || { why="the download of $f failed"; return 1; }
	curl -fsSL --retry 3 --retry-delay 20 --retry-all-errors --retry-max-time 300 -m 60 -o "$d/checksums.txt" "$base/checksums.txt" ||
		{ why="the download of checksums.txt failed"; return 1; }
	sum=$(sha256sum "$d/$f" | cut -d' ' -f1)
	want=$(awk -v f="$f" '$2 == f || $2 == "./" f {print $1; exit}' "$d/checksums.txt")
	[ -n "$want" ] && [ "$sum" = "$want" ] || { why="$f has SHA-256 $sum, checksums.txt says '$want'"; return 1; }
	if [ -n "${3:-}" ] && [ "$3" != "sha256:$sum" ]; then why="$f has SHA-256 $sum, GitHub's digest is $3"; return 1; fi
	tar -C "$d" -xzf "$d/$f" || { why="$f does not unpack"; return 1; }
	[ -f "$d/AdGuardHome/AdGuardHome" ] && [ -f "$d/AdGuardHome/AdGuardHome.sig" ] || { why="$f holds no AdGuardHome and AdGuardHome.sig"; return 1; }
	if ! gpgv --status-fd 1 --keyring "$KEYRING" "$d/AdGuardHome/AdGuardHome.sig" "$d/AdGuardHome/AdGuardHome" >"$d/gpgv.status" 2>/dev/null ||
		! grep -q "^\[GNUPG:\] VALIDSIG .* $FPR\$" "$d/gpgv.status"; then
		why="the signature of $t does not verify against AdGuard's key $FPR"
		return 1
	fi
	[ "$(version_of "$d/AdGuardHome/AdGuardHome")" = "$t" ] || { why="the binary in $f does not report $t"; return 1; }
}

# swap_in <dir>: stop, put <dir>/AdGuardHome and its signature in place (whole files, renamed in), start
swap_in() {
	local rc=0
	systemctl stop "$UNIT" || return 1
	install -m 0755 "$1/AdGuardHome" "$AGH_DIR/AdGuardHome.new" && mv -f "$AGH_DIR/AdGuardHome.new" "$AGH_DIR/AdGuardHome" || rc=1
	if [ -f "$1/AdGuardHome.sig" ]; then install -m 0644 "$1/AdGuardHome.sig" "$AGH_DIR/AdGuardHome.sig" || rc=1; fi
	[ -f "$1/AdGuardHome.yaml" ] && { install -m 0600 "$1/AdGuardHome.yaml" "$AGH_DIR/AdGuardHome.yaml" || rc=1; }
	systemctl start "$UNIT" || rc=1
	return "$rc"
}

# verify <version> <answer set before>, once LISTEN answers: runs that version, answers as before, and stays the same
# process. Sets why.
verify() {
	local pid0 n0 snap=""
	runs_file "$AGH_DIR/AdGuardHome" "$1" || { why="the service does not run $AGH_DIR/AdGuardHome at $1"; return 1; }
	pid0=$(systemctl show -p MainPID --value "$UNIT")
	n0=$(systemctl show -p NRestarts --value "$UNIT")
	sleep "$SETTLE"
	for _ in 1 2 3; do
		snap=$(snapshot)
		[ "$snap" = "$2" ] && break
		sleep 5
	done
	if [ "$snap" != "$2" ]; then
		why="the answers differ from before: $(diff <(echo "$2") <(echo "$snap") | grep '^[<>]' | tr '\n' ' ')"
		return 1
	fi
	if [ "$(systemctl show -p MainPID --value "$UNIT")" != "$pid0" ] || [ "$(systemctl show -p NRestarts --value "$UNIT")" != "$n0" ]; then
		why="the service restarted within $SETTLE s"
		return 1
	fi
}

# github <path>: GitHub's answer for this path under the repository's releases
github() {
	curl -fsSL --retry 3 --retry-delay 20 --retry-all-errors --retry-max-time 300 -m 60 -H 'Accept: application/vnd.github+json' \
		"https://api.github.com/repos/$REPO/releases$1"
}

# take <release, as JSON> <what it is>: sets tag, digest (of this machine's file) and pubs, the time its soak counts from.
# Fails on anything but a stable release vX.Y.Z, and on another one than --to names
take() {
	local pub pre upd upds f=AdGuardHome_linux_$ARCH.tar.gz
	tag=$(jq -r '.tag_name // empty' <<<"$1" 2>/dev/null)
	pub=$(jq -r '.published_at // empty' <<<"$1" 2>/dev/null)
	pre=$(jq -r '(.prerelease or .draft) | tostring' <<<"$1" 2>/dev/null)
	# when this machine's file was last uploaded: an asset replaced after the release went out starts its own soak
	upd=$(jq -r --arg f "$f" '.assets[]? | select(.name == $f) | .updated_at // empty' <<<"$1" 2>/dev/null)
	digest=$(jq -r --arg f "$f" '.assets[]? | select(.name == $f) | .digest // empty' <<<"$1" 2>/dev/null)
	if ! [[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || [ "$pre" != false ] || [ "$tag" != "${TO:-$tag}" ]; then
		fail "$2 looks wrong: tag '$tag', prerelease or draft '$pre'"
	fi
	pubs=$(date -d "$pub" +%s 2>/dev/null) || fail "the date '$pub' of $2 does not read"
	if [ -n "$upd" ]; then
		upds=$(date -d "$upd" +%s 2>/dev/null) || fail "the upload date '$upd' of $tag's file does not read"
		[ "$upds" -gt "$pubs" ] && pubs=$upds
	fi
}

if [ "$(id -u)" != 0 ]; then
	echo "agh-autoupdate: run it as root" >&2
	exit 1
fi
install -d -m 700 "$STATE_DIR" || exit 1
exec 9>"$STATE_DIR/lock"
if ! flock -n 9; then
	log "another run holds $STATE_DIR/lock; nothing done"
	exit 0
fi
trap 'rm -rf "$S"' EXIT
[ -n "$LISTEN" ] || fail "LISTEN is not set in $CONF"
[ -n "$ARCH" ] || fail "no release for machine type $(uname -m)"
if [ -e "$STATE_DIR/swapping" ]; then
	if [ "$MODE" != check ]; then
		recover
	fi
	log "check: a run stopped during a swap ($(cat "$STATE_DIR/swapping")); the next run checks the server first"
	CHECK_BAD=1
fi
if [ "$MODE" = recover ]; then
	log "recover: no run stopped during a swap; nothing to do"
	exit 0
fi

cur=$(version_of "$AGH_DIR/AdGuardHome")
[ -n "$cur" ] || fail "cannot read the version of $AGH_DIR/AdGuardHome"
if [ -n "$TO" ]; then rel=/tags/$TO what="the named release $TO"; else rel=/latest what="the latest release"; fi
api=$(github "$rel") || fail "cannot read $what from GitHub"
take "$api" "$what"

if [ "$MODE" = check ]; then
	if stage_release "$cur" "$S/installed"; then
		if cmp -s "$S/installed/AdGuardHome/AdGuardHome" "$AGH_DIR/AdGuardHome"; then
			log "check: the installed binary is the signed release $cur"
		else
			log "check: WARNING: the installed binary is not the signed release $cur"
			CHECK_BAD=1
		fi
	else
		log "check: the installed $cur could not be checked: $why"
		CHECK_BAD=1
	fi
fi
[ "$tag" = "$cur" ] && finish 0 up "up to date: $cur"
newer "$tag" "$cur" || finish 0 up "the installed $cur is newer than $tag; nothing done"
if [ -z "$TO" ] && [ "$(series "$tag")" != "$(series "$cur")" ]; then
	line="held: $tag starts a new series after $cur; it waits for a hand update: agh-autoupdate --to $tag"
	# GitHub's "latest" names one release: a fix of the installed series that came out shortly before the new series isn't
	# it any more, so the newest of the installed series comes from the list
	api=$(github "?per_page=50") || fail "cannot read the list of releases from GitHub"
	own=$(jq -c --arg s "$(series "$cur")." '[.[]? | select((.prerelease or .draft) | not)
		| select(.tag_name | test("^v[0-9]+[.][0-9]+[.][0-9]+$")) | select(.tag_name | startswith($s))]
		| max_by(.tag_name | ltrimstr("v") | split(".") | map(tonumber)) // empty' <<<"$api" 2>/dev/null)
	news=yes   # a new series is told once
	[ -e "$STATE_DIR/held-$tag" ] && news=no
	[ "$MODE" = run ] && : >"$STATE_DIR/held-$tag"
	owntag=$(jq -r '.tag_name // empty' <<<"$own" 2>/dev/null)
	[ -n "$owntag" ] && newer "$owntag" "$cur" || finish 0 up "$line" "$news"
	log "$line"
	[ "$news" = yes ] && tg "$line"
	also="; $tag starts a new series and waits for a hand update"
	take "$own" "the newest release of the series of $cur"
fi
age=$((($(date +%s) - pubs) / 86400))
[ -z "$TO" ] && [ "$age" -lt "$SOAK_DAYS" ] && finish 0 up "waiting: $tag is $age days old; it is taken from $SOAK_DAYS days$also"
failed_file=$STATE_DIR/failed-$tag
nfail=$(cat "$failed_file" 2>/dev/null || echo 0)
[ "$nfail" -ge 2 ] && finish 0 up "skipping $tag: rolled back here twice; delete $failed_file to let it try again"

stage_release "$tag" "$S/new" "$digest" || fail "$tag not taken: $why; nothing changed"
install -m 600 "$AGH_DIR/AdGuardHome.yaml" "$S/AdGuardHome.yaml.before" || fail "cannot copy the YAML; nothing changed"
install -m 600 "$AGH_DIR/AdGuardHome.yaml" "$S/new/AdGuardHome/AdGuardHome.yaml" || fail "cannot copy the YAML; nothing changed"
if ! "$S/new/AdGuardHome/AdGuardHome" --check-config -w "$S/new/AdGuardHome" -c "$S/new/AdGuardHome/AdGuardHome.yaml" >"$S/check-config.out" 2>&1; then
	fail "$tag not taken: its --check-config rejects the current YAML ($(tail -n 2 "$S/check-config.out" | tr '\n' ' ')); nothing changed"
fi
rm -f "$S/new/AdGuardHome/AdGuardHome.yaml"
usable || fail "DNS on $LISTEN does not work before the update ($(snapshot | tr '\n' ' ')); nothing changed"
before=$(snapshot)
steady=0
for _ in 1 2 3; do
	sleep 5
	look=$(snapshot)
	if [ "$look" = "$before" ]; then
		steady=1
		break
	fi
	before=$look
done
[ "$steady" = 1 ] || fail "DNS on $LISTEN answers differently from one look to the next; nothing changed"
if [ "$MODE" = check ]; then
	log "check: would update $cur to $tag: release verified, the YAML passes its --check-config, DNS answers as expected$also"
	finish 0 up "check: done"
fi

dkb=$(du -sk --exclude='querylog.json*' "$AGH_DIR/data" 2>/dev/null | cut -f1)
bkb=$(du -sk "$AGH_DIR/AdGuardHome" 2>/dev/null | cut -f1)
need=$((${dkb:-0} + 3 * ${bkb:-0} + 102400))
free=$(df -Pk "$STATE_DIR" | awk 'NR == 2 {print $4}')
[ "${free:-0}" -ge "$need" ] || fail "$tag not taken: $free KB free in $STATE_DIR, $need KB needed; nothing changed"
rm -rf "$RB.new"
if ! { install -d -m 700 "$RB.new" && cp -p "$AGH_DIR/AdGuardHome" "$RB.new/AdGuardHome" &&
	cp -p "$AGH_DIR/AdGuardHome.yaml" "$RB.new/AdGuardHome.yaml" &&
	{ [ ! -e "$AGH_DIR/AdGuardHome.sig" ] || cp -p "$AGH_DIR/AdGuardHome.sig" "$RB.new/AdGuardHome.sig"; } &&
	save_data &&
	echo "$cur" >"$RB.new/version"; }; then
	rm -rf "$RB.new"
	fail "$tag not taken: the way back could not be saved; nothing changed"
fi
rm -rf "$RB" && mv "$RB.new" "$RB" || fail "$tag not taken: the way back could not be put in $RB; nothing changed"
if ! cmp -s "$AGH_DIR/AdGuardHome.yaml" "$S/AdGuardHome.yaml.before" || ! cmp -s "$AGH_DIR/AdGuardHome.yaml" "$RB/AdGuardHome.yaml"; then
	fail "$tag not taken: the YAML changed while the update was prepared; nothing changed, the next run tries again"
fi

# The unit's time limit is 2 hours; the swap and the way back need a few minutes of it
[ $(($(date +%s) - START)) -lt 3600 ] ||
	fail "$tag not taken: the downloads and checks took over an hour; nothing changed, the next run tries again"
trap on_stop TERM INT HUP
printf '%s %s\n%s\n' "$cur" "$tag" "$before" >"$STATE_DIR/swapping"
t0=$(date +%s%N)
t0s=$(date +%s)
fatal=1   # it did not start, died, kept restarting or ran another file: skipped from now on. Other answers: one more try
if ! swap_in "$S/new/AdGuardHome"; then
	why="the stop, the install or the start failed"
else
	wait_answer
	rc=$?
	if [ "$rc" = 2 ]; then
		why="it died at the start (systemd restarted it)"
	elif [ "$rc" != 0 ]; then
		why="no DNS answer within $ANSWER_WAIT s of the start"
	else
		gap=$(awk -v a="$t0" -v b="$(date +%s%N)" 'BEGIN { printf "%.1f", (b - a) / 1e9 }')
		if verify "$tag" "$before"; then
			rm -f "$failed_file" "$STATE_DIR/swapping"
			finish 0 up "updated: $cur to $tag; DNS gap $gap s; answers as before$also" yes
		fi
		[[ "$why" == "the answers differ"* ]] && fatal=0
	fi
fi
save_log
if [ "$fatal" = 1 ]; then
	echo 2 >"$failed_file"
	next="skipped from now on"
else
	echo $((nfail + 1)) >"$failed_file"
	next=$([ "$nfail" -ge 1 ] && echo "skipped from now on" || echo "tried once more by the next run")
fi
if swap_in "$RB" && wait_answer && runs_file "$AGH_DIR/AdGuardHome" "$cur"; then
	sleep "$SETTLE"
	[ "$(snapshot)" = "$before" ] && same="answering as before" || same="but its answers differ from before the update: check by hand"
	rm -f "$STATE_DIR/swapping"
	finish 1 down "ROLLED BACK: $tag failed here ($why); $cur runs again, $same. $tag is $next; its log: $STATE_DIR/failed-$tag.log" yes
fi
finish 1 down "FAILED: $tag failed here ($why), and the way back did not bring DNS back on $LISTEN; the old files are in $RB" yes
