# DNS

Two small Debian VMs with AdGuard Home and Unbound. Every device in the house asks them.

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
  dev["Every device in the house"] --> a["DNS server 1"]
  dev --> b["DNS server 2,<br/>the same again"]
  a --> rules["Blocklists<br/>and our own names"]
  rules -->|"names of<br/>the house"| fw["Firewall"]
  rules -->|"the rest, encrypted,<br/>both at once"| out["Quad9 and<br/>Cloudflare"]
  rules -->|"only when both<br/>are silent"| ub["Unbound,<br/>the spare"]
  ub --> root["The internet's own<br/>name servers"]
```

## How it's put together

### Two of them, because one has to restart now and then

They sit on different SSDs, update on different days, and never restart in the same night. Before one goes down it checks that the other one answers. DHCP gives both addresses to every device.

### Both have to know the same

A device takes whichever answers first, so a name that only one of them knows works half of the time. Either copy the settings from one to the other ([adguardhome-sync](https://github.com/bakito/adguardhome-sync), or [nebula-sync](https://github.com/lovelaze/nebula-sync) for Pi-hole), or build both from one file and check that they're equal ([my way](../tools/adguard-lists)).

### Two companies outside, asked at the same time

The quicker answer counts, and if one of them has a bad day nobody notices. Both connections are encrypted, so your provider doesn't read along.

### One owner for the names of the house

The firewall hands out the addresses, so it knows the names. Both DNS servers send `home.arpa` and the reverse lookups to it, and it answers those itself. If it passed unknown ones on to the DNS servers, a question could [go around in circles](../notes/dns-and-tailscale.md#two-resolvers-that-point-at-each-other).

### One wildcard name for all apps

`*.lab.example.com` points to the reverse proxy, and that sorts by name. A new app needs no new DNS entry. Use a domain you own: then the proxy can get a real certificate for it through your DNS provider, and no browser complains, although nothing of it is reachable from outside.

### Rules per network, not per device

Guests can get protection from malware and nothing else, gadgets a stricter list than you. A network's address range is one entry, while devices come and go.

### Nobody else gets to answer

Some devices bring their own DNS server. The firewall sends every question on port 53 to yours, and blocks the well-known addresses for encrypted DNS.

## AdGuard Home

These are the lines of `AdGuardHome.yaml` that do all of the above, with made-up addresses. I ran them in a throwaway container with version 1.0.

```yaml
dns:
  upstream_dns:
    - https://dns.quad9.net/dns-query
    - https://security.cloudflare-dns.com/dns-query
    - '[/home.arpa/2.0.192.in-addr.arpa/]192.0.2.1'
  upstream_mode: parallel
  bootstrap_dns: [9.9.9.9, 1.1.1.2]
  fallback_dns: ['127.0.0.1:5335']
  upstream_timeout: 1s
  use_private_ptr_resolvers: true
  local_ptr_upstreams: [192.0.2.1]
  ratelimit: 0
filtering:
  rewrites_enabled: true
  rewrites:
    - domain: '*.lab.example.com'
      answer: 192.0.2.20
      enabled: true
clients:
  persistent:
    - name: guests
      ids: [198.51.100.0/24]
      use_global_settings: false
      filtering_enabled: false
      safebrowsing_enabled: true
```

And Unbound beside it, which asks the internet's own name servers and needs nobody else:

```
server:
    interface: 127.0.0.1
    port: 5335
    access-control: 127.0.0.0/8 allow
    prefetch: yes
```

### Take both upstreams away and see how long the spare takes

I'd never done it, and with the default limit of ten seconds each new name took 10 to 30 seconds. A phone gives up long before that. With `upstream_timeout: 1s` it was one to three.

## Pi-hole instead

Everything above works with it too. I ran two of them side by side with this file, from the image of December 2026 (Pi-hole 6).

```yaml
services:
  unbound:
    build:
      dockerfile_inline: |
        FROM alpine:3
        RUN apk add --no-cache unbound ca-certificates
        CMD ["unbound", "-d", "-c", "/etc/unbound/home.conf"]
    configs: [{source: unbound, target: /etc/unbound/home.conf}]
    networks: {dns: {ipv4_address: 172.28.0.2}}
    restart: unless-stopped

  pihole:
    image: pihole/pihole:2026.12.0
    hostname: dns1
    environment:
      TZ: America/New_York
      FTLCONF_webserver_api_password: ${PIHOLE_PASSWORD:?set it in .env}
      FTLCONF_dns_upstreams: 172.28.0.2#5335
      FTLCONF_dns_listeningMode: ALL
      FTLCONF_dns_revServers: "true,192.0.2.0/24,192.0.2.1#53,home.arpa"
      FTLCONF_misc_dnsmasq_lines: "address=/lab.example.com/192.0.2.20"
      FTLCONF_dns_rateLimit_count: "0"
      FTLCONF_dns_rateLimit_interval: "0"
    ports: ["53:53/tcp", "53:53/udp", "8053:80/tcp"]
    volumes: [pihole:/etc/pihole]
    networks: {dns: {ipv4_address: 172.28.0.3}}
    depends_on: [unbound]
    restart: unless-stopped

configs:
  unbound:
    content: |
      server:
        interface: 0.0.0.0
        port: 5335
        access-control: 172.28.0.0/24 allow
        do-ip6: no
        prefetch: yes
        tls-cert-bundle: /etc/ssl/certs/ca-certificates.crt
      forward-zone:
        name: "."
        forward-tls-upstream: yes
        forward-addr: 9.9.9.9@853#dns.quad9.net
        forward-addr: 1.1.1.2@853#security.cloudflare-dns.com

networks:
  dns:
    ipam: {config: [{subnet: 172.28.0.0/24}]}
volumes:
  pihole:
```

### What's different from AdGuard Home

- Pi-hole speaks plain DNS only. For encrypted questions it needs something beside it, here Unbound. When one of its two companies went silent in my test, the first question took six seconds, and from then on Unbound asked the other one.
- A wildcard name can only be set in the file or as an environment variable, not on the page. That's the `misc_dnsmasq_lines` line.
- A setting that comes from an environment variable can't be changed on the page.
- A second upstream isn't a spare. With the first one silent, Pi-hole gave no answer at all, ten seconds for each name. `all-servers` changes that: it asks every upstream each time and takes the first answer. So for a spare like AdGuard Home's, run a second Unbound without the `forward-zone`, which asks the internet's own name servers, add it to the upstreams, and write `address=/lab.example.com/192.0.2.20;all-servers`. The price is that every question also leaves the house unencrypted.
- `forward-first: yes` in Unbound looks like a spare too. With both companies silent, my test got no answer for more than three minutes.
- It answers a device at most 1,000 times a minute. If your firewall asks for a whole network, that's soon used up. The two `rateLimit` lines turn it off.

### Blocklists

On the page under Lists, or from a script. The first call signs in, the second one adds a list, and `pihole -g` loads it:

```bash
sid=$(curl -s http://localhost:8053/api/auth -d "{\"password\":\"$PIHOLE_PASSWORD\"}" | jq -r .session.sid)
curl -s "http://localhost:8053/api/lists?type=block" -H "sid: $sid" \
  -d '{"address":"https://cdn.jsdelivr.net/gh/hagezi/dns-blocklists@latest/adblock/pro.txt","enabled":true,"groups":[0]}'
docker compose exec pihole pihole -g
```

### Rules for one network

Make a group, enter the network as a client (`198.51.100.0/24`), take that client out of the default group, and check the new group at the lists that should count for it. A list that isn't in the group doesn't exist for that network. My pretend guests got `doubleclick.net`, everybody else didn't.

### Never block your own names

One day a list has your domain. Allow it as a regular expression, `(\.|^)lab\.example\.com$`. An allowed name counts for exactly that name: with `doubleclick.net` allowed, `ad.doubleclick.net` stayed blocked.

### The second one

The same file on the other machine, with `hostname: dns2`. Then copy lists, groups and settings over once a night:

```bash
docker run --rm -e PRIMARY="http://192.0.2.11:8053|$PIHOLE_PASSWORD" \
  -e REPLICAS="http://192.0.2.12:8053|$PIHOLE_PASSWORD" \
  -e FULL_SYNC=true -e RUN_GRAVITY=true ghcr.io/lovelaze/nebula-sync:v0.11.3
```

It took a second, and for a few more the second one didn't answer while it loaded its lists. Afterwards both gave the same answers, and with the first one switched off the second went on alone.
