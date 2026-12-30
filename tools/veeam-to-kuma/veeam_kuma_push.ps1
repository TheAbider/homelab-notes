# Reports the results of Veeam Backup & Replication's jobs to one Uptime Kuma push monitor. A scheduled task
# runs it every 30 minutes as SYSTEM with PowerShell 7 (Veeam's module needs it). It pushes "up" when every enabled job
# finished its last run with Success or Warning within MaxAgeHours, and "down" naming each job that failed, is overdue,
# has run too long or never ran. If the task itself stops, Kuma marks the monitor down after its heartbeat interval.
#
# Why it isn't a post-job script: that one runs inside its job, and whether Veeam has settled the job's result by then
# is undocumented. Reading finished sessions afterwards needs no such assumption, and it also notices a job that never
# ran.
#
# If Backblaze Personal Backup copies the backups off the site from the same machine ("backblaze": true), the same push
# covers that too, from the client's own reports (bzreports): down when its service's heartbeat is over 2 hours old,
# when its last complete copy is over offsite_max_age_days old (7; Backblaze keeps 30 days of history), or when files
# wait and nothing was uploaded for offsite_stall_hours (36: Backblaze may look for new files only once a day, so a
# healthy day can leave 23 hours between uploads).
#
# It also says which jobs are disabled, when the configuration backup's next run lies in the past (nothing started it,
# and its last result stays Success for ever), and, for a day, when a job is gone from Veeam's list. It keeps the names
# in -SeenFile for that: a list that came only in part would read as "3 jobs OK".
#
# Config (Administrators and SYSTEM only): {"push_url": "https://.../api/push/<token>", "max_age_hours": 26,
# "max_run_hours": 12, "backblaze": false, "offsite_stall_hours": 36, "offsite_max_age_days": 7}; each but push_url
# optional, with these defaults. The push token is the only secret. -DryRun prints the push instead of sending it.
param(
  [string]$Config = 'C:\VeeamScripts\kuma-push.json',
  [string]$LogDir = 'C:\VeeamScripts\logs',
  [string]$BackblazeDir = 'C:\ProgramData\Backblaze\bzdata\bzreports',
  [string]$SeenFile = 'C:\VeeamScripts\kuma-push.jobs.json',
  [switch]$DryRun
)

function Get-JobVerdict {
  # One job's verdict from its sessions. Sessions need State, Result, CreationTime and EndTime; Veeam's results are
  # Success, Warning, Failed or None, its states Stopped, Working and a few transient ones.
  param(
    [Parameter(Mandatory)] [string]$Name,
    [bool]$Enabled = $true,
    [object]$Created = $null,
    [object[]]$Sessions = @(),
    [Parameter(Mandatory)] [datetime]$Now,
    [double]$MaxAgeHours = 26,
    [double]$MaxRunHours = 12
  )
  $v = { param($ok, $text) [pscustomobject]@{ Name = $Name; Ok = $ok; Text = "${Name}: $text" } }
  if (-not $Enabled) { return & $v $true 'disabled' }
  $all = @($Sessions | Where-Object { $_ } | Sort-Object CreationTime -Descending)
  $running = $all | Where-Object { $_.State -ne 'Stopped' } | Select-Object -First 1
  $done = @($all | Where-Object { $_.State -eq 'Stopped' -and $_.EndTime })
  if ($running) {
    $for = ($Now - $running.CreationTime).TotalHours
    if ($for -gt $MaxRunHours) { return & $v $false ('running for {0:N0} h' -f $for) }
    return & $v $true ('running since {0:HH:mm}' -f $running.CreationTime)
  }
  if (-not $done) {
    if ($Created -and ($Now - [datetime]$Created).TotalHours -lt $MaxAgeHours) { return & $v $true 'no run yet' }
    return & $v $false 'no finished run'
  }
  $last = $done | Sort-Object EndTime -Descending | Select-Object -First 1
  $when = '{0:MM-dd HH:mm}' -f $last.EndTime
  $age = ($Now - $last.EndTime).TotalHours
  if ("$($last.Result)" -eq 'Failed') { return & $v $false "FAILED $when" }
  if ($age -gt $MaxAgeHours) { return & $v $false ('last run {0:N0} h ago ({1})' -f $age, $last.Result) }
  if ("$($last.Result)" -in 'Success', 'Warning') { return & $v $true "$($last.Result) $when" }
  return & $v $false "result '$($last.Result)' $when"
}

function Get-ConfigVerdict {
  # Veeam's own configuration backup, which shows its last result and its next run only.
  param([bool]$Enabled = $true, [string]$LastResult = '', [object]$NextRun = $null, [Parameter(Mandatory)] [datetime]$Now, [double]$GraceHours = 2)
  $v = { param($ok, $text) [pscustomobject]@{ Name = 'Configuration backup'; Ok = $ok; Text = "Configuration backup: $text" } }
  if (-not $Enabled) { return & $v $true 'disabled' }
  if ($LastResult -eq 'Failed') { return & $v $false 'FAILED' }
  if (-not $NextRun) { return & $v $false 'has no next run' }
  if (($Now - [datetime]$NextRun).TotalHours -gt $GraceHours) { return & $v $false ('its run of {0:MM-dd HH:mm} did not start' -f [datetime]$NextRun) }
  & $v $true "last result $LastResult"
}

function Read-Seen([string]$File) {
  # {job name: when the list last held it}; empty when there is no such file yet or it cannot be read.
  $h = @{}
  try { foreach ($p in (Get-Content -Raw $File -ErrorAction Stop | ConvertFrom-Json).PSObject.Properties) { $h[$p.Name] = [datetime]$p.Value } } catch { }
  $h
}

function Get-MissingVerdicts {
  # A job the list held within the last day and does not now. After a day it is taken as removed on purpose.
  param([string[]]$Names = @(), [hashtable]$Seen = @{}, [Parameter(Mandatory)] [datetime]$Now, [double]$Hours = 24)
  foreach ($n in $Seen.Keys | Sort-Object) {
    if ($Names -notcontains $n -and ($Now - $Seen[$n]).TotalHours -lt $Hours) {
      [pscustomobject]@{ Name = $n; Ok = $false; Text = "${n}: not in Veeam's list since $('{0:MM-dd HH:mm}' -f $Seen[$n])" }
    }
  }
}

function Save-Seen {
  param([string]$File, [string[]]$Names = @(), [hashtable]$Seen = @{}, [Parameter(Mandatory)] [datetime]$Now, [double]$Hours = 24)
  $h = [ordered]@{}
  foreach ($n in @($Names) + @($Seen.Keys) | Sort-Object -Unique) {
    $at = if ($Names -contains $n) { $Now } else { $Seen[$n] }
    if (($Now - $at).TotalHours -lt $Hours) { $h[$n] = $at.ToString('o') }
  }
  try { $h | ConvertTo-Json | Set-Content -Path $File -ErrorAction Stop } catch { Write-PushLog "the job names could not be kept: $($_.Exception.Message)" }
}

function Get-OffsiteVerdict {
  # The offsite copy's verdict from Backblaze's own reports: when it last completed a backup (everything selected sent),
  # when it last sent a file, what waits, and when its service last wrote its heartbeat. Times are local or $null.
  param(
    [object]$LastCompleted = $null,
    [object]$LastUpload = $null,
    [long]$WaitingFiles = 0,
    [long]$WaitingBytes = 0,
    [object]$Heartbeat = $null,
    [Parameter(Mandatory)] [datetime]$Now,
    [double]$MaxStallHours = 36,
    [double]$MaxAgeDays = 7,
    [double]$MaxHeartbeatHours = 2
  )
  $v = { param($ok, $text) [pscustomobject]@{ Name = 'Backblaze'; Ok = $ok; Text = "Backblaze: $text" } }
  $wait = if ($WaitingFiles -gt 0) { '{0} files ({1:N1} GB) waiting' -f $WaitingFiles, ($WaitingBytes / 1e9) } else { 'nothing waiting' }
  if (-not $Heartbeat) { return & $v $false 'its service has no heartbeat' }
  $quiet = ($Now - [datetime]$Heartbeat).TotalHours
  if ($quiet -gt $MaxHeartbeatHours) { return & $v $false ('its service has been silent for {0:N0} h' -f $quiet) }
  if (-not $LastCompleted) { return & $v $false "no complete copy yet; $wait" }
  $days = ($Now - [datetime]$LastCompleted).TotalDays
  if ($days -gt $MaxAgeDays) { return & $v $false ('last complete copy {0:N0} days ago; {1}' -f $days, $wait) }
  if ($WaitingFiles -gt 0) {
    if (-not $LastUpload) { return & $v $false "nothing uploaded yet; $wait" }
    $idle = ($Now - [datetime]$LastUpload).TotalHours
    if ($idle -gt $MaxStallHours) { return & $v $false ('nothing uploaded for {0:N0} h; {1}' -f $idle, $wait) }
  }
  & $v $true ('last complete copy {0:MM-dd HH:mm}; {1}' -f [datetime]$LastCompleted, $wait)
}

function Get-BackblazeReport {
  # What Backblaze's client last wrote about itself in bzreports, as plain values for Get-OffsiteVerdict.
  param([Parameter(Mandatory)] [string]$Dir)
  $file = { param($n) $p = Join-Path $Dir $n; if (-not (Test-Path $p)) { throw "no $n in $Dir" }; $p }
  [xml]$done = Get-Content -Raw (& $file 'bzstat_lastbackupcompleted.xml')
  [xml]$rem = Get-Content -Raw (& $file 'bzstat_remainingbackup.xml')
  [xml]$sync = Get-Content -Raw (& $file 'bzstat_last_synchostinfo_serv.xml')
  $ms = "$($done.contents.lastbackupcompleted.gmt_millis)"
  $up = "$($sync.contents.info.last_file_uploaded_gmt)"   # yyyyMMddHHmmss, UTC
  [pscustomobject]@{
    LastCompleted = $(if ($ms -match '^\d{12,}$') { [DateTimeOffset]::FromUnixTimeMilliseconds([long]$ms).LocalDateTime })
    LastUpload = $(if ($up -match '^\d{14}$') { [datetime]::ParseExact($up, 'yyyyMMddHHmmss', [Globalization.CultureInfo]::InvariantCulture,
      [Globalization.DateTimeStyles]::AssumeUniversal) })
    WaitingFiles = [long]"$($rem.contents.remaining.remainingnumfilesforbackup)"
    WaitingBytes = [long]"$($rem.contents.remaining.remainingnumbytesforbackup)"
    Heartbeat = (Get-Item (& $file 'bzserv_heartbeat.txt')).LastWriteTime
  }
}

function Get-PushPlan {
  # The push for a set of verdicts: down with every problem when any job is not OK, or when there are no jobs at all.
  # The offsite verdict, when given, follows the jobs' text, and turns the push down when it is not OK.
  param([object[]]$Verdicts = @(), [object]$Offsite = $null, [int]$MaxMessage = 240)
  $Verdicts = @($Verdicts | Where-Object { $_ })
  if (-not $Verdicts) { return [pscustomobject]@{ Status = 'down'; Message = 'no Veeam jobs found' } }
  $bad = @($Verdicts | Where-Object { -not $_.Ok })
  $off = @($Verdicts | Where-Object { $_.Text -match ': disabled$' })
  $named = if ($off) { ", $($off.Count) disabled ($($off.Name -join ', '))" } else { '' }
  if ($bad) {
    $m = "$($bad.Count) of $($Verdicts.Count) jobs need a look: " + ($bad.Text -join '; ') + $named
    $status = 'down'
  } else {
    $warn = @($Verdicts | Where-Object { $_.Text -match ': Warning ' }).Count
    $m = "$($Verdicts.Count - $off.Count) jobs OK" + $(if ($warn) { " ($warn with warnings)" } else { '' }) + $named
    $status = 'up'
  }
  if ($Offsite) {
    $m = "$m; $($Offsite.Text)"
    if (-not $Offsite.Ok) { $status = 'down' }
  }
  if ($m.Length -gt $MaxMessage) { $m = $m.Substring(0, $MaxMessage - 3) + '...' }
  [pscustomobject]@{ Status = $status; Message = $m }
}

function Get-VeeamJobRecords {
  # Every scheduled Veeam job with its recent sessions, as plain records for Get-JobVerdict. In Veeam 13 Get-VBRJob
  # returns the VM backup, backup copy and file share jobs; agent jobs come from Get-VBRComputerBackupJob. A job's
  # Info.CreationTimeUtc gives a new job its grace period. The configuration backup exposes its last result and its next
  # run: Get-ConfigVerdict judges it by the two.
  Import-Module Veeam.Backup.PowerShell -WarningAction SilentlyContinue -ErrorAction Stop
  # The server's own certificate is self-signed; this is a connection to localhost only.
  if (-not (Get-VBRServerSession -ErrorAction SilentlyContinue)) { Connect-VBRServer -Server localhost -ForceAcceptTlsCertificate -ErrorAction Stop }
  $since = (Get-Date).AddDays(-3)
  $sessions = @(Get-VBRBackupSession -WarningAction SilentlyContinue | Where-Object { $_.CreationTime -gt $since })
  $recs = @()
  foreach ($j in @(Get-VBRJob -WarningAction SilentlyContinue)) {
    # An agent job's sessions are not among Get-VBRBackupSession's; they come from Get-VBRComputerBackupJobSession.
    $js = if ("$($j.JobType)" -eq 'EpAgentBackup') {
      @(Get-VBRComputerBackupJobSession -Name $j.Name -WarningAction SilentlyContinue -ErrorAction SilentlyContinue | Where-Object { $_.CreationTime -gt $since })
    } else { @($sessions | Where-Object { $_.JobId -eq $j.Id }) }
    $recs += [pscustomobject]@{ Name = $j.Name; Enabled = [bool]$j.IsScheduleEnabled; Created = $(if ($j.Info.CreationTimeUtc) { $j.Info.CreationTimeUtc.ToLocalTime() })
      Sessions = $js }
  }
  foreach ($j in @(Get-VBRComputerBackupJob -WarningAction SilentlyContinue)) {
    if ($recs.Name -contains $j.Name) { continue }
    $recs += [pscustomobject]@{ Name = $j.Name; Enabled = [bool]$j.ScheduleEnabled; Created = $null
      Sessions = @(Get-VBRComputerBackupJobSession -Name $j.Name -WarningAction SilentlyContinue | Where-Object { $_.CreationTime -gt $since }) }
  }
  $c = Get-VBRConfigurationBackupJob -WarningAction SilentlyContinue
  if ($c) {
    $recs += [pscustomobject]@{ Name = 'Configuration backup'
      Verdict = Get-ConfigVerdict -Enabled ([bool]$c.Enabled) -LastResult "$($c.LastResult)" -NextRun $c.NextRun -Now (Get-Date) }
  }
  $recs
}

function Write-PushLog([string]$Line) {
  try {
    New-Item -ItemType Directory -Force $LogDir | Out-Null
    Add-Content -Path (Join-Path $LogDir ('kuma-push-{0:yyyyMMdd}.log' -f (Get-Date))) -Value ('{0:HH:mm:ss} {1}' -f (Get-Date), $Line)
    Get-ChildItem $LogDir -Filter 'kuma-push-*.log' | Where-Object LastWriteTime -lt (Get-Date).AddDays(-14) | Remove-Item -ErrorAction SilentlyContinue
  } catch { }
}

function Invoke-Main {
  $cfg = Get-Content -Raw $Config | ConvertFrom-Json
  $maxAge = if ($cfg.max_age_hours) { [double]$cfg.max_age_hours } else { 26 }
  $maxRun = if ($cfg.max_run_hours) { [double]$cfg.max_run_hours } else { 12 }
  try {
    $now = Get-Date
    $verdicts = foreach ($r in Get-VeeamJobRecords) {
      if ($r.PSObject.Properties['Verdict']) { $r.Verdict; continue }
      Get-JobVerdict -Name $r.Name -Enabled $r.Enabled -Created $r.Created -Sessions $r.Sessions -Now $now -MaxAgeHours $maxAge -MaxRunHours $maxRun
    }
    if ($verdicts) {                       # an empty list is said as such
      $seen = Read-Seen $SeenFile
      $names = @($verdicts.Name)
      $verdicts = @($verdicts) + @(Get-MissingVerdicts -Names $names -Seen $seen -Now $now)
      if (-not $DryRun) { Save-Seen -File $SeenFile -Names $names -Seen $seen -Now $now }
    }
    $offsite = $null
    if ($cfg.backblaze -eq $true) {
      try {
        $b = Get-BackblazeReport -Dir $BackblazeDir
        $offsite = Get-OffsiteVerdict -LastCompleted $b.LastCompleted -LastUpload $b.LastUpload -WaitingFiles $b.WaitingFiles `
          -WaitingBytes $b.WaitingBytes -Heartbeat $b.Heartbeat -Now $now `
          -MaxStallHours $(if ($cfg.offsite_stall_hours) { [double]$cfg.offsite_stall_hours } else { 36 }) `
          -MaxAgeDays $(if ($cfg.offsite_max_age_days) { [double]$cfg.offsite_max_age_days } else { 7 })
      } catch {
        $offsite = [pscustomobject]@{ Name = 'Backblaze'; Ok = $false; Text = "Backblaze: its reports cannot be read ($($_.Exception.Message.Split([Environment]::NewLine)[0]))" }
      }
    }
    $plan = Get-PushPlan -Verdicts @($verdicts) -Offsite $offsite
  } catch {
    $plan = [pscustomobject]@{ Status = 'down'; Message = "cannot read Veeam: $($_.Exception.Message.Split([Environment]::NewLine)[0])" }
  }
  $base = ($cfg.push_url -split '\?')[0]
  $url = '{0}?status={1}&msg={2}&ping=' -f $base, $plan.Status, [uri]::EscapeDataString($plan.Message)
  if ($DryRun) { "would push $($plan.Status): $($plan.Message)"; return }
  try {
    $r = Invoke-RestMethod -Uri $url -TimeoutSec 20
    Write-PushLog "pushed $($plan.Status) (ok=$($r.ok)): $($plan.Message)"
  } catch {
    Write-PushLog "push FAILED ($($_.Exception.Message)) for $($plan.Status): $($plan.Message)"
    exit 1
  }
}

if ($MyInvocation.InvocationName -ne '.') { Invoke-Main }
