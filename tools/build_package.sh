#!/usr/bin/env bash
# Build the Windows distribution zip.
#
# Default build is Pardik's residential IPTV client for the Ronika Palace
# complex in Kahak (MODE=residential). MODE=hotel builds the same code with the
# hospitality platform switched on - only mode.txt and the file name differ.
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
  source)      OUT="dist/PARDIK-SOURCE-${COMMIT}.zip" ;;
  *) echo "unknown MODE=$MODE (residential|hotel|portable|lite|source)" >&2; exit 1 ;;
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
       tools/smoke/package.json tools/smoke/package-lock.json \
       "$STAGE/PARDIK-SOURCE/smoke/" 2>/dev/null || true
    cat > "$STAGE/PARDIK-SOURCE/TESTING.txt" <<'TEOF'
How to reproduce the verification of this build
-----------------------------------------------
No head-end, no ffmpeg and no Windows are needed for the unit/wire tests.

1. Protocol and playback-source logic (no server at all):
       cd smoke && node test_picker.js
   35 assertions: source ordering for all 10 protocol modes, a 504-combination
   sweep proving no "auto" label survives, the VOD field mapping, and the
   multi-episode chooser.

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
if [ "$MODE" = "portable" ] || [ "$MODE" = "lite" ]; then
    # everything stays inside the folder: data_dir() sees portable.flag
    printf 'portable\r\n' > "$STAGE/PARDIK-SMART-IPTV/portable.flag"
    cp windows_app/PORTABLE.bat "$STAGE/PARDIK-SMART-IPTV/PORTABLE.bat"
    cp windows_app/STOP.bat "$STAGE/PARDIK-SMART-IPTV/STOP.bat"
    cp windows_app/README-PORTABLE-FA.md "$STAGE/PARDIK-SMART-IPTV/README-PORTABLE-FA.md"
    if [ "$MODE" = "portable" ]; then
        # FULL bundle: python + ffmpeg + vlc ship INSIDE the zip, so the target
        # machine needs no internet, no installer, no preinstalled anything.
        # tools/fetch_portable_deps.sh populates vendor/ before this runs.
        if [ ! -f vendor/python/python.exe ] || [ ! -f vendor/ffmpeg.exe ] \
           || [ ! -f vendor/vlc/vlc.exe ]; then
            bash tools/fetch_portable_deps.sh
        fi
        mkdir -p "$STAGE/PARDIK-SMART-IPTV/runtime"
        cp -r vendor/python "$STAGE/PARDIK-SMART-IPTV/runtime/python"
        cp vendor/ffmpeg.exe "$STAGE/PARDIK-SMART-IPTV/tools/ffmpeg.exe"
        cp -r vendor/vlc "$STAGE/PARDIK-SMART-IPTV/tools/vlc"
        if [ -f vendor/PROVENANCE.txt ]; then
            cp vendor/PROVENANCE.txt "$STAGE/PARDIK-SMART-IPTV/PROVENANCE.txt"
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
