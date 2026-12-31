# What runs by itself

Whatever can look after itself does. It checks whether it worked, goes back if it didn't, and says so.

```mermaid
---
config:
  look: classic
  theme: base
  htmlLabels: false
  flowchart: {wrappingWidth: 900, padding: 16, diagramPadding: 10, nodeSpacing: 30, rankSpacing: 42}
  themeVariables: {primaryColor: "#1b2733", primaryTextColor: "#e6edf3", primaryBorderColor: "#3fb68b", lineColor: "#7d8794", clusterBkg: "#8b949e1f", clusterBorder: "#8b949e80", titleColor: "#737d88", edgeLabelBackground: "#303a46"}
  themeCSS: ".node rect, .cluster rect {rx: 8px; ry: 8px} .edgeLabel rect, .edgeLabel .background {opacity: 1; fill: #303a46; rx: 5px} .edgeLabel text, .edgeLabel tspan {fill: #e6edf3; font-size: 14px} .cluster-label text, .cluster-label tspan {font-weight: 600}"
---
flowchart TB
  start["A timer starts the job"] --> lock["Is the last run<br/>still going?"]
  lock -->|"yes"| stop1["Stop,<br/>say nothing"]
  lock -->|"no"| busy["Is anybody using it?<br/>Is a backup running?"]
  busy -->|"yes"| later["Try again<br/>tomorrow night"]
  busy -->|"no"| copy["Keep the old version"]
  copy --> run["Do it"]
  run --> ok["Does it really work<br/>afterwards?"]
  ok -->|"yes"| stamp["Leave a time stamp"]
  ok -->|"no"| back["Put the old<br/>version back"]
  back --> say["Tell the chat"]
```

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
