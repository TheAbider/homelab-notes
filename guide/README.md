# How it all fits together

One server does everything here: the internet connection, the networks, the files, the apps, the backups, and telling me when something's wrong. These pages show how the parts fit together, why I picked them, and what you could use instead.

They go with the [notes](../README.md#notes), which are about single things that took me hours to find out.

```mermaid
---
config:
  look: classic
  theme: base
  htmlLabels: false
  flowchart: {wrappingWidth: 900, padding: 16, diagramPadding: 10, nodeSpacing: 30, rankSpacing: 42}
  themeVariables: {primaryColor: "#1b2733", primaryTextColor: "#e6edf3", primaryBorderColor: "#3fb68b", lineColor: "#7d8794", clusterBkg: "#8b949e1f", clusterBorder: "#8b949e80", titleColor: "#737d88", edgeLabelBackground: "#303a46"}
  themeCSS: ".node rect, .cluster rect {rx: 8px; ry: 8px} .edgeLabel rect, .edgeLabel .background {opacity: 1; fill: #303a46; rx: 5px} .edgeLabel text, .edgeLabel tspan {fill: #e6edf3; font-size: 14px} .cluster-label text, .cluster-label tspan {font-weight: 600} .cluster[id$=-server] .cluster-label {translate: 70px 0}"
---
flowchart TB
  net["Internet"]
  subgraph server["One server, everything in virtual machines"]
    fw["Firewall<br/>pfSense"]
    dns["Two DNS servers<br/>AdGuard Home"]
    docker["Docker<br/>all the apps"]
    nas["NAS<br/>TrueNAS"]
    bk["Backup server<br/>Veeam"]
  end
  house["The house<br/>phones, laptops,<br/>TVs, gadgets"]
  away["A copy<br/>outside the house"]
  chat["One quiet<br/>group chat"]
  net --- fw
  fw --- house
  fw --- dns
  fw --- docker
  docker ---|"files"| nas
  nas -->|"photos,<br/>documents"| bk
  bk -->|"encrypted"| away
  docker -->|"alerts"| chat
  away ~~~ room[" "]
  style room fill:none,stroke:none
```

Every box inside the server is a virtual machine. The firewall stands between every two networks, so nothing talks to anything else unless a rule says so.

## The parts

| Part | What I use | Why | What else works |
|---|---|---|---|
| [The server](the-server.md) | VMware ESXi | I started with it, and a move touches every VM | Proxmox VE, which is where I'm headed |
| [Networks and the firewall](network.md) | pfSense in a VM | it has done everything I've asked of it | OPNsense |
| [DNS](dns.md) | two AdGuard Homes | one set of blocklists for every device, and one of them can restart | Pi-hole |
| [Files](storage.md) | TrueNAS in a VM | ZFS, with a page to click on | ZFS on the host itself, plain Debian |
| [Apps](docker.md) | one Debian VM with Docker | one file describes all of them | a container or a small VM per app |
| [The way in from outside](from-outside.md) | Tailscale, and a Cloudflare Tunnel | neither needs an open port | WireGuard, a small rented server |
| [Watching it](watching.md) | Prometheus, Loki, Grafana, Uptime Kuma | numbers, logs and "is it up" in one place | Beszel, Netdata, Gatus |
| [Backups](backups.md) | Veeam | whole VMs, and single files out of them | Proxmox Backup Server, restic |
| [Power](power.md) | a UPS with PowerPanel | it came with the UPS | NUT |
| [What runs by itself](by-itself.md) | cron, systemd timers, small scripts | nobody has to remember anything | |

Each page says how mine is built, why, and how you'd do the same with something else. Where I describe a program I don't run, the page says whether I tried it in a throwaway container or only know it from its documentation.

## Should it all be one server?

It's one machine to buy, power, cool and back up, and its VMs talk to each other faster than any switch I could afford. The price is that everything stops when it stops, the internet included.

If your house can't be without internet for an hour, put the firewall on a small box of its own. Everything else on these pages stays the same.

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
