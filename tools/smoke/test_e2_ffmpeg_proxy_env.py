#!/usr/bin/env python3
"""External review item ج‑۱b (round 50) - ffmpeg inherited the proxy environment.

ج‑۱ was about urllib: `_proxy_http()` and the timeshift probe used a raw
`urlopen()`, which consults the system proxy, while every other fetch in the
file goes through `_NO_PROXY`. Fixing that left the CHILD process exposed to the
same hazard by a different mechanism: ffmpeg honours the http_proxy/all_proxy
ENVIRONMENT variables (it documents "-http_proxy <string> set HTTP proxy to
tunnel through"), and `StreamSession.start()` spawned it with the inherited
environment.

MEASURED, before the fix, on a backend started with http_proxy=http://127.0.0.1:1
(a dead proxy standing in for a VPN client that exports the variable):

    /stream/play?src=http://127.0.0.1:8030/iptv2/vod/test.ts -> 500
    {"error": "ffmpeg exit 145 [tcp @ 0x...] Connection to tcp://127.0.0.1:1
     failed: Connection refused | Error opening input: Connection refused |
     Error opening input file http://127.0.0.1:8030/iptv2/vod/test.ts."}

and the backend log recorded the same death twice for one session key, i.e. the
retry ladder paid it again. The same request against a backend started without
those variables returned a valid playlist. The remuxed set is essentially the
whole live line-up (184 of the field's 186 channels are pure multicast), so this
is a total loss of picture, not a degraded one.

After the fix, in the same hostile environment: playlist 200, first segment 200
with 535424 bytes starting with the MPEG-TS sync byte 0x47.

Honest scope note, also recorded in the code: Windows keeps the system proxy in
the REGISTRY and getenv() does not see it, so this is NOT proven to bite the
field today - install/launch.ps1 already had to solve the same problem for
PowerShell ("Psiphon/Nova live on the field machines") with Proxy=$null. What is
proven is that any machine which does export those variables loses every
remuxed channel, and that "direct, always" now covers the child too.

Section 3 is the part that matters: it runs the REAL ffmpeg with a dead proxy in
the environment and requires a real playlist and a real segment on disk. A test
that only checked the argv or the env dict would still pass if the spawn stopped
using direct_env().

Usage: IPTV_FFMPEG=/path/to/ffmpeg python3 tools/smoke/test_e2_ffmpeg_proxy_env.py
"""
import functools
import http.server
import os
import socketserver
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
def _app_dir():
    """Where iptv_backend.py lives - in the repo AND in a delivered bundle.

    A suite that hard-codes ../../windows_app/app imports nothing inside a
    bundle: tools/build_package.sh flattens tools/smoke/ into PARDIK-SOURCE/smoke
    and the app into PARDIK-SOURCE/app, so the ImportError kills every assertion
    in the file and the run reports nothing instead of failing honestly (the
    defect test_b2_cold_group.py carried). Search upwards from this file for the
    directory that actually holds it.
    """
    d = os.path.dirname(os.path.abspath(__file__))
    for _ in range(6):
        for rel in (("windows_app", "app"), ("app",), ("..", "app")):
            c = os.path.join(d, *rel)
            if os.path.isfile(os.path.join(c, "iptv_backend.py")):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    raise SystemExit("cannot find app/iptv_backend.py; looked near %s" % __file__)


sys.path.insert(0, _app_dir())

import iptv_backend as B  # noqa: E402

FAILS = []
PASSES = []
SKIPS = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


def skip(name, why):
    SKIPS.append(name)
    print("SKIP " + name + "  -> " + why)


DEAD = "http://127.0.0.1:1"
PROXY_VARS = {"http_proxy": DEAD, "HTTP_PROXY": DEAD,
              "all_proxy": DEAD, "ALL_PROXY": DEAD,
              "https_proxy": DEAD, "no_proxy": ""}
SAVED = {k: os.environ.get(k) for k in PROXY_VARS}


def set_hostile_env():
    os.environ.update(PROXY_VARS)


def restore_env():
    for k, v in SAVED.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


# ---------------------------------------------------------------------------
# 1. direct_env() itself
# ---------------------------------------------------------------------------
set_hostile_env()
try:
    check("precondition: the hostile proxy really is in the environment",
          all(os.environ.get(k) == v for k, v in PROXY_VARS.items() if v),
          repr({k: os.environ[k] for k in PROXY_VARS if k in os.environ}))
    e = B.direct_env()
    check("ج‑۱b: direct_env() removes every proxy variable, in both cases",
          not [k for k in B.PROXY_ENV_KEYS if k in e],
          repr([k for k in B.PROXY_ENV_KEYS if k in e]))
    check("ج‑۱b: and keeps everything else (ffmpeg needs PATH, TEMP, SystemRoot)",
          e.get("PATH") == os.environ.get("PATH") and len(e) > 5,
          "%d vars kept, PATH=%r" % (len(e), (e.get("PATH") or "")[:40]))
    check("ج‑۱b: it does not mutate os.environ (the backend's own _NO_PROXY "
          "fetches and any child that legitimately needs a proxy are unaffected)",
          os.environ.get("http_proxy") == DEAD, repr(os.environ.get("http_proxy")))
    check("ج‑۱b: an explicit base is honoured, so a caller can pass its own env",
          B.direct_env({"http_proxy": DEAD, "HOME": "/h"}) == {"HOME": "/h"},
          repr(B.direct_env({"http_proxy": DEAD, "HOME": "/h"})))
    check("ج‑۱b: PROXY_ENV_KEYS covers the names ffmpeg and curl actually read",
          set(B.PROXY_ENV_KEYS) >= {"http_proxy", "HTTP_PROXY", "all_proxy",
                                    "ALL_PROXY", "https_proxy", "no_proxy"},
          repr(B.PROXY_ENV_KEYS))

    # -----------------------------------------------------------------------
    # 2. the spawn boundary: the real Popen call must carry that env
    # -----------------------------------------------------------------------
    FF = B.find_ffmpeg()          # warm the cache BEFORE stubbing (see test_b5)
    SEEN = {}

    class Captured(object):
        def __init__(self, argv, **kw):
            SEEN["argv"] = list(map(str, argv))
            SEEN["env"] = kw.get("env")
            self.argv = list(argv)
            self.returncode = None

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    s = B.StreamSession("e2-boundary", "http://10.21.0.10:8030/x.ts", "http",
                        mode="copy", clean=True)
    real = B.subprocess.Popen
    B.subprocess.Popen = Captured
    try:
        s.start()
    finally:
        B.subprocess.Popen = real
    check("ج‑۱b: the ffmpeg spawn passes an env at all (before this round it "
          "inherited os.environ implicitly)", SEEN.get("env") is not None,
          "env=%r" % (type(SEEN.get("env")).__name__,))
    check("ج‑۱b: and that env carries no proxy variable, while the parent still "
          "has one", SEEN.get("env") is not None
          and not [k for k in B.PROXY_ENV_KEYS if k in (SEEN.get("env") or {})]
          and os.environ.get("http_proxy") == DEAD,
          "leaked=%r" % [k for k in B.PROXY_ENV_KEYS if k in (SEEN.get("env") or {})])
    check("ج‑۱b: the argv is still the real remux command (nothing else was "
          "disturbed by passing env=)", bool(SEEN.get("argv"))
          and "-i" in SEEN["argv"] and any(a.endswith(".m3u8") for a in SEEN["argv"]),
          " ".join(SEEN.get("argv", [])[:6]))
finally:
    restore_env()

# ---------------------------------------------------------------------------
# 3. END TO END with the real ffmpeg: a dead proxy in the environment must not
#    stop a remux. This is the assertion that reproduces exit 145 if direct_env()
#    is ever dropped from the spawn.
# ---------------------------------------------------------------------------
ASSET = os.path.join(HERE, "..", "mock_media", "safe.ts")
if not B.find_ffmpeg():
    skip("real-ffmpeg remux", "no ffmpeg resolved (set IPTV_FFMPEG)")
elif not os.path.isfile(ASSET):
    skip("real-ffmpeg remux",
         "tools/mock_media/safe.ts missing - run tools/mock_iptv_server.py once")
else:
    class _Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = socketserver.ThreadingTCPServer(
        ("127.0.0.1", 0),
        functools.partial(_Quiet, directory=os.path.dirname(os.path.abspath(ASSET))))
    srv.daemon_threads = True
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    src = "http://127.0.0.1:%d/%s" % (srv.server_address[1], os.path.basename(ASSET))

    set_hostile_env()
    sess = None
    try:
        # prove the environment really is fatal to a plain ffmpeg run first
        import subprocess
        bare = subprocess.run(
            [B.find_ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", src,
             "-t", "0.3", "-c", "copy", "-f", "mpegts", os.devnull],
            capture_output=True, timeout=90)
        check("MEASURED: with this environment a plain ffmpeg run really does "
              "fail on the proxy (otherwise this test proves nothing)",
              bare.returncode != 0 and b"127.0.0.1:1" in bare.stderr,
              "exit=%s %s" % (bare.returncode,
                              bare.stderr.decode("utf-8", "replace")[:110]))

        sess = B.StreamSession("e2-real", src, "http", mode="copy", clean=True)
        ok_start = sess.start()
        deadline = time.time() + 40
        playlist_text = ""
        while time.time() < deadline:
            try:
                with open(sess.playlist, "r", encoding="utf-8") as f:
                    playlist_text = f.read()
                if ".ts" in playlist_text:
                    break
            except Exception:
                time.sleep(0.4)
        segs = [l for l in playlist_text.splitlines()
                if l.strip() and not l.startswith("#")]
        seg_bytes = 0
        if segs:
            p = os.path.join(sess.dir, os.path.basename(segs[0]))
            seg_bytes = os.path.getsize(p) if os.path.isfile(p) else 0

        check("ج‑۱b: the shipped session STARTS in the hostile environment "
              "(before the fix this died with ffmpeg exit 145)",
              ok_start and not sess.error, "error=%r" % (sess.error,))
        check("ج‌-۱b: and it produces a real HLS playlist",
              playlist_text.startswith("#EXTM3U") and segs,
              "%d segment line(s)" % len(segs))
        check("ج‑۱b: and a real segment on disk - i.e. an actual picture, not "
              "just a manifest", seg_bytes > 10000, "%d bytes" % seg_bytes)
        if segs:
            with open(os.path.join(sess.dir, os.path.basename(segs[0])), "rb") as f:
                head = f.read(1)
            check("ج‑۱b: the segment is MPEG-TS (starts with the 0x47 sync byte)",
                  head == b"\x47", repr(head))
        check("ج‑۱b: no exit-145 proxy failure was recorded for the session",
              "145" not in str(sess.error or ""), repr(sess.error))
    finally:
        try:
            if sess:
                sess.stop()
        except Exception:
            pass
        restore_env()
        srv.shutdown()

print("\n%d passed, %d failed, %d skipped" % (len(PASSES), len(FAILS), len(SKIPS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
