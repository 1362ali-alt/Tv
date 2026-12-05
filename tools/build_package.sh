#!/usr/bin/env bash
# Build the Windows distribution zip.
#
# Default build is Pardik's residential IPTV client for the Ronika Palace
# complex in Kahak (MODE=residential). MODE=hotel builds the same code with the
# hospitality platform switched on - only mode.txt and the file name differ.
#
# MODE=portable is the self-contained bundle (python + ffmpeg + VLC, ~221 MB
# unpacked). MODE=slim (round 47) is the same build minus tools/vlc: VLC alone
# is 121 MB of that 221 MB, and the app does not require a bundled copy -
# find_vlc() also searches %ProgramFiles%, %ProgramFiles(x86)% and
# %LOCALAPPDATA%, and ensure_vlc() downloads and unpacks the pinned portable
# 3.0.21 on demand. python and ffmpeg still ship, so this is NOT MODE=lite,
# which shipped no runtime at all and failed in the field.
# Read README-SLIM-FA.md inside the bundle before choosing it: if the LAN has no
# internet AND the box has no installed VLC, the VLC fallback is unavailable,
# and launch.ps1 records a 2026-11-23 field proof that the bundled VLC played a
# live channel while python/ffmpeg received 0 bytes, because Windows had granted
# VLC a firewall allowance it never granted our executables.
set -e
cd "$(dirname "$0")/.."
VER="2.7.2.06"
MODE="${MODE:-residential}"
COMMIT=$(git -C /home/user/Tv rev-parse --short HEAD 2>/dev/null || echo unknown)
case "$MODE" in
  residential) OUT="dist/PARDIK-IPTV-RonikaPalace-Kohak-Win10-x64-${VER}-${COMMIT}.zip" ;;
  hotel)       OUT="dist/PARDIK-SMART-IPTV-Win10-x64-${VER}-${COMMIT}.zip" ;;
  portable)    OUT="dist/PARDIK-IPTV-PORTABLE-${VER}-${COMMIT}.zip" ;;
  lite)        OUT="dist/PARDIK-IPTV-PORTABLE-LITE-${VER}-${COMMIT}.zip" ;;
  slim)        OUT="dist/PARDIK-IPTV-SLIM-${VER}-${COMMIT}.zip" ;;
  source)      OUT="dist/PARDIK-SOURCE-${COMMIT}.zip" ;;
  *) echo "unknown MODE=$MODE (residential|hotel|portable|slim|lite|source)" >&2; exit 1 ;;
esac
if [ "$MODE" = "source" ]; then
    # the whole program source, for review: app, assets, installer, docs
    STAGE=$(mktemp -d)
    mkdir -p "$STAGE/PARDIK-SOURCE"
    cp -r windows_app/app "$STAGE/PARDIK-SOURCE/app"
    rm -rf "$STAGE/PARDIK-SOURCE/app/_userdata"
    cp -r windows_app/app_assets "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp -r windows_app/install "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp -r windows_app/tools "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp windows_app/PORTABLE.bat windows_app/PARDIK-SMART-IPTV.bat \
       windows_app/PARDIK-SMART-IPTV-silent.vbs windows_app/DIAGNOSE.bat \
       windows_app/headend.txt \
       windows_app/README-FA.md windows_app/README-EN.md \
       windows_app/README-PORTABLE-FA.md "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp analysis/REVERSE_ENGINEERING_REPORT.md "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp analysis/HANDOFF_REPORT.md "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp tools/build_package.sh tools/fetch_portable_deps.sh "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    # G13 (round 43): this bundle is the "whole program source, for review", but
    # it omitted the two artifacts that actually evidence the review - the
    # defect register and the test harness that pins each fix. Without them a
    # reviewer sees the code but cannot check any claim made about it. The mock
    # head-end is included too, since the tests need it. node_modules is not
    # (it is regenerable from package.json and would dwarf the source).
    cp analysis/DEFECTS_R39.md "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    # Round 48: the release body hit GitHub's 125,000-character cap, so the 28
    # Persian field-night narratives for builds 93b17e5..2f13813 moved out of the
    # release page into this archive. They are part of the review record, so the
    # source bundle ships them; the release page points here.
    cp analysis/RELEASE_NOTES_ARCHIVE.md "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    cp tools/mock_iptv_server.py tools/mock_img.png \
       tools/extract_headend.py "$STAGE/PARDIK-SOURCE/" 2>/dev/null || true
    mkdir -p "$STAGE/PARDIK-SOURCE/smoke"
    cp tools/smoke/test_ws.py tools/smoke/test_picker.js tools/smoke/smoke.js \
       tools/smoke/test_ad.js tools/smoke/test_h7_eof.py \
       tools/smoke/test_h8_ended.js \
       tools/smoke/test_p1_vlc_dedupe.py tools/smoke/test_p1_vlc_spawn.js \
       tools/smoke/test_p2_hd_dropout.py tools/smoke/test_p3_start_latency.py \
       tools/smoke/test_p4_stale_error.py \
       tools/smoke/test_slim_boot.js \
       tools/smoke/test_m2_reconnect.py tools/smoke/test_m4_epg_id.py \
       tools/smoke/test_n1_proxy_scheme.py \
       tools/smoke/test_e1_proxy_bypass.py \
       tools/smoke/test_e2_ffmpeg_proxy_env.py \
       tools/smoke/test_b4_fifo_unit.py tools/smoke/test_a1_local_ip.py \
       tools/smoke/test_b2_cold_group.py tools/smoke/test_b5_protocol_label.py \
       tools/smoke/test_d1_origin_gate.py tools/smoke/test_b6_playgen.js \
       tools/smoke/test_r51_review.py \
       tools/smoke/package.json tools/smoke/package-lock.json \
       "$STAGE/PARDIK-SOURCE/smoke/" 2>/dev/null || true
    cat > "$STAGE/PARDIK-SOURCE/TESTING.txt" <<'TEOF'
How to reproduce the verification of this build
-----------------------------------------------
No head-end, no ffmpeg and no Windows are needed for the unit/wire tests.

1. Protocol and playback-source logic (no server at all):
       cd smoke && node test_picker.js
   48 assertions: source ordering for all 10 protocol modes, a 504-combination
   sweep proving no "auto" label survives, the VOD field mapping, the
   multi-episode chooser, and (M1, round 48) 13 assertions that a channel's
   source order is decided by ITS OWN multicast group's probe result rather than
   by whichever group happened to be probed first.

2. Remote-control WebSockets (no server at all):
       python3 smoke/test_ws.py
   58 assertions in three layers: bean-schema decoding, a real TCP socket
   (handshake, acks, PONG opcode, event queue) and a deterministic regression
   for the handshake over-read.

3. Full UI smoke test against a running backend:
       python3 mock_iptv_server.py &        # mock head-end on :8030
       IPTV_PORT=8799 IPTV_HOST=127.0.0.1 IPTV_SERVER_IP=127.0.0.1 IPTV_SERVER_PORT=8030 IPTV_VLC_FETCH=0 IPTV_SWEEP=0 IPTV_FFMPEG_FETCH=0 python3 app/iptv_backend.py &
       cd smoke && npm ci && BASE=http://127.0.0.1:8799 node smoke.js
   EXPECT ZERO ERRORS. (An earlier revision of this file claimed six errors
   were "environmental and expected without ffmpeg.exe". That was wrong and was
   disproved in round 44: with a real ffmpeg on PATH the same six failures
   persisted. Four were a dialog-timing bug in the app (H4: /api/diagnose
   blocks ~6 s locally and ~20 s in the field, while the dialog used to open
   only AFTER it resolved) plus a fixed 4 s sleep in the test itself, and two
   were the test clicking a bouquet row and expecting a channel to play (H6).
   All six are fixed; anything reported now is a real regression.)

4. Advert pre-roll, with every guard instrumented:
       BASE=http://127.0.0.1:8799 node smoke/test_ad.js
   Prints which guard in startAdCheck() would stop the v2.7.2.06 pre-roll
   (settings.activeAdv, playlist channel, liveType), the GetNextAdv request and
   response, and whether #ad-countdown actually became visible.

5. What happens when a stream ends (needs a real ffmpeg):
       BASE=http://127.0.0.1:8799 python3 smoke/test_h7_eof.py
       BASE=http://127.0.0.1:8799 node smoke/test_h8_ended.js
   test_h7_eof.py drives the backend: a finite MSE-safe source
   (mock_media/safe.ts, generated by the mock on first run) is watched until
   ffmpeg exits with code 0, and it asserts the session is restarted twice and
   then records an honest error instead of sitting alive=false / error=null.
   test_h8_ended.js drives the browser: it asserts the main player arms
   #video.onended, that firing "ended" replays the source once, and that
   repeated events are bounded and finally show a panel that says the stream
   ended rather than blaming the decoder.

6. Injecting a head-end control message by hand:
       curl "http://127.0.0.1:8030/mock/ws?kind=prg&type=1&value=9"
       curl "http://127.0.0.1:8799/api/ws/events"
   The first simulates "force channel 9"; the second must show it decoded to
   channel_number 8 (the APK is 1-based, the player 0-based).

7. The ffmpeg recovery options adopted from the APK (needs a real ffmpeg, no
   server):
       IPTV_FFMPEG=/path/to/ffmpeg python3 smoke/test_m2_reconnect.py
   21 assertions. The APK's own player (IjkVideoView.createPlayer(), lines
   633-680 of the extracted source) asks ffmpeg for reconnect=1 /
   reconnect_at_eof=1 / reconnect_delay_amx=2. This port adopts three options
   (-reconnect, -reconnect_streamed, -reconnect_delay_max) and deliberately NOT
   -reconnect_at_eof, because here EOF is a meaningful state: H7 finalises the
   playlist and H8 tells the resident the channel ended. The test pins both the
   adoption and the exclusion, and above all the safety gate: an http-protocol
   option reaching a udp/rtsp input makes ffmpeg refuse to start, so the gate is
   the URL scheme and these assertions prove udp and rtsp sessions never see it.
   The option NAMES are probed from the binary at runtime, exactly as
   rtsp_timeout_opt() probes -stimeout vs -timeout, because an option ffmpeg does
   not know is not ignored - it prevents startup. Verified stable across ffmpeg
   4.2.2 (the shipped Windows binary) and 9.0.2.

8. The programme-guide id guard (no server needed; it starts its own mock):
       python3 smoke/test_m4_epg_id.py
   19 assertions. GetLiveEPG's liveId is an int in the APK
   (getEpgInfoData(int p4, ...) fed LiveTV.getId()), but channels imported from a
   local M3U file get ids like "m3u-7", which the port used to forward to the
   head-end - a request that can never succeed. The test spies on api_get to prove
   nine non-integer forms are skipped with NO call to the head-end, four genuine
   ids are still forwarded and forwarded as an int, and the mock still returns a
   real six-programme guide for liveId=1 - the guard must not over-reach. It runs
   its own mock instance on a free port (MOCK_PORT), so it needs nothing started
   by hand.

9. The fetch-boundary audit (no server needed; it starts its own):
       python3 smoke/test_n1_proxy_scheme.py
   39 assertions. /proxy?url= and /stream/play?src= used to pass a caller-supplied
   URL straight to urllib, and classify() has no file:// branch, so a local file
   URL fell through to its "http" default and was fetched: file:///…/canary.m3u8
   answered 200 WITH THE FILE'S OWN BYTES. Both routes are now behind a scheme
   allowlist (http/https for the proxy, plus udp/rtp/rtsp for playback).
   The test proves both directions, because a security gate that quietly breaks
   playback is worse than no gate: nine legitimate source forms must still be
   allowed - including the field head-end's single-slash "udp:/@224.3.0.3:10003",
   which is why the gate runs AFTER norm_media_url() - while ten hostile ones
   (file, data, ftp, gopher, javascript, empty, relative) are refused; a real
   http playlist and segment must still proxy, the segment byte-for-byte; and
   canary bytes must appear in no response. It also covers the same hole through
   the playlist-import URL, the None-vs-missing response status that used to
   answer "%d format: a real number is required, not NoneType", and the
   /api/raw + /api/img path parameters, where the URLs built for the values the
   page really sends are asserted byte-identical to the pre-fix strings.

10. The round-50 group (the proxy, the udp buffer, the local IP, the multicast
    warm-up, the protocol label, the zap race and the origin gate). All eight are
    self-contained: they start whatever they need and close it. Together they are
    200 assertions, none of which needs a head-end, a multicast source or Windows.

       python3 smoke/test_e1_proxy_bypass.py     (9)
       python3 smoke/test_e2_ffmpeg_proxy_env.py (15)
       python3 smoke/test_b4_fifo_unit.py        (17)
       python3 smoke/test_a1_local_ip.py         (21)
       python3 smoke/test_b2_cold_group.py       (35)
       python3 smoke/test_b5_protocol_label.py   (56)
       python3 smoke/test_d1_origin_gate.py      (21)
       node      smoke/test_b6_playgen.js        (26)

   test_e1 spawns a recording proxy and a live origin, then proves a raw urlopen
   of the head-end went TO THE PROXY as an absolute URI and got 502, while the
   same request on the backend's own _NO_PROXY opener reached the origin
   directly and read b'ok'. Every call site that talks to the head-end is now on
   that opener. The field machines run a proxy - launch.ps1:258 already had to
   defeat one for PowerShell, with $req.Proxy=$null, and its comment names
   Psiphon/Nova - so the worst case this closed is a box that lists channels and
   shows an EPG and still never gets a picture.

   test_e2 is the second half of the same defect, found while proving the first.
   ffmpeg reads http_proxy/all_proxy from its ENVIRONMENT and tunnels the input
   through it. It now exports http_proxy=http://127.0.0.1:1 (a port nothing
   listens on), asserts that a plain ffmpeg run in that environment really does
   die with "Connection to tcp://127.0.0.1:1 failed" - otherwise the test proves
   nothing - and then runs the shipped session against a real MPEG-TS asset over
   a real HTTP server and requires a playlist AND a multi-megabyte segment whose
   first byte is the 0x47 sync byte. The fix is direct_env(): a copy of
   os.environ with all eight proxy names removed, passed as env= to the ffmpeg
   Popen. It never mutates os.environ, so the backend's own fetches are
   unaffected, and it keeps PATH/TEMP/SystemRoot, which ffmpeg needs.

   test_b4 checks the unit of -fifo_size. For the udp demuxer ffmpeg documents
   it "in 188-byte packets", so the value that used to ship (1000000) was not the
   "1M" the commit message announced but 188 MB - 34.9x the default. The test
   reads the unit from ffmpeg itself and measures VmSize from /proc for a live
   child at three sizes: the deltas track fifo_size x 188 within 0.2 MB while RSS
   moves by tens of kB, i.e. it is reserved address space. The shipped value is
   now 65536, which saves 167.5 MB of VmSize per udp session - and on this
   line-up essentially every channel is udp.

   test_a1 covers detect_local_ip(), which used to ask only "which NIC owns the
   DEFAULT route" by connecting to 10.255.255.255, while detect_network() takes
   the mac and interface from the highest-ranked WIRED adapter. On a two-NIC box
   the reported ip and the reported mac described different adapters. The test
   builds the topology in a private network namespace (unshare -rn, both
   addresses on one NIC - the sandbox has no permission to add interfaces, which
   is recorded as a limitation) and shows the old code returning 127.0.1.1 for
   all four strategies, so GetRoomInfo/UpdateClient reported ip=127.0.1.1 to the
   head-end. The shipped version asks the head-end first and keeps two loopback
   guards. It also pins the bonus defect found on the way: local_subnet() now
   refuses a 127.x or 169.254.x base instead of sweeping 253 addresses of it.

   test_b2 is about the 10-second early kill that used to sit in
   StreamSession.check(). It fired while _multicast_probe(secs=3.0) was still
   counting bytes, and the field captures show a group flowing only 45-60 seconds
   after its FIRST IGMP join - so a channel that was about to work was killed as
   dead, and schedule_multicast_probe() probes the first three multicast urls, so
   MULTICAST["groups"] at t+10s often described a different channel. The kill is
   gone; check() now carries probe_verdict()'s sentence into the overlay text and
   CONNECTION.note. The suite also asserts the timer ordering across two files,
   against the shipped backend: MC_FIRST_GRACE=75 < hls.js manifestLoadingTimeOut
   85000 for udp < the page's _playW watchdog 88000, and it compares urls with
   mc_url_key() so a single-slash "udp:/@…" key matches its normalised form.

   test_b5 is the protocol LABEL. StreamSession re-derived "protocol" from a
   caller-supplied proto= parameter in three argv sites. The measurement section
   runs four real argv variants against a real TS over http through ffmpeg: the
   udp label adds -buffer_size/-fifo_size/-overrun_nonfatal/-timeout and ffmpeg
   answers "Option buffer_size not found" with exit 8 - a total failure to open
   the input, not a degraded stream. The page cannot send a label that disagrees
   with its src, but a hand-crafted GET /stream/play?src=http…&proto=udp on the
   loopback listener can, which is the same confused-deputy class as round 49's
   N1. StreamSession.__init__ now re-derives protocol from the URL for the http
   branch too, and the suite pins the reverse direction as well: a real udp://,
   a single-slash udp:/@, rtp:// and rtsp:// keep their own options under any
   label and never acquire -reconnect* (which the 4.2.2 build in the field does
   not even have).

   test_d1 is the origin gate. do_OPTIONS answered every preflight with
   Access-Control-Allow-Origin: * and Allow-Headers: *, and do_POST ran
   json.loads(body) whatever the Content-Type - so a guest web page on the same
   machine, or anything in the LAN if the box is ever bound there, could POST a
   "simple" text/plain body to /api/settings and move the box to a rogue
   head-end. Reads were already safe (_send sets no ACAO), so only the write half
   was open: the half that takes the picture away. The rule now is: no Origin
   accepted, Origin: null refused (any site can mint that from a sandboxed
   iframe), loopback hosts accepted, an Origin whose host equals the Host header
   accepted (so a proxied or previewed deployment keeps working), everything else
   403 plus an append_log("blocked …"). do_OPTIONS is 204 with only Allow. The
   test drives the real Handler over a real socket and proves both directions:
   hostile Origins are refused and change nothing, while same-origin and
   Origin-less traffic still gets the page, a byte-identical /proxy (1497/1497),
   a rewritten playlist and a 204 preflight. DNS rebinding is explicitly NOT
   closed by an Origin rule; it needs a Host allowlist, and a wrong Host verdict
   would 403 the channel list, so it is recorded as an open item rather than
   guessed.

   test_b6_playgen.js lifts app.js and asserts the zap race structurally:
   playItem takes a generation token, each of its three awaits is followed by a
   guard, and every player mutation sits after the last guard. Before the fix two
   zaps inside one window ran both invocations to completion and the OLDER one
   finished last, destroying the newer channel's S.hls. The key assertion is that
   the newest invocation is never stale to itself. It also pins ب‌-۷: a re-arm
   (stopVideo(false)) still destroys hls.js and resets the <video> but no longer
   POSTs name="" to the hotel PMS and no longer closes the external player, while
   the real exit still does both. Every needle is line-anchored and the suite
   fails loudly if a needle is not found at all - it once passed by matching its
   own comment.

DEFECTS_R39.md is the register: every item cites the decompiled class and line
it came from and the file:line it was fixed in, including the ones that were
investigated and rejected as non-defects.
TEOF
    find "$STAGE" -name "__pycache__" -type d -exec rm -rf {} +
    cd "$STAGE"
    zip -qr "/home/user/Tv/$OUT" PARDIK-SOURCE
    cd /home/user/Tv
    rm -rf "$STAGE"
    ls -la "$OUT"
    python3 -c "import hashlib,sys,zipfile; b=open(sys.argv[1],'rb').read(); print('entries =', len(zipfile.ZipFile(sys.argv[1]).namelist()), '| bytes =', len(b)); print('sha256  =', hashlib.sha256(b).hexdigest())" "$OUT"
    exit 0
fi
rm -f "$OUT"
mkdir -p dist
# stage a clean copy
STAGE=$(mktemp -d)
mkdir -p "$STAGE/PARDIK-SMART-IPTV"
cp -r windows_app/app "$STAGE/PARDIK-SMART-IPTV/app"
cp -r windows_app/app_assets "$STAGE/PARDIK-SMART-IPTV/app_assets"
cp -r windows_app/install "$STAGE/PARDIK-SMART-IPTV/install"
cp -r windows_app/tools "$STAGE/PARDIK-SMART-IPTV/tools"
cp windows_app/PARDIK-SMART-IPTV.bat windows_app/PARDIK-SMART-IPTV-silent.vbs \
   windows_app/DIAGNOSE.bat \
   windows_app/README-FA.md windows_app/README-EN.md "$STAGE/PARDIK-SMART-IPTV/"
# every screenshot of the title bar must identify the exact build running
COMMIT=$(git -C /home/user/Tv rev-parse --short HEAD 2>/dev/null || echo unknown)
printf '{"commit": "%s", "date": "%s"}\n' "$COMMIT" "$(date -u +%Y%m%d-%H%M)" \
  > "$STAGE/PARDIK-SMART-IPTV/build_info.json"
if [ "$MODE" = "portable" ] || [ "$MODE" = "slim" ] || [ "$MODE" = "lite" ]; then
    # everything stays inside the folder: data_dir() sees portable.flag
    printf 'portable\r\n' > "$STAGE/PARDIK-SMART-IPTV/portable.flag"
    cp windows_app/PORTABLE.bat "$STAGE/PARDIK-SMART-IPTV/PORTABLE.bat"
    cp windows_app/STOP.bat "$STAGE/PARDIK-SMART-IPTV/STOP.bat"
    cp windows_app/README-PORTABLE-FA.md "$STAGE/PARDIK-SMART-IPTV/README-PORTABLE-FA.md"
    if [ "$MODE" = "portable" ] || [ "$MODE" = "slim" ]; then
        # FULL bundle: python + ffmpeg + vlc ship INSIDE the zip, so the target
        # machine needs no internet, no installer, no preinstalled anything.
        # tools/fetch_portable_deps.sh populates vendor/ before this runs.
        # slim needs python + ffmpeg; only the full bundle also needs VLC
        if [ ! -f vendor/python/python.exe ] || [ ! -f vendor/ffmpeg.exe ]; then
            bash tools/fetch_portable_deps.sh
        fi
        if [ "$MODE" = "portable" ] && [ ! -f vendor/vlc/vlc.exe ]; then
            bash tools/fetch_portable_deps.sh
        fi
        mkdir -p "$STAGE/PARDIK-SMART-IPTV/runtime"
        cp -r vendor/python "$STAGE/PARDIK-SMART-IPTV/runtime/python"
        cp vendor/ffmpeg.exe "$STAGE/PARDIK-SMART-IPTV/tools/ffmpeg.exe"
        if [ "$MODE" = "portable" ]; then
            cp -r vendor/vlc "$STAGE/PARDIK-SMART-IPTV/tools/vlc"
        fi
        if [ -f vendor/PROVENANCE.txt ]; then
            cp vendor/PROVENANCE.txt "$STAGE/PARDIK-SMART-IPTV/PROVENANCE.txt"
        fi
        if [ "$MODE" = "slim" ]; then
            printf 'slim\r\n' > "$STAGE/PARDIK-SMART-IPTV/slim.flag"
            # The shared launcher's banner promises a bundled VLC and "no
            # internet is needed at any point"; in this flavour both halves are
            # false, so rewrite the whole three-line sentence in the STAGED copy
            # only - windows_app/PORTABLE.bat itself is not touched. A line-wise
            # sed was tried first and left the sentence still claiming that no
            # internet is needed, which is exactly the promise a slim build must
            # not make: the VLC self-heal downloads ~121 MB once.
            python3 - "$STAGE/PARDIK-SMART-IPTV/PORTABLE.bat" <<'PEOF'
import sys
p = sys.argv[1]
s = open(p, "rb").read().decode("utf-8", "replace")
old = ("rem  no shortcuts, no copies into the user profile. Python,\r\n"
       "rem  FFmpeg and VLC are ALL bundled inside - nothing downloads,\r\n"
       "rem  nothing installs, no internet is needed at any point.\r\n")
new = ("rem  no shortcuts, no copies into the user profile. Python and\r\n"
       "rem  FFmpeg are bundled inside. VLC is NOT - this is the SLIM build:\r\n"
       "rem  VLC runs from a Windows install if there is one, otherwise it is\r\n"
       "rem  fetched once on demand. See README-SLIM-FA.md before deploying.\r\n")
if s.count(old) == 1:
    open(p, "wb").write(s.replace(old, new).encode("utf-8"))
    print("PORTABLE.bat banner rewritten for the slim build")
else:
    print("WARNING: the portable banner text has drifted (count=%d); the slim "
          "banner was NOT rewritten - fix the anchor in build_package.sh"
          % s.count(old))
PEOF
            cat > "$STAGE/PARDIK-SMART-IPTV/README-SLIM-FA.md" <<'SEOF'
# بستهٔ SLIM — چه چیزی حذف شده و چه انتظاری داشته باشید

این بسته همان برنامه است با **یک تفاوت**: پوشهٔ `tools\vlc` داخل آن نیست.

## چرا
از ۲۲۱ مگابایت بستهٔ کامل، **۱۲۱ مگابایت فقط VLC است** (۳۳۹ فایل) و
۶۵ مگابایت `ffmpeg.exe`. یعنی ۸۴٪ بسته دو باینری شخص ثالث است و کل کد خود
برنامه ۱.۱۴ مگابایت. `python` و `ffmpeg` در این بسته **همچنان هستند**، چون
بدون آن‌ها برنامه یا اصلاً بالا نمی‌آید یا کانال RTSP/UDP پخش نمی‌شود.
تفاوت این بسته با `LITE` (که در میدان شکست خورد) دقیقاً همین است: LITE هیچ
runtime نمی‌فرستاد و فرض می‌کرد روی دستگاه هست.

## VLC از کجا می‌آید
۱. اگر روی ویندوز VLC نصب باشد، برنامه خودش پیدایش می‌کند — `find_vlc()`
   این مسیرها را می‌گردد: `%ProgramFiles%\VideoLAN\VLC\vlc.exe`،
   `%ProgramFiles(x86)%`، `%LOCALAPPDATA%` و پوشهٔ portable.
۲. اگر نباشد، برنامه نسخهٔ قابل‌حمل **۳.۰.۲۱** (همان نسخهٔ میدانی) را از
   `get.videolan.org` می‌گیرد و در `tools\vlc` باز می‌کند — بدون
   نصب‌کننده و بدون دسترسی Administrator. این کار با درخواست پخش در VLC یا
   با دکمهٔ «نصب VLC» در پنل خطای دیکد آغاز می‌شود و پیشرفتش روی صفحه
   می‌آید. برای غیرفعال‌کردن: `IPTV_VLC_FETCH=0`.

## هشدار صادقانه — قبل از انتخاب این بسته بخوانید
اگر شبکهٔ ساختمان **اینترنت نداشته باشد** و روی دستگاه هم VLC نصب نباشد،
مسیر جایگزین VLC در دسترس نخواهد بود. این فقط یک نکتهٔ تئوری نیست:
`install\launch.ps1` شاهد میدانی مورخ ۲۰۲۶-۱۱-۲۳ را ثبت کرده که در آن
**VLCِ بسته‌بندی‌شده کانال زنده را پخش کرد** درحالی‌که python/ffmpeg ما
۰ بایت دریافت کردند، چون ویندوز به VLC مجوز فایروال داده بود و به اجراهای
ما نداده بود. پس روی دستگاهی که قوانین multicast فایروال ثبت نشده، VLC
ممکن است تنها مسیر کارکننده باشد.

**توصیه:** اگر در LAN اینترنت دارید یا VLC روی دستگاه نصب است، این بسته
۵۵٪ کوچک‌تر است و هیچ قابلیتی را از دست نمی‌دهد. اگر هیچ‌کدام، همان بستهٔ
کامل (`PARDIK-IPTV-PORTABLE-...`) را نگه دارید.

## تأیید سلامت بسته
`SHA256SUMS.txt` فهرست همهٔ فایل‌های runtime و toolsِ داخل این بسته است:

    cd PARDIK-SMART-IPTV
    sha256sum -c SHA256SUMS.txt
SEOF
        fi
        # user-verifiable integrity list of every bundled runtime file
        (cd "$STAGE/PARDIK-SMART-IPTV" && find runtime tools -type f -print0 |
            sort -z | xargs -0 sha256sum > SHA256SUMS.txt)
    else
        # LITE test bundle (field request 2026-11-27): the ~200 MB of python
        # runtime + ffmpeg + VLC are ALREADY on the field machine (earlier
        # portable folders and the updater's AppData copy), so this zip ships
        # without them and the launcher/backend reuse them in place.
        printf 'lite\r\n' > "$STAGE/PARDIK-SMART-IPTV/lite.flag"
        (cd "$STAGE/PARDIK-SMART-IPTV" && find tools -type f -print0 2>/dev/null |
            sort -z | xargs -0 sha256sum > SHA256SUMS.txt)
    fi
fi
# launch.ps1 reads mode.txt to pick the deployment flavour (IPTV_MODE)
printf '%s\r\n' "$MODE" > "$STAGE/PARDIK-SMART-IPTV/mode.txt"
if [ -f windows_app/headend.txt ]; then
    cp windows_app/headend.txt "$STAGE/PARDIK-SMART-IPTV/headend.txt"
fi
rm -rf "$STAGE/PARDIK-SMART-IPTV/app/_userdata"
find "$STAGE" -name "__pycache__" -type d -exec rm -rf {} +
cd "$STAGE"
zip -qr9 "/home/user/Tv/$OUT" PARDIK-SMART-IPTV
cd /home/user/Tv
rm -rf "$STAGE"
ls -la "$OUT"
python3 - "$OUT" "$MODE" "$COMMIT" <<'PY'
import hashlib, json, os, sys, zipfile
p, mode, commit = sys.argv[1], sys.argv[2], sys.argv[3]
b = open(p, "rb").read()
sha = hashlib.sha256(b).hexdigest()
print("entries =", len(zipfile.ZipFile(p).namelist()), "| bytes =", len(b))
print("sha256  =", sha)
# MANIFEST.json is what the in-app updater reads: one url, sha-verified swap
man_path = os.path.join(os.path.dirname(p) or ".", "MANIFEST.json")
man = {}
if os.path.exists(man_path):
    try:
        man = json.load(open(man_path, encoding="utf-8"))
    except Exception:
        man = {}
man[mode] = {"name": os.path.basename(p), "sha256": sha, "size": len(b),
             "commit": commit,
             "url": "https://raw.githubusercontent.com/1362ali-alt/Tv/"
                    "arena/8d696e12-tv/dist/" + os.path.basename(p)}
man["commit"] = commit
json.dump(man, open(man_path, "w", encoding="utf-8"), indent=1)
print("manifest updated:", man_path)
PY
