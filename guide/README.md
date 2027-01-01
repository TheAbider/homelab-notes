# How it all fits together

One server does everything here: the internet connection, the networks, the files, the apps, the backups, and telling me when something's wrong. These pages show how the parts fit together, why I picked them, and what you could use instead.

They go with the [notes](../README.md#notes), which are about single things that took me hours to find out.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="img/overview-phone-dark.svg">
  <source media="(max-width: 600px)" srcset="img/overview-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="img/overview-dark.svg">
  <img alt="One server holds the firewall, two DNS servers, Docker, the NAS and the backup server, each in a virtual machine. The internet and the house meet at the firewall. Docker uses the files on the NAS, and the NAS sends photos and documents to the backup server. Alerts go to one group chat, and an encrypted copy goes outside the house." src="img/overview.svg">
</picture>

Every box inside the server is a virtual machine. The firewall stands between every two networks, so nothing talks to anything else unless a rule says so.

## The parts

- [The server](the-server.md): VMware ESXi, because I started with it and a move touches every VM. Also possible: Proxmox VE, which is where I'm headed
- [Networks and the firewall](network.md): pfSense in a VM, because it has done everything I've asked of it. Also possible: OPNsense
- [DNS](dns.md): two AdGuard Homes, because one set of blocklists covers every device and one of them can restart. Also possible: Pi-hole
- [Files](storage.md): TrueNAS in a VM, because it's ZFS with a page to click on. Also possible: ZFS on the host itself, plain Debian
- [Apps](docker.md): one Debian VM with Docker, because one file describes all of them. Also possible: a container or a small VM per app
- [The way in from outside](from-outside.md): Tailscale, and a Cloudflare Tunnel, because neither needs an open port. Also possible: WireGuard, a small rented server
- [Watching it](watching.md): Prometheus, Loki, Grafana, Uptime Kuma, because numbers, logs and "is it up" are in one place. Also possible: Beszel, Netdata, Gatus
- [Backups](backups.md): Veeam, because it saves whole VMs and gives back single files out of them. Also possible: Proxmox Backup Server, restic
- [Power](power.md): a UPS with PowerPanel, because it came with the UPS. Also possible: NUT
- [What runs by itself](by-itself.md): cron, systemd timers, small scripts, so nobody has to remember anything

Each page says how mine is built, why, and how you'd do the same with something else. Where I describe a program I don't run, the page says whether I tried it in a throwaway container or only know it from its documentation.

## Should it all be one server?

It's one machine to buy, power, cool and back up, and its VMs talk to each other faster than any switch I could afford. The price is that everything stops when it stops, the internet included.

If your house can't be without internet for an hour, put the firewall on a small box of its own. Everything else on these pages stays the same.

## What it can't do

Two DNS servers help when one of them restarts or an update breaks it. They don't help when the server is off, because both are in it. It's the same with the backup server: its disk survives a mistake or a broken VM, but not a fire or a thief. That's what the copy outside the house is for.

All containers share one VM and one kernel. If that VM hangs, every app is gone until it's back.

The rules for DNS only catch what asks the usual way. An app that hides its questions in ordinary web traffic gets around them.

## The order to build it in

1. The hypervisor, and a way to reach it that needs none of the rest: a cable, a fixed address, a password on paper.
2. The firewall and the networks, behind the router you already have. Nothing depends on them yet.
3. The DNS servers.
4. The NAS.
5. The Docker VM with the reverse proxy, then the apps, one at a time.
6. Backups, before the first app you'd miss.
7. The UPS.
8. Watching it.
9. The way in from outside. It comes last, when the walls stand.

## What needs what

| When this is off | This stops |
|---|---|
| the server | everything |
| the firewall | the internet, and everything between two networks |
| both DNS servers | the internet, as far as anybody in the house can tell |
| the NAS | every app that keeps its files there |
| the Docker VM | the apps, and the alerts about them |

It's also the order things start in, from the top down, and the order they stop in, from the bottom up.

## With open-source parts only

ESXi and Veeam are the two I don't have the source of. Proxmox VE replaces the first, Proxmox Backup Server or restic the second. Tailscale's server isn't open either, and plain WireGuard does without one. Everything else here already is: pfSense's community edition or OPNsense, AdGuard Home or Pi-hole, TrueNAS, Docker, Prometheus, Loki, Grafana, Uptime Kuma, and NUT for the UPS.
