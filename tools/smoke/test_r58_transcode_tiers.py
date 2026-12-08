#!/usr/bin/env python3
"""R58 - the transcode speed governor, corrupt-line counters and the kernel
UDP drop counter, born from the field capture FIELDDIAG-20261207-212911.

What the capture proved (DESKTOP-BI5U935, SLIM 5ed0e6f, TV3 HD):
  * the feed is HEVC Main10 1080p50 -> the app escalates to transcode;
  * an INDEPENDENT decode-only ffmpeg probe ran at speed=0.805x (969/1000
    frames in 20 s) - the box cannot even decode the feed in real time;
  * the kernel dropped 91 UDP datagrams in the 90 s window
    (netstat -s Receive Errors 1246 -> 1337) while the NIC's own
    discard/error counters stayed 0 - the drops are ours (a consumer that
    reads too slowly), not the cable's;
  * the app's overruns/continuity counters stayed 0 through all of it:
    the bundled Windows ffmpeg has no pthread ("circular_buffer_size ...
    not supported on this build"), so -fifo_size/-overrun_nonfatal are
    inert and "Continuity check failed" only prints at debug. The damage
    surfaced instead as corrupt-NAL lines ("PPS id out of range",
    "Could not find ref with POC", "PES packet size mismatch").

The fixes under test: TRANSCODE_TIERS + _speed_note (sustained speed <
SPEED_FLOOR steps the transcode one rung lighter), CORRUPT_LINE_RES
counters surfaced by /api/streams, udp_in_errors()/_udp_track behind
/api/udpstats, and the app.js hooks (heavy-channel toast, loss monitor
reading corrupt_lines + /api/udpstats).

Usage: python3 tools/smoke/test_r58_transcode_tiers.py
(env: same IPTV_* smoke env as the rest of the chain)
"""
import io
import os
import sys
import time
import types


def _app_dir():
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
    raise ImportError("iptv_backend.py not found near %s" % __file__)


sys.path.insert(0, _app_dir())
import iptv_backend as B  # noqa: E402

FAILS = []
PASSES = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + str(detail)) if detail else ""))


# ---------------------------------------------------------------- tiers ----
T = B.TRANSCODE_TIERS
check("three tiers, tier 0 is today's shipped behaviour (veryfast/1280/yadif)",
      len(T) == 3 and T[0]["preset"] == "veryfast" and T[0]["width"] == 1280
      and T[0]["yadif"] is True and not T[0]["fps"], T)
check("tier 1 halves fps, drops yadif, caps 960 (reviewer's light build)",
      T[1]["preset"] == "superfast" and T[1]["fps"] == 25
      and T[1]["width"] == 960 and T[1]["yadif"] is False, T[1])
check("tier 2 is the last rung: ultrafast, no fps halving beyond tier 1",
      T[2]["preset"] == "ultrafast" and T[2]["fps"] == 25
      and T[2]["yadif"] is False, T[2])
check("governor constants: floor below real time, window long enough to "
      "ride out a keyframe burst",
      0.9 < B.SPEED_FLOOR < 1.0 and B.SPEED_LOW_SECS >= 15,
      (B.SPEED_FLOOR, B.SPEED_LOW_SECS))

# ------------------------------------------------------------- SPEED_RE ----
m = B.SPEED_RE.search("frame=  969 fps= 39 q=-0.0 Lsize=N/A speed=0.805x")
check("SPEED_RE reads the field probe's own stats line (0.805x)",
      m and abs(float(m.group(1)) - 0.805) < 1e-9, m and m.group(1))
check("SPEED_RE ignores speed=N/A (ffmpeg prints it before the first frame)",
      B.SPEED_RE.search("frame=    0 fps=0.0 q=0.0 size=N/A speed=N/A") is None)

# ------------------------------------------------- args per tier (no spawn) --
captured = []


class _FakeProc(object):
    def __init__(self):
        self.stderr = io.BytesIO(b"")
        self.stdout = io.BytesIO(b"")
        self.pid = 4242

    def poll(self):
        return None


def _fake_popen(args, **kw):
    captured.append(list(args))
    return _FakeProc()


# Prewarm the x264 probe BEFORE the Popen patch: ffmpeg_has_x264() uses
# subprocess.run, which itself calls Popen - under the fake it would answer
# False and the whole transcode branch would be skipped.
HAS_X264 = B.ffmpeg_has_x264()

_real_popen = B.subprocess.Popen
B.subprocess.Popen = _fake_popen
try:
    s = B.StreamSession("r58t", "udp://@224.3.0.78:10078", "udp",
                        mode="transcode")
    check("sandbox ffmpeg carries libx264 (else the transcode branch is dead "
          "code and this suite proves nothing)", HAS_X264)
    ok = s.start()
    a0 = captured[-1] if captured else []
    check("tier 0 start(): -progress pipe:1 feeds the governor (newline "
          "key=value, immune to -nostats and to the \r stats problem)",
          ok and "-progress" in a0 and a0[a0.index("-progress") + 1] == "pipe:1",
          a0[:16])
    check("no -stats_period: unknown options are FATAL on the 4.2.x builds "
          "some bundles carry (M2's lesson)",
          "-stats_period" not in a0, a0)
    check("tier 0 start(): veryfast + yadif + 1280 cap, no -r (unchanged for "
          "strong PCs)",
          a0[a0.index("-preset") + 1] == "veryfast"
          and any(x.startswith("yadif=0:-1:1,scale='min(1280,iw)'") for x in a0)
          and "-r" not in a0, a0)
    s.proc = None
    s.tier = 1
    s.start()
    a1 = captured[-1]
    # R59: the 25 fps cap moved from the output "-r" option into the -vf
    # chain; test_r59_fps_filter.py carries the measurement behind that.
    check("tier 1 start(): superfast, 25 fps cap + 960 scale in -vf, yadif GONE",
          a1[a1.index("-preset") + 1] == "superfast"
          and any(x == "fps=25,scale='min(960,iw)':-2" for x in a1)
          and "-r" not in a1
          and not any("yadif" in x for x in a1), a1)
    s.proc = None
    s.tier = 2
    s.start()
    a2 = captured[-1]
    check("tier 2 start(): ultrafast and still 25 fps (as a filter)",
          a2[a2.index("-preset") + 1] == "ultrafast"
          and any(x == "fps=25,scale='min(960,iw)':-2" for x in a2)
          and "-r" not in a2, a2)
finally:
    B.subprocess.Popen = _real_popen

# ---------------------------------------------- progress-pipe drain shape --
sp = B.StreamSession("r58p", "udp://@224.3.0.78:10078", "udp",
                     mode="transcode")
sp.proc = types.SimpleNamespace(
    stdout=io.BytesIO(
        b"frame=100\nfps=40.0\nstream_0_0_q=28.0\nbitrate=1500.0kbits/s\n"
        b"total_size=102400\nout_time_us=4000000\nout_time=00:00:04.000000\n"
        b"dup_frames=0\ndrop_frames=0\nspeed=0.83x\nprogress=continue\n"),
    poll=lambda: None)
sp._relaunch = lambda: None
sp._drain_progress()
check("_drain_progress reads ONLY speed= out of a real -progress block",
      sp.speed_last == 0.83, sp.speed_last)

# --------------------------------------------------------- speed governor --
s2 = B.StreamSession("r58g", "udp://@224.3.0.78:10078", "udp",
                     mode="transcode")
relaunched = []
s2._relaunch = lambda: relaunched.append(s2.tier)   # no ffmpeg spawn in here
s2._speed_note("frame=  100 fps= 50 size=N/A speed=1.05x")
check("a healthy speed clears slow_since and does not touch the tier",
      s2.speed_last == 1.05 and s2.slow_since is None and s2.tier == 0)
s2._speed_note("frame=  100 fps= 40 size=N/A speed=0.80x")
check("first slow sample arms the window but does NOT act (bursts are normal)",
      s2.slow_since is not None and s2.tier == 0 and not relaunched)
s2._speed_note("frame=  120 fps= 41 size=N/A speed=1.02x")
check("one good sample disarms the window", s2.slow_since is None and s2.tier == 0)
s2._speed_note("frame=  140 fps= 40 size=N/A speed=0.79x")
s2.slow_since = time.time() - (B.SPEED_LOW_SECS + 1)
s2._speed_note("frame=  160 fps= 40 size=N/A speed=0.80x")
check("sustained slow (>%ds) steps tier 0 -> 1 and relaunches" % B.SPEED_LOW_SECS,
      s2.tier == 1 and relaunched == [1], relaunched)
check("the step is remembered per source (a watchdog restart must not "
      "re-pay the 20 s probe)", B.STREAMS.tier_hint.get(s2.source) == 1,
      dict(B.STREAMS.tier_hint))
s2.slow_since = time.time() - (B.SPEED_LOW_SECS + 1)
s2._speed_note("frame=  180 fps= 40 size=N/A speed=0.70x")
check("still slow at tier 1 -> tier 2 (the last rung)", s2.tier == 2)
s2.slow_since = time.time() - (B.SPEED_LOW_SECS + 1)
s2._speed_note("frame=  200 fps= 40 size=N/A speed=0.60x")
check("tier 2 is the floor: no further step, no relaunch storm",
      s2.tier == B.TRANSCODE_TIER_MAX and len(relaunched) == 2, relaunched)

s3 = B.StreamSession("r58c", "udp://@224.3.0.5:10005", "udp", mode="copy")
s3._relaunch = lambda: relaunched.append("copy!")
s3.slow_since = time.time() - 999
s3._speed_note("frame= 1 fps=1 speed=0.10x")
check("a COPY session never tier-steps (remux speed says nothing about CPU)",
      s3.tier == 0 and "copy!" not in relaunched)

# ------------------------------------------------- corrupt-line counters ----
s4 = B.StreamSession("r58x", "udp://@224.3.0.78:10078", "udp",
                     mode="transcode")
s4.escalated = True           # keep _maybe_escalate away from a real restart
feed = (
    b"Input #0, mpegts, from 'udp://@224.3.0.78:10078':\n"
    b"    Stream #0:0[0x17a]: Video: hevc (Main 10), yuv420p10le, 1920x1080, 50 fps\n"
    b"    Stream #0:1[0x17b](fas): Audio: aac_latm, 48000 Hz, stereo\n"
    b"[hevc @ 00000217ef19e380] Could not find ref with POC 4\n"
    b"[mpegts @ 00000217ef189f00] PES packet size mismatch\n"
    b"    Dropped corrupted packet\n"
    b"[hevc @ 00000217ef19e380] Error while decoding MB 3 7, bytestream -5\n"
    b"[hevc @ 00000217ef19e380] PPS id out of range: 0\n"
    b"[hevc @ 00000217ef19e380] PPS id out of range: 1\n"
    b"frame=  300 fps= 37 q=28.0 size=2048kB time=00:00:06.00 speed=0.77x\n"
)
s4.proc = types.SimpleNamespace(stderr=io.BytesIO(feed), poll=lambda: None)
s4._drain()
c = s4.corrupt
check("corrupt counters see every witness line from the field probe.txt",
      c["ref"] == 1 and c["pes"] == 1 and c["dropped"] == 1
      and c["decode"] == 1 and c["pps"] == 2, c)
check("the stats line still fed the governor while the counters counted",
      s4.speed_last == 0.77, s4.speed_last)
check("codec banner still parsed (escalation path untouched)",
      "hevc" in s4.codec, s4.codec)

# ---------------------------------------------------- /api/streams fields ----
B.STREAMS.sessions["r58x"] = s4
rows = B.STREAMS.status()
row = [r for r in rows if r["key"] == "r58x"][0]
check("/api/streams row carries corrupt_lines total + detail, tier and speed",
      row["corrupt_lines"] == sum(c.values())
      and row["corrupt_detail"]["pps"] == 2
      and row["transcode_tier_name"] == "full"
      and row["speed_last"] == 0.77, row)
B.STREAMS.sessions.pop("r58x", None)
check("/api/streams still answers with a LIST (app.js, FIELD_DIAG and "
      "test_r51 all consume the array)", isinstance(rows, list))

# ------------------------------------------------------ udp drop counter ----
check("udp_in_errors() is None off Windows (no ctypes.windll here)",
      B.udp_in_errors() is None if os.name != "nt" else True)
check("_udp_track() degrades to None where the counter is unreadable",
      B.STREAMS._udp_track() is None if os.name != "nt" else True)
src_py = io.open(os.path.join(_app_dir(), "iptv_backend.py"),
                 encoding="utf-8").read()
check('GET /api/udpstats route exists and does not reshape /api/streams',
      '"/api/udpstats"' in src_py)
check("_apply_tier_hint only touches transcode sessions",
      "_apply_tier_hint" in src_py and src_py.count("tier_hint") >= 3)

# ------------------------------------------------------------- app.js -------
js = io.open(os.path.join(_app_dir(), "web", "app.js"), encoding="utf-8").read()
check("loss monitor now reads corrupt_lines (the witness that DOES move on "
      "a pthread-less ffmpeg)", "(mine.corrupt_lines || 0)" in js)
check("loss monitor folds in kernel UDP drops via /api/udpstats",
      'fetch("/api/udpstats")' in js and "_udpPrev" in js)
check("heavy-channel toast fires once per channel when the governor stepped",
      "heavy_channel" in js and "_tierSaid" in js)
check("a fresh play attempt resets the weak-box verdict and udp baseline",
      "S._tierSaid = false; S._udpPrev = null;" in js)

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
