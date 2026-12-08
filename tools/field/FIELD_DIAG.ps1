<#
FIELD_DIAG r7 - PARDIK IPTV field evidence collector (round 60)
Put FIELD_DIAG.bat + FIELD_DIAG.ps1 INSIDE the PARDIK-SMART-IPTV folder
(next to PARDIK-SMART-IPTV.bat and STOP.bat), start the app, put TV3 HD on,
double-click FIELD_DIAG.bat (NOT the .ps1 - the .bat handles the policy).
It collects for ~5 minutes and ALWAYS leaves output behind:
  Desktop\FIELDDIAG-<timestamp>.zip   (or, if zipping itself fails,
  Desktop\FIELDDIAG-<timestamp>\ folder) - send that one item back.
r5 never dies silently (r4's rule): full console transcript, per-section
guards, and the zip is built in a finally block from whatever was collected.
r5 added the measurements round 58 needed (CPU/GPU model, ffmpeg.exe CPU use,
kernel UDP Receive Errors delta, an OFFLINE transcode speed bench) and the
2026-12-08 capture answered with them: i5-3337U 2c/4t, ffmpeg at 171% CPU,
+25 Receive Errors in 90 s (down from +91), and a live tier=tiny at
speed=1.02x.
r6 fixes what that capture exposed about the TOOL itself:
  * the bench now runs the app's real recipe (fps=25 inside -vf, not the
    output -r option that round 59 removed) and benches the two tiers the
    app actually falls back to, light and tiny;
  * the verdict prints the LIVE tier+speed next to the bench numbers, so a
    contended bench can no longer read as "this PC cannot play" while the
    app is in fact keeping up (r5 said exactly that, wrongly);
  * index.m3u8 is captured and every segment in it is size-checked - a
    0-byte segment LISTED in the playlist is the glitch a guest sees;
  * the live row is sampled again AFTER the bench, so "did the governor
    settle?" is answered by the zip and not by memory;
  * the bench temp dir is deleted through .NET, which survives the 8.3 short
    path in %TEMP% (r5 left a TerminatingError in the transcript).
r7 teaches the bench about INTERLACED feeds (round 60). The probe banner
already carries the field order ("(top first)", "(bottom coded first
(swapped))"), and since round 60 the app deinterlaces such a feed on every
transcode tier - bwdif (yadif if the build lacks it) ahead of fps=25 and
scale. A bench that omitted the deinterlacer on an interlaced channel
measured a recipe the app no longer runs and over-rated the box, which is
exactly the GEM Classic/Life/Film/Fit family the 2026-12-08 photos combed
on. r7 prepends the same filter when the banner says interlaced, names it
in the transcript, and leaves progressive feeds on the plain tier recipe.
CONTROL RUN: run the tool once on TV3 HD and once on an H.264/SD channel
(-Group ip:port of the SD channel) and compare the Receive Errors deltas.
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

$VERSION = "r7"
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
$ts  = Get-Date -Format "yyyyMMdd-HHmmss"
$out = Join-Path $env:TEMP ("fielddiag-" + $ts)
New-Item -ItemType Directory -Force -Path $out | Out-Null
$BASE = "http://127.0.0.1:" + $Port
$summary = @()
("FIELD_DIAG " + $VERSION + " - PS " + $PSVersionTable.PSVersion.ToString() +
 " - " + (Get-Date -Format "s")) | Out-File (Join-Path $out "VERSION.txt") -Encoding utf8

function Note($line) {
  Write-Host $line
  $script:summary += $line
}

function Save-Err($what) {
  ("[" + (Get-Date -Format "HH:mm:ss") + "] " + $what) |
    Out-File (Join-Path $out "errors.txt") -Append -Encoding utf8
}

function Get-JsonTo($url, $file) {
  try {
    $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 20
    [IO.File]::WriteAllText((Join-Path $out $file), $r.Content, [Text.Encoding]::UTF8)
    return $r.Content | ConvertFrom-Json
  } catch {
    Save-Err ("GET " + $url + " : " + $_.Exception.Message)
    return $null
  }
}

try { Start-Transcript -Path (Join-Path $out "console.txt") -Force | Out-Null } catch {}

Write-Host "=== FIELD_DIAG $VERSION - do NOT close this window ==="
Write-Host ("Output folder: " + $out)

try {

# ---------------------------------------------------------------- backend ---
Note "== backend =="
$diag = Get-JsonTo ($BASE + "/api/diagnose") "diagnose.json"
$cfg  = Get-JsonTo ($BASE + "/api/config")  "config.json"
if ($null -eq $diag) {
  Note "backend NOT reachable at $BASE - IS THE APP RUNNING? (collecting the rest anyway)"
} else {
  Note ("backend reachable at " + $BASE)
  try {
    $tsf = $diag.checks | Where-Object { $_.name -eq "ts_fflags" }
    if ($tsf) { Note ("ts_fflags: " + $tsf.detail) }
    else      { Note "ts_fflags row MISSING -> bundle is older than 5ed0e6f (round 57)" }
    $vmr = $diag.checks | Where-Object { $_.name -eq "vlc_mcast_route" }
    if ($vmr) { Note ("vlc_mcast_route: " + $vmr.detail) }
  } catch { Save-Err ("diagnose parse: " + $_.Exception.Message) }
}
try {
  foreach ($p in @("$PSScriptRoot\build_info.json", "$PSScriptRoot\..\build_info.json")) {
    if (Test-Path $p) { Copy-Item $p (Join-Path $out "build_info.json") -Force; break }
  }
} catch { Save-Err ("build_info: " + $_.Exception.Message) }

# ------------------------------------------------------------ streams watch -
Note "== passive watch window ($WatchSecs s) - keep TV3 HD playing =="
function Net-Snapshot($tag) {
  try {
    Get-NetAdapterStatistics | Format-List * |
      Out-File (Join-Path $out ("netstats-" + $tag + ".txt")) -Encoding utf8
  } catch { Save-Err ("netstats-" + $tag + ": " + $_.Exception.Message) }
  try { cmd /c "netstat -s -p udp > ""$out\netstat-$tag.txt"" 2>&1" } catch { Save-Err ("netstat $tag : " + $_.Exception.Message) }
}
try {
  Get-NetAdapter | Format-List Name, InterfaceDescription, LinkSpeed, Status, MacAddress, FullDuplex |
    Out-File (Join-Path $out "netadapters.txt") -Encoding utf8
  Get-NetIPAddress -AddressFamily IPv4 | Format-Table IPAddress, InterfaceAlias, PrefixLength -AutoSize |
    Out-File (Join-Path $out "netip.txt") -Encoding utf8
} catch { Save-Err ("adapter list: " + $_.Exception.Message) }

Note "== hardware (round 58's missing measurement #1) =="
try {
  Get-CimInstance Win32_Processor |
    Format-List Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed |
    Out-File (Join-Path $out "cpu.txt") -Encoding utf8
  Get-CimInstance Win32_VideoController |
    Format-List Name, DriverVersion, AdapterRAM |
    Out-File (Join-Path $out "cpu.txt") -Append -Encoding utf8
  $cpuRow = @(Get-CimInstance Win32_Processor)[0]
  if ($cpuRow) { Note ("cpu: " + $cpuRow.Name + " cores=" + $cpuRow.NumberOfCores + "/" + $cpuRow.NumberOfLogicalProcessors + " maxMHz=" + $cpuRow.MaxClockSpeed) }
  $gpuRow = @(Get-CimInstance Win32_VideoController)[0]
  if ($gpuRow) { Note ("gpu: " + $gpuRow.Name) }
} catch { Save-Err ("cpu: " + $_.Exception.Message) }

Note "== ffmpeg.exe CPU use (measurement #2: 100%+ of ALL cores = saturated) =="
try {
  $ffp = @(Get-Process ffmpeg -ErrorAction SilentlyContinue)
  if ($ffp.Count -eq 0) {
    Note "no ffmpeg.exe process running - IS THE CHANNEL PLAYING?"
  } else {
    $c0 = @{}
    foreach ($fp in $ffp) { $c0[$fp.Id] = $fp.TotalProcessorTime.TotalSeconds }
    $t0 = Get-Date
    Start-Sleep -Seconds 10
    $el = ((Get-Date) - $t0).TotalSeconds
    foreach ($fp in @(Get-Process ffmpeg -ErrorAction SilentlyContinue)) {
      if ($c0.ContainsKey($fp.Id)) {
        $pct = [Math]::Round((($fp.TotalProcessorTime.TotalSeconds - $c0[$fp.Id]) / $el) * 100, 1)
        Note ("ffmpeg pid=" + $fp.Id + " cpu=" + $pct + "% (all cores summed, " + [Math]::Round($el) + "s sample)")
      }
    }
  }
} catch { Save-Err ("ffcpu: " + $_.Exception.Message) }

Net-Snapshot "before"
$nSnap = 4
for ($i = 1; $i -le $nSnap; $i++) {
  $s = Get-JsonTo ($BASE + "/api/streams") ("streams-" + $i + ".json")
  if ($i -lt $nSnap) { Start-Sleep -Seconds ([int]($WatchSecs / ($nSnap - 1))) }
}
Net-Snapshot "after"

try {
  function Parse-NetStats($file) {
    $h = @{}; $name = ""
    foreach ($ln in Get-Content $file -ErrorAction SilentlyContinue) {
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
} catch { Save-Err ("netstats delta: " + $_.Exception.Message) }

try {
  $rawB = Get-Content (Join-Path $out "netstat-before.txt") -Raw -ErrorAction SilentlyContinue
  $rawA = Get-Content (Join-Path $out "netstat-after.txt") -Raw -ErrorAction SilentlyContinue
  $mB = [regex]::Match($rawB, "Receive Errors\s*=\s*(\d+)")
  $mA = [regex]::Match($rawA, "Receive Errors\s*=\s*(\d+)")
  if ($mB.Success -and $mA.Success) {
    $dUdp = [int64]$mA.Groups[1].Value - [int64]$mB.Groups[1].Value
    Note ("UDP kernel Receive Errors delta during watch = " + $dUdp + " (0 = the app kept up; >0 = THIS PC dropped datagrams while the NIC counters stayed clean)")
  }
} catch { Save-Err ("udp delta: " + $_.Exception.Message) }

# ------------------------------------------------------------- backend.log --
Note "== backend.log =="
try {
  $log = $null
  foreach ($c in @("$PSScriptRoot\_userdata\backend.log",
                   "$PSScriptRoot\..\_userdata\backend.log",
                   "$PSScriptRoot\app\_userdata\backend.log",
                   "$env:APPDATA\PARDIK-SMART-IPTV\backend.log")) {
    if (Test-Path $c) { $log = $c; break }
  }
  if ($log) {
    Note ("log found: " + $log)
    Get-Content $log -Tail 400 -ErrorAction SilentlyContinue |
      Out-File (Join-Path $out "backend-log-tail.txt") -Encoding utf8
    Get-Content $log -Tail 5000 -ErrorAction SilentlyContinue |
      Select-String -Pattern "dead \(exit|CAPPED|overrun|Continuity|kill" |
      Select-Object -Last 120 | ForEach-Object { $_.Line } |
      Out-File (Join-Path $out "backend-kill-lines.txt") -Encoding utf8
    $kills = Get-Content (Join-Path $out "backend-kill-lines.txt") -ErrorAction SilentlyContinue |
      Select-String "dead \(exit" | Select-Object -Last 5
    foreach ($k in $kills) { Note ("kill: " + $k.Line.Substring(0, [Math]::Min(180, $k.Line.Length))) }
  } else {
    Note "backend.log NOT FOUND - FIELD_DIAG must sit INSIDE the PARDIK-SMART-IPTV folder"
  }
} catch { Save-Err ("log: " + $_.Exception.Message) }

# ------------------------------------------------------- hls dir of the row --
try {
  $udpSrc = ""; $rowKey = ""
  $s1 = Get-Content (Join-Path $out "streams-1.json") -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
  $rows = @($s1 | Where-Object { $_.source -like "udp://*" })
  if ($rows.Count -gt 0) {
    $fresh = $rows | Sort-Object { [double]$_.idle_s } | Select-Object -First 1
    $udpSrc = $fresh.source; $rowKey = $fresh.key
    Note ("playing udp row: " + $udpSrc + " key=" + $rowKey + " idle_s=" + $fresh.idle_s +
          " tier=" + $fresh.transcode_tier_name + " speed=" + $fresh.speed_last +
          " corrupt=" + $fresh.corrupt_lines +
          " continuity=" + $fresh.continuity_errors + " overruns=" + $fresh.overruns + " bytes_in=" + $fresh.bytes_in)
  } else { Note "no udp:// row in /api/streams (channel not playing as udp?)" }
  if ($rowKey) {
    foreach ($hd in @("$PSScriptRoot\_userdata\hls\$rowKey", "$PSScriptRoot\..\_userdata\hls\$rowKey",
                      "$env:APPDATA\PARDIK-SMART-IPTV\hls\$rowKey")) {
      if (Test-Path $hd) {
        Get-ChildItem $hd | Sort-Object LastWriteTime | Select-Object -Last 25 Name, Length, LastWriteTime |
          Format-Table -AutoSize | Out-File (Join-Path $out "hls-segments.txt") -Encoding utf8
        # r6: the playlist itself, and a size check of every segment it lists.
        # r5 only listed the folder, where a 0-byte file is normal for one
        # moment (ffmpeg opens the next segment before it fills it) - what a
        # guest actually sees is a 0-byte segment PUBLISHED in index.m3u8.
        $m3u8 = Join-Path $hd "index.m3u8"
        if (Test-Path $m3u8) {
          Copy-Item $m3u8 (Join-Path $out "index.m3u8") -Force -ErrorAction SilentlyContinue
          $listed = @(Get-Content $m3u8 -ErrorAction SilentlyContinue | Where-Object { $_ -match '^seg[^#]*\.ts$' })
          $bad = 0
          foreach ($seg in $listed) {
            $sp = Join-Path $hd $seg
            if (-not (Test-Path $sp)) { $bad = $bad + 1 }
            elseif ((Get-Item $sp).Length -eq 0) { $bad = $bad + 1 }
          }
          $onDisk = @(Get-ChildItem $hd -Filter "seg*.ts")
          $emptyDisk = @($onDisk | Where-Object { $_.Length -eq 0 }).Count
          Note ("hls: " + $onDisk.Count + " segments on disk (" + $emptyDisk + " empty right now), playlist lists " +
                $listed.Count + ", of which " + $bad + " are missing or 0 bytes" +
                $(if ($bad -gt 0) { "  <-- THE GUEST SAW THIS" } else { " (clean)" }))
        } else { Note "hls: index.m3u8 not found in the session folder" }
        break
      }
    }
  }
} catch { Save-Err ("streams/hls: " + $_.Exception.Message) }

# --------------------------------------------------------- ffmpeg raw probe --
Note "== direct ffmpeg probe (independent of the app) =="
try {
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
    $cands = @()
    if ($diag) {
      try {
        $vmr2 = $diag.checks | Where-Object { $_.name -eq "vlc_mcast_route" }
        if ($vmr2 -and ($vmr2.detail -match "(\d+\.\d+\.\d+\.\d+)")) { $cands += $Matches[1] }
      } catch {}
    }
    try {
      $ips = Get-NetIPAddress -AddressFamily IPv4 |
             Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
             ForEach-Object { $_.IPAddress }
      $cands += $ips
    } catch {}
    $cands = @($cands | Select-Object -Unique)
    if ($cands.Count -eq 0) { $cands = @("") }
    $probeTxt = Join-Path $out "probe.txt"
    $ok = $false
    foreach ($lip in $cands) {
      $q = ""
      if ($lip -ne "") { $q = "?localaddr=" + $lip + "&" } else { $q = "?" }
      $url = "udp://" + $Group + $q + "buffer_size=8388608&fifo_size=65536&overrun_nonfatal=1&timeout=10000000"
      Note ("probing " + $url)
      cmd /c """$ff"" -hide_banner -i ""$url"" -t 20 -f null NUL > ""$probeTxt"" 2>&1"
      $body = ""
      if (Test-Path $probeTxt) { $body = Get-Content $probeTxt -Raw -ErrorAction SilentlyContinue }
      if ($body -match "Stream #0") {
        $via = "default"
        if ($lip -ne "") { $via = $lip }
        Note ("probe SUCCESS via localaddr=" + $via)
        $ok = $true
        $contN = ([regex]::Matches($body, "Continuity check failed")).Count
        $overN = ([regex]::Matches($body, "[Cc]ircular buffer overrun|max overrun")).Count
        $streamLine = ($body -split "`n" | Select-String "Stream #0:0" | Select-Object -First 1)
        Note ("probe codec: " + $streamLine)
        # r7: field order rides the same banner line the app parses
        # (INTERLACED_RE in iptv_backend.py). The bench must deinterlace
        # exactly when the app does, or its speed number measures a
        # recipe nobody runs.
        $script:deint = ""
        $script:feedInterlaced = $false
        if ($body -match "(top|bottom) (coded )?first( \(swapped\))?\)") {
          $script:feedInterlaced = $true
          $flist = cmd /c """$ff"" -hide_banner -filters 2>&1"
          if (($flist | Out-String) -match "(?m)^\s*\S+\s+bwdif\s+V->V") {
            $script:deint = "bwdif=0:-1:1,"
          } elseif (($flist | Out-String) -match "(?m)^\s*\S+\s+yadif\s+V->V") {
            $script:deint = "yadif=0:-1:1,"
          }
          Note ("probe field order: INTERLACED - the bench prepends " + ($script:deint -replace ",$", "") + " like the app's round-60 recipe")
        } else {
          Note "probe field order: progressive (or unstated) - the bench runs the plain tier recipe"
        }
        Note ("probe continuity-lines=" + $contN + " overrun-lines=" + $overN)
        break
      }
    }
    if (-not $ok) { Note "probe FAILED on every local address (0 bytes?) - raw output saved in probe.txt" }
  }
} catch { Save-Err ("probe: " + $_.Exception.Message) }

# ------------------------------------------------- offline transcode bench --
Note "== offline speed bench (measurement #3: the real ceiling of this PC) =="
try {
  if (-not $ff) { Note "bench skipped: no ffmpeg.exe found" }
  elseif (-not $ok) { Note "bench skipped: the live probe never succeeded" }
  else {
    Note ("bench runs WHILE the app keeps playing - numbers are worst case")
    $benchDir = Join-Path $env:TEMP ("fdbench-" + $ts)
    New-Item -ItemType Directory -Force -Path $benchDir | Out-Null
    $cap = Join-Path $benchDir "cap.ts"
    Note ("capturing 30 s of the live feed with -c copy ...")
    cmd /c """$ff"" -hide_banner -loglevel error -y -i ""$url"" -t 30 -c copy ""$cap"" 2>&1" | Out-Null
    if (-not (Test-Path $cap)) {
      Note "bench capture FAILED (no file written)"
    } else {
      Note ("captured " + [Math]::Round((Get-Item $cap).Length / 1MB, 1) + " MB - two offline transcode runs now")
      # r6: these are the app's OWN two fallback tiers, argument for argument
      # (round 59 put the 25 fps cap in the -vf chain; the old "-r 25" bench
      # measured a recipe the app no longer runs, and on ffmpeg 4.2.x that
      # recipe encoded every frame anyway). tier0/veryfast/1280 measured
      # speed=0.593x on the field box on 2026-12-08 and is not repeated -
      # the question now is which fallback tier this PC can hold.
      if ($null -eq $script:deint) { $script:deint = "" }
      $benchVf = $script:deint + "fps=25,scale='min(960,iw)':-2"
      Note ("bench -vf for BOTH tiers (r7): " + $benchVf)
      $benches = @(
        @{ tag = "tier1-light-superfast-960-fps25"; extra = @("-preset", "superfast", "-vf", $benchVf) },
        @{ tag = "tier2-tiny-ultrafast-960-fps25"; extra = @("-preset", "ultrafast", "-vf", $benchVf) }
      )
      $script:benchSpeed = @()
      foreach ($b in $benches) {
        $blog = Join-Path $benchDir ("bench-" + $b.tag + ".txt")
        $cmdLine = """$ff"" -hide_banner -y -stats -i ""$cap"" -map 0:v:0 -an -c:v libx264 " + ($b.extra -join " ") + " -tune zerolatency -pix_fmt yuv420p -crf 23 -f null NUL"
        cmd /c "$cmdLine > ""$blog"" 2>&1"
        $body = ""
        if (Test-Path $blog) { $body = Get-Content $blog -Raw -ErrorAction SilentlyContinue }
        $spd = "?"; $fr = "?"
        $ms = [regex]::Matches($body, 'speed=\s*([0-9.]+)x')
        if ($ms.Count -gt 0) { $spd = $ms[$ms.Count - 1].Groups[1].Value + "x" }
        $fm = [regex]::Matches($body, 'frame=\s*(\d+)\s')
        if ($fm.Count -gt 0) { $fr = $fm[$fm.Count - 1].Groups[1].Value }
        Note ("bench " + $b.tag + " -> FINAL speed=" + $spd + " frames=" + $fr)
        $sv = 0.0
        if ([double]::TryParse(($spd -replace "x$", ""), [ref]$sv)) { $script:benchSpeed += $sv }
        Copy-Item $blog (Join-Path $out ("bench-" + $b.tag + ".txt")) -Force -ErrorAction SilentlyContinue
      }
      # r6: a bench that runs WHILE the app plays is a contended bench. r5
      # printed "this PC cannot transcode" from 0.593x/0.738x while the app
      # itself was holding speed=1.02x at tier tiny - the two lines
      # contradicted each other in the same summary.txt. So the verdict now
      # reads the live row too and says which of the two cases it is.
      $liveTier = "?"; $liveSpeed = "?"
      try {
        $ls = Get-JsonTo ($BASE + "/api/streams") "streams-bench.json"
        $lrow = @($ls | Where-Object { $_.source -like "udp://*" } | Sort-Object { [double]$_.idle_s } | Select-Object -First 1)
        if ($lrow.Count -gt 0) { $liveTier = $lrow[0].transcode_tier_name; $liveSpeed = $lrow[0].speed_last }
      } catch { Save-Err ("bench live row: " + $_.Exception.Message) }
      Note ("live app during the bench: tier=" + $liveTier + " speed=" + $liveSpeed)
      $slow = @($script:benchSpeed | Where-Object { $_ -lt 1.0 }).Count
      if ($liveSpeed -ne "?" -and [double]$liveSpeed -ge 1.0) {
        Note ("VERDICT: the app IS keeping up (live speed=" + $liveSpeed + " at tier " + $liveTier +
              "). The bench numbers are worst case - they were measured while the app played, so they only say what a SECOND stream would cost.")
      } elseif ($script:benchSpeed.Count -eq 0) {
        Note "VERDICT: no bench produced a speed= number - the encode never ran (see bench-*.txt in the zip). Send it anyway; the live numbers above still say something."
      } elseif ($slow -eq $script:benchSpeed.Count) {
        Note "VERDICT: neither bench reached 1.0x AND the live transcode is behind - this PC cannot transcode this channel live. The grey blocks are the CPU, not the cable: play the SD version of the channel."
      } else {
        Note ("VERDICT: mixed - " + $slow + " of " + $script:benchSpeed.Count +
              " benches under 1.0x and live speed=" + $liveSpeed + ". Send the zip; the tier that holds is in these numbers.")
      }
    }
    # r6: Remove-Item -Recurse on a path under the 8.3 short name (%TEMP% is
    # C:\Users\YAALI~1\... on the field box) died with "An object at the
    # specified path C:\Users\YAALI~1 does not exist" and printed a
    # TerminatingError into the transcript. .NET deletes it without asking
    # PowerShell to resolve the short name.
    try { [IO.Directory]::Delete($benchDir, $true) } catch { Save-Err ("bench cleanup: " + $_.Exception.Message) }
  }
} catch { Save-Err ("bench: " + $_.Exception.Message) }

# --------------------------------------- final live state (r6: did it settle?)
Note "== live state AFTER the bench =="
try {
  $s5 = Get-JsonTo ($BASE + "/api/streams") "streams-5.json"
  $u5 = Get-JsonTo ($BASE + "/api/udpstats") "udpstats-2.json"
  $n5 = 0
  foreach ($r in @($s5)) {
    if ($r.source -like "udp://*") {
      $n5 = $n5 + 1
      Note ("live: " + $r.source + " tier=" + $r.transcode_tier_name + " speed=" + $r.speed_last +
            " corrupt=" + $r.corrupt_lines + " restarts=" + $r.restarts +
            " continuity=" + $r.continuity_errors + " bytes_in=" + $r.bytes_in)
    }
  }
  if ($n5 -eq 0) { Note "live: no udp:// session any more (the guest left the channel)" }
  if ($u5 -and $null -ne $u5.in_errors) {
    Note ("udpstats after everything: in_errors=" + $u5.in_errors + " delta=" + $u5.delta +
          " rate_per_min=" + $u5.rate_per_min)
  } else { Note "udpstats: not readable (non-Windows or the counter is unavailable)" }
} catch { Save-Err ("final live state: " + $_.Exception.Message) }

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

} catch {
  Note ("FATAL at line " + $_.InvocationInfo.ScriptLineNumber + ": " + $_.Exception.Message)
  Save-Err ("FATAL: " + $_.ToString())
} finally {

# --------------------------------------------------------------- package ----
Note "== packing =="
$summary | Out-File (Join-Path $out "summary.txt") -Encoding utf8
try { Stop-Transcript | Out-Null } catch {}
$desktop = [Environment]::GetFolderPath("Desktop")
$zip = Join-Path $desktop ("FIELDDIAG-" + $ts + ".zip")
$folder = Join-Path $desktop ("FIELDDIAG-" + $ts)
$packed = $null
try {
  if (Test-Path $zip) { Remove-Item $zip -Force }
  Compress-Archive -Path (Join-Path $out "*") -DestinationPath $zip -Force
  if (Test-Path $zip) { $packed = $zip }
} catch { Save-Err ("zip: " + $_.Exception.Message) }
if (-not $packed) {
  try {
    Copy-Item $out $folder -Recurse -Force
    $packed = $folder
  } catch { $packed = $out }
}
Note ("OUTPUT: " + $packed)
Write-Host ""
Write-Host "############################################################"
Write-Host ("#  SEND THIS: " + $packed)
Write-Host "#  این یک مورد را برای ما بفرستید - تمام."
Write-Host "############################################################"
}
