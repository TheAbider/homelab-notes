# Docker

Seen with Docker 29 and Compose 5 on Debian 12.

## Networks and walls

### DOCKER-USER sees the destination after Docker has rewritten it

A container that calls one of the host's published ports is sent to the target container's address before the packet reaches your rule. So "drop everything to 10.0.0.0/8" doesn't match it, and the container reaches every published port on the host. Drop redirected connections by state (`-m conntrack --ctstate DNAT`), and test your rules from inside the container (`nsenter -t PID -n`), the host's published ports included.

### A rule on the original destination matches the replies too

`--ctorigdst` is the same for both directions of a connection. A rule written that way dropped the answers, so UDP worked and TCP didn't. Add `--ctdir ORIGINAL`.

### Published ports skip UFW, calls from containers to the host don't

Clients on the LAN come in through Docker's own rules and never meet UFW. A container that calls the host's LAN address lands in the host's INPUT chain, where UFW does count. A check that runs in a container can fail while every browser works, and the other way round.

### Close every published port except the ones on a list

This is for Docker's iptables rules, which it uses unless you tell it otherwise (`docker info` says `Firewall Backend: iptables`). With the [nftables ones](https://docs.docker.com/engine/network/firewall-nftables/), still experimental in Docker 29, nothing goes through DOCKER-USER. The same rules then belong in a table of your own.

This goes at the end of `/etc/ufw/after.rules`, with a line for each machine that needs a port. `ens192` is the network card, and `ctorigdstport` is the port as it was called, before Docker rewrote it.

```
*filter
:DOCKER-USER - [0:0]
-A DOCKER-USER -i ens192 -m conntrack --ctstate RELATED,ESTABLISHED -j RETURN
-A DOCKER-USER -s 192.0.2.10/32 -i ens192 -j RETURN
-A DOCKER-USER -s 192.0.2.20/32 -i ens192 -p tcp -m conntrack --ctorigdstport 3001 -j RETURN
-A DOCKER-USER -i ens192 -m limit --limit 10/min -j LOG --log-prefix "DOORS "
-A DOCKER-USER -i ens192 -j DROP
COMMIT
```

The second line empties the chain at every reload, so all of your own rules for DOCKER-USER belong in this block. It covers IPv4 only. A port that a container publishes tomorrow is closed from the start. Before you load it, set a timer that puts the old file back, and stop the timer once you've seen that you still get in.

### Containers on one bridge reach each other, whatever DOCKER-USER says

Traffic that stays on a bridge passes the DOCKER-USER rules only when `br_netfilter` is loaded, and Docker 29 doesn't load it any more. Two containers that mustn't meet need two networks. For the same reason conntrack shows nothing of their traffic. Count inside the container instead (`/proc/net/snmp`, `/proc/net/dev`).

### A container that may reach nothing can still look up any name

Docker answers on 127.0.0.11 and asks the host's DNS servers from the host itself, so your rules never see the question. Data can leave that way, one lookup at a time. Look for `host(...)` in the container's `/etc/resolv.conf`. Name the servers in the compose file, or use `dns: 127.0.0.1` for a container that needs no names.

### With two networks, only one of them carries the default route

My rules were written for one network's subnet, and the traffic left through the other. Pick the route with `gw_priority` in the compose file and test it from the container's own namespace.

### Interface names inside a container aren't in a fixed order

From the same kind of compose block one container got its VLAN as `eth0` and another as `eth1`. Don't tie an app's setting to an interface name.

### Asking for "the" address of a container glues two together

`{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}` prints both addresses without a space when there are two networks. A script of mine failed every five minutes for a day and a half because of it. Ask for one network by name: `{{(index .NetworkSettings.Networks "front").IPAddress}}`.

### ipvlan: the last link sets the mode for all

The kernel keeps mode and flags per parent adapter. A test link made with the default flags switches off VEPA for every container already on it, until the next container joins. In VEPA mode two containers on the same VLAN can't reach each other if the virtual switch doesn't send frames back to where they came from (VMware's doesn't), and Docker's DNS gives them exactly those addresses. Give them a second, internal bridge and a network alias that exists only there.

### A container keeps the DNS servers the host had when it started

After I moved the host to new DNS servers, 38 of 45 containers went on asking the old one. `docker inspect` doesn't show it. `docker cp NAME:/etc/resolv.conf - | tar -xO` does. A restart of the container fixes it.

## Mounts

### Replacing a file that's mounted by itself changes nothing in the container

A single-file mount sticks to the file's inode. Move a new file into place and the container goes on reading the old one. Write into the existing file: `cat new > file`.

### A container keeps the network share it started with

When an NFS share is mounted again on the host, every container that binds it stays on the old one or gets "Stale file handle" until it's restarted. `rslave` doesn't help, because the share is replaced at its own mount point. Compare what each container sees with what the host sees, and restart the ones that differ.

### Compose keeps the old folder when a bind turns into a tmpfs at the same place

An entry without a source looks like an anonymous volume to Compose, and it carries those over. The file said tmpfs, the container still had the old folder. `docker compose up -d --renew-anon-volumes NAME` starts clean. Read the mounts from the container, not from the file.

### To hide a folder of a share from a container, cover it with a tiny read-only tmpfs

```yaml
volumes:
  - /mnt/share:/data
  - {type: tmpfs, target: /data/private, read_only: true, tmpfs: {size: 4096, mode: 0555}}
```

A bind of an empty folder works too, but apps that list their disks then show it as one more disk.

### `--tmpfs` is noexec unless you say otherwise

A test in a container started with `--tmpfs /tmp` put fake programs there, and none of them would run. Use `--tmpfs /tmp:exec`, or leave `/tmp` to the container's own layer.

## Starting, stopping, updating

### `docker kill` counts as stopped by hand, whatever the signal

`docker kill -s HUP prometheus` reloaded it fine, and Docker noted a manual stop. After the next reboot `unless-stopped` left it down. Send the signal from inside: `docker exec prometheus kill -HUP 1`.

### After an engine upgrade a container can stay down

Twice, one container out of about 45 exited cleanly while the daemon went away and wasn't started again. List what ran before an upgrade and compare afterwards. Leave out containers started with `--rm`, or you'll wait for ones that simply finished (`HostConfig.AutoRemove`).

### `depends_on` counts for `docker compose up` only

At boot the daemon starts everything at once, in no order. If the order matters, stop the project from a systemd unit at shutdown and start it with `docker compose up -d --no-recreate --wait` at boot. Don't let a boot that was cut short overwrite the list of what should run.

### A container without a health check is "running" before it answers

One question right after the start called a good update broken. Ask a few times.

### `docker compose up -d NAME` may recreate the containers it depends on

That happens when an older Compose made them. One of mine didn't stop within its 30 seconds and was killed. Use `--no-deps`, and look first with `docker compose --dry-run up -d NAME`.

### A dry run says "Recreate" for everything Watchtower has updated

To find out whether a compose block really changed, compare `docker compose config --hash NAME` with the container's label `com.docker.compose.config-hash`.

### Watchtower (the nickfedor fork)

- It recreates every container that lists the updated one in `depends_on`, pinned or not.
- It drops per-network settings such as `gw_priority`. A container whose isolation hangs on them should update through Compose.
- By default it skips a container that's stopped at that moment. A job that runs at night and exits kept a six-month-old image until its service refused the old version.
- It doesn't retry a pull within a run, and its log doesn't say which container failed.

### `docker image prune -a` takes images that only short-lived containers use

At night nothing ran from it, so my converter's image was gone, and 167 files got marked as broken before anybody noticed. Give such an image a label and leave it out: `--filter 'label!=keep=yes'`. Have the job check for its image first, and treat Docker's own exit codes (125 to 127) as "Docker's fault", not "the file's fault".

### An image's ID changes with every build

Even if nothing in it changed. A weekly rebuild that compared IDs restarted the app every Sunday for nothing. Compare `RootFS.Layers` and `Config`.

### With the containerd image store, a running image loses its digest when the tag moves

`{{.RepoDigests}}` is empty after a newer image was pulled under the same tag, so an update check skips exactly the containers that are behind. In that store the image's ID is the index digest. Compare that as well.

## Shutdown with a network share

### Live-restore makes a reboot hang

It leaves the containers running when Docker stops, so the share can't be unmounted, the network goes first, and the shutdown waits for writes that can never finish. Mine took ten minutes, about half of it because of this. Switch live-restore off and order `docker.service` after the share's mount unit. With that and the unit from the next note a reboot took 67 seconds.

### Docker gives up on a container a few seconds after its stop time

Even while the container is still writing to the share. Give slow writers a longer `stop_grace_period`, and have a unit between Docker and the share that waits for what's left.

### On Debian 12, rpc.statd goes away early in the shutdown

Letting go of an NFS v3 mount ends with a call to it, so the share's last user then waits 90 seconds. Every shutdown of mine lost them. A drop-in for `rpc-statd.service` makes it stop after the mounts:

```ini
[Unit]
Before=remote-fs-pre.target

[Service]
ExecStop=/bin/sleep 3
```

The three seconds are for a program that lets go just after the unmount.

## GPU

### NVIDIA's CDI file is written after Docker has started the containers

`nvidia-cdi-refresh.service` runs late and `/var/run/cdi` is empty at every boot, so a container that asks for the GPU through a device request can't use it at boot. It falls back to the old hook, and a hardened kernel breaks that one (`bpf_jit_harden`, on the [Linux page](linux.md)). Write the file from a unit of your own before `docker.service`. After moving that file by hand, generate it again. Docker doesn't notice a file that was put back.

## The rest

### The socket proxy's switches are wider than they sound

With `CONTAINERS=1` and everything else at 0, the linuxserver image still allows every read under `/containers`. That includes `inspect`, which returns each container's whole environment with its passwords, and the attach websocket. Mount your own `haproxy.cfg` over `/templates/haproxy.cfg`, with the exact calls your app makes.

### A container that switches to another user loses the groups you added

`group_add: docker` never reached the app that dropped to PUID 1000. Give it a read-only socket proxy instead of the socket.

### A template prints nothing for a missing option

`docker network inspect -f '{{index .Options "parent"}}'` gives an empty string, not `<no value>`, so in a line of several fields the next one moves into its place. Write `{{with index .Options "parent"}}{{.}}{{else}}-{{end}}`.

### What a throwaway container prints lands in your logs

A log collector takes the output of `docker run --rm` too. Six containers that printed a hash per picture wrote 389,000 lines into Loki in 15 minutes. Use `--log-driver none` or write to a file.

### A name in `.env` can be in use although the compose file doesn't mention it

Compose reads some itself (`COMPOSE_PROJECT_NAME`), other lines of `.env` build on it, and so may your scripts. Compare the whole output of `docker compose config` before and after, and look for "variable is not set" as well.

### Moving a published port breaks scripts without a sound

Search for `localhost:PORT` and `127.0.0.1:PORT` first, and let every scheduled job tell you when it fails.
