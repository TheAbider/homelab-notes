# pfSense

Seen on 2.8.1 and 2.9.0 CE, with pfSense running as a VM. Where a note depends on the version, it says so.

## Getting in, and not getting locked out

### sshguard blocks an address, and all of your remote sessions may share one

A few failed logins over SSH or in the GUI block the source address for both. If you come in through a Tailscale subnet router, every remote session arrives from that router's address, so one careless retry locks out everybody at once. Put the router on sshguard's pass list, and never retry a failed login before you know why it failed.

### config.xml is readable by every account with a shell, and it's full of secrets

Password hashes, private keys, pre-shared keys. Parse it on the box and take away only what you need. Don't copy the file off to look at it at home.

### Only the last 30 saves are kept

Every Save on a page is one, before Apply too. One evening of adding rules by hand pushed the whole afternoon out of Config History. Download a backup before a long session.

### Don't power off a virtual pfSense from somewhere else

If your way in goes through its WAN, nothing can switch it on again. A reboot comes back by itself, a shutdown doesn't. On 2.9.0 a reboot takes the internet away for about 40 seconds.

### pfSense doesn't answer a ping on its WAN

Unless you add a rule for it. On the WAN side, look for its ARP entry instead.

## Running PHP from Diagnostics > Command Prompt

### A snippet that reloads the filter has to load three more files

The page loads `config.inc` and `functions.inc` only. `filter_configure_sync()` also needs `shaper.inc`, `ipsec.inc` and `vpn.inc`. Without them it dies with "Call to undefined function" after `write_config()` has already saved, so the config holds the change and pf doesn't.

### An alias you add isn't there yet for the same request

pfSense builds its alias table when a request starts. Add a port alias and load the filter in one request, and every rule that names the alias is left out. `config.xml` looks right, `pfctl` is happy, and the only sign is a notice. Call `alias_make_table()` after adding aliases and before `filter_configure_sync()`, and check what pf really loaded.

### `$g` and `$config` at the top level are pfSense's own

A snippet that used `$g` for its own purposes broke every pfSense function that reads it, `write_config()` included, and nothing was printed. Put your code in a function, or use other names.

### An uncaught error shows the arguments, and may be sent to you as a message

The page runs PHP with `zend.exception_ignore_args=0`, so a stack trace holds the first 15 characters of each argument. pfSense files the crash as a notice, and notices go to your email or Telegram. Keep secrets out of function arguments, catch every `\Throwable` at the top, and print only the message.

### `write_config()` reads the file back, so an emptied list is no longer an empty list

The XML has nothing for an empty list. A section whose only list you emptied comes back as `''` after the save. A check that compares what it saved with what it reads has to treat `''`, `[]` and nothing at all as the same.

### Return values that aren't what you'd guess

`system_syslogd_start()` returns a process number, never 0, and 1 only when it can't write its configuration. `notify_via_telegram()` returns nothing when it sent the message and the error's text when it failed, but it also returns nothing when Telegram is switched off. `/etc/rc.reboot` returns at once on 2.9.0 while the reboot is still on its way.

### A script pasted into the box gets Windows line ends

The browser turns every line end of a form into CR LF. Use the page's Upload File instead, which leaves the file alone in `/tmp`, and compare checksums.

### A snippet can't see who sent it

It runs with the command line PHP, so `$_SERVER['REMOTE_ADDR']` is empty. If you need to know which way you came in, look for your own session in pf's states.

## Reading the loaded rules with pfctl

### How a rule looks once it's loaded

- A rule with protocol "TCP/UDP" is two lines, one for each.
- The description is `label "descr=..."`. Anything over 57 characters is cut to 54 and `...`.
- A range from 2500 to 3300 is printed as `port 2499 >< 3301`.
- A port is printed by its service name, so 80 is `http` and 853 is `domain-s`.
- A port alias turns into one line per entry.
- `rdr pass` in `/tmp/rules.debug` is printed as `rdr` by `pfctl -sn`.
- `ridentifier` comes last, with nothing after it, so a search for `ridentifier N ` with a trailing space finds nothing.

### "Max states" counts for each of those lines

One forward for six port ranges, TCP and UDP, is 12 lines. Its limit of 100,000 allowed 1.2 million states, more than the firewall can hold. Look at `pfctl -sr`, not only at the form.

### Two interfaces can have rules with the same description

Match the device as well (`on vmx0.20`), or you'll count a rule of another interface as the one you removed.

### An alias's table exists only while a loaded rule names it

`pfctl -t NAME -T show` says "Table does not exist" for an alias that no rule or port forward uses. That isn't a fault. An alias that contains another alias shows up in `/tmp/rules.debug` with its contents filled in.

### pf loads lines of its own

For every enabled interface there are scrub and antispoof lines ahead of your rules, two antispoof lines per address. Count only lines with `label "tags=user_rule"` when you want to know whether your own rules changed.

### "Interface address" is the first address only, "interface net" is all of them

A rule for "LAN address" doesn't cover an IP alias on that interface. The interface's network table does take in the alias's subnet, so a host there passes the "LAN net" rules. `pfctl -t LAN__NETWORK -T test ADDRESS` tells you what pf thinks.

## Rules that don't do what they seem to

### A quick pass that loads first wins over a floating match rule

A match rule only marks. If a quick pass rule comes before it, the packet never reaches it, its queues never apply, and nothing says so.

### A match rule on an inside interface never sees a connection that started on the WAN

Only the first packet of a state meets the rules, and pf keeps one state per interface. A connection opened from outside through a port forward got its first state on the WAN. To shape it, mark it there, with the two pipes swapped.

### Removing a limiter stalls the connections that still use it

A state keeps the queue number it started with. Changing the rate of a limiter is harmless, taking it out isn't. I read that in FreeBSD's source and haven't tried it.

### Two subnets on one wire: small things work, big ones break

If a host answers directly while the question came through pfSense, pf sees one half of the connection. An SSH command and its answer pass. A copy of 530 KB was reset after 20 seconds. If you're moving a machine from one subnet to the other, do it in one go.

### An allowlist that ends in "block the rest" can block the question before the connection

Guests were allowed to reach the TV's casting ports, every check passed, and still no guest could have found a TV. A phone asks for it by mDNS first (UDP 5353 to 224.0.0.251), and that fell into the last rule without a log line. Follow one whole conversation through the rules, starting with the first packet.

### Multicast that pfSense itself sends on the WAN goes to the gateway only

The built-in rule for its own traffic sends everything outside the WAN's subnet to the gateway, multicast included. An mDNS question on a WAN that is really your home network needs a floating rule: out, quick, with "Disable reply-to" set.

### Before you switch off a rule that allows everything, let it log for a while

It showed uses nobody had written down: a second time source, a controller's own remote access, pings. Give each its own rule first. Nothing broke that way.

### The end of a cut connection looks like blocked traffic

After a machine restarts, the last packets of its old connections arrive without a state and get dropped. An alert on dropped packets should count new connections only, a lone SYN, and pings.

### A list of networks to stay away from, tested from inside

The Spamhaus Project gives away a [list of networks that belong to criminals](https://www.spamhaus.org/blocklists/do-not-route-or-peer/). A script writes it to a web server in the house, one network per line, a URL table alias fetches it once a day, and a floating rule rejects and logs everything that goes there. Reject, so a program hears "no" at once and doesn't hang. I put 192.0.2.66 on my copy, an address that's reserved for examples. If a connection to it is refused at once, the rule works.

### A port forward can't overlap another one

"Everything except these ports" works as one forward with a port alias of several ranges that leaves the gaps open.

## Services

### syslogd dies at a log rotation after the receiver refused one message (2.8.1)

If the machine that takes the logs is up but its collector isn't listening, it answers with "port unreachable". pfSense stops forwarding, and at the next rotation syslogd exits without a word. Local logging is gone too. `kill -HUP` is what kills it, so restart it fully: Status > System Logs > Settings > Save. The Service Watchdog package can watch it. Better still, keep the receiver from ever sending that refusal. Fixed in 2.9.0 (Netgate #16362). Have an alert for "no logs from the firewall" either way.

### SNMP listens on nothing without a bind address (2.9.0)

With no bind interface chosen, which is the default, the agent starts and opens no port. Choose one, then look with `sockstat -4 -l -p 161`.

### FreeBSD's storage table over SNMP is mostly kernel memory

`hrStorageTable` had 743 rows, about 730 of them memory zones named `MALLOC:` and `UMA:`. Drop those in your collector.

### Private addresses vanish from forwarded DNS answers

That's the DNS rebinding protection. If your resolver forwards to another one that answers with 10.x or 192.168.x addresses, those arrive empty. Host overrides aren't filtered. For the rest, put this into the resolver's custom options:

```
server:
private-domain: "example.org"
```

### The resolver asks its forwarders from its outgoing interface

Not from the address that faces them. A firewall rule or an exemption for "pfSense" on the other side has to name that address.

### Kea ignores custom DHCP options (2.9.0)

The page still takes and saves "Additional BOOTP/DHCP Options", but the code that wrote them into the configuration is commented out for Kea. Option 43 for UniFi can't be served this way. Let the devices find the controller through the DNS name `unifi`.

### Kea's leases are in `/var/db/kea/dhcp4.leases` (2.9.0)

A file of the same name in `/var/lib/kea` is old and reads as if nobody had a lease. `/usr/local/etc/kea/kea-dhcp4.conf` names the right one.

### An hourly `arp -d -a` also deletes your static ARP entries

I had it as a workaround for a flaky WAN. It took the entries of the DHCP mappings with it, and pfSense only makes those again when an interface or a scope is saved. Clear one interface instead: `arp -d -i vmx0 -a`.

### Telegram messages make a sound

I found no setting for silent ones. A one-line patch in `/etc/inc/notices.inc` does it (`disable_notification`), and every upgrade replaces that file.

### sshguard isn't a process called sshguard

It's a shell script, so `pgrep -x sshguard` never finds it. Look for `sshg-blocker`.

### pfSense's own name points to the LAN address

When LAN gets another address, the name follows.

### The traffic graphs stay flat after a VLAN got another tag

They go by device name (`vmx0.20`), and editing the VLAN doesn't tell them. `enable_rrd_graphing()` writes them anew. Until it runs, the graph shows nothing.
