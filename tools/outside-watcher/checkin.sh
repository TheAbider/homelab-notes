#!/bin/sh
# One check-in, for cron on a server of yours:   */10 * * * * /usr/local/sbin/checkin.sh
# The key lies in a file only root can read, as one line: Authorization: Bearer <key>
# Says nothing when all is well. Otherwise it prints one line, and cron can mail it or a script can send it on.
#   TG   what this server says of its own way to Telegram: ok, or failing since 2026-01-31 12:00 UTC: <why>
URL=${URL:-https://beat.example.com/beat/vps-east}
HEADER=${HEADER:-/root/.beat-header}
answer=$(curl -sS -m 30 -H "@$HEADER" --data-urlencode "tg=${TG:-ok}" "$URL" 2>&1)
# Only the Worker's own first line counts. An error page can come with a 200 as well.
if [ "$(printf '%s\n' "$answer" | head -n 1)" != ok ]; then
  echo "the check-in failed: $(printf '%s' "$answer" | tr '\n' ' ' | cut -c 1-120)"; exit 1
fi
age=$(printf '%s\n' "$answer" | sed -n 's/^cron_age_s=//p')
if ! [ "${age:-9999}" -le 1800 ]; then echo "the watcher itself hasn't run for ${age:-an unknown number of} seconds"; exit 1; fi
tg=$(printf '%s\n' "$answer" | sed -n 's/^telegram=//p')
if [ "$tg" != ok ]; then echo "the watcher can't write to Telegram: $tg"; exit 1; fi
