# TrueNAS and ZFS

Seen on TrueNAS 25.10, as a VM with the disk controller passed through.

### Keep the old disk of a replacement attached until the resilver is done

I pulled a failing disk 20 minutes in. The next day its twin gave back a few damaged records, and there was no second copy any more. One file was lost. A failing disk can still read almost everything.

### "ONLINE" doesn't mean the cable is good

Every disk was ONLINE while one line in the cable produced millions of errors and the controller repeated 3,000 commands an hour. After any work on cables or cards, look at the counters:

```sh
sudo sh -c 'grep . /sys/class/sas_phy/*/invalid_dword_count'
sudo dmesg | grep log_info
```

### A cable whose link is up may carry nothing

One of two cables between card and expander was moved with everything running. Its links came up and all eight disks were there, so I moved the second one too. All eight disks were gone for four minutes. The card had made two separate connections, and the driver used only one of them. Look at `/sys/class/sas_port` first, or shut the machine down. That costs ten minutes, and they're well spent.

### `zpool scrub -e` doesn't prove that nothing was damaged

After those four minutes it looked at 44 of 1,547 places, emptied the list of damaged files, and the pool said "No known data errors". Save the list of files first (`zpool status -v`) and read each of them in full.

### The first estimate of a resilver can be far off

It said five days and took an hour, because only what the disk had missed had to be copied. Look again after an hour. A resilver also goes on after a reboot, it doesn't start over.

### If your home is on the pool, your SSH key goes away with the pool

The key is in the user's home. Know the way to the console before you need it.

### A user's home on a shared dataset gives your login away

Everybody who can write to the share as that user can write `authorized_keys`. The shell's start files are just as good (`.zshenv`, `.profile` and the others), and one that doesn't exist yet can be created. Put the home somewhere that isn't shared. Until then: create the missing files, empty, and lock them all with `chattr +i`, and the folder `.ssh` too.

### A cron job's own redirection does nothing when its output is hidden

With "Hide Standard Output" and "Hide Standard Error" on, TrueNAS appends `> /dev/null 2> /dev/null` to your command, and the last redirection wins. My log stayed empty for two weeks. Use a pipe instead: `script 2>&1 | logger -t NAME`.

### A pool alert can stay after the trouble is over

TrueNAS keeps the text and looks again only after certain events. `sudo midclt call cache.pop VolumeStatusAlerts` makes it look now.

### `midclt call` prints `True` when the whole answer is a yes

That's Python's word, not JSON's `true`, so a JSON parser stops at it.

### 25.10 renamed the remote syslog setting

`syslogserver` is now the list `syslogservers`, up to two, each with host and transport.

### Its Telegram alerts always make a sound

If you want quiet ones, have a small script read the alerts and post them.

### Before you delete, ask for something that has to be there

A clean-up job took "can't read the file" for "nobody uses the file". With the share away for a minute it would have deleted everything past its date. Check for the share's own folder first, let "can't tell" mean "keep", and stop when the number is far above the usual.

### Run long self-tests one disk at a time

On big disks one takes a day or two. [truenas-smart](../tools/truenas-smart) starts the next one only when the last has ended, and none while the pool is being repaired.
