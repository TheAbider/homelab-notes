# veeam-to-kuma

Tells Uptime Kuma how the backups went. One push monitor for all jobs of Veeam Backup & Replication, no mail server.

The monitor goes down, and names the job, when

- a job failed, or hasn't finished a run for more than 26 hours
- a job has been running for more than 12 hours, or never ran
- Veeam's own configuration backup failed or didn't start
- a job has vanished from Veeam's list. After a day that counts as removed on purpose
- nothing comes any more, because the server or the task is dead

Jobs you've disabled are named, but don't count. A job that ends with a warning counts as done.

## Set it up

1. In Uptime Kuma, make a push monitor with a heartbeat interval of 3600 seconds and one retry.
2. On the backup server, put [veeam_kuma_push.ps1](veeam_kuma_push.ps1) into `C:\VeeamScripts`, and the monitor's address into a file that only administrators can read:

   ```powershell
   '{"push_url": "https://kuma.example.com/api/push/TOKEN"}' | Set-Content C:\VeeamScripts\kuma-push.json
   icacls C:\VeeamScripts\kuma-push.json /inheritance:r /grant '*S-1-5-32-544:F' '*S-1-5-18:F'
   ```

3. Look at what it would send: `pwsh -File C:\VeeamScripts\veeam_kuma_push.ps1 -DryRun`
4. Let it run every 30 minutes. In PowerShell 7, as administrator:

   ```powershell
   $script = 'C:\VeeamScripts\veeam_kuma_push.ps1'
   $a = New-ScheduledTaskAction -Execute "$PSHOME\pwsh.exe" `
       -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File $script"
   $t = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 30)
   $p = New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest
   $s = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
   Register-ScheduledTask -TaskName 'Veeam to Kuma' -Action $a -Trigger $t -Principal $p -Settings $s
   ```

If Backblaze Personal Backup copies the backups off the site from the same machine, add `"backblaze": true`. Then the monitor also goes down when uploads have stopped.

## Limits

- It's made for jobs that run every day. It looks back three days, so a weekly job would count as one that never ran.
- Seen with Veeam 13.1 and 13.2 on Windows. Veeam's module needs PowerShell 7 there.
- It says that a backup ran, not that it can be restored. Restore something now and then.

## For developers

`pwsh -File veeam_kuma_push.test.ps1` needs no Veeam. `pwsh -File veeam_kuma_push.mutants.ps1` breaks the script on purpose.
