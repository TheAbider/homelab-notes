# baseline-check

Looks at a Debian or Ubuntu server and says what's missing from [my list](../../standards.md). It changes nothing.

```sh
ssh HOST 'sudo bash -s' < baseline_check.sh
```

```
PASS ssh.keys-only        password and keyboard-interactive logins are off
PASS firewall             UFW: deny (incoming), allow (outgoing), deny (routed), 9 rules
WARN firewall.docker      14 published around the firewall, and DOCKER-USER lets everything through
FAIL updates.ran          updates installed by the daily job: 37 day(s) ago
...
== 1 FAIL, 1 WARN
```

It covers SSH, root's password, the firewall (published Docker ports too), fail2ban, kernel settings, AppArmor, automatic updates and whether they really ran, a restart that's waiting, the clock, metrics and logs. At the end it lists the ports that other machines can reach. The exit status is the number of FAILs.

Some items need to know your place:

```sh
ssh HOST 'sudo LOG_HOST=192.0.2.20 SKIP="metrics apparmor" bash -s' < baseline_check.sh
```

`LOG_HOST` is your syslog receiver, `REBOOT_TIMERS` names timers of yours that restart the machine after an update, and `SKIP` leaves items out.

[90-hardening.conf](90-hardening.conf) has the kernel settings it asks for. Read the three comments in it before you copy it.

## Limits

- It reads the settings. It doesn't try to get in.
- For the published ports of Docker it only sees whether DOCKER-USER turns anything away, not whether your rules are the right ones. Test those from another machine.
- UFW's own `/etc/ufw/sysctl.conf` is loaded after yours and switches `log_martians` off again. Ubuntu's apport sets `fs.suid_dumpable` to 2 when it starts. If one of the two shows up as a WARN after you've set it, that's why.

## For developers

`python3 baseline_check.test.py` runs the whole script against made-up machines, on Linux. `python3 baseline_check.mutants.py -j 8` breaks it on purpose with [mutants](../mutants).
