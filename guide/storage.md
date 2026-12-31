# Files

TrueNAS in a VM, with its own disk controller and a pool of mirrored disks.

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
  disks["Disks in pairs,<br/>on a controller of their own"] --> pool["One pool"]
  pool --> personal["Photos and<br/>documents"]
  pool --> media["Media"]
  personal --> snap["Snapshots,<br/>every hour"]
  personal -->|"SMB,<br/>read-only"| bk["Backup<br/>server"]
  personal -->|"NFS"| docker["Docker"]
  media -->|"NFS"| docker
  media -->|"SMB"| laptop["Your<br/>laptop"]
  docker ~~~ room[" "]
  laptop ~~~ room2[" "]
  style room fill:none,stroke:none
  style room2 fill:none,stroke:none
```

## How it's put together

### Pairs of disks instead of one big group

Half of the space goes to the second copy. For that, a new disk is filled in hours instead of days, I can add two disks at a time, and reading from many places at once is quicker. If you'd rather have the space, take RAID-Z2, and buy all the disks at once.

### One dataset per kind of data

A dataset is a folder with rules of its own: who may write, how often it's saved, how it's compressed. Photos and documents need an hourly snapshot. A media library doesn't, because a snapshot holds on to everything you delete.

### Snapshots for whatever people make themselves

Every hour, kept for two days, and one a day, kept for two weeks. They cost next to nothing and they're the quickest way back from a deleted folder. They sit on the same disks, so they aren't a [backup](backups.md).

### Whoever only reads gets to read only

The media server and the backup server get their shares read-only. If one of them is broken into, or a script of yours has a bad day, the files are still there.

### All containers write as the same user

NFS doesn't know names, only numbers. Two containers with different numbers can't open each other's files. For a share that only people's files are on, let the NAS turn everybody into one user (`all_squash` with that user's numbers), and it never matters again.

### NFS for the server, SMB for people

NFS goes over the [storage network](network.md#the-storage-network-has-no-router) that only the Docker VM and the NAS are on. Windows and Macs get SMB with a login.

### Leave some room, as an amount and not as a percentage

ZFS gets slow when it's nearly full. With a big pool, "10 percent free" is a whole disk of nothing. I picked a number of terabytes, and one job keeps an eye on it.

### Check the disks on a schedule

A scrub once a month reads everything and repairs what doesn't match. A long self-test for each disk, [one disk at a time](../notes/truenas-zfs.md#run-long-self-tests-one-disk-at-a-time), and somebody who [reads the results](../tools/truenas-smart).

## NFS settings that helped

### Read further ahead

Linux asks an NFS server for 128 KiB ahead of what a program reads. With 4 MiB, one big file came in at 250 to 290 MB/s instead of 30 to 140, on a busy pool. In `/etc/nfs.conf.d/readahead.conf`, on Debian 12 and newer:

```
[nfsrahead]
nfs=4096
```

It counts from the next mount on.

### Mount it hard, and only when somebody needs it

```
192.0.2.40:/mnt/tank/media  /mnt/nas/media  nfs  rw,hard,vers=3,nofail,x-systemd.automount  0 0
```

With `hard`, a program waits while the NAS restarts and then goes on. With `soft` it gets an error, and some programs write that into their database. `x-systemd.automount` mounts the share at the first look into the folder, so the VM starts without the NAS too.

## Other ways

### ZFS on the hypervisor itself

Proxmox VE has ZFS built in. The pool belongs to the host, no controller has to be passed through, and the VMs' disks can live on it as well. You give up TrueNAS's pages for shares, users and disk health, and do that in a small container with Samba and an NFS server. For a new build on Proxmox I'd think hard about this one.

### Plain Debian with Samba and NFS

Everything in text files, nothing hidden, and you write the reminders for bad disks yourself.

### Different disks of any size

Mergerfs with SnapRAID puts a pile of unequal disks behind one folder and calculates parity at night. That's good for media that rarely changes, and wrong for photos and databases, because the last day isn't protected.

### A ready-made NAS box

It takes the files off the one server, which is a good thing by itself. Most of these pages still hold if "NAS" is a box from Synology or QNAP.
