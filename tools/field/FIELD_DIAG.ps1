<#
FIELD_DIAG - PARDIK IPTV field evidence collector (round 57, build 5ed0e6f)
Put FIELD_DIAG.bat + FIELD_DIAG.ps1 INSIDE the PARDIK-SMART-IPTV folder
(next to PARDIK-SMART-IPTV.bat and STOP.bat), start the app, put TV3 HD on,
double-click FIELD_DIAG.bat.
It collects everything for ~2.5 minutes and leaves ONE zip on the Desktop:
FIELDDIAG-<timestamp>.zip  - send that single file back.
Optional switches (normally NOT needed):
  -Group 224.3.0.78:10078   probe a specific multicast group
  -WatchSecs 120            longer passive watch window
  -Port 8788                if the backend bound a different port
  -AB                       also run the discard_corrupt A/B (asks you to watch)
#>
param(
  [string]$Group = "",
  [int]$WatchSecs = 90,
  [string]$Port = "8787",
  [switch]$AB
)

$ErrorActionPreference = "Continue"
$ts  = Get-Date -Format "yyyyMMdd-HHmmss"
$out = Join-Path $env:TEMP ("fielddiag-" + $ts)
New-Item -ItemType Directory -Force -Path $out | Out-Null
$BASE = "http://127.0.0.1:" + $Port
$summary = @()

function Note($line) {
  Write-Host $line
  $script:summary += $line
}

function Get-JsonTo($url, $file) {
  try {
    $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 20
    [IO.File]::WriteAllText((Join-Path $out $file), $r.Content, [Text.Encoding]::UTF8)
    return $r.Content | ConvertFrom-Json
  } catch {
    ("FAIL " + $url + " : " + $_.Exception.Message) | Out-File (Join-Path $out "errors.txt") -Append -Encoding utf8
    return $null
  }
}

Write-Host "=== FIELD_DIAG collector - do NOT close this window ==="
Write-Host ("Output folder: " + $out)

# ---------------------------------------------------------------- backend ---
Note "== backend =="
$diag = Get-JsonTo ($BASE + "/api/diagnose") "diagnose.json"
$cfg  = Get-JsonTo ($BASE + "/api/config")  "config.json"
if ($null -eq $diag) {
  Note "backend NOT reachable at $BASE - is the app running? (collecting the rest anyway)"
} else {
  Note ("backend reachable at " + $BASE)
  $tsf = $diag.checks | Where-Object { $_.name -eq "ts_fflags" }
  if ($tsf) { Note ("ts_fflags: " + $tsf.detail) }
  else      { Note "ts_fflags row MISSING -> bundle is older than 5ed0e6f (round 57)" }
  $vmr = $diag.checks | Where-Object { $_.name -eq "vlc_mcast_route" }
  if ($vmr) { Note ("vlc_mcast_route: " + $vmr.detail) }
}
foreach ($p in @("$PSScriptRoot\build_info.json", "$PSScriptRoot\..\build_info.json")) {
  if (Test-Path $p) { Copy-Item $p (Join-Path $out "build_info.json") -Force; break }
}

# ------------------------------------------------------------ streams watch -
Note "== passive watch window ($WatchSecs s) - keep TV3 HD playing =="
function Net-Snapshot($tag) {
  try {
    Get-NetAdapterStatistics | Format-List * | Out-File (Join-Path $out ("netstats-" + $tag + ".txt")) -Encoding utf8
  } catch { ("netstats-" + $tag + " failed: " + $_.Exception.Message) | Out-File (Join-Path $out "errors.txt") -Append -Encoding utf8 }
  cmd /c "netstat -s -p udp > ""$out\netstat-$tag.txt"" 2>&1"
}
try {
  Get-NetAdapter | Format-List Name, InterfaceDescription, LinkSpeed, Status, MacAddress, FullDuplex |
    Out-File (Join-Path $out "netadapters.txt") -Encoding utf8
  Get-NetIPAddress -AddressFamily IPv4 | Format-Table IPAddress, InterfaceAlias, PrefixLength -AutoSize |
    Out-File (Join-Path $out "netip.txt") -Encoding utf8
} catch { ("adapter list failed: " + $_.Exception.Message) | Out-File (Join-Path $out "errors.txt") -Append -Encoding utf8 }

Net-Snapshot "before"
$nSnap = 4
for ($i = 1; $i -le $nSnap; $i++) {
  $s = Get-JsonTo ($BASE + "/api/streams") ("streams-" + $i + ".json")
  if ($i -lt $nSnap) { Start-Sleep -Seconds ([int]($WatchSecs / ($nSnap - 1))) }
}
Net-Snapshot "after"

# deltas (locale-independent CIM counters)
try {
  # parse the saved Format-List snapshots (re-reading live counters after the
  # window would measure the wrong interval):
  function Parse-NetStats($file) {
    $h = @{}; $name = ""
    foreach ($ln in Get-Content $file) {
      if ($ln -match "^\s*Name\s*:\s*(.+?)\s*$") { $name = $Matches[1] }
      elseif ($ln -match "^\s*ReceivedDiscardedPackets\s*:\s*(\d+)") { $h[$name + "|disc"] = [int64]$Matches[1] }
      elseif ($ln -match "^\s*ReceivedPacketErrors\s*:\s*(\d+)")     { $h[$name + "|err"]  = [int64]$Matches[1] }
      elseif ($ln -match "^\s*ReceivedUnicastPackets\s*:\s*(\d+)")   { $h[$name + "|uni"]  = [int64]$Matches[1] }
      elseif ($ln -match "^\s*ReceivedBytes\s*:\s*(\d+)")            { $h[$name + "|bytes"] = [int64]$Matches[1] }
    }
    return $h
  }
  $b = Parse-NetStats (Join-Path $out "netstats-before.txt")
  $a = Parse-NetStats (Join-Path $out "netstats-after.txt")
  foreach ($k in $a.Keys) {
    if ($b.ContainsKey($k)) {
      $d = $a[$k] - $b[$k]
      if ($k -like "*|disc" -or $k -like "*|err" -or $d -ne 0) {
        Note ("NIC delta " + $k + " = " + $d)
      }
    }
  }
} catch { ("netstats delta failed: " + $_.Exception.Message) | Out-File (Join-Path $out "errors.txt") -Append -Encoding utf8 }

# ------------------------------------------------------------- backend.log --
Note "== backend.log =="
$log = $null
foreach ($c in @("$PSScriptRoot\_userdata\backend.log",
                 "$PSScriptRoot\..\_userdata\backend.log",
                 "$PSScriptRoot\app\_userdata\backend.log",
                 "$env:APPDATA\PARDIK-SMART-IPTV\backend.log")) {
  if (Test-Path $c) { $log = $c; break }
}
if ($log) {
  Note ("log found: " + $log)
  Get-Content $log -Tail 400 | Out-File (Join-Path $out "backend-log-tail.txt") -Encoding utf8
  Get-Content $log -Tail 5000 | Select-String -Pattern "dead \(exit|CAPPED|overrun|Continuity|kill" |
    Select-Object -Last 120 | ForEach-Object { $_.Line } |
    Out-File (Join-Path $out "backend-kill-lines.txt") -Encoding utf8
  $kills = Get-Content (Join-Path $out "backend-kill-lines.txt") | Select-String "dead \(exit" | Select-Object -Last 5
  foreach ($k in $kills) { Note ("kill: " + $k.Line.Substring(0, [Math]::Min(180, $k.Line.Length))) }
} else {
  Note "backend.log NOT FOUND - put FIELD_DIAG inside the PARDIK-SMART-IPTV folder"
}

# ------------------------------------------------------- hls dir of the row --
$udpSrc = ""; $rowKey = ""
try {
  $s1 = Get-Content (Join-Path $out "streams-1.json") -Raw | ConvertFrom-Json
  $rows = @($s1 | Where-Object { $_.source -like "udp://*" })
  if ($rows.Count -gt 0) {
    $fresh = $rows | Sort-Object { [double]$_.idle_s } | Select-Object -First 1
    $udpSrc = $fresh.source; $rowKey = $fresh.key
    Note ("playing udp row: " + $udpSrc + " key=" + $rowKey + " idle_s=" + $fresh.idle_s +
          " continuity=" + $fresh.continuity_errors + " overruns=" + $fresh.overruns + " bytes_in=" + $fresh.bytes_in)
  } else { Note "no udp:// row in /api/streams (channel not playing as udp?)" }
} catch { ("streams parse failed: " + $_.Exception.Message) | Out-File (Join-Path $out "errors.txt") -Append -Encoding utf8 }
if ($rowKey) {
  foreach ($hd in @("$PSScriptRoot\_userdata\hls\$rowKey", "$PSScriptRoot\..\_userdata\hls\$rowKey",
                    "$env:APPDATA\PARDIK-SMART-IPTV\hls\$rowKey")) {
    if (Test-Path $hd) {
      Get-ChildItem $hd | Sort-Object LastWriteTime | Select-Object -Last 25 Name, Length, LastWriteTime |
        Format-Table -AutoSize | Out-File (Join-Path $out "hls-segments.txt") -Encoding utf8
      break
    }
  }
}

# --------------------------------------------------------- ffmpeg raw probe --
Note "== direct ffmpeg probe (independent of the app) =="
$ff = $null
foreach ($c in @("$PSScriptRoot\tools\ffmpeg.exe", "$PSScriptRoot\..\tools\ffmpeg.exe",
                 "$PSScriptRoot\ffmpeg.exe", "$env:APPDATA\PARDIK-SMART-IPTV\tools\ffmpeg.exe")) {
  if (Test-Path $c) { $ff = $c; break }
}
if (-not $ff) { $ffCmd = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue; if ($ffCmd) { $ff = $ffCmd.Source } }
if (-not $ff) { Note "ffmpeg.exe NOT FOUND - probe skipped" }
else {
  if ($Group -eq "" -and $udpSrc -ne "") {
    if ($udpSrc -match "udp://([^:/]+):(\d+)") { $Group = $Matches[1] + ":" + $Matches[2] }
  }
  if ($Group -eq "") { $Group = "224.3.0.78:10078"; Note "no group detected, using default $Group" }
  # candidate local addresses: parsed egress from diagnose first, then NIC IPs
  $cands = @()
  if ($diag) {
    $vmr2 = $diag.checks | Where-Object { $_.name -eq "vlc_mcast_route" }
    if ($vmr2 -and ($vmr2.detail -match "(\d+\.\d+\.\d+\.\d+)")) { $cands += $Matches[1] }
  }
  try {
    $ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
           ForEach-Object { $_.IPAddress }
    $cands += $ips
  } catch {}
  $cands = $cands | Select-Object -Unique
  if ($cands.Count -eq 0) { $cands = @("") }
  $probeTxt = Join-Path $out "probe.txt"
  $ok = $false
  foreach ($lip in $cands) {
    $url = "udp://" + $Group + $(if ($lip -ne "") { "?localaddr=" + $lip + "&" } else { "?" }) + "buffer_size=8388608&fifo_size=65536&overrun_nonfatal=1&timeout=10000000"
    Note ("probing " + $url)
    cmd /c """$ff"" -hide_banner -i ""$url"" -t 20 -f null NUL > ""$probeTxt"" 2>&1"
    $body = ""
    if (Test-Path $probeTxt) { $body = Get-Content $probeTxt -Raw }
    if ($body -match "Stream #0") {
      Note ("probe SUCCESS via localaddr=" + $(if ($lip) { $lip } else { "default" }))
      $ok = $true
      $contN = ([regex]::Matches($body, "Continuity check failed")).Count
      $overN = ([regex]::Matches($body, "[Cc]ircular buffer overrun|max overrun")).Count
      $streamLine = ($body -split "`n" | Select-String "Stream #0:0" | Select-Object -First 1)
      Note ("probe codec: " + $streamLine)
      Note ("probe continuity-lines=" + $contN + " overrun-lines=" + $overN)
      break
    }
  }
  if (-not $ok) { Note "probe FAILED on every local address (0 bytes?) - saved in probe.txt" }
}

# ------------------------------------------------------------------- A/B -----
if ($AB) {
  Note "== A/B discard_corrupt =="
  try {
    Invoke-WebRequest -Method POST -Uri ($BASE + "/api/settings") -ContentType "application/json" -Body '{"discard_corrupt": false}' -UseBasicParsing -TimeoutSec 15 | Out-Null
    Note "flag turned OFF - RE-TUNE TV3 now (leave the channel and come back)"
    Read-Host "Watch 3 minutes, then press ENTER"
    $verdict = Read-Host "Better, Worse or Same? (b/w/s)"
    Note ("A/B verdict: " + $verdict)
  } finally {
    try {
      Invoke-WebRequest -Method POST -Uri ($BASE + "/api/settings") -ContentType "application/json" -Body '{"discard_corrupt": true}' -UseBasicParsing -TimeoutSec 15 | Out-Null
      Note "flag restored ON (default)"
    } catch { Note "COULD NOT RESTORE the flag - POST /api/settings {discard_corrupt:true} manually!" }
  }
}

# --------------------------------------------------------------- summary ----
Note "== done =="
$desktop = [Environment]::GetFolderPath("Desktop")
$zip = Join-Path $desktop ("FIELDDIAG-" + $ts + ".zip")
$summary | Out-File (Join-Path $out "summary.txt") -Encoding utf8
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $out "*") -DestinationPath $zip -Force
Note ("ZIP: " + $zip)
Write-Host ""
Write-Host "############################################################"
Write-Host ("#  " + $zip)
Write-Host "#  این یک فایل را برای ما بفرستید - تمام.")
Write-Host "############################################################"
