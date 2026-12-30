# Veeam Backup & Replication

Community Edition 13.1 and 13.2 on a Windows 11 VM, backing up ESXi VMs, one Linux machine with an agent, and file shares.

## Setup and updates

### The updater can say "Success" for months and never offer an update

It checked 158 times while two newer builds were out and mine had critical holes. "Checked" isn't "current". Compare the build with Veeam's own list.

### Setup wants three times its ISO plus 5 GB free on the disk it's installed on

For 13.2 that was 64 GB on C:. Look before you plan an evening around it.

### A silent install stops with 1603 when a prerequisite fails

The main log only says it was interrupted. The reason is in the log of the package that failed, under `C:\ProgramData\Veeam\Setup\Temp`. For me another installer was running at the same time (1618). For Community Edition the answer file needs `VBR_LICENSE_FILE` 0, and `VBR_LICENSE_AUTOUPDATE` and `VBR_PROACTIVE_SUPPORT` 1.

### An installer started over SSH goes on after the session ends

I started it again and raced the first one. Look at the Application log (MsiInstaller) before a second try.

### The new address has to be in every list that names the old one

ESXi's allowed addresses for the API, and the firewall of every machine with an agent.

## On Linux machines

### The deployer opens port 6160 for everybody

It adds `6160/tcp ALLOW IN Anywhere` to UFW, and puts it back at every start after you delete it. Limit the port on another firewall, or put one deny rule in front that names 6160 and 6162 together. A deny for 6160 alone doesn't last, because UFW turns it into the deployer's allow.

### Its transport service can hold up a shutdown for five minutes

It waits for another service to close a firewall port. A drop-in with `TimeoutStopSec=30s` ends that.

## PowerShell

### The module needs PowerShell 7.6 or newer

Windows PowerShell 5.1 stops at the import. Use `pwsh`.

### `Remove-VBRJobObject` without `-Completely` keeps the machine as an exclusion

It answers without an error, and the machine is still listed, now as "Exclude". Read the job back.

### Agent jobs have sessions of their own

`Get-VBRBackupSession` doesn't return them. `Get-VBRComputerBackupJobSession -Name JOB` does. A check that only asks the first one says "never ran".

### Look at what's chained to a job before you start it

`Start-VBRJob` starts the chained ones only with `-StartChainedJobs`, but it's good to know what would follow.

### A `Veeam.Backup.Manager` process isn't always a job

Rescans, discovery and maintenance use it too, and a rescan can stay up for hours. The first argument on its command line tells you which one it is.

## Jobs

### Start times overlap when one job runs long

Chain them if they write to the same disk.

### A backup can knock a USB device off its VM

While a VM's disk was being read, the guest reset its USB port, and the UPS on it was gone until the VM restarted. Watch the UPS link by itself, not only the VM.

## Restores

### Instant Recovery leaves its datastore mounted on ESXi

After you stop publishing, `VeeamBackup_NAME` stays there, served by the Veeam server, and mine is a VM on that same host. Once no VM uses it: `esxcli storage nfs remove -v VeeamBackup_NAME`.

### A restored VM reports its old address even with its adapter disconnected

VMware Tools show the static address that came back with the system. What proves it's off the network is the adapter's `connected = false`. Check that before you power it on.

### Restoring single files from a file share backup

- The root of a session is the job's source folder.
- An item inside a folder is named by its whole path joined with `|`, for example `photos|2024`. If you search by plain name, it looks as if the file isn't in the backup. That gave me a bad quarter of an hour.
- You can only restore to a share or server Veeam knows. Since 13.2 that can be the backup server itself. Veeam then refuses a path of your own and uses `C:\ProgramData\Veeam\Uploads`.

### Try it, regularly

Pick 40 random files, restore them somewhere else, compare checksums, delete the copies. It takes six minutes and it's the only thing that proves the backup.
