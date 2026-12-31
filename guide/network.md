# Networks and the firewall

pfSense in a VM, with one network for each kind of thing in the house.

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
  net["Internet"] --- fw["Firewall<br/>a leg in every network but one"]
  subgraph house["On the house's switch and Wi-Fi"]
    home["Home<br/>phones, laptops"] ~~~ iot["Gadgets<br/>plugs, vacuum, printer"]
    media["Media<br/>TVs, players"] ~~~ guest["Guests"]
    iot ~~~ admin["Admin<br/>hypervisor, switches"]
  end
  subgraph inside["Only inside the server"]
    dns["DNS<br/>two servers"] ~~~ srv["Servers<br/>Docker"]
    pub["Public<br/>apps for people outside"] ~~~ nasn["Files<br/>NAS"]
    srv === sto["Storage<br/>no router"]
    nasn === sto
  end
  fw --- house
  fw --- inside
```

## One network per kind of thing

### Sort by what a thing needs, not by who bought it

| Network | Who's on it | What it may start |
|---|---|---|
| Home | phones and laptops | the internet, DNS, the TVs, the apps' front door |
| Media | TVs and players | the internet, DNS, the media server |
| Gadgets | plugs, the vacuum, the printer | the internet, DNS |
| Guests | everybody else | the internet, DNS, casting to the TVs |
| Admin | the hypervisor, the switches, the UPS | next to nothing. You get in over the VPN |
| DNS | the two DNS servers | the resolvers outside |
| Servers | the Docker VM | what its apps need |
| Public | apps that people outside can open | the internet, nothing in the house |
| Files | the NAS, the backup server | updates |
| Storage | the NAS and the Docker VM | nothing. It has no router |

If your work laptop comes home with you, it gets one too.

### A rule belongs to the network where the connection starts

pfSense looks at a connection once, where it comes in, and lets the answers through by itself. What a TV may do stands on the TVs' network, not on the server's.

### Write down what a group needs, and block the rest with the log on

The log tells you what you forgot. Let the last rule allow and write down for two weeks, then turn it into a block.

### The storage network has no router

NFS believes whoever has the right address. So the NAS and the Docker VM share a network that nothing else is on and that no router knows. Nobody can even send a packet there. It's also faster, because it doesn't pass the firewall.

### Use the VLAN's number in its addresses

VLAN 120 is 192.168.120.0/24. You'll read logs at night.

## The firewall as a VM

### It needs two virtual switches

One holds the network card that goes to the house. The other has no card at all and is for the servers. The firewall has a leg in both, so two servers can talk without leaving the machine, and still have to pass a rule.

On ESXi, a port group with VLAN 4095 hands the firewall every VLAN of a switch through one network card, and pfSense makes an interface out of each. Every other VM gets a port group with exactly one VLAN.

### The internet's cable gets a card of its own

Then nothing else can sit on that wire by mistake.

### What you give up

A restart of the server takes the internet down for some minutes. And the hypervisor's own page sits behind a firewall that runs on it, so you need [a way in without it](the-server.md#keep-a-way-in-that-needs-none-of-the-vms).

## Building it without locking yourself out

1. Leave the old network as it is. The new firewall starts as one more device behind the router you have. Two routers in a row aren't pretty, but they work.
2. Make one new network, put one machine on it, and look from both sides whether the rules do what you meant.
3. Move one group at a time. Gadgets first, your own laptop last.
4. Move the admin network at the very end, and leave one port as it was until the new way in has worked for a week.
5. Never change the network you're connected through. Come in another way first.
6. Before each change, save the firewall's settings and start a timer that puts them back in ten minutes unless you stop it.
7. Change one thing, look, then the next. Ten changes at once can't be taken apart.

## Wi-Fi

### A few names, many networks

A name for each network fills the air and nobody knows which one to take. Two ways to get several networks out of one name:

- A password per network, called PPSK or private keys. It's simple, and it doesn't work with WPA3 or on 6 GHz.
- A list of devices. The access point asks a RADIUS server (FreeRADIUS) for each device and gets back a network's number. Whoever isn't on the list lands with the guests. Phones like to make up a new hardware address, so turn that off for your network.

The first one suits gadgets, the second one phones and laptops. More in the [UniFi notes](../notes/unifi.md#wi-fi).

## OPNsense instead of pfSense

They have the same roots, so everything above holds for both. I haven't run it. This is from [its documentation](https://docs.opnsense.org/).

| pfSense | OPNsense |
|---|---|
| Firewall, Rules: a tab per interface, floating ones apart | [Firewall, Rules](https://docs.opnsense.org/manual/firewall.html): floating first, then groups of interfaces, then the interface |
| alias of the type URL Table | [alias of the type URL Table (IPs)](https://docs.opnsense.org/manual/aliases.html), with a time for the refresh |
| NAT, Port Forward | [NAT, Destination NAT](https://docs.opnsense.org/manual/nat.html) |
| DNS Resolver with host and domain overrides | [Unbound DNS](https://docs.opnsense.org/manual/unbound.html) with overrides, forwarding, DNS over TLS, and blocklists built in |
| Limiters and queues | [Shaper](https://docs.opnsense.org/manual/shaping.html): pipes, queues and rules |
| Config History, the last 30 saves | [History](https://docs.opnsense.org/manual/backups.html) with a comparison, and a [plugin](https://docs.opnsense.org/manual/git-backup.html) that puts every change into git |
| boot environments | [Snapshots](https://docs.opnsense.org/manual/snapshots.html), with ZFS only |

It gets [two big updates a year and small ones about every two weeks](https://docs.opnsense.org/manual/updates.html). [As a VM](https://docs.opnsense.org/manual/virtuals.html) it wants the hardware offloading left off, and VMXNET3 cards on ESXi.
