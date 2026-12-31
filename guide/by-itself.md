# What runs by itself

Whatever can look after itself does. It checks whether it worked, goes back if it didn't, and says so.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="img/by-itself-phone-dark.svg">
  <source media="(max-width: 600px)" srcset="img/by-itself-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="img/by-itself-dark.svg">
  <img alt="A timer starts the job. If the last run is still going, it stops and says nothing. If somebody is using the thing or a backup runs, it tries again tomorrow night. Otherwise it keeps the old version and does its work. If it doesn't work afterwards, the old version goes back and the chat hears about it. If it does, the job leaves a time stamp." src="img/by-itself.svg">
</picture>

## A night and a week

The times are examples. What matters is the order, and that the big things don't meet.

| When | What | Why then |
|---|---|---|
| 00:15 | databases write themselves into files | the backup takes the files along |
| 00:30 | backups, one job after the other | everybody's asleep |
| 02:00 to 05:30 | restarts, if an update needs one | after the backup, one machine at a time |
| 03:00 to 05:00 | updates of what keeps data, with a copy first | the backup from tonight is an hour old |
| 04:00 | the NAS writes out its settings | |
| 06:00 | the easy container updates | somebody's up soon if one goes wrong |
| 08:00 | one short message: all fine, or what isn't | with the coffee |
| Saturday | last night's database files are loaded into a throwaway container | proves the backups |
| Sunday | block lists, scrubs, self-tests of disks | nobody waits for the disks |
| Monday | a list of what needs a person: "TrueNAS has an update, here's how" | |

## Rules for a job

### One at a time

`flock` makes sure that a slow job doesn't run twice. Two jobs that touch the same thing share a lock.

### Not while somebody's using it

The media server doesn't restart in the middle of a film, and nothing restarts during a backup. Each job asks first, and waits for the next night if it has to.

### Two of the same never on the same night

One DNS server restarts on odd days, the other one on even days, and only if the other one answers.

### Look at it from the outside afterwards

"The container is running" isn't enough. Open the page, ask the app for its version, look something up in the database.

### Know the way back before you start

Keep the old version and the old data until the new one has proven itself. If it goes wrong at four in the morning, nobody's there to help.

### Silent when it worked, clear when it didn't

A message for every good night is a message you stop reading. A time stamp for every good night is what [an alert can look at](watching.md#jobs-have-to-report-that-they-ran).

## A frame for all of them

Most of my jobs work like this one. `tell` is the script from [Watching it](watching.md#everything-goes-to-one-place).

```bash
#!/bin/bash
# job NAME COMMAND...: runs a command once at a time, keeps what it said, leaves a time stamp when it worked,
# and tells the chat when it didn't.
set -uo pipefail
name=$1; shift
state=${STATE:-/var/lib/jobs}; metrics=${METRICS:-/var/lib/node_exporter}
mkdir -p "$state" "$metrics"
exec 9>"$state/$name.lock"
flock -n 9 || exit 0
if "$@" >"$state/$name.log" 2>&1 9>&-; then
  printf 'job_last_success_seconds{job_name="%s"} %s\n' "$name" "$(date +%s)" >"$metrics/job_$name.prom.new"
  mv "$metrics/job_$name.prom.new" "$metrics/job_$name.prom"
else
  code=$?
  tell "$name failed (code $code): $(tail -n 3 "$state/$name.log" | cut -c1-300)"
  exit "$code"
fi
```

```
15 0 * * *  root  /usr/local/bin/job nightly_dump /usr/local/bin/dump-databases
```

## Updates

| What | How | Who |
|---|---|---|
| Debian's packages | `unattended-upgrades`, every day | by itself |
| restarts for a new kernel | a small script between two and half past five, if nothing's in use | by itself |
| most containers | Watchtower | by itself |
| containers with data | a script with a copy, a check and a way back | by itself |
| DNS servers | [a script that goes back when DNS doesn't work](../tools/adguard-updater) | by itself, never both |
| a database's new big version | dump and restore | me |
| the hypervisor, the firewall, the NAS | they carry everything else | me, on a quiet evening |

### What can't update itself says so once a week

One message on Monday: what has a new version, and the exact steps. It comes again until it's done. Without it, "I'll do that later" is half a year.

### Turn off nothing you've forgotten how to turn on

After a change to how a machine starts, restart it once while you're there. What comes up by itself then will come up after a power cut too.
