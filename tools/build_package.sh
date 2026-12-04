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
