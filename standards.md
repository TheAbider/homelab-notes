# What a machine has to meet before I call it ready

It's a checklist, not a theory. A host or a service isn't ready until every line holds and I've seen it hold, not just set it up. [baseline-check](tools/baseline-check) reads most of the Linux part and prints PASS, WARN or FAIL for each item. A WARN is fine only with a reason written down.

## Linux hosts

| Item | What | Why |
|---|---|---|
| `ssh.keys-only` | No password and no keyboard-interactive login | Nothing to guess |
| `ssh.no-root` | No root login | Every action has a name on it |
| `ssh.who` | `AllowUsers` names the account and the networks it may come from | A stolen key still needs the right network |
| `ssh.no-forwarding` | `DisableForwarding yes` | A login can't become a tunnel into the rest of the house |
| `accounts.root` | root has no password | One shared password less |
| `firewall` | Closed for incoming by default, only listed ports open | One place to see what a host shows |
| `firewall.docker` | Published ports filtered in `DOCKER-USER` | Docker goes around UFW |
| `fail2ban` | A jail for sshd that reads the journal, with your own way in on the ignore list | One ban on your VPN router's address locks you out |
| `kernel.sysctl` | See below | |
| `apparmor` | On | The distribution's limits stay in place |
| `updates.auto`, `.lists`, `.ran` | Security and stable updates daily, proven by the job's own stamps | "On" can mean that nothing gets installed for months |
| `updates.reboot` | A restart at a quiet time when an update needs one | New kernels that never run don't help |
| `updates.restart` | needrestart restarts services by itself | Patched libraries count right away |
| `updates.outside-apt` | Everything installed another way has its own updater | apt only updates what apt installed |
| `reboot.pending` | No restart waiting | |
| `time` | Clock synchronized | Logs and certificates need it |
| `metrics` | Node exporter, with updates and restarts in it | You see it before it's a problem |
| `logs` | The machine's own journal goes to the central store, with an alert when it goes quiet | |

An updater for something outside apt checks a signature or a checksum, keeps the old version, and puts it back if the new one fails. Here's [mine for AdGuard Home](tools/adguard-updater).

Two machines that do the same job never restart in the same night, and each one checks that the other answers before it goes down.

### Kernel settings

`kptr_restrict 2`, `dmesg_restrict 1`, `yama.ptrace_scope 1`, `panic 10`, `protected_regular 2`, `suid_dumpable 0`, `unprivileged_bpf_disabled 1`, `bpf_jit_harden 2`, `rp_filter 1`, no redirects, no source routing, log martians.

Exceptions I had to learn about:

- Docker hosts and VPN routers need `rp_filter 2` (loose), or their routing breaks. The larger of the "all" and the interface value counts.
- With the NVIDIA container toolkit, `bpf_jit_harden` has to be 1. With 2, the toolkit's old hook fails and a container with the graphics card doesn't start.

## Windows servers

- Block rules for everybody but the machines that need it. In Windows Firewall, block wins over allow, and every setup adds allow rules of its own.
- LLMNR, NetBIOS and the search for a web proxy off.
- SMB 1, SSL, TLS 1.0 and 1.1 off. Its own shares signed and encrypted.
- Remote Desktop and WinRM off, if nobody uses them.
- Defender with tamper protection, UAC and LSA protection on.
- One administrator, no guest.
- A script that checks all of it every day, because updates put things back.

## Hypervisor, firewall, NAS

They don't take agents, so:

- Patches are tracked and go in at a planned time.
- Their admin pages are never on the internet, and only on a network of their own at home.
- Their log goes to the central store, with an alert when it goes quiet.
- Metrics over SNMP or whatever they offer.
- Their own alerts arrive where I look. I've sent a test.
- Their settings are exported into the backup.

## Services

A service is done when it has all eight:

1. The right way in: at home by name, from outside only if somebody needs it.
2. A check that it does its job, not only that the port answers.
3. A tile on the dashboard.
4. Metrics.
5. Its log in the central store.
6. Alerts that say what and for how long.
7. A backup, and a known way it gets updates.
8. A page about it.

## How changes are made

1. The repository is right, and what runs has to match it. Compare checksums.
2. Save every file a change touches, on that machine, before the change.
3. Try it on a copy when it's a database or a big config. Use the program's own check: `docker compose config`, `caddy validate`, `promtool check config`, `sshd -t`, `visudo -c`.
4. Firewall changes over SSH get a dead man's switch: a timer that puts the old rules back unless a new login works.
5. Secrets never on a command line, in a repository or in a chat. They go through stdin.
6. Look at it from the other end: it works, its alert arrives, and it comes back after a restart.
7. Trust a test only after it has failed for a broken version. See [testing](notes/testing.md).
8. Check by name, not by count.
9. Deletions wait for a yes to the exact list.
10. Write it down in the same go.

## Alerts

Quiet messages for things that can wait until morning, a loud one only for what can't. Every new alert gets forced once to see that it arrives. A few rules watch the machinery itself: updates waiting for three days, lists that weren't refreshed, a restart pending for four days, a log source gone quiet, a file of numbers that got old.
