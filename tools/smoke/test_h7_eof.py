#!/usr/bin/env python3
"""H7 (round 44) live check: what happens when ffmpeg exits CLEANLY (code 0)
while somebody is watching?

Before the fix, StreamSession.check() guarded its dead-path with
`poll() not in (None, 0)`, so a clean exit fell through BOTH branches (the
`elif self.alive()` stall watchdog cannot run once poll() returns a number).
The session then sat alive=false / error=null / restarts=0 with an open-ended
playlist: an HLS client keeps polling a manifest that can never advance, so the
viewer got a frozen picture and an endless spinner with no message.

This drives a FINITE, MSE-safe MPEG-TS source (safe.ts: h264 Main / yuv420p /
10 s, so no transcode escalation confuses the timeline) and keeps
re-requesting the playlist exactly like a real player would, so last_use stays
fresh and the session counts as "watching". It then reports every state
transition and, at the end, whether the playlist was finalised with
#EXT-X-ENDLIST and whether an honest error was recorded.

NOTE on source choice: /stream/play only opens an HLS session for
rtsp/udp/mpegts kinds - an http .mp4 is proxied raw (correct, the browser plays
it directly) and creates NO session, so an mp4 cannot exercise this path.
safe.ts is built from boot.mp4 with:
  ffmpeg -i boot.mp4 -c:v libx264 -profile:v main -pix_fmt yuv420p \
         -preset veryfast -c:a aac -b:a 96k -f mpegts safe.ts

Usage: BASE=http://127.0.0.1:8799 python3 tools/smoke/test_h7_eof.py
"""
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request

BASE = os.environ.get("BASE", "http://127.0.0.1:8799").rstrip("/")
SRC = os.environ.get("SRC", "http://127.0.0.1:8030/iptv2/vod/safe.ts")
BUDGET = float(os.environ.get("BUDGET", "150"))

play_url = BASE + "/stream/play?src=" + urllib.parse.quote(SRC, safe="")


def get(url, timeout=30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.status, r.read()


def streams():
    try:
        _, b = get(BASE + "/api/streams", timeout=10)
        d = json.loads(b.decode("utf-8", "replace"))
        return d if isinstance(d, list) else (d.get("streams") or [])
    except Exception:
        return []


def mine(ss):
    return next((x for x in ss if x.get("source") == SRC), (ss or [None])[-1] if ss else None)


def main():
    t0 = time.time()
    print("source : %s" % SRC)
    print("budget : %.0f s (2 automatic restarts are allowed, so a 10 s clip\n"
          "         needs ~3 passes before the dead-path can report)" % BUDGET)

    # first request blocks until the playlist exists; keep it off the main thread
    first = {}

    def open_stream():
        try:
            first["status"], first["body"] = get(play_url, timeout=90)
        except Exception as e:
            first["error"] = "%s: %s" % (e.__class__.__name__, e)

    th = threading.Thread(target=open_stream, daemon=True)
    th.start()
    while not first and time.time() - t0 < 90:
        time.sleep(0.5)
    print("\nfirst /stream/play -> %s%s" % (
        first.get("status"), "" if not first.get("error") else " ERROR " + first["error"]))

    seen = []
    last_sig = None
    while time.time() - t0 < BUDGET:
        # a real player re-reads the manifest; this is also what keeps
        # last_use fresh so the session counts as actively watched
        try:
            get(play_url, timeout=20)
        except Exception:
            pass
        s = mine(streams())
        if s:
            sig = (s.get("alive"), s.get("restarts"), bool(s.get("error")), s.get("mode"))
            if sig != last_sig:
                last_sig = sig
                seen.append((round(time.time() - t0, 1), sig))
                print("  t=%5.1fs alive=%-5s restarts=%s error=%-5s mode=%s"
                      % (seen[-1][0], s.get("alive"), s.get("restarts"),
                         bool(s.get("error")), s.get("mode")))
            if s.get("error"):
                print("\n  error text: %s" % s.get("error"))
                break
        time.sleep(2)

    s = mine(streams()) or {}
    print("\n--- verdict ---")
    print("  alive      :", s.get("alive"))
    print("  restarts   :", s.get("restarts"))
    print("  error      :", repr(s.get("error")))

    endlist = None
    try:
        _, b = get(play_url, timeout=20)
        txt = b.decode("utf-8", "replace")
        endlist = "#EXT-X-ENDLIST" in txt
        print("  playlist   : ENDLIST present = %s | lines = %d" % (endlist, len(txt.splitlines())))
        print("  tail       : %s" % " / ".join(txt.splitlines()[-2:]))
    except Exception as e:
        print("  playlist   : could not fetch (%s: %s)" % (e.__class__.__name__, e))

    problems = []
    if not s.get("error"):
        problems.append("the session died with error=null - the viewer gets no message (H7)")
    if s.get("restarts", 0) == 0 and not s.get("alive"):
        problems.append("a watched stream that ended was never restarted (restarts=0)")
    if endlist is False:
        problems.append("the playlist was left open-ended: an HLS client polls it forever (H7)")
    print("\n=== H7 %s ===" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("  ! %s" % p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
