#!/usr/bin/env python3
"""External review item ب‑۲ (round 50) - a 10 s "dead group" verdict could kill
a group that was merely cold, i.e. it could take the picture away on a normal zap.

The watchdog used to kill a multicast session ~10 s in when the probe showed
0 bytes for the channel while a NEIGHBOUR group flowed, on the reasoning that the
head-end simply was not transmitting it. That reasoning does not hold on this
head-end, and the numbers are all in the repo already:

  * `_multicast_probe(url, secs=3.0)` counts bytes for **3 s** per group.
  * `MC_FIRST_GRACE = 75` exists because field captures show a group starting to
    flow **45-60 s after its FIRST IGMP join** (the comment on the P3 socket
    timeout says so, and `test_p3_start_latency.py` measured 80.24 s of repeated
    20 s deaths before it).

A 3 s probe therefore cannot distinguish "cold, will warm at 45-60 s" from
"never transmitted". Zapping from a warm channel to a never-watched one presents
exactly the kill signature for the whole warm-up, so the early fail killed the
one join that the 75 s grace was written to hold - and `_restart()` then drops
the IGMP membership and re-joins, which P3 already recorded as "risking to step
over the exact moment the group went warm". Two more reasons the old evidence was
weaker than it looked: `schedule_multicast_probe()` probes the FIRST THREE
multicast urls of the channel list, so "mine" was frequently some other channel's
result, and at t+10 s that probe may not have finished, leaving the previous
probe's numbers in `MULTICAST["groups"]`.

No larger threshold makes an early kill safe either, because 75 s IS the warm-up
bound (60 s) plus margin - anything earlier eats that margin. So the evidence is
now used the only way it is sound: to NAME the cause when the grace itself
expires. GEM SPORT 2 HD, the case the kill was written for, still reports
"multicast group dead (probe 0 B while N neighbour group(s) flowed)" instead of
the generic stall line; it reports it at 75 s rather than 10 s, and no channel
that would have played is killed early.

Also pinned here: `mc_url_key()`, because the old comparison was a raw string
equality and the field sends both `udp://224.3.0.3:10003` and
`udp://@224.3.0.3:10003` - a raw compare silently fails to match a channel
against its own probe result, in both directions.

Usage: python3 tools/smoke/test_b2_cold_group.py
"""
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))


def _find_app_dir(rels):
    """The directory that holds iptv_backend.py, searched instead of assumed.

    R51 (external review, item "تست‌ها"): this suite inserted exactly ONE
    candidate, ../../windows_app/app, so inside a delivered bundle - where the
    same file sits at app/iptv_backend.py - the import raised and the suite did
    not run at all. That is worse than a failing test: the smoke run still
    looked green while the assertions that protect the cold-group grace were
    simply absent. The p1/p2/ws suites already search two layouts; this now
    does the same, and walks up from the suite's own directory so it works
    from a bundle root, from tools/smoke, and from the repository.
    """
    tried = []
    d = _HERE
    while True:
        for rel in rels:
            c = os.path.join(d, *rel)
            tried.append(c)
            if os.path.isfile(os.path.join(c, "iptv_backend.py")):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    raise SystemExit("cannot find iptv_backend.py; looked in:\n  %s"
                     % "\n  ".join(tried))


APP_DIR = _find_app_dir([("windows_app", "app"), ("app",), ("..", "app")])
sys.path.insert(0, APP_DIR)

import iptv_backend as B  # noqa: E402

FAILS = []
PASSES = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


COLD = "udp://@224.3.0.3:10003"        # the channel being watched
COLD_PROBED = "udp://224.3.0.3:10003"  # how the probe stored the same group
WARM = "udp://224.3.0.9:10009"         # a neighbour that IS flowing


class FakeProc(object):
    """A live ffmpeg: poll() stays None, and terminate() is recorded because
    'the watchdog killed my cold group' is precisely what must not happen."""

    def __init__(self):
        self.terminated = 0

    def poll(self):
        return None

    def terminate(self):
        self.terminated += 1

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.terminated += 1


def session(source, elapsed, groups, ever=True, first_media=None):
    s = B.StreamSession("b2-%d" % int(elapsed), source, "udp",
                        mode="copy", clean=True)
    s.proc = FakeProc()
    s.first_media = first_media
    s.started = time.time() - elapsed
    s.last_use = time.time()
    s.restarting = False
    B.MULTICAST["ever"] = ever
    B.MULTICAST["groups"] = groups
    return s


FLOWING_NEIGHBOUR = [
    {"url": COLD_PROBED, "bytes": 0, "error": "", "mode": "any-bind"},
    {"url": WARM, "bytes": 4812800, "error": "", "mode": "any-bind"},
]

# ---------------------------------------------------------------------------
# 0. the constants this argument rests on, read from the module
# ---------------------------------------------------------------------------
check("MC_FIRST_GRACE is still 75 s (the warm-up bound plus margin - the early "
      "kill was eating exactly this)", B.MC_FIRST_GRACE == 75, str(B.MC_FIRST_GRACE))
check("the probe window really is 3 s, i.e. far shorter than the 45-60 s warm-up "
      "that makes its verdict unsound as a kill",
      B._multicast_probe.__defaults__ == (3.0,),
      repr(B._multicast_probe.__defaults__))

# ---------------------------------------------------------------------------
# 1. mc_url_key(): the comparison the old raw `==` got wrong
# ---------------------------------------------------------------------------
check("mc_url_key matches the two shapes the field sends for the SAME group",
      B.mc_url_key(COLD) == B.mc_url_key(COLD_PROBED)
      == ("224.3.0.3", 10003),
      "%r vs %r" % (B.mc_url_key(COLD), B.mc_url_key(COLD_PROBED)))
check("mc_url_key accepts rtp:// too", B.mc_url_key("rtp://239.1.1.1:5000")
      == ("239.1.1.1", 5000), repr(B.mc_url_key("rtp://239.1.1.1:5000")))
check("mc_url_key is case-insensitive on the group", B.mc_url_key("UDP://@224.3.0.3:10003")
      == ("224.3.0.3", 10003), repr(B.mc_url_key("UDP://@224.3.0.3:10003")))
check("mc_url_key separates a different port and a different group",
      B.mc_url_key("udp://224.3.0.3:10004") != B.mc_url_key(COLD)
      and B.mc_url_key(WARM) != B.mc_url_key(COLD), "")
for junk in ("", None, "http://10.21.0.10/x.ts", "not a url",
             "udp:/@224.3.0.3:10003"):
    check("mc_url_key(%r) is None, so it can never invent a verdict" % junk,
          B.mc_url_key(junk) is None, repr(B.mc_url_key(junk)))
check("the single-slash shape needs norm_media_url() first (it is normalised "
      "before a session is built, and None here is the safe answer)",
      B.mc_url_key(B.norm_media_url("udp:/@224.3.0.3:10003")) == ("224.3.0.3", 10003),
      repr(B.norm_media_url("udp:/@224.3.0.3:10003")))

# ---------------------------------------------------------------------------
# 2. THE REGRESSION: a cold group with a flowing neighbour must survive
# ---------------------------------------------------------------------------
for elapsed in (10.5, 11, 20, 30, 45, 55, 60, 70, 74):
    s = session(COLD, elapsed, FLOWING_NEIGHBOUR)
    s.check()
    check("ب‌ـ۲: a COLD group (0 B) with a flowing neighbour is NOT killed at "
          "t=%.1f s - this is the zap that used to lose the picture" % elapsed,
          s.error is None and s.proc.terminated == 0,
          "error=%r terminated=%d" % (s.error, s.proc.terminated))

s = session(COLD, 30, FLOWING_NEIGHBOUR)
check("ب‌ـ۲: and the grace it is being held for is the full MC_FIRST_GRACE",
      s.stall_grace() == B.MC_FIRST_GRACE, str(s.stall_grace()))
check("ب‑۱ (by design, unchanged): the patient 75 s socket timeout applies "
      "because multicast HAS flowed on this machine",
      s.socket_timeout_us() == B.MC_FIRST_GRACE * 1000000, str(s.socket_timeout_us()))
B.MULTICAST["ever"] = False
check("ب‑۱ (by design, unchanged): with nothing ever flowed here the short "
      "20 s timeout applies instead - waiting 75 s for a path that does not "
      "exist is a slow lie", s.socket_timeout_us() == 20 * 1000000,
      str(s.socket_timeout_us()))

# ---------------------------------------------------------------------------
# 3. the evidence still NAMES the cause, at the grace, not before it
# ---------------------------------------------------------------------------
s = session(COLD, 80, FLOWING_NEIGHBOUR)
s.check()
check("ب‑۲: past the grace the session is still killed and named (nothing is "
      "left spinning forever)", s.error is not None and s.proc.terminated >= 1,
      "error=%r" % (s.error,))
check("ب‑۲: ...and the message carries the probe verdict, so GEM SPORT 2 HD is "
      "still distinguishable from a generic stall",
      "multicast group dead per probe" in (s.error or "")
      and "1 neighbour group(s) flowed" in (s.error or ""), repr(s.error))
check("ب‑۲: the stall duration is still stated for the technician",
      "delivered nothing for" in (s.error or ""), repr(s.error))

s = session(COLD, 80, FLOWING_NEIGHBOUR, first_media=time.time() - 100)
v = s.probe_verdict()
check("ب‑۲: a session that already delivered media gets no dead-group verdict "
      "(its silence is a dropout, not a dead group)", v == "", repr(v))

s = session(COLD, 80, [{"url": COLD_PROBED, "bytes": 0, "error": "", "mode": ""},
                       {"url": WARM, "bytes": 0, "error": "", "mode": ""}])
check("ب‑۲: with NO neighbour flowing the verdict is silent - that is a blind "
      "machine, not a dead group, and saying 'group dead' would mislead",
      s.probe_verdict() == "", repr(s.probe_verdict()))

s = session(COLD, 80, [{"url": COLD_PROBED, "bytes": 999, "error": "", "mode": ""},
                       {"url": WARM, "bytes": 5000, "error": "", "mode": ""}])
check("ب‑۲: when the probe DID see this group flow there is no verdict",
      s.probe_verdict() == "", repr(s.probe_verdict()))

s = session(COLD, 80, [{"url": WARM, "bytes": 5000, "error": "", "mode": ""}])
check("ب‑۲: when the probe never visited this channel there is no verdict - the "
      "old code's `mine is None` guard, kept", s.probe_verdict() == "",
      repr(s.probe_verdict()))

s = session("http://10.21.0.10/x.ts", 80, FLOWING_NEIGHBOUR)
check("ب‑۲: a non-multicast session is untouched by any of this",
      s.probe_verdict() == "", repr(s.probe_verdict()))

# ---------------------------------------------------------------------------
# 4. the early-fail kill is really gone from the source, not just unreachable
# ---------------------------------------------------------------------------
# R51: read the source of the module THIS suite imported, not a second path
# derived by hand. Two independent resolutions of the same file is how a
# structural assertion ends up passing against a copy nobody is running.
src = open(B.__file__, encoding="utf-8").read()
check("no `time.time() - self.started > 10` kill threshold remains in check()",
      "- self.started > 10" not in src,
      "found" if "- self.started > 10" in src else "absent")
body = src[src.index("    def check(self):"):src.index("    def probe_verdict(self):")]
check("check() contains exactly ONE self.stop() - the grace kill - so no early "
      "kill path can be re-added without this test noticing",
      body.count("self.stop()") == 1, "%d stop() call(s) in check()"
      % body.count("self.stop()"))
check("and probe_verdict() only ever RETURNS a string: it has no stop(), no "
      "error assignment and no return-code write",
      not any(t in src[src.index("    def probe_verdict(self):"):
                       src.index("    def _restart(self):")]
              for t in ("self.stop()", "self.error =", "self.proc")), "")

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
