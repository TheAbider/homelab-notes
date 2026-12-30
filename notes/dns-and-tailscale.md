# DNS and Tailscale

AdGuard Home on two Debian VMs, pfSense's resolver, and Tailscale for the way in.

## AdGuard Home

Two tools go with this part: [adguard-lists](../tools/adguard-lists) keeps the lists the same on every server, [adguard-updater](../tools/adguard-updater) does the updates.

### An allow rule without `^` at the end is a prefix

`@@||example.com` also allows `example.com.login-check.example`, so a phishing name gets past every list. Write `@@||example.com^`.

### A blocklist can list your own domain one day

A threat feed did it with mine. Every public name answered 0.0.0.0 at home, and every alert blamed the server. The sign is `ECONNREFUSED 0.0.0.0:443`. AdGuard's "Check the filtering" tells you which list. Allow the names you use one by one, not the whole domain.

### The rate limit counts a whole /24 together

A limit of 30 means 30 a second for all devices of a network together, and one page load asks three questions per name. A resolver that forwards for others gets one share for all of them. Set `ratelimit_subnet_len_ipv4: 32`, or turn the limit off inside the house.

### "Bypass" lists can block your VPN

HaGeZi's list against encrypted DNS, VPN and proxies includes `tailscale.com`. That would have cut my way in.

### adguardhome-sync needs HOME

It stops with "$HOME is not defined" in a systemd unit. `Environment=HOME=/root`.

### The query log is written in batches of about a thousand

A counter that reads the file sees nothing for minutes and then a lot at once.

## Two resolvers that point at each other

### A home domain can go around in circles

pfSense forwarded everything to AdGuard, and AdGuard sent the home domain back to pfSense. A name nobody knew went around until it timed out. Make the zone `static` on the one that owns it, so it says no at once.

### Private addresses are dropped on the way

See "Private addresses vanish from forwarded DNS answers" in [pfsense.md](pfsense.md).

## Testing DNS

- On a laptop where Tailscale overrides the DNS servers, `Resolve-DnsName -Server X` doesn't ask X. Tailscale's rule for all names catches it. `nslookup NAME X` does.
- `Resolve-DnsName` can also say that an `.arpa` name doesn't exist while the server answers it.
- Windows reports "no such host" for a name that exists without an address.
- `dig +short` prints a timeout as a line of text, so "the answer isn't empty" is true for a dead server. Leave out lines that start with `;`.

## Tailscale

### A route shows up for approval only while the machine offers it

Bring it up first, then approve. The approval stays when the route goes away and comes back.

### A client can stick to a relay the other side has left

The laptop lost everything behind one subnet router. The control server still showed that router as online, so the second one never took over. `tailscale down` and `up` with the same settings helped at once. `rebind` and `restun` didn't.

### One failed probe isn't an outage

Single pings and connects get lost now and then on the way through a subnet router. Count three in a row.

### Both ends behind the same router

If your laptop is on the house router's network and the subnet router sits behind another firewall in the same house, the traffic may go out to a relay and back. `tailscale ping` shows "via DERP".

### Without the subnet routes there's no way in when the cable drops

I had switched them off on the laptop so that a cable into the LAN would be used. When the cable's adapter failed, nothing at home answered until `tailscale set --accept-routes=true`.

### On a PiKVM the sign-in is gone after a restart

Its card is read-only, so Tailscale's state stays in memory. `rw`, change any Tailscale setting once, `ro`.

## "Nothing answers" can mean several things

A firewall in between, a blocked name, a machine that moved, or a machine that's gone. Silence proves something only next to a machine on the same network that does answer. With a wildcard name in your reverse proxy, compare with a name you made up.
