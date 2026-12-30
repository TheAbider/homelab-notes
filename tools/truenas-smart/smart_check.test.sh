#!/bin/bash
# The test of smart_check.sh: bash smart_check.test.sh [script]. Needs jq. lsblk, smartctl, zpool, midclt and curl are
# faked, so no disk is touched and nothing is sent. The disks: a SAS one (sdc, with a grown defect list), a SATA one behind
# a SAS controller (sde: lsblk says sas, smartctl gives ATA attributes), and a CD drive, which is never asked.
# shellcheck disable=SC2034  # variables that look unused are read by the checks, which are evaluated as text
SCRIPT=${1:-$(cd "$(dirname "$0")" && pwd)/smart_check.sh}
export T; T=$(mktemp -d)
mkdir -p "$T/bin" "$T/ops" "$T/disk/sdc" "$T/disk/sde"
REALJQ=$(command -v jq)
cat > "$T/bin/lsblk" <<'EOF'
#!/bin/sh
cat "$T/lsblk"
EOF
cat > "$T/bin/smartctl" <<'EOF'
#!/bin/sh
echo "$*" >> "$T/smartctl.log"
eval "dev=\${$#}"; d=$T/disk/$(basename "$dev")
case "$1" in
  -i) cat "$d/i" ;; -H) cat "$d/H" ;; -l) cat "$d/selftest" ;; -A) cat "$d/attrs" 2>/dev/null ;; -a) cat "$d/all" ;; -t) [ ! -f "$T/no-tests" ] || exit 4 ;;
  -j) cat "$d/json" ;;
esac
exit 0
EOF
cat > "$T/bin/midclt" <<'EOF'
#!/bin/sh
if [ -f "$T/midclt.out" ]; then cat "$T/midclt.out"; exit 0; fi
echo '[{"type":"Telegram","enabled":false,"attributes":{"type":"Telegram","bot_token":"BOTSECRET123","chat_ids":[-100]}}]'
EOF
# The fake curl: its command line apart in curl.args (what ps would show); a config on stdin (-K -) logged with it in
# curl.log; Telegram answers the code in curl.code (200), Kuma the reply in kuma.reply ({"ok":true}).
cat > "$T/bin/curl" <<'EOF'
#!/bin/bash
args=$(printf '%s ' "$@" | tr '\n' ' '); conf=""
for a in "$@"; do [ "$a" = -K ] && conf=$(cat | tr '\n' ' '); done
printf '%s\n' "$args" >> "$T/curl.args"
printf '%s%s\n' "$conf" "$args" >> "$T/curl.log"
case $conf in
  *api/push*) printf '%s' "$(cat "$T/kuma.reply" 2>/dev/null || echo '{"ok":true}')" ;;
  *) printf '%s' "$(cat "$T/curl.code" 2>/dev/null || echo 200)" ;;
esac
EOF
printf '#!/bin/sh\necho nas\n' > "$T/bin/hostname"
printf '#!/bin/sh\necho "zpool $*" >> "$T/zpool.log"; cat "$T/zpool"\n' > "$T/bin/zpool"
printf '#!/bin/sh\n"%s" "$@" | tr -d "\\r"\n' "$REALJQ" > "$T/bin/jq"   # a native Windows jq writes CRLF
chmod +x "$T/bin/"*
export PATH="$T/bin:$PATH"
echo 42 > "$T/ops/tg_owner_id"
cp "$SCRIPT" "$T/check.sh"; export OPS=$T/ops
TODAY=$(date +%F)
STATE=$T/ops/smart_counts

# A disk's answers: sas or ata, serial, health word, the self-test line, and its count (grown defects or reallocated)
disk() {   # disk NAME KIND SERIAL HEALTH SELFTEST COUNT [PENDING]
  d=$T/disk/$1; mkdir -p "$d"
  if [ "$2" = sas ]; then
    printf 'Vendor: EXAMPLE\nSerial number: %s\n' "$3" > "$d/i"
    printf 'SMART Health Status: %s\n' "$4" > "$d/H"
    printf '# 1  Background short  %s   -   39729   - [-   -    -]\n' "$5" > "$d/selftest"
    : > "$d/attrs"
    printf 'Serial number: %s\nElements in grown defect list: %s\n\nError counter log:\n' "$3" "$6" > "$d/all"
    # smartctl -j -a, the parts read: power-on hours, then the newest self-test's (154 hours before). A long
    # one finished 50 hours before (the other disk's 45): second in the log, so that the weekly one's age counts
    echo '{"power_on_time":{"hours":39738,"minutes":19},"scsi_self_test_0":{"code":{"string":"Background short"},"result":{"string":"Completed"},"power_on_time":{"hours":39584}},"scsi_self_test_1":{"code":{"string":"Background long"},"result":{"value":0},"power_on_time":{"hours":39688}}}' > "$d/json"
  else
    printf 'Device Model: EXAMPLE16T\nSerial Number:    %s\n' "$3" > "$d/i"
    printf 'SMART overall-health self-assessment test result: %s\n' "$4" > "$d/H"
    printf '# 1  Short offline       %s       00%%     12000         -\n' "$5" > "$d/selftest"
    printf '  5 Reallocated_Sector_Ct   0x0033   100   100   010    Pre-fail  Always       -       %s\n197 Current_Pending_Sector  0x0012   100   100   000    Old_age   Always       -       %s\n' "$6" "${7:-0}" > "$d/attrs"
    { printf 'Serial Number:    %s\n' "$3"; cat "$d/attrs"; } > "$d/all"
    echo '{"power_on_time":{"hours":12465},"ata_smart_self_test_log":{"standard":{"table":[{"type":{"string":"Short offline"},"status":{"string":"Completed without error","passed":true},"lifetime_hours":12311},{"type":{"string":"Extended offline"},"status":{"value":0},"lifetime_hours":12420}]}}}' > "$d/json"
  fi
}
aged() { printf '%s\n' "$2" > "$T/disk/$1/json"; }   # aged NAME JSON: smartctl -j -a's answer for the disk
# tested NAME sas|ata NOW LEFT TEST...: the disk's self-tests as smartctl -j -a gives them, newest first, each as
# s|l:HOURS AGO:RESULT (s short, l long; 0 done, 1 and 2 broken off, 7 failed, 15 running), and how much is left of one
# that runs now (SATA; '-' for none)
tested() {
  n=$1; how=$2; now=$3; left=$4; shift 4; i=0; rows=""
  for x in "$@"; do
    kind=${x%%:*}; end=${x##*:}; ago=${x#*:}; ago=${ago%:*}; at="\"hours\":$((now - ago))"
    if [ "$how" = sas ]; then
      if [ "$kind" = l ]; then k="Background long"; else k="Background short"; fi
      [ "$end" != 15 ] || at='"unknown":true'
      rows="$rows,\"scsi_self_test_$i\":{\"code\":{\"string\":\"$k\"},\"result\":{\"value\":$end},\"power_on_time\":{$at}}"
    else
      if [ "$kind" = l ]; then k="Extended offline"; else k="Short offline"; fi
      rows="$rows,{\"type\":{\"string\":\"$k\"},\"status\":{\"value\":$((end * 16 + 1))},\"lifetime_hours\":$((now - ago))}"
    fi
    i=$((i + 1))
  done
  if [ "$how" = sas ]; then aged "$n" "{\"power_on_time\":{\"hours\":$now}$rows}"; return; fi
  if [ "$left" = - ]; then st='"value":0'; else st="\"value\":$((240 + left / 10)),\"remaining_percent\":$left"; fi
  aged "$n" "{\"power_on_time\":{\"hours\":$now},\"ata_smart_data\":{\"self_test\":{\"status\":{$st}}},\"ata_smart_self_test_log\":{\"standard\":{\"table\":[${rows#,}]}}}"
}
healthy() {
  echo '  scan: scrub repaired 0B in 2 days 19:09:58 with 0 errors on Tue Oct 20 19:10:00 2025' > "$T/zpool"
  printf '/dev/sdc disk sas\n/dev/sde disk sas\n/dev/sr0 rom sata\n' > "$T/lsblk"
  disk sdc sas EXAMPLESAS01 OK Completed 3
  disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0
}
run() { : > "$T/curl.log"; : > "$T/curl.args"; : > "$T/smartctl.log"; out=$(sh "$T/check.sh" "$@" 2>"$T/err"); rc=$?; }
msgs() { grep -c sendMessage "$T/curl.log"; }
silent='! grep -qF parse_mode "$T/curl.log" && ! grep -qF "🚨" "$T/curl.log" && grep -qF "disable_notification=true" "$T/curl.log"'

fail=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

echo "first run, all healthy"
healthy; run
check "a first run sends nothing" '[ "$(msgs)" = 0 ] && [ "$rc" = 0 ]'
check "each disk's count is recorded with today's date: the SAS disk's grown defects, the SATA disk's reallocated" \
  '[ "$(cat "$STATE")" = "EXAMPLESAS01 3 $TODAY
EXAMPLESATA2 0 $TODAY" ]'
check "the CD drive is never asked" '! grep -q sr0 "$T/smartctl.log"'
check "no temporary state file is left" '[ ! -e "$STATE.new" ]'

echo "the same counts the next day"
printf 'EXAMPLESAS01 3 2025-10-01\nEXAMPLESATA2 0 2025-09-28\n' > "$STATE"
before=$(stat -c %i "$STATE")
healthy; run
check "the same counts send nothing" '[ "$(msgs)" = 0 ]'
check "the record is replaced (a new file moved over it), never rewritten in place" '[ "$(stat -c %i "$STATE")" != "$before" ]'
check "the day each count was reached is kept" '[ "$(cat "$STATE")" = "EXAMPLESAS01 3 2025-10-01
EXAMPLESATA2 0 2025-09-28" ]'

echo "a SAS disk's grown defects rose"
healthy; disk sdc sas EXAMPLESAS01 OK Completed 5; run
check "one message, without a sound" '[ "$(msgs)" = 1 ] && eval "$silent"'
check "  it names the disk, the old count and since when, and the new one" \
  'grep -qF "sdc (EXAMPLESAS01): grown defects 3 (since 2025-10-01) → 5" "$T/curl.log"'
check "  and says nothing failed" 'grep -qF "a disk wearing (nothing failed)" "$T/curl.log"'
check "the new count is recorded, from today; the unchanged one keeps its day" '[ "$(cat "$STATE")" = "EXAMPLESAS01 5 $TODAY
EXAMPLESATA2 0 2025-09-28" ]'

echo "a SATA disk's reallocated sectors rose (lsblk calls it sas)"
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 2; run
check "one message without a sound, naming reallocated sectors" '[ "$(msgs)" = 1 ] && eval "$silent" \
  && grep -qF "sde (EXAMPLESATA2): reallocated sectors 0 (since 2025-09-28) → 2" "$T/curl.log"'

echo "a failure and a rise together"
printf 'EXAMPLESAS01 5 2025-10-02\nEXAMPLESATA2 2 2025-10-03\n' > "$STATE"
healthy; disk sdc sas EXAMPLESAS01 OK Completed 6; disk sde ata EXAMPLESATA2 'FAILED!' 'Completed without error' 2; run
check "two messages: the failure rings, the rise does not" '[ "$(msgs)" = 2 ] \
  && grep -F "health FAILED" "$T/curl.log" | grep -qF "parse_mode=HTML" && grep -F "health FAILED" "$T/curl.log" | grep -qF "🚨" \
  && ! grep -F "health FAILED" "$T/curl.log" | grep -qF disable_notification \
  && grep -F "grown defects 5 (since 2025-10-02) → 6" "$T/curl.log" | grep -qF "disable_notification=true" \
  && ! grep -F "grown defects 5" "$T/curl.log" | grep -qF parse_mode'
check "  the failure mentions the owner" 'grep -F "health FAILED" "$T/curl.log" | grep -qF "tg://user?id=42"'

echo "the message about a rise cannot be sent"
printf 'EXAMPLESAS01 6 2025-10-04\nEXAMPLESATA2 2 2025-10-03\n' > "$STATE"
healthy; disk sdc sas EXAMPLESAS01 OK Completed 7; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 2
echo 500 > "$T/curl.code"; run
check "the counts stay unrecorded, and it says so" '[ "$(cat "$STATE")" = "EXAMPLESAS01 6 2025-10-04
EXAMPLESATA2 2 2025-10-03" ] && grep -qF "stay unrecorded" "$T/err"'
rm -f "$T/curl.code"; run
check "  the next run says it again, and records it" '[ "$(msgs)" = 1 ] && grep -qF "grown defects 6 (since 2025-10-04) → 7" "$T/curl.log" \
  && grep -qx "EXAMPLESAS01 7 $TODAY" "$STATE"'

echo "a disk not read this time, a count that fell, a count that is not a number, a disk without a serial"
printf 'EXAMPLESAS01 7 2025-10-05\nEXAMPLESATA2 2 2025-10-03\nGONE1234 9 2025-09-30\n' > "$STATE"
healthy; disk sdc sas EXAMPLESAS01 OK Completed 7; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 1; run
check "a disk not read keeps its line; a count that fell is recorded from today, without a message" '[ "$(msgs)" = 0 ] \
  && grep -qx "GONE1234 9 2025-09-30" "$STATE" && grep -qx "EXAMPLESATA2 1 $TODAY" "$STATE" && grep -qx "EXAMPLESAS01 7 2025-10-05" "$STATE"'
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 1
printf 'Serial number: EXAMPLESAS01\nElements in grown defect list: unknown\n' > "$T/disk/sdc/all"; run
check "a count that is not a number is not recorded, and its old line stays" '[ "$(msgs)" = 0 ] && grep -qx "EXAMPLESAS01 7 2025-10-05" "$STATE"'
healthy; : > "$T/disk/sdc/i"; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 1; printf '' > "$STATE"; run
check "a disk without a serial gets no line" '[ "$(cat "$STATE")" = "EXAMPLESATA2 1 $TODAY" ]'

echo "--dry-run"
printf 'EXAMPLESAS01 3 2025-10-01\nEXAMPLESATA2 0 2025-09-28\n' > "$STATE"
healthy; disk sdc sas EXAMPLESAS01 OK Completed 4; run --dry-run
check "it prints the rise, sends nothing and records nothing" '[ "$(msgs)" = 0 ] \
  && printf "%s" "$out" | grep -qF "sdc (EXAMPLESAS01): grown defects 3 (since 2025-10-01) → 4" \
  && [ "$(cat "$STATE")" = "EXAMPLESAS01 3 2025-10-01
EXAMPLESATA2 0 2025-09-28" ]'

echo "the findings that were there before"
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; run
check "pending sectors ring" '[ "$(msgs)" = 1 ] && grep -qF "sde (EXAMPLESATA2): 5 pending sectors" "$T/curl.log" && grep -qF "🚨" "$T/curl.log"'
healthy; disk sdc sas EXAMPLESAS01 OK 'Failed in segment --> 3' 3; printf 'EXAMPLESAS01 3 2025-10-01\nEXAMPLESATA2 0 2025-09-28\n' > "$STATE"; run
check "a failed self-test rings" '[ "$(msgs)" = 1 ] && grep -qF "last self-test: Background short  Failed in segment" "$T/curl.log" && grep -qF "🚨" "$T/curl.log"'
healthy; run --test-alert
check "--test-alert: one message, without a sound" '[ "$(msgs)" = 1 ] && eval "$silent" && grep -qF "test: this check can post here (2 disks checked" "$T/curl.log"'
healthy; run --start-short
check "--start-short: a short test on each disk, nothing else" '[ "$(grep -c "^-t short" "$T/smartctl.log")" = 2 ] && [ "$(grep "^-t" "$T/smartctl.log" | grep -vc short)" = 0 ] && [ "$(msgs)" = 0 ]'
check "  and it says how many it started" 'printf "%s" "$out" | grep -qxF "short self-tests started on 2 of 2 disks"'

echo "each finding rings once"
RUNGF=$T/ops/smart_rung
bad() { printf '# 1  Background short  Failed in segment -->       8   %s         %s [0x3 0x11 0x1]\n' "$2" "$3" > "$T/disk/$1/selftest"; }
printf 'EXAMPLESAS01 3 2025-10-01\nEXAMPLESATA2 0 2025-09-28\n' > "$STATE"; rm -f "$RUNGF"
healthy; bad sdc 39830 104901536; run
check "a failed self-test rings, and says it rings once" '[ "$(msgs)" = 1 ] && grep -qF "🚨" "$T/curl.log" \
  && grep -qF "last self-test: Background short  Failed in segment" "$T/curl.log" && grep -qF "each rings once" "$T/curl.log"'
check "  it is recorded by its serial, its kind and its first bad LBA, from today" \
  '[ "$(cat "$RUNGF")" = "EXAMPLESAS01 selftest 104901536 $TODAY" ] && [ ! -e "$RUNGF.new" ]'
printf 'EXAMPLESAS01 selftest 104901536 2025-10-17\n' > "$RUNGF"
healthy; bad sdc 39998 104901536; run
check "the next week's test failing at the same spot: quiet, counted, its day kept" '[ "$(msgs)" = 0 ] \
  && printf "%s" "$out" | grep -qF "findings: 1, " && [ "$(cat "$RUNGF")" = "EXAMPLESAS01 selftest 104901536 2025-10-17" ]'
healthy; bad sdc 40166 104909999; run
check "a failure at another spot rings" '[ "$(msgs)" = 1 ] && grep -qF "104909999" "$T/curl.log" \
  && [ "$(cat "$RUNGF")" = "EXAMPLESAS01 selftest 104909999 $TODAY" ]'
healthy; run
check "a test that passed takes the finding out of the record" '[ "$(msgs)" = 0 ] && [ -e "$RUNGF" ] && [ ! -s "$RUNGF" ]'
healthy; bad sdc 40334 104909999; run
check "  so the same spot failing again rings again" '[ "$(msgs)" = 1 ] && grep -qF "104909999" "$T/curl.log"'
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; : > "$RUNGF"; run
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; run
check "pending sectors: the same count the next day is quiet" '[ "$(msgs)" = 0 ] && grep -qx "EXAMPLESATA2 pending 5 $TODAY" "$RUNGF"'
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 7; run
check "  more pending sectors ring" '[ "$(msgs)" = 1 ] && grep -qF "sde (EXAMPLESATA2): 7 pending sectors" "$T/curl.log"'
healthy; bad sdc 39830 104901536; : > "$RUNGF"; echo 500 > "$T/curl.code"; run; rm -f "$T/curl.code"
check "a finding whose post Telegram did not take stays unrecorded" '[ "$(msgs)" = 1 ] && [ ! -s "$RUNGF" ]'
healthy; bad sdc 39830 104901536; run
check "  and rings at the next check" '[ "$(msgs)" = 1 ] && grep -qx "EXAMPLESAS01 selftest 104901536 $TODAY" "$RUNGF"'
healthy; bad sdc 39830 104901536; : > "$RUNGF"; run --seed
check "--seed records today's findings as rung, and posts and pushes nothing" '[ "$(msgs)" = 0 ] && ! grep -qF "api/push" "$T/curl.log" \
  && grep -qx "EXAMPLESAS01 selftest 104901536 $TODAY" "$RUNGF" \
  && printf "%s" "$out" | grep -qxF "seeded: 1 findings recorded as rung; nothing posted or pushed"'
healthy; bad sdc 39830 104901536; run
check "  so the check after it is quiet" '[ "$(msgs)" = 0 ]'
healthy; bad sdc 39830 104901536; run --dry-run
check "--dry-run says which findings stay quiet" \
  'printf "%s" "$out" | grep -A1 -F "of them rung before, so quiet:" | grep -qF "sdc (EXAMPLESAS01): last self-test"'
printf 'EXAMPLESAS01 selftest 104901536 2025-10-17\nGONE1234 selftest 1 2025-10-01\n' > "$RUNGF"
healthy; bad sdc 39830 104901536; run --test-alert
check "--test-alert posts every finding, the quiet ones too, and leaves the record as it was" '[ "$(msgs)" = 1 ] \
  && grep -qF "last self-test" "$T/curl.log" && grep -qF "test: this check can post here" "$T/curl.log" \
  && [ "$(cat "$RUNGF")" = "EXAMPLESAS01 selftest 104901536 2025-10-17
GONE1234 selftest 1 2025-10-01" ]'
healthy; run

echo "the bot token"
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; run
check "a post gives the bot token on stdin, never on curl's command line (ps shows that)" '[ "$(msgs)" = 1 ] \
  && grep -qF "api.telegram.org/botBOTSECRET123/sendMessage" "$T/curl.log" && ! grep -qF BOTSECRET123 "$T/curl.args"'

echo "the heartbeat: Uptime Kuma"
HB=$T/ops/smart_heartbeat_url; PUSHTOK=Pu5hT0kenAbCdEf123
printf 'http://kuma.test:3001/api/push/%s\n' "$PUSHTOK" > "$HB"
pushes() { grep -cF "api/push" "$T/curl.log"; }
kuma() { grep -F "api/push" "$T/curl.log"; }
SUM='2 disks checked, newest self-tests within 6 d 10 h, findings: 0, counts that rose: 0, long self-tests: the last one finished 1 d 21 h ago'
printf 'EXAMPLESAS01 3 2025-10-01\nEXAMPLESATA2 0 2025-09-28\n' > "$STATE"
healthy; run
check "a healthy day pushes once, up, saying what it checked" '[ "$(pushes)" = 1 ] && kuma | grep -qF "status=up" \
  && kuma | grep -qF "msg=$SUM" && [ "$(msgs)" = 0 ]'
check "  the push token is on no command line; the push is a GET" '! grep -qF "$PUSHTOK" "$T/curl.args" \
  && kuma | grep -qF "url = http://kuma.test:3001/api/push/$PUSHTOK" && kuma | grep -qF -- "-G"'
check "  what it did is printed, for syslog" 'printf "%s" "$out" | grep -qxF "Uptime Kuma took the heartbeat: up" \
  && printf "%s" "$out" | grep -qxF "result: $SUM"'
tests() { grep -c "^-t " "$T/smartctl.log"; }
check "  no self-test is started on a normal day (the newest is 6 d 10 h old)" '[ "$(tests)" = 0 ]'
healthy; aged sdc '{"power_on_time":{"hours":40000},"scsi_self_test_0":{"power_on_time":{"hours":39826}}}'; run
check "the weekly test missed (7 d 6 h old): a short one started on that disk alone, the heartbeat up and naming it" \
  '[ "$(tests)" = 1 ] && grep -qx -- "-t short /dev/sdc" "$T/smartctl.log" && kuma | grep -qF "status=up" \
  && kuma | grep -qF "counts that rose: 0, a missed self-test started now on /dev/sdc" && [ "$(msgs)" = 0 ]'
run --dry-run
check "  --dry-run starts none and says which it would" '[ "$(tests)" = 0 ] \
  && printf "%s" "$out" | grep -qxF "missed self-tests it would start now: /dev/sdc"'
run --test-alert
check "  --test-alert starts none" '[ "$(tests)" = 0 ]'
run --seed
check "  --seed starts none" '[ "$(tests)" = 0 ]'
: > "$T/no-tests"; run; rm -f "$T/no-tests"
check "  one that will not start is not called started" 'grep -qF "could not start a short test on /dev/sdc" "$T/err" \
  && ! kuma | grep -qF "started now"'
healthy; aged sdc '{"power_on_time":{"hours":40000},"scsi_self_test_0":{"power_on_time":{"hours":39832}}}'; run
check "exactly a week old: none started" '[ "$(tests)" = 0 ] && kuma | grep -qF "status=up"'
healthy; aged sdc '{"power_on_time":{"hours":40000},"scsi_self_test_0":{"power_on_time":{"hours":39783}}}'; run
check "a disk whose newest self-test is over 9 days old: down, naming it, and nothing posted" '[ "$(pushes)" = 1 ] \
  && kuma | grep -qF "status=down" && kuma | grep -qF "msg=could not find a self-test within 9 days on /dev/sdc (9 d)" && [ "$(msgs)" = 0 ]'
check "  the result says so too" 'printf "%s" "$out" | grep -qF "; could not find a self-test within 9 days on /dev/sdc (9 d)"'
check "  and one is started again" '[ "$(tests)" = 1 ]'
healthy; aged sdc '{"power_on_time":{"hours":40000},"scsi_self_test_0":{"power_on_time":{"hours":39784}}}'; run
check "exactly 9 days old is within" 'kuma | grep -qF "status=up" && kuma | grep -qF "newest self-tests within 9 d 0 h"'
healthy; aged sde '{"power_on_time":{"hours":12465},"ata_smart_self_test_log":{"standard":{"table":[]}}}'; run
check "a disk with no self-test at all: down" 'kuma | grep -qF "status=down" && kuma | grep -qF "/dev/sde (none found)"'
check "  and gets its first one" '[ "$(tests)" = 1 ] && grep -qx -- "-t short /dev/sde" "$T/smartctl.log"'
healthy; aged sde '{"smartctl":{"exit_status":2}}'; run
check "a disk whose power-on hours cannot be read: down" 'kuma | grep -qF "status=down" && kuma | grep -qF "/dev/sde (none found)"'
healthy; aged sdc '{"power_on_time":{"hours":39738},"scsi_self_test_0":{"code":{"string":"Background long"}},"scsi_self_test_1":{"power_on_time":{"hours":39700}}}'; run
check "a test still running (no hours yet) is passed over for the newest with hours" 'kuma | grep -qF "status=up"'
healthy; aged sde '{"power_on_time":{"hours":12465},"ata_smart_self_test_log":{"standard":{"table":[{"lifetime_hours":12441},{"lifetime_hours":12000}]}}}'
aged sdc '{"power_on_time":{"hours":39738},"scsi_self_test_0":{"code":{"string":"Background long"},"power_on_time":{"hours":39728}}}'; run
check "the log is newest first: the first entry counts (24 h), not an older one" 'kuma | grep -qF "status=up" && kuma | grep -qF "within 1 d 0 h"'
healthy; aged sde '{"power_on_time":{"hours":70000},"ata_smart_self_test_log":{"standard":{"table":[{"lifetime_hours":4364}]}}}'
aged sdc '{"power_on_time":{"hours":39738},"scsi_self_test_0":{"code":{"string":"Background long"},"power_on_time":{"hours":39728}}}'; run
check "a self-test log's 16-bit hours wrap: 4364 logged at 70000 now is 100 h ago" 'kuma | grep -qF "status=up" && kuma | grep -qF "within 4 d 4 h"'
printf '/dev/sr0 rom sata\n' > "$T/lsblk"; run
check "no disk found: down" 'kuma | grep -qF "status=down" && kuma | grep -qF "msg=could not find a disk: lsblk lists no SAS or SATA disk"'
healthy; printf 'Serial number: EXAMPLESAS01\nElements in grown defect list: unknown\n' > "$T/disk/sdc/all"; run
check "a disk whose count cannot be read: down, naming it" 'kuma | grep -qF "status=down" && kuma | grep -qF "could not read the serial or the defect count of /dev/sdc"'
healthy; : > "$T/disk/sdc/i"; run
check "a disk without a serial: down, naming it" 'kuma | grep -qF "status=down" && kuma | grep -qF "could not read the serial or the defect count of /dev/sdc"'
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; run
check "a finding posted leaves it up (the check worked), counted" '[ "$(msgs)" = 1 ] && kuma | grep -qF "status=up" && kuma | grep -qF "findings: 1,"'
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; : > "$RUNGF"; echo 500 > "$T/curl.code"; run; rm -f "$T/curl.code"
check "a finding Telegram did not take: down" 'kuma | grep -qF "status=down" && kuma | grep -qF "get the findings taken"'
printf 'EXAMPLESAS01 3 2025-10-01\nEXAMPLESATA2 0 2025-09-28\n' > "$STATE"
healthy; disk sdc sas EXAMPLESAS01 OK Completed 4; echo 500 > "$T/curl.code"; run; rm -f "$T/curl.code"
check "counts that rose but were not said: down" 'kuma | grep -qF "status=down" && kuma | grep -qF "get the counts that rose said"'
healthy; disk sde ata EXAMPLESATA2 PASSED 'Completed without error' 0 5; : > "$RUNGF"; echo '[]' > "$T/midclt.out"; run; rm -f "$T/midclt.out"
check "no Telegram alert service: exit 1, nothing posted, down" '[ "$rc" = 1 ] && [ "$(msgs)" = 0 ] && kuma | grep -qF "status=down" \
  && kuma | grep -qF "post: TrueNAS has no Telegram alert service with a bot token"'
healthy; mkdir "$T/ops/smart_counts.new"; run; rmdir "$T/ops/smart_counts.new"
check "counts it could not record: down" 'kuma | grep -qF "status=down" && kuma | grep -qF "could not record the counts in"'
healthy; bad sdc 39830 104901536; : > "$RUNGF"; mkdir "$RUNGF.new"; run; rmdir "$RUNGF.new"
check "findings rung that it could not record: down" '[ "$(msgs)" = 1 ] && kuma | grep -qF "status=down" \
  && kuma | grep -qF "could not record the findings rung in"'
healthy; echo '{"ok":false,"msg":"Monitor not found or not active."}' > "$T/kuma.reply"; run; rm -f "$T/kuma.reply"
check "a push Kuma refused is said, with its reason" 'printf "%s" "$out" | grep -qxF "the heartbeat failed (curl exit 0; Monitor not found or not active.)"'
mv "$HB" "$HB.away"; healthy; run; mv "$HB.away" "$HB"
check "no heartbeat file: no push, and it says so" '[ "$(pushes)" = 0 ] && printf "%s" "$out" | grep -qxF "no heartbeat sent: $HB is missing"'
printf 'stray\nhttp://kuma.test:3001/api/push/%s\n' "$PUSHTOK" > "$HB"; healthy; run
check "a heartbeat file of two lines: no push, and it says so" '[ "$(pushes)" = 0 ] && printf "%s" "$out" | grep -qxF "no heartbeat sent: $HB is not one push URL"'
printf 'http://kuma.test:3001/api/push/%s?status=up&msg=OK\n' "$PUSHTOK" > "$HB"; healthy; run
check "  nor one whose URL has a query of its own" '[ "$(pushes)" = 0 ] && printf "%s" "$out" | grep -qxF "no heartbeat sent: $HB is not one push URL"'
printf 'http://kuma.test:3001/api/push/%s\n' "$PUSHTOK" > "$HB"
healthy; run --dry-run
check "--dry-run pushes nothing, and prints the heartbeat it would send" '[ "$(pushes)" = 0 ] \
  && printf "%s" "$out" | grep -qxF "the heartbeat it would send: up: $SUM"'
healthy; run --test-alert
check "--test-alert pushes nothing" '[ "$(pushes)" = 0 ] && [ "$(msgs)" = 1 ]'
healthy; run --start-short
check "--start-short pushes nothing" '[ "$(pushes)" = 0 ]'

echo "the long self-tests, one disk at a time"
longs() { grep -c "^-t long" "$T/smartctl.log"; }
began() { [ "$(longs)" = 1 ] && grep -qx -- "-t long /dev/$1" "$T/smartctl.log"; }
healthy; tested sdc sas 39738 - s:100:0 l:60:0; tested sde ata 12465 - s:100:0 l:300:0; run
check "60 hours after the last one finished the next begins: on the disk whose last is the oldest, and on that one alone" \
  'began sde && [ "$(tests)" = 1 ] && [ "$(msgs)" = 0 ]'
check "  the heartbeat stays up and names it" 'kuma | grep -qF "status=up" && kuma | grep -qF "long self-tests: started now on /dev/sde"'
healthy; tested sdc sas 39738 - s:100:0 l:300:0; tested sde ata 12465 - s:100:0 l:59:0; run
check "59 hours after it none begins yet" '[ "$(tests)" = 0 ] && kuma | grep -qF "long self-tests: the last one finished 2 d 11 h ago"'
healthy; tested sdc sas 39738 - s:100:0 l:200:0; tested sde ata 12465 - s:100:0; run
check "a disk that never finished one goes first" 'began sde && kuma | grep -qF "status=up"'
healthy; tested sdc sas 39738 - s:100:0; tested sde ata 12465 - s:100:0 l:200:0; run
check "  the first in the list too, a SAS disk" 'began sdc'
healthy; tested sdc sas 39738 - s:100:0 l:100:0; tested sde ata 12465 - l:5:2 s:100:0 l:300:0; run
check "one that a restart broke off did not finish: that disk goes again" 'began sde'
healthy; tested sdc sas 39738 - l:5:2 l:6:1 s:100:0 l:300:0; tested sde ata 12465 - s:100:0 l:100:0; run
check "  the same on a SAS disk, stopped by a reset or by a command" 'began sdc'
healthy; tested sdc sas 39738 - s:100:0 l:300:0; tested sde ata 12465 - l:10:7 s:100:0; run
check "one that failed did finish: none begins a day later" '[ "$(tests)" = 0 ] && kuma | grep -qF "the last one finished 0 d 10 h ago"'
healthy; tested sdc sas 39738 - s:100:0 l:300:0; tested sde ata 12465 80 s:100:0; run
check "never two at once: while one runs none begins, and the heartbeat says how far it is" '[ "$(tests)" = 0 ] \
  && kuma | grep -qF "status=up" && kuma | grep -qF "long self-tests: running on /dev/sde (80 % left)"'
healthy; tested sdc sas 39738 - l:0:15 s:100:0; tested sde ata 12465 - s:100:0 l:300:0; run
check "  a SAS disk's, which does not say how far it is" '[ "$(tests)" = 0 ] && kuma | grep -qF "running on /dev/sdc (? % left)"'
healthy; tested sdc sas 39738 - s:100:0; tested sde ata 12465 - s:100:0 l:200:0; bad sdc 39638 104901536; run
check "a disk with a finding gets none: the turn goes to the next" 'began sde'
healthy; tested sdc sas 39738 - s:100:0 l:200:0; aged sde '{"smartctl":{"exit_status":2}}'; run
check "a disk that does not say anything gets none either" 'began sdc'
for what in scrub resilver; do
  healthy; echo "  scan: $what in progress since Tue Dec 29 10:14:25 2025" > "$T/zpool"
  tested sdc sas 39738 - s:100:0 l:200:0; tested sde ata 12465 - s:100:0 l:100:0; run
  check "while the pool has a $what none begins" '[ "$(tests)" = 0 ] && kuma | grep -qF "status=up"'
done
healthy; tested sdc sas 39738 - s:100:0 l:200:0; tested sde ata 12465 - s:100:0 l:100:0; : > "$T/no-tests"; run; rm -f "$T/no-tests"
check "one that will not start: down, naming the disk" 'kuma | grep -qF "status=down" && kuma | grep -qF "could not start a long self-test on /dev/sdc" \
  && grep -qF "could not start a long test on /dev/sdc" "$T/err" && ! printf "%s" "$out" | grep -qF "started now"'
healthy; tested sdc sas 39738 - s:100:0 l:336:0; tested sde ata 12465 - s:100:0 l:400:0; run
check "the last one finished exactly 14 days ago: up" 'kuma | grep -qF "status=up" && began sde'
healthy; tested sdc sas 39738 - s:100:0 l:337:0; tested sde ata 12465 - s:100:0 l:400:0; run
check "longer than 14 days ago: down, and the next one begins all the same" 'kuma | grep -qF "status=down" && began sde \
  && kuma | grep -qF "could not find a long self-test that finished within 14 days"'
healthy; tested sdc sas 39738 - s:100:0; tested sde ata 12465 - s:100:0; run
check "none finished on any disk: down, and the first begins" 'kuma | grep -qF "status=down" && began sdc'
healthy; tested sdc sas 39738 - s:100:0; tested sde ata 12465 90 s:100:0; run
check "  not while the first one runs" 'kuma | grep -qF "status=up" && [ "$(tests)" = 0 ]'
healthy; tested sdc sas 39738 - s:100:0 l:200:0; tested sde ata 12465 - s:100:0 l:100:0; run --dry-run
check "--dry-run begins none and says which it would" '[ "$(tests)" = 0 ] \
  && printf "%s" "$out" | grep -qF "a long self-test it would start now: /dev/sdc"'
run --test-alert
check "  --test-alert begins none" '[ "$(tests)" = 0 ]'
run --seed
check "  --seed begins none" '[ "$(tests)" = 0 ]'
healthy; tested sdc sas 39738 - s:100:0 l:100:0; tested sde ata 12465 50 s:312:0; run
check "a disk busy with its long test has not missed the weekly one: none started, up, for four days more" '[ "$(tests)" = 0 ] \
  && kuma | grep -qF "status=up" && kuma | grep -qF "newest self-tests within 13 d 0 h"'
healthy; tested sdc sas 39738 - s:100:0 l:100:0; tested sde ata 12465 50 s:313:0; run
check "  after that the test must hang: down, naming it" '[ "$(tests)" = 0 ] && kuma | grep -qF "status=down" \
  && kuma | grep -qF "could not find a self-test within 9 days on /dev/sde (13 d)"'
healthy; tested sde ata 12465 90; run
check "  nor is a disk late whose first test ever runs now" '[ "$(tests)" = 0 ] && kuma | grep -qF "status=up"'
healthy; tested sdc sas 39738 - s:100:0 l:100:0; tested sde ata 12465 - s:180:0 l:300:0; run
check "a long one makes up for a missed weekly one on the same disk" 'began sde && [ "$(tests)" = 1 ]'
healthy; tested sdc sas 39738 - s:180:0 l:100:0; tested sde ata 12465 - s:100:0 l:300:0; run
check "  not for one on another disk" '[ "$(tests)" = 2 ] && grep -qx -- "-t long /dev/sde" "$T/smartctl.log" \
  && grep -qx -- "-t short /dev/sdc" "$T/smartctl.log"'
healthy; tested sde ata 12465 50 s:160:0; run --start-short
check "the weekly short tests leave out a disk that is busy with its long one" '[ "$(tests)" = 1 ] \
  && grep -qx -- "-t short /dev/sdc" "$T/smartctl.log" && printf "%s" "$out" | grep -qF "/dev/sde is busy with its long self-test"'

rm -rf "$T"
if [ "$fail" = 0 ]; then echo "all passed"; else echo "SOME FAILED"; fi
exit "$fail"
