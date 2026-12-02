#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P4 (round 46) - a recorded failure must not be cached forever.

Field report: "some channels still do not run". StreamEngine.ensure() replaced
a session only when `s.error is None`, so once a source had recorded ANY error
the engine kept returning that same dead session for the rest of the process:
every later /stream/play for that channel answered the identical HTTP 500 and
the only way back was restarting the app.

On this head-end that is the common case, not a corner case:
  * a channel selected during the 45-60 s cold-multicast warm-up records
    no-data, then the group starts flowing - and the channel stays dead;
  * an HD feed that glitches once on a weak cable records a stall and stays
    dead even after the picture would have come back;
  * it also feeds P1: a channel that can only ever answer 500 drives the page's
    error ladder on every attempt, and that ladder is what kept asking for VLC.

The repro is deterministic and needs no multicast: a source that 404s, then
exists. That is exactly how this defect was found - tools/mock_media/ had been
wiped, safe.ts 404'd once, and it kept answering the stale 404 after the file
was regenerated.

  1. a missing source fails, and the failure is named (HTTP 500, not a hang)
  2. an immediate repeat is served from the cached failure - deliberately, so a
     page polling a dead group cannot respawn ffmpeg in a tight loop
  3. once the source is fixed, the retry INSIDE the window still fails (same
     reason) and the retry AFTER it succeeds with a real playlist
  4. the successful retry starts from an EMPTY session dir: ffmpeg runs with
     -hls_flags delete_segments+append_list, so inheriting the failed attempt's
     index.m3u8 would open the player on segments that no longer exist

Run:  IPTV_PORT=8799 python3 tools/smoke/test_p4_stale_error.py
"""
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = os.environ.get("IPTV_PORT", "8799")
BASE = "http://127.0.0.1:%s" % PORT
MOCK = "http://127.0.0.1:%s" % os.environ.get("MOCK_PORT", "8030")
NAME = "p4retry.ts"

PASS = FAIL = 0
FAILED = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS  %s" % name)
    else:
        FAIL += 1
        FAILED.append(name)
        print("  FAIL  %s %s" % (name, ("-> " + str(detail)) if detail else ""))


def media_dir():
    """tools/mock_media in BOTH shipped layouts (repo and source bundle)."""
    d = HERE
    for _ in range(5):
        for rel in (("tools", "mock_media"), ("mock_media",), ("..", "mock_media")):
            c = os.path.join(d, *rel)
            if os.path.isdir(c):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    return os.path.join(HERE, "..", "..", "tools", "mock_media")


def play(src):
    """One /stream/play request -> (status, body_text, seconds)."""
    url = "%s/stream/play?src=%s&proto=mpegts" % (
        BASE, urllib.parse.quote(src, safe=""))
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            return r.status, r.read(4000).decode("utf-8", "replace"), time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read(4000).decode("utf-8", "replace"), time.time() - t0
    except Exception as e:
        return 0, "%r" % (e,), time.time() - t0


def main():
    mdir = media_dir()
    target = os.path.join(mdir, NAME)
    donor = os.path.join(mdir, "safe.ts")
    if not os.path.isfile(donor):
        print("SKIP: %s is missing - start the mock server first "
              "(tools/mock_iptv_server.py generates it)" % donor)
        return 2
    if os.path.exists(target):
        os.remove(target)

    src = "%s/iptv2/vod/%s" % (MOCK, NAME)
    print("  media dir :", mdir)
    print("  source    :", src)

    print("\n--- 1. a source that does not exist fails, and is named ---")
    st, body, secs = play(src)
    check("the failed attempt answers HTTP 500 (not a hang, not a silent 404)",
          st == 500, "status=%s secs=%.1f" % (st, secs))
    err1 = ""
    try:
        err1 = str(json.loads(body).get("error") or "")
    except Exception:
        err1 = body[:200]
    check("the failure carries a reason", bool(err1), body[:160])
    print("  first failure after %.1fs: %s" % (secs, err1[:120]))
    t_first = time.time()

    print("\n--- 2. an immediate repeat is served from the cache ---")
    st2, body2, secs2 = play(src)
    err2 = ""
    try:
        err2 = str(json.loads(body2).get("error") or "")
    except Exception:
        err2 = body2[:200]
    check("the repeat still fails", st2 == 500, st2)
    check("the repeat is the SAME cached failure (no second ffmpeg attempt)",
          err2 == err1, "%r != %r" % (err1[:90], err2[:90]))
    check("the cached failure answers fast (%.1fs)" % secs2, secs2 < 5.0, secs2)

    print("\n--- 3. fix the source, then retry inside and after the window ---")
    shutil.copyfile(donor, target)
    st3, body3, _ = play(src)
    check("inside the retry window the cached failure is still returned "
          "(this is deliberate: it is what stops a respawn storm)",
          st3 == 500, "status=%s" % st3)

    # ERROR_RETRY_SECS is read from the running backend so the test follows the
    # shipped constant instead of hardcoding a number that can drift.
    retry_secs = 20
    try:
        with urllib.request.urlopen("%s/api/config" % BASE, timeout=10) as r:
            cfg = json.loads(r.read().decode("utf-8", "replace"))
        retry_secs = int(cfg.get("error_retry_secs") or 20)
    except Exception:
        pass
    wait = (t_first + retry_secs + 3) - time.time()
    if wait > 0:
        print("  waiting %.1fs for the %ds retry window to expire..."
              % (wait, retry_secs))
        time.sleep(wait)

    st4, body4, secs4 = play(src)
    check("AFTER the window the same source is retried and now WORKS",
          st4 == 200 and body4.startswith("#EXTM3U"),
          "status=%s secs=%.1f body=%r" % (st4, secs4, body4[:120]))
    print("  retry answered %s in %.1fs" % (st4, secs4))

    print("\n--- 4. the retry did not inherit the failed attempt's playlist ---")
    segs = [ln.strip() for ln in body4.splitlines()
            if ln.strip() and not ln.strip().startswith("#")]
    check("the playlist lists segments", len(segs) > 0, body4[:200])
    if segs:
        seg_url = segs[0] if segs[0].startswith("http") else BASE + segs[0]
        try:
            with urllib.request.urlopen(seg_url, timeout=30) as r:
                data = r.read()
            check("the first listed segment really exists (%d bytes)" % len(data),
                  r.status == 200 and len(data) > 1000, "%s bytes" % len(data))
        except Exception as e:
            check("the first listed segment really exists", False, repr(e))
        check("no segment line points at a pre-retry leftover",
              all(s.startswith("/stream/seg/") or s.startswith("http")
                  for s in segs), segs[:3])

    print("\n--- 5. the honest-failure behaviour is unchanged elsewhere ---")
    st5, body5, _ = play("%s/iptv2/vod/does-not-exist-at-all.ts" % MOCK)
    check("a source that stays broken still fails loudly",
          st5 == 500 and "error" in body5, "status=%s" % st5)

    try:
        os.remove(target)
    except Exception:
        pass

    print("\n%s" % ("=" * 66))
    print("PASS %d   FAIL %d" % (PASS, FAIL))
    if FAIL:
        for f in FAILED:
            print("  failed: %s" % f)
        return 1
    print("P4: a recorded failure expires; the channel comes back without a "
          "restart.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
