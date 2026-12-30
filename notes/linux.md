# Linux servers, SSH and shell scripts

Debian 12 and 13, Ubuntu 24.04. NVIDIA's driver is at the end.

## SSH

### `pkill -f` and `pgrep -f` over SSH find the shell that runs them

The remote shell's own command line holds the pattern. `pkill -f` ends your session, and `while pgrep -f NAME; do sleep 20; done` never ends. One of mine waited all night for a job that had finished in the early afternoon. List first and `kill` by number, or wait on the number with `kill -0`.

### Stopping the ssh client doesn't stop the command

Without a terminal, the remote command goes on after the client is gone. Put `timeout` in front of every long remote search, and look for leftovers after you stop one.

### A dead connection can stay open on the server for two hours

The close never arrived, and a job that waits until nobody is signed in would have waited that long too. `ClientAliveInterval 300` and `ClientAliveCountMax 2` end it within ten minutes.

### `who` doesn't list most logins

Only sessions with a terminal. `ssh host command`, scp, rsync and a tmux left behind don't show. Count with `loginctl list-sessions`.

### With forwarding switched off, relay through a plain session

`ssh -J` needs forwarding on the jump host. This doesn't: `ssh -o ProxyCommand="ssh JUMP nc -q 0 %h %p" HOST`. Keep the `-q 0`. Without it, the traditional netcat doesn't quit when its input closes, and forgotten relays kept sessions open for days.

### After a host's address changes, known_hosts has the old one

`ssh -o HostKeyAlias=OLD-ADDRESS ...` checks the same key under its old name until you've sorted it out.

### Reading several values from one stdin: `read -r`, never `head -n 1`

On a pipe `head` takes a whole buffer and throws the rest away, so the second value is gone.

### Try sudo's password on its own first

`sudo -S` reads no password while the login is still cached. Pipe a password together with data into `sudo -S sh -c 'cat > file'`, and the password ends up in the file. Do `sudo -S -v` with the password alone, then use `sudo -n` for the rest.

## Shell scripts

### Checks that pass when they shouldn't

- `! grep -q PATTERN FILE` passes when the file is missing. Count instead: `[ "$(grep -c PATTERN FILE)" = 0 ]`.
- `systemctl is-active a b c` succeeds when any one of them is active.
- `if cmd | tail -3; then` tests `tail`.
- A test helper called as `ok "name ($(cmd))" $?` gets the wrong result, because the `$(...)` in the name sets `$?` anew.
- A guard that can't read its answer must not mean "all clear". Mine asked an address that had moved, got nothing, and went ahead.

### Under `pipefail`, `| grep -q` and `| head` can turn success into failure

They stop reading at the first match, the command in front dies of the closed pipe, and the line as a whole fails. Not every time, which makes it worse. `lsmod | grep -q nvidia` said "not loaded" for a loaded module. Write to a variable or a file first, or use `sed -n 1,2p`.

### Don't call a variable LINES or COLUMNS

Bash overwrites both with the terminal's size after each external command. It works in every test whose output goes to a pipe and fails in a real terminal.

### In `sh`, a function's variables are global

A helper that sets `text` overwrites the caller's `text`.

### `timeout` runs programs, not shell functions

`timeout 200 dc stop` with `dc` as a function runs nothing. Put the command in an array.

### A deploy has to stop when its backup fails

One went on without it. I got the old file back only because the new one contained it.

### A dead man's switch and a second run

If a first run left its "put it back in five minutes" timer armed, a second run says "nothing to do", and then the timer undoes the change. Refuse to start while a timer is pending. A timer from `systemd-run` also doesn't survive a reboot, so a revert that has to work after one needs a real unit.

### Read a child's output while it runs

A process whose stderr goes into a pipe stops as soon as the pipe is full, about 64 KB. Reading it only after the process has ended waits forever. Use `communicate()` or a thread.

## systemd and cron

### Without capabilities, root is a user like any other

A unit with an empty `CapabilityBoundingSet=` can't open a folder that belongs to somebody else and isn't open to all. The script worked with sudo and failed at every run of its timer, for five hours. `SupplementaryGroups=` gives it the one group it needs. Try a new unit with `systemctl start`, not only the script by hand, and look at `systemctl --failed` when you're done.

### `$` in an Exec line belongs to systemd

A shell's `$(...)` in there has to be written `$$(...)`. Also, `HOME` isn't set in a unit without `User=`, and some programs stop without it.

### cron throws output away when no mail program is installed

A traceback, an error, everything. Send it somewhere: `2>&1 | logger -t cron-NAME`. And `a && b >> log 2>&1` redirects only `b`.

### `/dev/shm` loses your files when your last session ends, `/tmp` at boot

The first is logind's `RemoveIPC`, the second Debian 12's tmpfiles rule. Don't leave a script there that you'll need after a restart.

### Test an ordering change before you install it

Put the new unit files into `/tmp/try`. `SYSTEMD_UNIT_PATH=/tmp/try: systemd-analyze verify default.target` then reports a loop, if there is one. Make one on purpose first and see that it's found.

## Updates

### "Unattended upgrades: on" can mean that nothing gets installed

On two machines `apt-get update` hung for months and held apt's lock. The package lists were old, so there was nothing to upgrade and everything looked fine. Check when it last ran (`ls -l /var/lib/apt/periodic/`), and give `apt-daily.service` a `TimeoutStartSec`.

### A dry run writes into apt's history as if it had installed something

`unattended-upgrade --dry-run` put a new kernel into `/var/log/apt/history.log` that was never there. `dpkg-query -W` and `/var/log/dpkg.log` tell the truth.

### Watch the first hour of a new kernel

One Debian 12 kernel (6.1.0-55) passed every check after the restart and hung the disk 20 minutes later. Debian replaced it within two days. `grub-reboot ENTRY` starts a kernel just once, so a reset goes back to the old one (not with `/boot` on LVM or RAID, where GRUB can't clear its mark). `sync; echo 1 > /proc/sys/vm/drop_caches` brought the fault on at once.

### needrestart would restart Docker, and all containers with it

Leave `docker` and `containerd` out of its automatic restarts.

### Pin a signing key by counting the keys first

A check that reads the first fingerprint accepts a file with a second key behind it, and apt trusts every key in the file. Require exactly one `pub:` and no `sec:` from `gpg --show-keys --with-colons`, and then compare the fingerprint.

## Firewall and kernel settings

### Reloading `/etc/nftables.conf` can cut Tailscale off

Debian's file starts with `flush ruleset`. That also removes the tables Tailscale has made for itself, and your way in may be one of them. Insert the rule live, put the same line into the file, and check the file with `nft -c -f`.

### A UFW rule "from the LAN" means nothing next to one from anywhere

The wide one lets everybody in, whatever the narrow one says. Read `ufw status numbered` line by line. An installer may add its own rules at every update.

### UFW stores comments in hex

Searching `/etc/ufw/user.rules` for a comment finds nothing. A delete without the comment works, one with a different comment doesn't.

### UFW has a sysctl file of its own

It's loaded after the system's and switches `log_martians` off again.

### Kernel settings that don't stay, or don't count

- Reverse path filtering in effect is the larger of `all` and the interface's own value, and systemd sets every interface to 2. Set the interface too. Docker hosts and Tailscale routers need 2.
- Ubuntu's apport sets `fs.suid_dumpable` back to 2 at every boot.
- `sysctl -p` fails on keys the kernel doesn't have, IPv6 for example.
- `net.core.bpf_jit_harden = 2` stops the old NVIDIA container hook from working. 1 is fine.

### fail2ban ignores nobody until you say so

If all remote sessions come through one router, one ban locks everybody out. Put your ways in on `ignoreip`.

### A firewall on another host may know you by your address

Before you move a machine to a new address, read the rules on both ends. And make a list of what calls the old address from places a search won't show you, such as token files with a URL in them.

## Networking

### With two addresses on one adapter, UDP answers come from the one the route picks

TCP keeps the address it was asked on, UDP may not. SNMP timed out while everything over TCP worked.

### An adapter that's disconnected but keeps its address still owns its subnet

Linux went on sending answers for that subnet into the dead link. Take the address off first.

### timesyncd's `FallbackNTP=` isn't a second server

It's used only when there's no other. List both in `NTP=`. After a change of server, `NTPSynchronized=yes` is left over from the old one, so wait for an answer (`timedatectl timesync-status`, Packet count).

### VMware Tools and an NTP client both set the clock

Where NTP runs: `vmware-toolbox-cmd timesync disable`.

### `dig +short` prints its errors as if they were answers

And BusyBox's `nslookup` prints an empty answer as nothing at all under "Non-authoritative answer:". `drill` wants its options before the name.

## Installing Debian without a screen

### A `\n` in a preseed value becomes a real line break

The command was cut in half and never ran. Keep backslashes out and ship the steps as a script.

### `in-target` has a `/run` of its own

`sshd -t` failed on a missing `/run/sshd` that I had made in `/target/run`. Make it in the same call.

### On a VM, a package for real hardware can leave a failed unit behind

`prometheus-node-exporter-collectors` pulls in `openipmi`, which fails at every boot of a VM. Disable it there.

## NVIDIA's driver

### Between installing a driver and loading it, no GPU container can start

The libraries are newer than the module in the kernel: "Driver/library version mismatch". Running containers go on, a restarted one fails. Reload or reboot right after the install.

### From Debian's packages to NVIDIA's own takes more than one step

The change stopped on a file diversion for `libGL.so.1`. `update-alternatives --remove-all glx` cleared it. Name every package to remove. A pattern such as `glx|libnv` also catches `libglx0` and `libnvme1`.
