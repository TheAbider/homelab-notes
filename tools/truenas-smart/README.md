# truenas-smart

Runs the disks' self-tests on TrueNAS and tells you when a disk gets worse. TrueNAS 25.10 [took the schedule for self-tests out of its web page](https://www.truenas.com/docs/scale/25.10/gettingstarted/scalereleasenotes/), so I wrote one. [Some of it is meant to come back](https://forums.truenas.com/t/we-re-bringing-some-smart-options-back/64029), so look at what your version can do first.

- Once a week, a short test on every disk. A disk that missed it gets it at the next daily check.
- Long tests one disk at a time. The next one starts 60 hours after the last has ended, on the disk that has waited longest. With eight disks, each gets its turn about once a month. None starts during a scrub or a resilver, or on a disk that already has a problem.
- Once a day it looks at every disk: health, the last self-test, pending sectors, and whether the number of bad spots went up.

You hear about each problem once, over the Telegram alert service that's already set up in TrueNAS. If Uptime Kuma waits for its push, you also hear when the check itself stops working.

## Set it up

1. Put [smart_check.sh](smart_check.sh) into a folder that only root can read and that isn't on a share. Change `OPS` at the top to that folder.
2. In TrueNAS, add a Telegram alert service, if you don't have one. A disabled one works too, the script only reads the bot's token and the chat from it.
3. Optional: an Uptime Kuma push monitor with a limit of 25 hours. Its address goes into `smart_heartbeat_url` in the same folder, as one line without anything after the token.
4. Optional: your own Telegram user ID in a file `tg_owner_id` there. Messages about a real problem mention you then.
5. Two cron jobs as root, made in TrueNAS's web page:

   ```
   0 3 * * 6   sh /mnt/tank/ops/smart_check.sh --start-short 2>&1 | logger -t smart_check
   0 9 * * *   sh /mnt/tank/ops/smart_check.sh 2>&1 | logger -t smart_check
   ```

Try it with `--dry-run` first. It prints what it sees and what it would start, and does nothing. `--test-alert` sends you a message. If you already know about a bad disk, `--seed` takes today's findings as told.

## Limits

- It looks at whole SAS and SATA disks. NVMe is left out.
- A long test takes a day or two on a large disk. The disk gives way to other work, so it takes longer on a busy one.
- `smartctl` has to see the real disks. In a VM that means passing the controller through.

## For developers

`bash smart_check.test.sh` needs `jq` and touches no disk. `python3 smart_check.mutants.py -j 8` breaks the script on purpose with [mutants](../mutants).
