# Tests for veeam_kuma_push.ps1's verdict and push logic (no Veeam, no network). Run: pwsh -File veeam_kuma_push.test.ps1
# Set VEEAM_KUMA_PUSH to test another copy of the script (veeam_kuma_push.mutants.ps1 does).
param([string]$Target = $(if ($env:VEEAM_KUMA_PUSH) { $env:VEEAM_KUMA_PUSH } else { Join-Path $PSScriptRoot 'veeam_kuma_push.ps1' }))
$ErrorActionPreference = 'Stop'
. $Target
$now = [datetime]'2026-10-02 08:00'
$fails = 0
function S($result, $endHoursAgo, $state = 'Stopped', $startHoursAgo = $null) {
  $start = if ($null -ne $startHoursAgo) { $now.AddHours(-$startHoursAgo) } else { $now.AddHours(-$endHoursAgo - 1) }
  [pscustomobject]@{ State = $state; Result = $result; CreationTime = $start; EndTime = $(if ($state -eq 'Stopped') { $now.AddHours(-$endHoursAgo) } else { $null }) }
}
function Check($label, $verdict, [bool]$ok, [string]$like) {
  $good = ($verdict.Ok -eq $ok) -and ($verdict.Text -like $like)
  if (-not $good) { $script:fails++; "FAIL $label -> Ok=$($verdict.Ok) Text='$($verdict.Text)' (wanted Ok=$ok, like '$like')" } else { "ok   $label" }
}
function V($sessions, [bool]$enabled = $true, $created = $null) { Get-JobVerdict -Name 'J' -Enabled $enabled -Created $created -Sessions $sessions -Now $now }

Check 'a disabled job with no runs is not a problem' (V @() $false) $true 'J: disabled'
Check 'success 2 h ago' (V @(S Success 2)) $true 'J: Success *'
Check 'warning 2 h ago counts as done' (V @(S Warning 2)) $true 'J: Warning *'
Check 'failed 2 h ago' (V @(S Failed 2)) $false 'J: FAILED *'
Check 'success 30 h ago is overdue' (V @(S Success 30)) $false 'J: last run 30 h ago (Success)'
Check 'a stopped run with no result is a problem' (V @(S None 2)) $false "J: result 'None'*"
Check 'the newest run decides: failed after a success' (V @((S Success 26), (S Failed 2))) $false 'J: FAILED *'
Check 'the newest run decides: success after a failure' (V @((S Failed 26), (S Success 2))) $true 'J: Success *'
Check 'a run in progress for 1 h, the last one 30 h ago' (V @((S Success 30), (S None 0 'Working' 1))) $true 'J: running since *'
Check 'a run in progress for 13 h' (V @(S None 0 'Working' 13)) $false 'J: running for 13 h'
Check 'a new job that has not run yet' (V @() $true $now.AddHours(-2)) $true 'J: no run yet'
Check 'an old job that never finished a run' (V @()) $false 'J: no finished run'
Check 'nulls in the session list are ignored' (V @($null, (S Success 2))) $true 'J: Success *'

function P($label, $plan, $status, $like) {
  if ($plan.Status -ne $status -or $plan.Message -notlike $like) { $script:fails++; "FAIL $label -> $($plan.Status) '$($plan.Message)'" } else { "ok   $label" }
}
$okv = [pscustomobject]@{ Name = 'A'; Ok = $true; Text = 'A: Success 10-02 01:30' }
$warnv = [pscustomobject]@{ Name = 'W'; Ok = $true; Text = 'W: Warning 10-02 01:40' }
$badv = [pscustomobject]@{ Name = 'B'; Ok = $false; Text = 'B: FAILED 10-02 01:20' }
P 'no jobs at all is a problem' (Get-PushPlan -Verdicts @()) 'down' 'no Veeam jobs found'
P 'all good' (Get-PushPlan -Verdicts @($okv, $okv)) 'up' '2 jobs OK'
P 'warnings are counted' (Get-PushPlan -Verdicts @($okv, $warnv)) 'up' '2 jobs OK (1 with warnings)'
P 'one failure is down and named' (Get-PushPlan -Verdicts @($okv, $badv)) 'down' '1 of 2 jobs need a look: B: FAILED 10-02 01:20'
$long = 1..20 | ForEach-Object { [pscustomobject]@{ Name = "J$_"; Ok = $false; Text = "J${_}: FAILED 10-02 01:20" } }
$lp = Get-PushPlan -Verdicts $long
P 'a long message is cut to 240 characters' $lp 'down' '20 of 20 jobs need a look: *...'
if ($lp.Message.Length -ne 240) { $fails++; "FAIL the cut message is $($lp.Message.Length) characters, not 240" }

$offv = V @() $false
P 'a disabled job is named, and is not one of the OK ones' (Get-PushPlan -Verdicts @($okv, $okv, $offv)) 'up' '2 jobs OK, 1 disabled (J)'
P 'named beside a failure too' (Get-PushPlan -Verdicts @($okv, $badv, $offv)) 'down' '1 of 3 jobs need a look: B: FAILED 10-02 01:20, 1 disabled (J)'

# Veeam's configuration backup: daily at 05:30, its last result and its next run are all it shows
function C($result = 'Success', $next = $now.AddHours(21.5), $enabled = $true) { Get-ConfigVerdict -Enabled $enabled -LastResult $result -NextRun $next -Now $now }
Check 'config backup: fine' (C) $true 'Configuration backup: last result Success'
Check 'config backup: failed' (C 'Failed') $false 'Configuration backup: FAILED'
Check 'config backup: its next run lies 2.5 h back, though its last result is Success' (C 'Success' $now.AddHours(-2.5)) $false 'Configuration backup: its run of 10-02 05:30 did not start'
Check 'config backup: 1.5 h back may still be running' (C 'Success' $now.AddHours(-1.5)) $true 'Configuration backup: last result Success'
Check 'config backup: no next run' (C 'Success' $null) $false 'Configuration backup: has no next run'
Check 'config backup: disabled, said' (C 'Success' $null $false) $true 'Configuration backup: disabled'

# Jobs gone from Veeam's list
$sf = Join-Path ([IO.Path]::GetTempPath()) "vkp-seen-$PID.json"
try {
  if ((Read-Seen $sf).Count) { $fails++; 'FAIL seen: no file yet gave names' } else { 'ok   seen: no file yet: nothing known' }
  Save-Seen -File $sf -Names 'VMs', 'Laptop' -Now $now
  $seen = Read-Seen $sf
  $miss = @(Get-MissingVerdicts -Names 'VMs' -Seen $seen -Now $now.AddHours(0.5))
  if ($miss.Count -eq 1) { Check 'seen: a job gone from the list is a problem, by its name' $miss[0] $false "Laptop: not in Veeam's list since 10-02 08:00" } else { $fails++; "FAIL seen: $($miss.Count) missing, not 1" }
  Save-Seen -File $sf -Names 'VMs' -Seen $seen -Now $now.AddHours(23.5)
  $n = @(Get-MissingVerdicts -Names 'VMs' -Seen (Read-Seen $sf) -Now $now.AddHours(23.5)).Count
  Save-Seen -File $sf -Names 'VMs' -Seen (Read-Seen $sf) -Now $now.AddHours(24.5)
  $m = @(Get-MissingVerdicts -Names 'VMs' -Seen (Read-Seen $sf) -Now $now.AddHours(24.5)).Count
  if ($n -eq 1 -and $m -eq 0 -and (Read-Seen $sf).Count -eq 1) { 'ok   seen: said for a day, then taken as removed on purpose' } else { $fails++; "FAIL seen: after 23.5 h $n, after 24.5 h $m" }
  if (@(Get-MissingVerdicts -Names 'VMs', 'Laptop', 'New' -Seen $seen -Now $now).Count) { $fails++; 'FAIL seen: a whole list has a missing job' } else { 'ok   seen: a whole list, a new job in it: nothing missing' }
} finally { Remove-Item $sf -ErrorAction SilentlyContinue }

# The offsite copy (Backblaze) on an ordinary day: last complete copy 21 h ago, 270 files (17.7 GB) since waiting
function O($completedHoursAgo = 21, $uploadHoursAgo = 21, $files = 270, $bytes = 17691897556, $heartbeatMinutesAgo = 5) {
  Get-OffsiteVerdict -Now $now -WaitingFiles $files -WaitingBytes $bytes `
    -LastCompleted $(if ($null -ne $completedHoursAgo) { $now.AddHours(-$completedHoursAgo) }) `
    -LastUpload $(if ($null -ne $uploadHoursAgo) { $now.AddHours(-$uploadHoursAgo) }) `
    -Heartbeat $(if ($null -ne $heartbeatMinutesAgo) { $now.AddMinutes(-$heartbeatMinutesAgo) })
}
Check 'offsite: a healthy day, the night''s files waiting' (O) $true 'Backblaze: last complete copy 10-01 11:00; 270 files (17.7 GB) waiting'
Check 'offsite: nothing waiting' (O 2 2 0 0) $true 'Backblaze: last complete copy 10-02 06:00; nothing waiting'
Check 'offsite: its service silent for 3 h' (O -heartbeatMinutesAgo 180) $false 'Backblaze: its service has been silent for 3 h'
Check 'offsite: no heartbeat at all' (O -heartbeatMinutesAgo $null) $false 'Backblaze: its service has no heartbeat'
Check 'offsite: never a complete copy' (O -completedHoursAgo $null) $false 'Backblaze: no complete copy yet; 270 files*'
Check 'offsite: the last complete copy 8 days ago' (O -completedHoursAgo 192 -uploadHoursAgo 1) $false 'Backblaze: last complete copy 8 days ago; 270 files*'
Check 'offsite: 6 days since a complete copy, still sending (a monthly full)' (O -completedHoursAgo 144 -uploadHoursAgo 1) $true 'Backblaze: last complete copy *'
Check 'offsite: files waiting, nothing sent for 40 h' (O -uploadHoursAgo 40) $false 'Backblaze: nothing uploaded for 40 h; 270 files (17.7 GB) waiting'
Check 'offsite: files waiting, 35 h since the last upload is still fine' (O -uploadHoursAgo 35) $true 'Backblaze: last complete copy *'
Check 'offsite: files waiting, never an upload' (O -uploadHoursAgo $null) $false 'Backblaze: nothing uploaded yet; 270 files*'
Check 'offsite: nothing waiting, no upload for 100 h is no stall' (O 30 100 0 0) $true 'Backblaze: last complete copy *; nothing waiting'

$offok = O; $offbad = O -uploadHoursAgo 40
P 'jobs and offsite fine: up, the offsite after the jobs' (Get-PushPlan -Verdicts @($okv, $okv) -Offsite $offok) 'up' '2 jobs OK; Backblaze: last complete copy *'
P 'jobs fine, offsite stalled: down, named' (Get-PushPlan -Verdicts @($okv) -Offsite $offbad) 'down' '1 jobs OK; Backblaze: nothing uploaded for 40 h*'
P 'a job failed, offsite fine: down, both said' (Get-PushPlan -Verdicts @($okv, $badv) -Offsite $offok) 'down' '1 of 2 jobs need a look: B: FAILED 10-02 01:20; Backblaze: last complete copy *'
P 'no offsite verdict (backblaze off): as before' (Get-PushPlan -Verdicts @($okv)) 'up' '1 jobs OK'

# Backblaze's reports read from files written as the client writes them, in a folder of the test's own
$bz = Join-Path ([IO.Path]::GetTempPath()) "vkp-bz-$PID"
New-Item -ItemType Directory $bz | Out-Null
try {
  Set-Content (Join-Path $bz 'bzstat_lastbackupcompleted.xml') '<?xml version="1.0" encoding="UTF-8" ?> <contents> <lastbackupcompleted gmt_millis="1792072150068" localdatetime="20261015134910" /> </contents>'
  Set-Content (Join-Path $bz 'bzstat_remainingbackup.xml') '<?xml version="1.0" encoding="UTF-8" ?> <contents> <remaining remainingnumfilesforbackup="270" remainingnumbytesforbackup="17691897556" /> <bzvolume bzVolumeGuid="v1" pervol_remaining_files_numfiles="42" pervol_remaining_files_numbytes="9505089" /> </contents>'
  Set-Content (Join-Path $bz 'bzstat_last_synchostinfo_serv.xml') '<?xml version="1.0" encoding="UTF-8"?> <contents> <info this_file_written_gmt="1792147995645" date_time_written_gmt="20261016035315" last_file_uploaded_gmt="20261015134813" last_backup_completed_gmt_millis="1792072150068" backup_stage="steady_state" /> </contents>'
  Set-Content (Join-Path $bz 'bzserv_heartbeat.txt') '1792149540000'
  (Get-Item (Join-Path $bz 'bzserv_heartbeat.txt')).LastWriteTime = [datetime]'2026-10-16 04:19:00'
  $r = Get-BackblazeReport -Dir $bz
  $want = @{ LastCompleted = [DateTimeOffset]::FromUnixTimeMilliseconds(1792072150068).LocalDateTime
             LastUpload = [datetime]::SpecifyKind([datetime]'2026-10-15 13:48:13', 'Utc').ToLocalTime()
             WaitingFiles = 270; WaitingBytes = 17691897556; Heartbeat = [datetime]'2026-10-16 04:19:00' }
  foreach ($k in $want.Keys) {
    if ($r.$k -ne $want[$k]) { $fails++; "FAIL report: $k is '$($r.$k)', not '$($want[$k])'" } else { "ok   report: $k read as the client writes it" }
  }
  Remove-Item (Join-Path $bz 'bzstat_remainingbackup.xml')
  try { Get-BackblazeReport -Dir $bz | Out-Null; $fails++; 'FAIL report: a missing file was not refused' }
  catch { if ("$_" -like 'no bzstat_remainingbackup.xml in *') { 'ok   report: a missing file is named' } else { $fails++; "FAIL report: a missing file gave '$_'" } }
} finally { Remove-Item -Recurse -Force $bz -ErrorAction SilentlyContinue }

if ($fails) { "$fails FAILED"; exit 1 } else { 'all passed' }
