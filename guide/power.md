# Power

A UPS on the server's USB port, PowerPanel in a VM of its own, and an order in which everything goes down.

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="img/power-phone-dark.svg">
  <source media="(max-width: 600px)" srcset="img/power-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="img/power-dark.svg">
  <img alt="When the power goes out, the battery takes over and nothing happens yet. With 8 minutes of battery left, Docker shuts down first, then the NAS and the backup server, then the firewall and DNS, and last the server itself. When the power comes back, everything starts in the opposite order." src="img/power.svg">
</picture>

## How it's put together

### Every VM is shut down by its own system

The host asks, the guest tools inside pass it on, and the VM closes its files like it does at any other shutdown. Without the tools, "shut down" is pulling its plug.

### First whoever uses something, then whoever provides it

Docker goes before the NAS, because its containers write there. The NAS goes before the firewall. The UPS software goes last, with the host.

### Start early enough for the slowest night

Measure how long a full shutdown takes, with everything running. Begin when the battery still has twice that. The estimate on the UPS changes with the load, so [look at it again after new hardware](../notes/ups.md#new-hardware-changes-what-minutes-left-means).

### The router, the switch and the access point need a battery too

Otherwise the first thing that goes is the way for the message that the power is gone.

### Let it come back by itself

In the server's BIOS, "After power loss" on "Power on". And think of a power cut that comes in two parts: when the second one hits, the battery is still empty. Some UPSes can wait with their output until they're charged again.

### Pull the plug once

Everything can look right and [shut down nothing](../notes/ups.md#pull-the-plug-once). Pick an evening, tell everybody, and pull it.

## NUT instead of PowerPanel

[Network UPS Tools](https://networkupstools.org/) is open source and knows hundreds of UPSes. On Proxmox VE or plain Debian it runs on the host itself, so there's no extra VM. I ran the files below in a throwaway container with a made-up UPS (NUT 2.8 on Debian 13, its `dummy-ups` driver) and let the power go twice. The only line I couldn't try is the one with the real driver.

`/etc/nut/nut.conf`: `MODE=netserver`

`/etc/nut/ups.conf`, where `nut-scanner -U` tells you what to write:

```
[home]
  driver = usbhid-ups
  port = auto
```

`/etc/nut/upsd.conf`: `LISTEN 127.0.0.1 3493`

`/etc/nut/upsd.users`:

```
[watch]
  password = made-up
  upsmon primary
```

`/etc/nut/upsmon.conf`:

```
MONITOR home@localhost 1 watch made-up primary
MINSUPPLIES 1
SHUTDOWNCMD "/sbin/shutdown -h now"
NOTIFYCMD /sbin/upssched
POLLFREQ 5
POLLFREQALERT 5
DEADTIME 15
FINALDELAY 5
POWERDOWNFLAG /run/nut/killpower
NOTIFYFLAG ONBATT SYSLOG+EXEC
NOTIFYFLAG ONLINE SYSLOG+EXEC
NOTIFYFLAG LOWBATT SYSLOG+EXEC
```

`/etc/nut/upssched.conf`, which starts a timer when the battery takes over and stops it when the power is back:

```
CMDSCRIPT /etc/nut/what-to-do.sh
PIPEFN /run/nut/upssched.pipe
LOCKFN /run/nut/upssched.lock
AT ONBATT * START-TIMER stop-everything 300
AT ONLINE * CANCEL-TIMER stop-everything
AT ONLINE * EXECUTE power-is-back
```

The last line looks like one too many. `CANCEL-TIMER` can run a command as well, but only if the timer has already run out.

`/etc/nut/what-to-do.sh`, which has to be executable:

```sh
#!/bin/sh
case "$1" in
  power-is-back) logger "the power is back, nothing stops" ;;
  stop-everything) logger "five minutes on battery, shutting down"; /sbin/upsmon -c fsd ;;
esac
```

With a short cut, the timer stopped and nothing else happened. With a long one, `upsmon` ran the shutdown command five seconds after the timer. It does the same by itself when the UPS reports a low battery.

### The order on Proxmox VE

When the host shuts down, it stops its guests by itself, in the reverse of their start order, and waits for each. So the order from [the server's page](the-server.md#the-vms) is all it needs, plus the guest agent in each VM.

### More than one machine

The others run `upsmon` as `secondary` and point to the first one, which has to listen on an address they can reach. They go down first, and the first one waits for them.
