# Mutation check for veeam_kuma_push.test.ps1: each mutant breaks one rule of veeam_kuma_push.ps1, and the tests must
# fail on every one. Run: pwsh -File veeam_kuma_push.mutants.ps1
$ErrorActionPreference = 'Stop'
$src = Get-Content -Raw (Join-Path $PSScriptRoot 'veeam_kuma_push.ps1')
$mutants = [ordered]@{
  'disabled jobs are judged'        = @('if (-not $Enabled) { return & $v $true ''disabled'' }', '')
  'no overdue check'                = @('if ($age -gt $MaxAgeHours)', 'if ($false)')
  'no failure check'                = @('if ("$($last.Result)" -eq ''Failed'') { return & $v $false "FAILED $when" }', '')
  'oldest finished run decides'     = @('$last = $done | Sort-Object EndTime -Descending', '$last = $done | Sort-Object EndTime')
  'running jobs ignored'            = @('if ($running) {', 'if ($false) {')
  'no long-run check'               = @('if ($for -gt $MaxRunHours)', 'if ($false)')
  'new jobs are failures'           = @('-lt $MaxAgeHours) { return & $v $true ''no run yet'' }', '-lt 0) { return & $v $true ''no run yet'' }')
  'Warning not accepted'            = @('-in ''Success'', ''Warning''', '-in ''Success''')
  'no jobs counts as up'            = @('if (-not $Verdicts) { return [pscustomobject]@{ Status = ''down''', 'if (-not $Verdicts) { return [pscustomobject]@{ Status = ''up''')
  'any job decides the status'      = @('$bad = @($Verdicts | Where-Object { -not $_.Ok })', '$bad = @($Verdicts | Where-Object { $false })')
  'no truncation'                   = @('if ($m.Length -gt $MaxMessage)', 'if ($false)')
  # disabled jobs, the configuration backup, missing jobs
  'disabled jobs unnamed'           = @('$m = "$($Verdicts.Count - $off.Count) jobs OK" + $(if ($warn) { " ($warn with warnings)" } else { '''' }) + $named', '$m = "$($Verdicts.Count - $off.Count) jobs OK" + $(if ($warn) { " ($warn with warnings)" } else { '''' })')
  'disabled jobs are OK ones'       = @('$($Verdicts.Count - $off.Count) jobs OK', '$($Verdicts.Count) jobs OK')
  'config backup never overdue'     = @('if (($Now - [datetime]$NextRun).TotalHours -gt $GraceHours)', 'if ($false)')
  'config backup overdue at once'   = @('[double]$GraceHours = 2)', '[double]$GraceHours = 0)')
  'config backup without a next run' = @('if (-not $NextRun) { return & $v $false', 'if (-not $NextRun) { return & $v $true')
  'missing jobs unsaid'             = @('if ($Names -notcontains $n -and', 'if ($false -and')
  'missing jobs said for ever'      = @('    if (($Now - $at).TotalHours -lt $Hours) { $h[$n]', '    if ($true) { $h[$n]')
  'missing jobs forgotten at once'  = @('foreach ($n in @($Names) + @($Seen.Keys) | Sort-Object -Unique)', 'foreach ($n in @($Names) | Sort-Object -Unique)')
  # the offsite copy
  'offsite heartbeat ignored'       = @('if ($quiet -gt $MaxHeartbeatHours)', 'if ($false)')
  'offsite age unchecked'           = @('if ($days -gt $MaxAgeDays)', 'if ($false)')
  'offsite stall unchecked'         = @('if ($idle -gt $MaxStallHours)', 'if ($false)')
  'offsite stall sooner'            = @('[double]$MaxStallHours = 36,', '[double]$MaxStallHours = 30,')
  'offsite stall later'             = @('[double]$MaxStallHours = 36,', '[double]$MaxStallHours = 48,')
  'offsite stall with nothing waiting' = @('  if ($WaitingFiles -gt 0) {', '  if ($true) {')
  'offsite never-uploaded accepted' = @('if (-not $LastUpload) { return & $v $false', 'if (-not $LastUpload) { return & $v $true')
  'offsite never downs the push'    = @('if (-not $Offsite.Ok) { $status = ''down'' }', '')
  'offsite text dropped'            = @('$m = "$m; $($Offsite.Text)"', '$m = "$m"')
  'upload time read as local'       = @('[Globalization.DateTimeStyles]::AssumeUniversal', '[Globalization.DateTimeStyles]::AssumeLocal')
  'missing report unnamed'          = @('if (-not (Test-Path $p)) { throw "no $n in $Dir" }', 'if ($false) { throw "no $n in $Dir" }')
  'waiting bytes from the files'    = @('WaitingBytes = [long]"$($rem.contents.remaining.remainingnumbytesforbackup)"', 'WaitingBytes = [long]"$($rem.contents.remaining.remainingnumfilesforbackup)"')
}
# A mutant only counts as killed if the unchanged script passes: otherwise every mutant "fails" for the wrong reason.
& pwsh -NoProfile -File (Join-Path $PSScriptRoot 'veeam_kuma_push.test.ps1') *> $null
if ($LASTEXITCODE -ne 0) { 'the unchanged script fails its own test: fix that first'; exit 1 }
# eight at a time
$test = Join-Path $PSScriptRoot 'veeam_kuma_push.test.ps1'
$res = @($mutants.Keys) | ForEach-Object -ThrottleLimit 8 -Parallel {
  $name = $_; $from, $to = ($using:mutants)[$name]; $src = $using:src
  if (-not $src.Contains($from)) { return "BROKEN MUTANT (text not found): $name" }
  $tmp = Join-Path ([IO.Path]::GetTempPath()) "vkp-mutant-$PID-$([guid]::NewGuid().ToString('N')).ps1"
  try {
    Set-Content -Path $tmp -Value $src.Replace($from, $to) -NoNewline
    $out = & pwsh -NoProfile -File $using:test $tmp 2>&1
    if ($LASTEXITCODE -eq 0) { "SURVIVED: $name" } else { "killed:   $name ($(@($out | Select-String '^FAIL').Count) failing)" }
  } finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
}
$res
$survived = @($res | Where-Object { $_ -notlike 'killed:*' }).Count
if ($survived) { "$survived mutant(s) survived"; exit 1 } else { "all $($mutants.Count) mutants killed" }
