# Homelab notes

What I've learned from running one big server at home: how it all fits together, notes on things that took me hours to find out, a checklist for every machine, and the scripts I wouldn't want to be without.

The server is an ESXi host. On it run pfSense, TrueNAS, a Docker VM with about 50 containers, UniFi, Veeam, and two DNS servers. A UPS shuts it all down when the power goes.

## How it all fits together

[The guide](guide/README.md) shows how one server does all of it, why I built it that way, and what you could use instead: Proxmox VE, OPNsense, Pi-hole and others. It has a page with a drawing for each part.

- [The server](guide/the-server.md), and Proxmox VE instead of ESXi
- [Networks and the firewall](guide/network.md), and OPNsense instead of pfSense
- [DNS](guide/dns.md), with AdGuard Home or Pi-hole
- [Files](guide/storage.md)
- [Apps](guide/docker.md)
- [The way in from outside](guide/from-outside.md)
- [Watching it](guide/watching.md)
- [Backups](guide/backups.md)
- [Power](guide/power.md), and NUT instead of PowerPanel
- [What runs by itself](guide/by-itself.md)

## Notes

Each note is a few sentences with a heading that says what it's about, so searching works well.

- [pfSense](notes/pfsense.md)
- [Docker](notes/docker.md)
- [Linux](notes/linux.md)
- [TrueNAS, ZFS and disks](notes/truenas-zfs.md)
- [ESXi](notes/esxi.md)
- [Veeam](notes/veeam.md)
- [Alerts, metrics and logs](notes/monitoring.md): Grafana, Prometheus, Loki, Uptime Kuma, Telegram
- [UPS and shutting everything down](notes/ups.md)
- [UniFi](notes/unifi.md)
- [DNS and Tailscale](notes/dns-and-tailscale.md): AdGuard Home, Unbound
- [Caddy, Cloudflare and Nextcloud](notes/web-and-cloudflare.md)
- [Windows and PowerShell](notes/windows-powershell.md)
- [Plex and ffmpeg](notes/plex-and-ffmpeg.md)
- [Testing scripts that run a house](notes/testing.md)

[What I found when I checked everything](lessons.md) is about my own mistakes. Start there if you'd like to know what to look for in yours.

## Checklist

[standards.md](standards.md) is what every machine here has to have, with the reason for each item. [baseline-check](tools/baseline-check) reads a Debian or Ubuntu server and says what's missing.

## Tools

| Tool | What it does |
|---|---|
| [adguard-lists](tools/adguard-lists) | one set of blocklists for all your AdGuard Homes, checked after every change |
| [adguard-updater](tools/adguard-updater) | updates AdGuard Home and goes back by itself when DNS doesn't work afterwards |
| [baseline-check](tools/baseline-check) | says what a server is missing from the checklist |
| [grafana-silence](tools/grafana-silence) | keeps Grafana quiet during a planned restart |
| [mutants](tools/mutants) | breaks a script on purpose and sees whether its test notices |
| [outside-watcher](tools/outside-watcher) | a free Cloudflare Worker that tells you when the whole house is silent |
| [truenas-smart](tools/truenas-smart) | runs the disks' self-tests on TrueNAS and tells you when a disk gets worse |
| [veeam-to-kuma](tools/veeam-to-kuma) | tells Uptime Kuma how the backups went |

I use all of them. Each comes with its test and with a list of deliberate mistakes that the test has to catch. `bash tools/test.sh` runs all the tests.

## Before you use any of it

This is one house, not a product. The notes say which versions I saw something on, and newer ones may behave differently. Read a script before you run it as root, and try its dry run first where it has one.

Names and addresses are made up.

MIT license.
