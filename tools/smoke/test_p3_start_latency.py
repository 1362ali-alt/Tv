#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P3 (round 46) - MEASURE where channel-start time actually goes.

Field report: "the start-up speed of working channels improved but it must
improve further - they should run fast". Every tuning decision in this repo has
been made from a capture, and one (H7) was retracted because it was reasoned
about instead of run, so this script measures before anything is changed.

It times a real /stream/play for a source that WORKS and breaks the wait down
against the artefacts ffmpeg leaves on disk:

    request sent
      -> session dir created           (engine accepted the source)
      -> first segment file appears    (ffmpeg finished probe/analyse and had
                                        hls_time seconds of media to cut)
      -> index.m3u8 appears            (playlist_for stops blocking)
      -> HTTP 200 returns to the caller

The gap that matters is "first segment appears", because that is where
-analyzeduration/-probesize and -hls_time are paid. Everything after it is
local file I/O.

Run:  IPTV_PORT=8799 python3 tools/smoke/test_p3_start_latency.py [src ...]
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PORT = os.environ.get("IPTV_PORT", "8799")
BASE = "http://127.0.0.1:%s" % PORT
MOCK = "http://127.0.0.1:%s" % os.environ.get("MOCK_PORT", "8030")


def data_dirs():
    """Every candidate session root, newest first."""
    out = []
    for root in (os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "..", "..", "windows_app", "app", "_userdata"),
                 os.path.expanduser("~/.pardik"),
                 os.path.expanduser("~/AppData/Local/PARDIK")):
        p = os.path.join(root, "hls")
        if os.path.isdir(p):
            out.append(p)
    return out


def watch_session(mark, stop, hits):
    """Poll for the newest session dir and stamp when its parts appear."""
    seen_dir = None
    while not stop.is_set():
        for base in data_dirs():
            try:
                ents = [os.path.join(base, d) for d in os.listdir(base)]
            except Exception:
                continue
            fresh = [d for d in ents if os.path.isdir(d)
                     and os.path.getmtime(d) >= mark - 1]
            if not fresh:
                continue
            d = max(fresh, key=os.path.getmtime)
            if seen_dir is None:
                seen_dir = d
                hits["dir"] = time.time() - mark
            try:
                names = os.listdir(d)
            except Exception:
                names = []
            if "dir_files" not in hits and names:
                hits["dir_files"] = time.time() - mark
            # R54: stamp first_seg from ANY session dir whose segment FILE was
            # written after this run started, not from the dir the first poll
            # happened to lock onto. Back-to-back runs leave stale dirs with
            # fresh mtimes (the reaper and stop paths touch them), and the
            # locked dir could then be last run's dead udp session - which
            # never writes a segment - making a fast first segment measure as
            # "never observed" (-1). File mtime is the event; the dir is not.
            if "first_seg" not in hits:
                for base2 in data_dirs():
                    try:
                        ents2 = [os.path.join(base2, x) for x in os.listdir(base2)
                                 if os.path.isdir(os.path.join(base2, x))]
                    except Exception:
                        continue
                    for d2 in ents2:
                        try:
                            segs = [n for n in os.listdir(d2)
                                    if n.startswith("seg") and n.endswith(".ts")]
                        except Exception:
                            continue
                        for n in segs:
                            try:
                                mt = os.path.getmtime(os.path.join(d2, n))
                            except OSError:
                                continue
                            if mt >= mark - 0.5:
                                hits["first_seg"] = time.time() - mark
                                hits["seg_name"] = n
                                break
                        if "first_seg" in hits:
                            break
                    if "first_seg" in hits:
                        break
            if "index.m3u8" in names and "playlist" not in hits:
                hits["playlist"] = time.time() - mark
        if seen_dir and "playlist" in hits:
            break
        time.sleep(0.02)


def run(src):
    mark = time.time()
    hits = {}
    stop = threading.Event()
    th = threading.Thread(target=watch_session, args=(mark, stop, hits),
                          daemon=True)
    th.start()
    url = "%s/stream/play?src=%s&proto=mpegts" % (
        BASE, urllib.parse.quote(src, safe=""))
    try:
        with urllib.request.urlopen(url, timeout=150) as r:
            status = r.status
            body = r.read(3000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        status = e.code
        body = e.read(600).decode("utf-8", "replace")
    except Exception as e:
        status, body = 0, repr(e)
    total = time.time() - mark
    # R56: the watcher's window used to BE the HTTP request. That was honest
    # while /stream/play blocked inside playlist_for, and silently became a
    # ZERO-length window the moment the handler answers at once (a fresh
    # session on a long-lived engine answers 200 in 0.00 s and writes the
    # segment a second later): first_seg then measured "never observed" on a
    # backend that was fast. Hold the window open until the artefacts actually
    # land on disk (or 10 s), independent of how long the request took - the
    # thing the resident feels is the segment, not the status line.
    deadline = time.time() + 10
    while time.time() < deadline:
        if "first_seg" in hits and "playlist" in hits:
            break
        time.sleep(0.02)
    stop.set()
    th.join(timeout=2)

    print("  source            : %s" % src.split("/")[-1])
    print("  HTTP status       : %s   total %.2fs" % (status, total))
    for k in ("dir", "dir_files", "first_seg", "playlist"):
        if k in hits:
            print("  %-18s: %.2fs" % (k, hits[k]))
        else:
            print("  %-18s: (never observed)" % k)
    if "seg_name" in hits:
        print("  first segment     : %s" % hits["seg_name"])
    if status == 200:
        lines = [l for l in body.splitlines() if l.startswith("#EXT-X-")]
        for l in lines[:5]:
            print("    %s" % l)
        segs = [l.strip() for l in body.splitlines()
                if l.strip() and not l.strip().startswith("#")]
        print("  segments listed   : %d" % len(segs))
    else:
        print("  error             : %s" % body[:200])
    return {"src": src, "status": status, "total": total,
            "body": body, **hits}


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


def streams():
    try:
        with urllib.request.urlopen("%s/api/streams" % BASE, timeout=10) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return []


def clean_own_sessions(sources):
    """R56: back-to-back runs of THIS suite strand session dirs whose STALE
    index.m3u8 makes /stream/play answer in a quarter of a second - before
    the new session's ffmpeg wrote anything - so the watcher's window closes
    with first_seg 'never observed' and a fast backend measures as a slow
    one (measured here: HTTP 200 in 0.26 s against a dir from the previous
    run). Stop our own sessions through the public API and remove their dirs
    so every run measures a cold start, the way a field channel-zap does.
    Only keys /api/streams names as ours are touched."""
    import hashlib
    import shutil
    # The engine keys a session by md5(source) - the SAME dir on every run,
    # including runs whose session the 120 s reaper already forgot while the
    # dir (and its stale index.m3u8) stayed. So the dirs are addressed by
    # computed key, not by what /api/streams still lists; the stop POST is
    # best-effort for the sessions that are still live.
    for src in sources:
        key = hashlib.md5(src.encode("utf-8")).hexdigest()
        try:
            req = urllib.request.Request(
                BASE + "/api/stream/stop",
                data=json.dumps({"src": src}).encode("utf-8"),
                headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10).read()
        except Exception:
            pass
        for base in data_dirs():
            d = os.path.join(base, key)
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)


def main():
    args = sys.argv[1:]
    measure_only = bool(args)
    if not args:
        args = ["%s/iptv2/vod/seg000.ts" % MOCK,
                "%s/iptv2/vod/seg001.ts" % MOCK,
                "udp://224.3.0.3:10003"]
    print("=" * 70)
    print("P3 start latency - measured, then asserted")
    print("=" * 70)
    clean_own_sessions(set(args))
    out = []
    for s in args:
        print("")
        out.append(run(s))
    print("\n%s" % ("=" * 70))
    print("SUMMARY  (the number the resident feels is 'total')")
    for r in out:
        print("  %-16s status=%s total=%.2fs first_seg=%s playlist=%s" % (
            r["src"].split("/")[-1], r["status"], r["total"],
            ("%.2fs" % r["first_seg"]) if "first_seg" in r else "-",
            ("%.2fs" % r["playlist"]) if "playlist" in r else "-"))

    if measure_only:
        return 0

    # ---------------------------------------------------------------- assert
    # The bounds below are the round-46 measurements with headroom. They exist
    # so a regression shows up as a number, not as a resident complaining that
    # zapping got slow again.
    print("\n%s" % ("=" * 70))
    print("ASSERTIONS")
    work = [r for r in out if r["status"] == 200]
    dead = [r for r in out if r["src"].startswith("udp")]
    check("a working source starts inside 10s",
          bool(work) and all(r["total"] < 10 for r in work),
          ["%.2f" % r["total"] for r in work])
    check("a working source has its first segment inside 5s",
          bool(work) and all(r.get("first_seg", 99) < 5 for r in work),
          ["%.2f" % r.get("first_seg", -1) for r in work])
    if dead:
        d = dead[0]
        # 80.24s was the round-46 "before" number: three ffmpeg attempts, each
        # paying the 20s udp socket timeout, before the failure was named.
        # R54: the 45 s bound was written when the first-join fuse was an
        # unconditional 20 s. R53 narrowed the fail-fast population to
        # no-history AND no-answered-handshake; every real box (and this
        # sandbox against a healthy mock) is in the PATIENT population, where
        # a dead first join is allowed the full 75 s first-join grace before
        # it names itself - that is the trade the field asked for (cold groups
        # warm 45-60 s after the join). The bound therefore moves with the
        # population the live backend reports, and the fail-fast half stays
        # pinned at module level in test_r51_review.py. R53's pass here was a
        # race: the single-threaded mock dropped a handshake mid-run and
        # flipped the backend into the fail-fast population by accident.
        diag = {}
        try:
            with urllib.request.urlopen(BASE + "/api/diagnose",
                                        timeout=30) as r:
                diag = json.loads(r.read().decode("utf-8", "replace"))
        except Exception:
            diag = {}
        con = diag.get("connection") or {}
        mc = diag.get("multicast") or {}
        patient = bool(mc.get("ever")) or bool(con.get("connected"))
        bound = 90 if patient else 45
        check("a dead multicast channel names its failure inside %ds "
              "(was 80.24s on the three-restart ladder; the bound moves with "
              "the first-join population R53 measured)" % bound,
              d["total"] < bound,
              "%.2fs (patient=%s ever=%s connected=%s)"
              % (d["total"], patient, mc.get("ever"), con.get("connected")))
        check("it answers 500 with a named reason, not a hang",
              d["status"] == 500 and "error" in str(d.get("body", "")),
              "status=%s body=%r" % (d["status"], str(d.get("body"))[:90]))
        sess = [x for x in streams() if x.get("source") == d["src"]]
        check("the session is on record", bool(sess), streams())
        if sess:
            x = sess[0]
            # The restart ladder is for a source that STOPPED mid-watch. A
            # source that never delivered a byte must not spend three attempts.
            check("a source that never delivered media is NOT restarted "
                  "(was restarts=2)", x.get("restarts") == 0, x.get("restarts"))
            check("the failure is named", bool(x.get("error")), x)
    print("\n%s" % ("=" * 70))
    print("PASS %d   FAIL %d" % (PASS, FAIL))
    if FAIL:
        for f in FAILED:
            print("  failed: %s" % f)
        return 1
    print("P3: a dead channel fails fast; a working one starts fast.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
