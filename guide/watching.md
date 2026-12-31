# Watching it

Prometheus for numbers, Loki for logs, Uptime Kuma for "does it answer", Grafana for looking at it, and one group chat.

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
  all["Every machine, every container, every job"]
  all -->|"numbers"| prom["Prometheus"]
  all -->|"logs"| loki["Loki"]
  all -->|"does it<br/>answer?"| kuma["Uptime<br/>Kuma"]
  all -.->|"I'm alive"| out["A watcher<br/>outside the house"]
  prom --> graf["Grafana"]
  loki --> graf
  graf --> chat["One group chat"]
  kuma --> chat
  out -->|"when all<br/>is silent"| chat
```

## Four questions, four tools

### Does it answer?

Uptime Kuma opens every page once a minute and looks for a word that's only there when the app really works. A page that says "database error" with a status of 200 isn't up.

### How is it doing?

Prometheus collects numbers from every machine: memory, disks, temperatures, the age of the last backup. [node_exporter](https://github.com/prometheus/node_exporter) does it for Linux, [windows_exporter](https://github.com/prometheus-community/windows_exporter) for Windows, cAdvisor for containers. The firewall and the switches answer over SNMP.

### What happened?

All logs go to Loki, brought there by Grafana Alloy. When something breaks at three in the morning, the machine it happened on may not be there anymore to ask.

### Is anybody still looking?

All of this runs on the server it watches. So everything at home checks in with [a small program outside the house](../tools/outside-watcher), and that one speaks up when nobody checks in. It's the only one that can tell you that the power is out.

## One chat, and it's quiet

### Everything goes to one place

One group, one bot, and one script that every other script calls. Then you turn off, change or test the way to your phone in one spot.

```bash
#!/bin/bash
# tell TEXT: one line into the group chat, without a sound. TOKEN and CHAT come from a file only root can read.
. /etc/tell.conf
curl -fsS -m 20 --retry 3 -K - --data-urlencode "text=$*" -d "chat_id=$CHAT" -d disable_notification=true \
  <<<"url = \"${API:-https://api.telegram.org}/bot$TOKEN/sendMessage\"" >/dev/null
```

The token goes in through stdin, because everybody on a machine can read the command line of a running program.

### Only a few things may ring

The rule I use: it rings if I'd want to be woken up for it. A dark house, power trouble, storage in danger. Everything else is there in the morning, without a sound, and so is the news that something works again.

### A message says what, since when, and what to do

"disk_free < 10" makes you look for half an hour. "The Docker VM's disk will be full in about three days. Biggest folder: ..." doesn't.

### Wait for the second or third miss

One lost packet isn't an outage. Most of my noise went away with "for five minutes".

### Tell it when you're working on something

Before a planned restart, one command keeps Grafana and Uptime Kuma quiet for as long as it takes. Otherwise you learn to look away. [Mine for Grafana](../tools/grafana-silence).

## Jobs have to report that they ran

A job that never starts doesn't fail either. Each one leaves a time stamp when it has worked, and an alert looks at how old the stamp is.

```bash
f=/var/lib/node_exporter/nightly_dump.prom
echo "job_last_success_seconds{job_name=\"nightly_dump\"} $(date +%s)" >"$f.new" && mv "$f.new" "$f"
```

```yaml
- alert: JobTooOld
  expr: time() - job_last_success_seconds > 26 * 3600
  annotations:
    summary: "{{ $labels.job_name }} hasn't worked for {{ $value | humanizeDuration }}"
```

node_exporter reads the file with `--collector.textfile.directory=/var/lib/node_exporter`. The `mv` matters: without it, it may read half a file.

## Where to start

1. Uptime Kuma and the chat, on the first day.
2. The watcher outside.
3. Prometheus with node_exporter and three alerts: a disk fills up, a machine is gone, a backup is too old.
4. Logs, when you've wished for them twice.

Force every alert once and see it arrive. [Half of mine could never have fired](../lessons.md#half-of-the-alert-rules-could-never-fire).

## Other ways

- [Beszel](https://github.com/henrygd/beszel) is small and quick to set up, and shows machines and containers with alerts. For one or two servers it may be all you need.
- [Netdata](https://github.com/netdata/netdata) shows hundreds of numbers each second without any setup.
- [Gatus](https://github.com/TwiN/gatus) does what Uptime Kuma does, from a text file.
- [VictoriaMetrics](https://github.com/VictoriaMetrics/VictoriaMetrics) takes Prometheus's place with less memory and disk.
- [ntfy](https://github.com/binwiederhier/ntfy), Discord, Matrix or Pushover instead of Telegram. `tell` is the only script you'd change.
