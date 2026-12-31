# Backups

Veeam in a Windows VM saves the other VMs and the files, onto a disk that's only for that, and a copy leaves the house.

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
  db["Databases write<br/>themselves into files"] --> vms["All VMs"]
  conf["The NAS writes out<br/>its settings"] --> files["Photos, documents,<br/>settings"]
  vms -->|"every night"| disk["The backup server's<br/>own disk"]
  files -->|"every night"| disk
  files --> snap["Snapshots<br/>on the NAS,<br/>every hour"]
  disk -->|"encrypted"| off["Outside the house,<br/>old versions kept"]
  off ~~~ room[" "]
  style room fill:none,stroke:none
```

## How it's put together

### Three layers, for three kinds of trouble

| What went wrong | What helps | How far back |
|---|---|---|
| somebody deleted a folder, a script had a bad day | the NAS's snapshots | two days by the hour, two weeks by the day |
| a VM doesn't start after an update, an SSD died | the backup server's disk | days to weeks |
| fire, theft, somebody got in and deleted everything | the copy outside | up to a year |

### The backups' disk isn't on the NAS

If the NAS is what broke, its backup is what you need.

### The copy outside can't be deleted from here

Whoever takes over the server can delete what it can reach. So the place outside keeps old versions for a time, whatever the server says. Look for "object lock", "versioning" or "append only".

### It's encrypted before it leaves, and the key isn't only in the server

Without the key the copy is worth nothing to anybody, you included. It belongs in a password manager and on a sheet of paper that isn't in the house.

### Databases are written out first

A copy of a running database's files is a gamble. Every night each one writes itself into a file with its own tool (`pg_dump`, `mariadb-dump`), and that file is in the VM when the backup comes.

### Settings are part of it

The firewall, the NAS and the hypervisor can each write their settings into one file. Have a job fetch them every night. A new pfSense with the old settings is ten minutes of work. Without them it's a weekend.

### What you can get again doesn't need a copy

A list of it does. Leaving big things out is what makes the rest affordable.

## A backup you haven't tried isn't one

- Every week: a job takes last night's database files, loads them into a throwaway container, counts the tables and compares with the real ones.
- Every quarter: a few dozen files, picked at random, are fetched from the backup and compared by checksum.
- Every quarter: one whole VM is started from the backup, without a network.
- Once a year: the page with the steps from nothing, read slowly. Is everything it needs outside the house?

## Coming back from nothing

Write this down while it all works, and keep it somewhere that isn't the server.

1. A machine, the hypervisor, and the notes about addresses and passwords.
2. The backup program on any computer, the copy from outside, and the key.
3. The firewall. From here on there's internet and there are networks.
4. DNS.
5. The NAS. Its disks may have survived; then it needs only its settings.
6. The Docker VM.
7. Everything else.

## Proxmox Backup Server

It's the natural partner if you run Proxmox VE. I haven't used it. From [its documentation](https://pbs.proxmox.com/docs/introduction.html):

- After the first time it only saves what changed, and equal pieces of different VMs are kept once.
- It can encrypt before anything leaves the machine that's being saved.
- It keeps by rules, such as 7 daily, 4 weekly and 12 monthly ones, and checks old backups against their checksums on a schedule.
- It can copy itself to a second one somewhere else.
- It can run on the same machine as Proxmox VE, and they [advise against that](https://pbs.proxmox.com/docs/installation.html), for the reason you'd think of. A small old PC with one big disk will do.

## restic, for files and for one machine at a time

It needs no server, it encrypts everything, and it writes to a disk, to another machine, or to most cloud storage. I ran this in a throwaway container:

```bash
export RESTIC_REPOSITORY=/mnt/backup/restic RESTIC_PASSWORD_FILE=/root/restic.key
restic init                                               # once
restic backup /srv/photos /srv/dumps --tag nightly        # every night
restic forget --keep-hourly 48 --keep-daily 14 --keep-monthly 12 --prune
restic check --read-data-subset=5%                        # reads a part of it back
restic restore latest --target /tmp/back --include /srv/photos/2024
```

For the copy outside, the same with `RESTIC_REPOSITORY=s3:https://...` and storage that keeps deleted files for a while. [Kopia](https://kopia.io/) and [Borg](https://www.borgbackup.org/) do about the same.

## ZFS to ZFS

If there's a second machine with ZFS, `zfs send` moves a snapshot over exactly as it is, and after the first time only the changes. TrueNAS has a page for it ("Replication Tasks").
