#!/bin/sh
# Disk self-tests on TrueNAS, for versions that don't schedule any. Runs as root from TrueNAS cron jobs.
#   smart_check.sh --start-short   start a short self-test on every SAS and SATA disk (about 2 minutes each), but on one
#                                  that's busy with a long test. Once a week
#   smart_check.sh                 once a day: check every disk, post to Telegram only when something is wrong or a
#                                  defect count rose, start a short test on a disk that missed the weekly one, start the
#                                  next long self-test when it's time, then push to Uptime Kuma
#   smart_check.sh --dry-run       check every disk and print the findings and the push it would send. Posts, pushes,
#                                  starts and records nothing
#   smart_check.sh --test-alert    check every disk and always post, to prove that the way to Telegram works. No push
#   smart_check.sh --seed          check every disk and record today's findings as already posted, without a post or push
# What it posts with a sound: a health other than PASSED or OK, a failed self-test, pending sectors. Each finding once. It's
# known by what doesn't change from day to day: the serial, its kind, and its value (the failed test's first bad LBA, the
# pending count, the health word). $OPS/smart_rung keeps those that Telegram took. A new one posts, or one whose value
# changed. One that's gone today leaves the record, so it posts again if it comes back.
# Without a sound: a disk's defect count that rose (a SCSI disk's grown defects, else an ATA disk's reallocated sectors),
# which means a disk wearing out and nothing failed. $OPS/smart_counts has serial, count, and the day it got there. The new
# counts are recorded once the message went out, so a failed send says them again the next day.
# The push goes to the URL in $OPS/smart_heartbeat_url (an Uptime Kuma push monitor with a limit of 25 hours): up, or down
# with what the check couldn't do: find a disk, read a serial or a count, find a self-test within 9 days on every disk, get
# a post taken, record something. Findings leave it up. The monitor says that the check itself works.
# The long self-tests read a whole disk, one to two days, and give way to whatever else it's asked. The daily check starts
# the next one on the disk whose last finished one is the oldest: never two at once, and LONG_GAP hours after the last one
# finished, so eight disks take about a month. None starts during a scrub or a resilver (those read the disks already), nor
# on a disk with a finding (a day of reading wears it and says nothing new). One that a restart broke off starts over.
# The bot's token and the chats come from TrueNAS's own Telegram alert service at run time. Nothing is stored here.
# TrueNAS's cron throws away what a job prints when its output is hidden, so pipe it into logger.
set -u
OPS=${OPS:-/mnt/tank/ops}   # a folder only root can read, outside every share
STATE=$OPS/smart_counts
RUNG=$OPS/smart_rung   # the findings rung: "serial kind value date" each, today's alone
OVERDUE=168 # hours: a disk whose newest self-test is over a week old missed the weekly one (the server was off, say).
            # The daily check starts a short test on it, and the next day's finds that one
STALE=216   # hours: older than 9 days, so that one didn't run either. Four days more for a disk whose test runs now
LONG_GAP=60 # hours after the last long self-test finished before the next disk's begins: one about every fifth day
LONG_STALE=336 # hours: two weeks without one that finished, so something breaks them off
dry=0; test_alert=0; seed=0
case "${1:-}" in
  --dry-run) dry=1 ;;
  --test-alert) test_alert=1 ;;
  --seed) seed=1 ;;
esac

# Whole disks on a SAS or SATA transport only; the VMware virtual CD drive also reports "sata" but is TYPE rom.
disks() { lsblk -dnpo NAME,TYPE,TRAN | awk '$2 == "disk" && ($3 == "sas" || $3 == "sata") {print $1}'; }
list=$(disks)
ndisks=$(printf '%s' "$list" | grep -c .)
# A disk's self-tests as "AGE LEFT LONG", '-' for none, nothing when it does not say. AGE: the newest one's age in hours,
# the power-on hours now less the test's (the log is newest first; one still running has none; a log's hours are 16
# bits, hence modulo 65536). LEFT: how many percent of a running one are left ('?': SAS does not say). LONG: the age of
# the newest long one that went to its end, whatever it found: not broken off (1, 2) and not running (15).
tests() {
  smartctl -j -a "$1" | jq -r '(.power_on_time.hours // empty) as $now
    | ([((.ata_smart_self_test_log.standard.table // [])[]
          | {at: .lifetime_hours, end: ((.status.value // 0) / 16 | floor), kind: .type.string}),
        (to_entries[] | select(.key | test("^scsi_self_test_[0-9]+$")) | .value
          | {at: .power_on_time.hours, end: (.result.value // 0), kind: .code.string})]
       | map(select(.at | type == "number" and . > 0) | .ago = (($now - .at) % 65536 + 65536) % 65536)) as $log
    | (.ata_smart_data.self_test.status // {}) as $ata
    | [$log[0].ago,
       (if ($ata.value // 0) >= 240 then $ata.remaining_percent // "?"
        elif .scsi_self_test_0.result.value == 15 then "?" else null end),
       ($log | map(select((.kind // "" | test("extended|long"; "i")) and (.end | . != 1 and . != 2 and . != 15))) | .[0].ago)]
    | map(. // "-" | tostring) | join(" ")' 2>/dev/null
}

if [ "${1:-}" = "--start-short" ]; then
  started=0
  for d in $list; do
    case "$(tests "$d" | cut -d' ' -f2)" in ''|-) ;; *) echo "$d is busy with its long self-test: no short one"; continue ;; esac
    if smartctl -t short "$d" >/dev/null 2>&1; then started=$((started + 1)); else echo "could not start a short test on $d"; fi
  done
  echo "short self-tests started on $started of $ndisks disks"
  exit 0
fi

report=""; seen=""; problems=""; unread=""; stale=""; overdue=""; started=""; maxage=0; fresh=""; known=""; rung=""
running=""; next=""; oldest=-1; newest=99999; begun=""   # the long self-tests: 99999 for a disk that never finished one
add() { report="$report
$1"; }
finding() {   # finding KEY TEXT: KEY is "serial kind value"; one in $RUNG keeps its date and stays quiet
  add "$2"; bad=1
  since=$([ -r "$RUNG" ] && awk -v k="$1" '($1 " " $2 " " $3) == k { print $4; exit }' "$RUNG")
  if [ -n "$since" ]; then
    known="$known
$2"
  else
    fresh="$fresh
$2"
    since=$(date +%F)
  fi
  rung="$rung$1 $since
"
}
# A failed self-test's first bad LBA: the last field before SCSI's sense codes ([SK ASC ASQ]), '-' when it names none
lba() { printf '%s\n' "$1" | sed 's/ *\[[^]]*\] *$//' | awk '{ print ($NF ~ /^[0-9]+$/) ? $NF : "-" }'; }
trouble() { problems="$problems${problems:+; }$1"; }
[ "$ndisks" -gt 0 ] || trouble "find a disk: lsblk lists no SAS or SATA disk"

for d in $list; do
  bad=0
  serial=$(smartctl -i "$d" | awk -F: '/[Ss]erial [Nn]umber/ {gsub(/ /, "", $2); print $2; exit}')
  health=$(smartctl -H "$d" | grep -Eo 'PASSED|FAILED!?|: OK' | head -1 | tr -d ': ')
  # First entry of the self-test log. ATA prints "Completed without error", SAS prints "Completed";
  # any failure is spelled out ("read failure", "Failed in segment"), so flag those words.
  last=$(smartctl -l selftest "$d" | awk '/^# ?1 / {sub(/^# ?1 +/, ""); print; exit}')
  pending=$(smartctl -A "$d" | awk '$2 == "Current_Pending_Sector" {print $10}')
  read -r age left long <<EOF
$(tests "$d")
EOF
  [ "$dry" = 1 ] && echo "$d serial=$serial health=${health:-?} pending=${pending:-n/a} selftest_age=${age:-?} running=${left:-?} long_age=${long:-?} last=${last:-none}"
  case "$health" in
    PASSED|OK) ;;
    *) finding "${serial:-$d} health ${health:-unknown}" "$d ($serial): health ${health:-unknown}" ;;
  esac
  case "$last" in
    *[Ff]ail*) finding "${serial:-$d} selftest $(lba "$last")" "$d ($serial): last self-test: $last" ;;
  esac
  if [ -n "$pending" ] && [ "$pending" -gt 0 ] 2>/dev/null; then
    finding "${serial:-$d} pending $pending" "$d ($serial): $pending pending sectors"
  fi
  # A test that runs now is in the log only at its end, so a disk busy with one is not late: unless it hangs.
  if [ "${left:--}" = - ]; then left=""; late=$STALE; else running="$running, $d ($left % left)"; late=$((STALE + 96)); fi
  case "$age" in
    ''|*[!0-9]*) if [ -z "$left" ]; then stale="$stale, $d (none found)"; overdue="$overdue $d"; fi ;;
    *) if [ "$age" -gt "$late" ]; then stale="$stale, $d ($((age / 24)) d)"; elif [ "$age" -gt "$maxage" ]; then maxage=$age; fi
       if [ "$age" -gt "$OVERDUE" ] && [ -z "$left" ]; then overdue="$overdue $d"; fi ;;
  esac
  if [ -n "$long" ]; then   # whose turn it is, and when the last one finished
    [ "$long" != - ] || long=99999
    if [ "$long" -lt "$newest" ]; then newest=$long; fi
    if [ "$bad" = 0 ] && [ "$long" -gt "$oldest" ]; then oldest=$long; next=$d; fi
  fi
  # The defect count: the grown defect list when smartctl reports one, else Reallocated_Sector_Ct's raw value.
  all=$(smartctl -a "$d")
  n=$(printf '%s\n' "$all" | awk -F: '/^Elements in grown defect list/ {gsub(/ /, "", $2); print $2; exit}')
  kind='grown defects'
  if [ -z "$n" ]; then
    n=$(printf '%s\n' "$all" | awk '$2 == "Reallocated_Sector_Ct" {print $10; exit}')
    kind='reallocated sectors'
  fi
  case "$n" in
    ''|*[!0-9]*) unread="$unread $d" ;;
    *) if [ -n "$serial" ]; then seen="$seen$serial $n $d $kind
"; else unread="$unread $d"; fi ;;
  esac
done
[ -n "$unread" ] && trouble "read the serial or the defect count of$unread"
if [ "$test_alert$seed" = 00 ]; then   # the next long test, then the missed weekly ones (a dry run only says which)
  if [ -n "$next" ] && [ -z "$running" ] && [ "$newest" -ge "$LONG_GAP" ] && ! zpool status | grep -Eq '(scrub|resilver) in progress'; then
    if [ "$dry" = 1 ] || smartctl -t long "$next" > /dev/null 2>&1; then begun=$next
    else echo "could not start a long test on $next" >&2; trouble "start a long self-test on $next"; fi
  fi
  for d in $overdue; do
    [ "$d" != "$begun" ] || continue
    if [ "$dry" = 1 ] || smartctl -t short "$d" > /dev/null 2>&1; then started="$started $d"
    else echo "could not start a short test on $d" >&2; fi
  done
fi
[ -n "$stale" ] && trouble "find a self-test within 9 days on ${stale#, }: did the weekly short tests stop?"
[ -n "$running" ] || [ "$newest" -le "$LONG_STALE" ] || trouble "find a long self-test that finished within 14 days: does something break them off?"

# Against the counts recorded: a rise becomes a note; every disk read gets its line (the day it reached its count:
# kept while the count holds, today when it changed or is new); a disk not read this time keeps its old line.
result=$(printf '%s' "$seen" | awk -v today="$(date +%F)" -v state="$STATE" '
  BEGIN { while ((getline l < state) > 0) { split(l, f, " ")
            if (f[1] != "" && f[2] ~ /^[0-9]+$/ && !(f[1] in old)) { old[f[1]] = f[2]; since[f[1]] = f[3]; order[++k] = f[1] } } }
  NF >= 4 { s = $1; n = $2 + 0; kind = $4; for (i = 5; i <= NF; i++) kind = kind " " $i
            if (s in old && n > old[s] + 0) print "NOTE " $3 " (" s "): " kind " " old[s] " (since " since[s] ") → " n
            print "STATE " s " " n " " ((s in old && n == old[s] + 0) ? since[s] : today)
            read[s] = 1 }
  END   { for (i = 1; i <= k; i++) if (!(order[i] in read)) print "STATE " order[i] " " old[order[i]] " " since[order[i]] }')
notes=""; newstate=""
while IFS= read -r line; do
  case "$line" in
    "NOTE "*) notes="$notes
${line#NOTE }" ;;
    "STATE "*) newstate="$newstate${line#STATE }
" ;;
  esac
done <<EOF
$result
EOF
record() {
  [ -n "$newstate" ] || return 0
  { printf '%s' "$newstate" > "$STATE.new" && mv "$STATE.new" "$STATE"; } && return 0
  echo "could not record the counts in $STATE" >&2
  trouble "record the counts in $STATE"
}
record_rung() {   # the findings rung, today's alone: one gone leaves the record
  { printf '%s' "$rung" > "$RUNG.new" && mv "$RUNG.new" "$RUNG"; } && return 0
  echo "could not record the findings rung in $RUNG" >&2
  trouble "record the findings rung in $RUNG"
  return 1
}

hours() { echo "$(($1 / 24)) d $(($1 % 24)) h"; }
if [ -n "$running" ]; then longs="running on ${running#, }"
elif [ -n "$begun" ]; then longs="started now on $begun"
elif [ "$newest" = 99999 ]; then longs="none finished"
else longs="the last one finished $(hours "$newest") ago"; fi
summary="$ndisks disks checked, newest self-tests within $(hours "$maxage"), findings: $(printf '%s' "$report" | grep -c .), counts that rose: $(printf '%s' "$notes" | grep -c .)${started:+, a missed self-test started now on$started}, long self-tests: $longs"
verdict() { if [ -n "$problems" ]; then status=down; msg="could not $problems"; else status=up; msg=$summary; fi; }

# Real findings ring, marked 🚨 and mentioning you (your Telegram user ID in $OPS/tg_owner_id, if that file exists).
# The --test-alert run and the counts that rose arrive without a sound
post() {   # post TEXT URGENT: to each chat of the alert service; 1 when a chat did not answer 200
  text=$1; mode=""; quiet=true; prc=0
  if [ "$2" = 1 ]; then
    text=$(printf '%s' "$text" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')
    if [ -n "$owner" ]; then text="🚨 <a href=\"tg://user?id=$owner\">Urgent</a>: $text"; else text="🚨 Urgent: $text"; fi
    mode=HTML; quiet=""
  fi
  for chat in $(printf '%s' "$conf" | jq -r '.chat_ids[]?'); do
    # The bot token goes to curl as a config on stdin, never on its command line, where ps would show it.
    code=$(printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$tok" | curl -s -m 15 -o /dev/null -w '%{http_code}' -K - \
      --data-urlencode "chat_id=$chat" --data-urlencode "text=$text" ${mode:+--data-urlencode "parse_mode=$mode"} \
      ${quiet:+--data-urlencode "disable_notification=true"})
    echo "Telegram answered $code"
    [ "$code" = 200 ] || prc=1
  done
  return $prc
}
beat() {   # the Kuma push: up, or down naming what the check could not do; never shows the URL, which holds a token
  hb=$OPS/smart_heartbeat_url
  verdict
  if [ ! -r "$hb" ]; then echo "no heartbeat sent: $hb is missing"; return 0; fi
  if [ "$(awk 'END { print NR }' "$hb")" != 1 ] || ! grep -Eqx 'https?://[^[:space:]?#]+/api/push/[A-Za-z0-9]+' "$hb"; then
    echo "no heartbeat sent: $hb is not one push URL"; return 0
  fi
  # The push token too goes to curl as a config on stdin; the file is one URL with no space (checked above).
  reply=$(sed 's/^/url = /' "$hb" | curl -s -m 10 -G -K - --data-urlencode "status=$status" --data-urlencode "msg=$msg"); hrc=$?
  case $reply in
    *'"ok":true'*) echo "Uptime Kuma took the heartbeat: $status" ;;
    *) echo "the heartbeat failed (curl exit $hrc$(printf '%s' "$reply" | jq -r '"; " + .msg' 2>/dev/null | head -c 120))" ;;
  esac
}

if [ "$dry" = 1 ]; then
  echo "disks checked: $ndisks"
  echo "findings:${report:- none}"
  echo "of them rung before, so quiet:${known:- none}"
  echo "counts that rose (said without a sound):${notes:- none}"
  echo "missed self-tests it would start now:${started:- none}"
  echo "a long self-test it would start now: ${begun:-none} (whose turn it is: ${next:-no disk})"
  verdict; echo "the heartbeat it would send: $status: $msg"
  exit 0
fi
if [ "$seed" = 1 ]; then
  record_rung || exit 1
  echo "seeded: $(printf '%s' "$rung" | grep -c .) findings recorded as rung; nothing posted or pushed"
  exit 0
fi
[ "$test_alert" = 1 ] && add "test: this check can post here ($ndisks disks checked, findings above if any)"
# what posts: a test, every finding; a check, those not rung before
if [ "$test_alert" = 1 ]; then say=$report; else say=$fresh; fi

rc=0; conf=""; tok=""; owner=""
if [ -n "$say$notes" ]; then
  conf=$(midclt call alertservice.query | jq -c '[.[] | select((.attributes.type // .type) == "Telegram")][0].attributes')   # a disabled one will do
  tok=$(printf '%s' "$conf" | jq -r '.bot_token // empty')
  owner=$(cat "$OPS/tg_owner_id" 2>/dev/null)
  if [ -z "$tok" ]; then
    echo "SMART problems found but no Telegram alert service with a bot token:$say$notes" >&2
    trouble "post: TrueNAS has no Telegram alert service with a bot token"; rc=1
  fi
fi
taken=0
if [ -n "$say" ] && [ -n "$tok" ]; then
  urgent=1; text="TrueNAS disk check on $(hostname):$say"
  if [ "$test_alert" = 1 ]; then urgent=0; else text="$text
(each rings once: again only at another spot or count, or when it comes back after it cleared)"; fi
  if post "$text" "$urgent"; then taken=1; else trouble "get the findings taken: Telegram refused or did not answer"; fi
fi
# The findings rung: recorded when nothing new was to be said, or once it was taken; a test leaves the record as it is
if [ "$test_alert" != 1 ] && { [ -z "$fresh" ] || [ "$taken" = 1 ]; }; then record_rung; fi
if [ -z "$notes" ]; then
  record
elif [ -n "$tok" ] && post "TrueNAS disk check on $(hostname): counts that rose, a disk wearing (nothing failed):$notes" 0; then
  record
else
  echo "the counts that rose were not said: they stay unrecorded, to be said again" >&2
  trouble "get the counts that rose said, so they stay unrecorded"
fi
[ "$test_alert" = 1 ] || beat
echo "result: $summary${problems:+; could not $problems}"
exit $rc
