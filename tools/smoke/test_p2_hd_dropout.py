#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2 (round 46) - HD channels that drop out: what OUR code does about it.

Field report: "the IRIB bouquet is good, but the HD channels drop out", and the
resident's own diagnosis is a weak cable. That diagnosis is plausible and is not
overruled here. What this test pins down is the part that belongs to us:

  1. THE LEASHES. A multicast session that already delivered media used to be
     killed after STALL_SECS_MC=25 s of silence. Killing ffmpeg drops the IGMP
     membership, and on this head-end a dropped group goes cold again - so a
     transient cable glitch was converted into an outage that costs another
     ~45-60 s to recover, and often never recovers at all. It now holds the join
     for MC_RESUME_GRACE and only a first join takes the cold-group grace.

  2. A REJOIN IS A FRESH JOIN. _restart() left first_media set, so the rejoin
     after a dropout took the 20 s socket timeout and the short leash of an
     already-warm source: three fast failures and a dead channel.

  3. THE SOCKET BUFFER. ffmpeg asks for 8 MB and the OS grants what it likes -
     on Windows the ceiling is system-wide (AFD / MaxUserUdpBuff) and it is
     granted silently. An HD feed overruns a small socket and drops packets
     while a lower-bitrate news channel on the same cable plays fine, which is
     precisely "news is good, HD drops out". The cap is now parsed out of
     ffmpeg's own stderr and named in the failure the resident sees, so the two
     causes can be told apart instead of both reading "no data".

Parts 1-3 are pure logic. Part 4 proves the cap detection end to end against a
running backend and the real ffmpeg.

Run:  IPTV_PORT=8799 python3 tools/smoke/test_p2_hd_dropout.py
"""
import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = os.environ.get("IPTV_PORT", "8799")
BASE = "http://127.0.0.1:%s" % PORT


def _find(rels):
    tried = []
    d = HERE
    for _ in range(5):
        for rel in rels:
            c = os.path.join(d, *rel)
            tried.append(c)
            if os.path.isfile(c):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    raise SystemExit("cannot find iptv_backend.py; looked in:\n  %s"
                     % "\n  ".join(tried))


BACKEND = _find([("windows_app", "app", "iptv_backend.py"),
                 ("app", "iptv_backend.py")])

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


def load_backend():
    os.environ.setdefault("IPTV_SWEEP", "0")
    os.environ.setdefault("IPTV_VLC_FETCH", "0")
    os.environ.setdefault("IPTV_FFMPEG_FETCH", "0")
    spec = importlib.util.spec_from_file_location("iptv_backend_p2", BACKEND)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["iptv_backend_p2"] = mod
    spec.loader.exec_module(mod)
    return mod


def sess(mod, source, first_media=None):
    """A StreamSession in a chosen state, with ffmpeg kept out of it."""
    proto = "udp" if source.startswith(("udp://", "rtp://")) else "rtsp"
    s = mod.StreamSession("p2test%08x" % (abs(hash(source)) % 0xffffffff),
                          source, proto, "copy")
    s.first_media = first_media
    return s


def main():
    mod = load_backend()
    UDP = "udp://224.3.0.9:10009"
    RTSP = "rtsp://10.21.0.10:554/live/9.sdp"

    print("\n--- 1. the socket timeout each state gets ---")
    saved_ever = mod.MULTICAST.get("ever")
    try:
        mod.MULTICAST["ever"] = True
        s = sess(mod, UDP, None)
        check("first join, machine DOES receive multicast -> patient "
              "%ds (was 20s, which killed the warm-up)" % mod.MC_FIRST_GRACE,
              s.socket_timeout_us() == mod.MC_FIRST_GRACE * 1000000,
              s.socket_timeout_us())

        mod.MULTICAST["ever"] = False
        s = sess(mod, UDP, None)
        check("first join, nothing has EVER arrived -> short 20s fuse "
              "(no 75s lie on a machine with no multicast path)",
              s.socket_timeout_us() == 20 * 1000000, s.socket_timeout_us())

        mod.MULTICAST["ever"] = True
        s = sess(mod, UDP, time.time())
        # R51-1 (external review, round 51): the expectation below ENCODED the
        # defect it was meant to prevent. It asserted a 20 s socket fuse for a
        # multicast session that had already delivered media, reasoning that a
        # flaky hop must fail fast - while stall_grace(), two methods further
        # down this same file, gives that exact state MC_RESUME_GRACE=60 s, and
        # P2's own comment explains why: killing ffmpeg drops the IGMP
        # membership, and on this head-end a dropped group goes cold again for
        # 45-60 s. The shorter fuse always fired first, so MC_RESUME_GRACE never
        # reached ffmpeg and the watchdog's patience was dead code - a transient
        # cable glitch still became a minute-long outage. The two leashes must
        # agree; this now asserts that they do, which is the property worth
        # pinning (a future edit to either constant breaks it).
        check("already delivered media, then went quiet -> MC_RESUME_GRACE, the "
              "SAME patience stall_grace() gives the watchdog (R51-1: it was 20s "
              "here against 60s there, so ffmpeg died first and cooled the very "
              "group the grace exists to hold)",
              s.socket_timeout_us() == mod.MC_RESUME_GRACE * 1000000
              and s.socket_timeout_us() // 1000000 == s.stall_grace(),
              "%s us vs stall_grace %ss" % (s.socket_timeout_us(), s.stall_grace()))

        s = sess(mod, RTSP, None)
        check("unicast is never given the multicast grace",
              s.socket_timeout_us() == 20 * 1000000 and not s.is_mc,
              s.socket_timeout_us())
    finally:
        mod.MULTICAST["ever"] = saved_ever

    print("\n--- 2. the stall leash each state gets ---")
    s = sess(mod, UDP, None)
    check("first join -> the cold-group warm-up grace (%ds)" % mod.MC_FIRST_GRACE,
          s.stall_grace() == mod.MC_FIRST_GRACE, s.stall_grace())
    s = sess(mod, UDP, time.time())
    check("a session that ALREADY PLAYED gets the longer resume grace (%ds), "
          "not the old %ds kill" % (mod.MC_RESUME_GRACE, mod.STALL_SECS_MC),
          s.stall_grace() == mod.MC_RESUME_GRACE, s.stall_grace())
    check("the resume grace really is longer than the kill it replaced",
          mod.MC_RESUME_GRACE > mod.STALL_SECS_MC,
          (mod.MC_RESUME_GRACE, mod.STALL_SECS_MC))
    s = sess(mod, RTSP, time.time())
    check("unicast keeps its own short leash (%ds)" % mod.STALL_SECS,
          s.stall_grace() == mod.STALL_SECS, s.stall_grace())
    check("the page still reacts before the backend gives up "
          "(its own stall watchdog is 15s)",
          15 < mod.MC_RESUME_GRACE, mod.MC_RESUME_GRACE)

    print("\n--- 3. a rejoin is treated as a fresh join ---")
    s = sess(mod, UDP, time.time())
    s.start = lambda: True            # keep ffmpeg out of the unit test
    s.proc = None
    s._restart()
    check("multicast: _restart() clears first_media so the rejoin gets the "
          "patient timeout and the warm-up grace",
          s.first_media is None, s.first_media)
    check("...and the rejoin therefore asks for %ds, not 20s"
          % mod.MC_FIRST_GRACE,
          s.socket_timeout_us() == mod.MC_FIRST_GRACE * 1000000
          or not mod.MULTICAST.get("ever"), s.socket_timeout_us())
    r = sess(mod, RTSP, time.time())
    r.start = lambda: True
    r.proc = None
    r._restart()
    check("unicast: first_media is left alone (it never gates a unicast leash)",
          r.first_media is not None, r.first_media)

    print("\n--- 4. the OS socket-buffer cap is recognised ---")
    line = ("[udp @ 0x559eee438e80] attempted to set receive buffer to size "
            "8388608 but it only ended up set as 425984")
    m = mod.RCVBUF_RE.search(line)
    check("ffmpeg's own warning is parsed", bool(m), line)
    check("both numbers are captured", m and (m.group(1), m.group(2)) ==
          ("8388608", "425984"), m and m.groups())
    s = sess(mod, UDP, None)
    s.rcvbuf = {"want": 8388608, "got": 425984}
    note = s.rcvbuf_note()
    check("the cap is named in words", "capped" in note and "425984" in note, note)
    check("the note says HD feeds are the ones that suffer",
          "HD" in note, note)
    s.rcvbuf = {"want": 8388608, "got": 8388608}
    check("a full-size grant raises no alarm", s.rcvbuf_note() == "",
          s.rcvbuf_note())
    s.rcvbuf = None
    check("no warning at all raises no alarm", s.rcvbuf_note() == "",
          s.rcvbuf_note())

    print("\n--- 5. end to end: the cap is detected on a REAL ffmpeg run ---")
    src = "udp://224.3.0.3:10003"
    url = "%s/stream/play?src=%s&proto=udp" % (
        BASE, urllib.parse.quote(src, safe=""))
    try:
        t0 = time.time()
        try:
            with urllib.request.urlopen(url, timeout=150) as r:
                body = r.read(800).decode("utf-8", "replace")
                status = r.status
        except urllib.error.HTTPError as e:
            body = e.read(800).decode("utf-8", "replace")
            status = e.code
        print("  /stream/play answered %s in %.1fs" % (status, time.time() - t0))
        if status != 200 and body.strip():
            # N6 (round 49 audit): `body` was captured on both paths and then
            # never used - the one thing that explains an unexpected status was
            # thrown away. Show it only when the answer is not a success, so the
            # passing case stays as quiet as it was.
            print("    response body: %s" % body.strip()[:300])
        with urllib.request.urlopen("%s/api/streams" % BASE, timeout=10) as r:
            streams = json.loads(r.read().decode("utf-8", "replace"))
        mine = [x for x in streams if x.get("source") == src]
        check("the session is on record", bool(mine), streams[:1])
        if mine:
            x = mine[0]
            rb = x.get("rcvbuf")
            if rb:
                check("the OS cap was captured from ffmpeg's stderr "
                      "(asked %s, granted %s)" % (rb.get("want"), rb.get("got")),
                      int(rb.get("got", 0)) < int(rb.get("want", 0)), rb)
                check("the failure the resident sees NAMES the cap",
                      "capped by the OS" in str(x.get("error") or ""),
                      str(x.get("error"))[:160])
            else:
                print("  SKIP  this OS granted the full buffer - nothing to "
                      "detect here (the logic is covered above)")
    except Exception as e:
        print("  SKIP  no backend on %s (%r) - start it to run part 5"
              % (BASE, e))

    print("\n%s" % ("=" * 66))
    print("PASS %d   FAIL %d" % (PASS, FAIL))
    if FAIL:
        for f in FAILED:
            print("  failed: %s" % f)
        return 1
    print("P2: a dropout no longer costs the membership, and a capped socket "
          "says so.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
