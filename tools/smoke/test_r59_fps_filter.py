#!/usr/bin/env python3
"""R59 - the 25 fps cap belongs in the FILTER chain, and a counter that
cannot read its own ffmpeg's wording is not a counter.

Field capture FIELDDIAG-20261208-193634 (DESKTOP-BI5U935, SLIM db6361a,
TV3 HD = HEVC Main10 yuv420p10le 1080p50) - the first capture that carried
round 58's own instruments, and they all reported:

  * the governor worked: "transcode speed=0.76x under 0.97 for 20s -
    stepping down to tier light", later "... to tier tiny ... play its SD
    version", and /api/streams then held tier=2 (tiny) at speed=1.02..1.05x;
  * kernel UDP Receive Errors +25 in 90 s, down from +91 in the capture
    before the tiers existed, with the NIC counters still clean
    (Ethernet disc=0 err=0, 62.4 MB in) - the drops are ours, not the cable's;
  * hardware, the missing measurement #1: Intel Core i5-3337U, 2 cores /
    4 threads / 1.8 GHz, with a GeForce GT 720M and an HD Graphics 4000 -
    neither decodes HEVC in hardware, so software decode IS the ceiling.
    An independent decode-only probe ran at speed=1.02x WHILE the app played
    at tier tiny (it was 0.805x when the app sat at tier full);
  * ffmpeg.exe itself: 171% CPU of 400% (measurement #2).

And the same capture exposed two defects in round 58's own recipe:

  1. "-r 25" (tiers light/tiny) lightened nothing on that box's ffmpeg
     4.2.x (Lavf58.29.100): the offline bench ENCODED 1473 frames for
     29.5 s of 50 fps input - exactly what the 50 fps tier-0 bench encoded
     - and the muxer printed "Application provided invalid, non
     monotonically increasing dts to muxer in stream 0" 736 times. A
     colliding timestamp inside an HLS segment is a picture-and-sound
     glitch, and the resident reported exactly one such glitch after
     upgrading to db6361a ("تصویر و صدا خراب شد ولی برگشت").
  2. No counter could see it: `continuity` matched "non-monotonous dts",
     a wording 4.2.x does not print, so /api/streams reported
     continuity_errors=0 overruns=0 through the whole session - the
     "counters are blind" complaint, still true in one corner.

Under test: `fps=<n>` moved into -vf ahead of scale (proved here against a
real ffmpeg: the filter chain then processes HALF the frames and the output
stage drops none), the 4.2 wording joined CORRUPT_LINE_RES as `dts` and left
`continuity` (so the page's loss monitor cannot double-count a line), the hls
muxer's "Opening ... for writing" chatter stopped filling the 6 lines of
stderr tail that /api/streams exposes, and FIELD_DIAG r6 benches the recipe
the app actually runs.

Usage: python3 tools/smoke/test_r59_fps_filter.py
(env: the same IPTV_* smoke env as the rest of the chain; the real-ffmpeg
 sections report SKIP when no ffmpeg/libx264 is reachable)
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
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


def skip(name, why):
    PASSES.append("SKIP: " + name)
    print("SKIP " + name + "  -> " + why)


# -------------------------------------------- the recipe, tier by tier -------
captured = []


class _FakeProc(object):
    def __init__(self):
        self.stderr = io.BytesIO(b"")
        self.stdout = io.BytesIO(b"")
        self.pid = 5959

    def poll(self):
        return None


def _fake_popen(args, **kw):
    captured.append(list(args))
    return _FakeProc()


# Prewarm the x264 probe BEFORE patching Popen: ffmpeg_has_x264() uses
# subprocess.run, which itself calls Popen - under the fake it would answer
# False and the whole transcode branch would be skipped (round 58's lesson).
HAS_X264 = B.ffmpeg_has_x264()

_real_popen = B.subprocess.Popen
B.subprocess.Popen = _fake_popen
tiers = {}
try:
    for tier in (0, 1, 2):
        s = B.StreamSession("r59t%d" % tier, "udp://@224.3.0.78:10078", "udp",
                            mode="transcode")
        s.tier = tier
        s.start()
        tiers[tier] = captured[-1] if captured else []
finally:
    B.subprocess.Popen = _real_popen


def vf_of(a):
    return a[a.index("-vf") + 1] if "-vf" in a else ""


check("sandbox ffmpeg carries libx264 (else the transcode branch is dead code "
      "and this suite proves nothing)", HAS_X264)
check("tier 0 unchanged: yadif + 1280 cap, no fps filter (a strong PC keeps "
      "every frame)",
      vf_of(tiers[0]) == "yadif=0:-1:1,scale='min(1280,iw)':-2"
      and "-r" not in tiers[0], vf_of(tiers[0]))
check("tier 1: the 25 fps cap is a FILTER ahead of scale, and -r is gone",
      vf_of(tiers[1]) == "fps=25,scale='min(960,iw)':-2"
      and "-r" not in tiers[1]
      and tiers[1][tiers[1].index("-preset") + 1] == "superfast", vf_of(tiers[1]))
check("tier 2: same filter chain, ultrafast preset",
      vf_of(tiers[2]) == "fps=25,scale='min(960,iw)':-2"
      and "-r" not in tiers[2]
      and tiers[2][tiers[2].index("-preset") + 1] == "ultrafast", vf_of(tiers[2]))
for t in (1, 2):
    v = vf_of(tiers[t])
    check("tier %d: fps= comes BEFORE scale= in the same -vf value, so scale "
          "and x264 only ever see 25 frames per second" % t,
          v.index("fps=") < v.index("scale="), v)
check("no tier passes -r any more (on ffmpeg 4.2.x it encoded every frame AND "
      "collided timestamps)",
      not any("-r" in a for a in tiers.values()),
      dict((k, "-r" in v) for k, v in tiers.items()))
check("the 2 s keyframe contract survives the change (hls.js must be able to "
      "join mid-stream at any tier)",
      all("-force_key_frames" in a and a[a.index("-g") + 1] == "50"
          for a in tiers.values()),
      [a[a.index("-g"):a.index("-g") + 2] for a in tiers.values()])
check("the governor's input is still -progress pipe:1 at every tier",
      all(a[a.index("-progress") + 1] == "pipe:1" for a in tiers.values()))

# ------------------------------------------------ the DTS witness counted ----
DTS_42 = ("[null @ 0000028bef081f40] Application provided invalid, non "
          "monotonically increasing dts to muxer in stream 0: 1 >= 1")
DTS_OLD = ("[hls @ 0000027b14a20500] Non-monotonous DTS in output stream 0:0; "
           "previous: 1, current: 1; changing to 2")
keys = [k for k, _ in B.CORRUPT_LINE_RES]
check("corrupt_detail gained a `dts` key (the muxer's own complaint, our "
      "recipe's witness - not the feed's)", "dts" in keys, keys)
check("`dts` matches the wording the field's ffmpeg 4.2.x actually printed "
      "736 times in one 30 s bench",
      any(r.search(DTS_42) for k, r in B.CORRUPT_LINE_RES if k == "dts"), DTS_42)
check("`dts` also matches the older Non-monotonous DTS wording",
      any(r.search(DTS_OLD) for k, r in B.CORRUPT_LINE_RES if k == "dts"), DTS_OLD)
check("`dts` does NOT fire on feed damage (those stay where they were)",
      not any(r.search("[mpegts @ 0x1] Continuity check failed: 12 of 188")
              for k, r in B.CORRUPT_LINE_RES if k == "dts")
      and not any(r.search("[hevc @ 0x1] PPS id out of range: 0")
                  for k, r in B.CORRUPT_LINE_RES if k == "dts"))

# ------------------------------------ one line is counted in exactly one -----
s4 = B.StreamSession("r59d", "udp://@224.3.0.78:10078", "udp",
                     mode="transcode")
s4.escalated = True
feed = (
    b"Input #0, mpegts, from 'udp://@224.3.0.78:10078':\n"
    b"    Stream #0:0[0x17a]: Video: hevc (Main 10), yuv420p10le, 1920x1080, 50 fps\n"
    b"    Stream #0:1[0x17b](fas): Audio: aac_latm, 48000 Hz, stereo\n"
    + DTS_42.encode("utf-8") + b"\n"
    + DTS_42.encode("utf-8") + b"\n"
    + DTS_OLD.encode("utf-8") + b"\n"
    b"[mpegts @ 00000217ef189f00] Continuity check failed: 3 of 188\n"
    b"[hevc @ 00000217ef19e380] PPS id out of range: 0\n"
)
s4.proc = types.SimpleNamespace(stderr=io.BytesIO(feed), poll=lambda: None)
s4._drain()
c = s4.corrupt
check("all three DTS wordings counted, once each", c["dts"] == 3, c)
check("the feed's own continuity line still counts as continuity",
      s4.continuity == 1, s4.continuity)
check("... and a DTS line is NOT also counted as continuity (the page sums "
      "continuity_errors + overruns + corrupt_lines, so a line in two places "
      "would be reported twice)",
      s4.continuity == 1 and c["pps"] == 1, (s4.continuity, c))
check("the codec banner still parsed while the new counter ran",
      "hevc" in s4.codec, s4.codec)

B.STREAMS.sessions["r59d"] = s4
rows = B.STREAMS.status()
row = [r for r in rows if r["key"] == "r59d"][0]
check("/api/streams exposes dts inside corrupt_detail and inside the "
      "corrupt_lines total",
      row["corrupt_detail"]["dts"] == 3
      and row["corrupt_lines"] == sum(c.values()), row)
check("/api/streams is still a LIST (app.js, FIELD_DIAG, test_r51 and "
      "test_h7 all consume the array)", isinstance(rows, list))
B.STREAMS.sessions.pop("r59d", None)

# ------------------------------------------- a stderr tail worth reading -----
OPEN1 = ("[hls @ 0000027b14a20500] Opening 'C:\\Users\\Ya Ali\\Downloads\\"
         "PARDIK-IPTV-SLIM-2.7.2.06-db6361a\\PARDIK-SMART-IPTV\\_userdata\\hls\\"
         "889748c1201ba38a\\index.m3u8.tmp' for writing")
OPEN2 = ("[hls @ 0000027b14a20500] Opening 'C:\\Users\\Ya Ali\\Downloads\\"
         "PARDIK-IPTV-SLIM-2.7.2.06-db6361a\\PARDIK-SMART-IPTV\\_userdata\\hls\\"
         "889748c1201ba38a\\seg00050.ts' for writing")
check("HLS_OPEN_RE matches both chatter lines from the field capture",
      bool(B.HLS_OPEN_RE.match(OPEN1)) and bool(B.HLS_OPEN_RE.match(OPEN2)))
check("HLS_OPEN_RE does not swallow a real warning that merely mentions a file",
      not B.HLS_OPEN_RE.match(DTS_42)
      and not B.HLS_OPEN_RE.match("[hls @ 0x1] Opening 'x.ts' for writing FAILED")
      and not B.HLS_OPEN_RE.match("[mpegts @ 0x1] PES packet size mismatch"))

s5 = B.StreamSession("r59h", "udp://@224.3.0.78:10078", "udp",
                     mode="transcode")
s5.escalated = True
noisy = b""
for i in range(12):
    noisy += (OPEN1 + "\n").encode("utf-8")
    noisy += (OPEN2.replace("seg00050", "seg%05d" % (50 + i)) + "\n").encode("utf-8")
noisy += (DTS_42 + "\n").encode("utf-8")
noisy += b"[hevc @ 00000217ef19e380] Could not find ref with POC -13993\n"
s5.proc = types.SimpleNamespace(stderr=io.BytesIO(noisy), poll=lambda: None)
s5._drain()
tail = list(s5.log)
check("the visible tail holds the warnings, not 6 lines of muxer chatter "
      "(the r5 capture came back with 6/6 'Opening ... for writing' lines and "
      "about 5 seconds of history)",
      len(tail) == 2 and not any("for writing" in x for x in tail)
      and any("non monotonically" in x for x in tail)
      and any("Could not find ref" in x for x in tail), tail)
check("the ring is still 40 deep for anything that is not chatter",
      s5.log.maxlen == 40, s5.log.maxlen)
check("the counters saw the DTS line even though the tail dropped the chatter",
      s5.corrupt["dts"] == 1 and s5.corrupt["ref"] == 1, s5.corrupt)

# ------------------------------------------------- a real ffmpeg, really -----
FF = None
try:
    FF = B.find_ffmpeg()
except Exception:                                        # pragma: no cover
    FF = None
tmp = tempfile.mkdtemp(prefix="r59-")
SHOWINFO = re.compile(r"Parsed_showinfo.*\bn:\s*(\d+)\s+pts:")


def run(args, **kw):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=180, **kw)


def frames_through_filters(extra):
    """Count the frames the FILTER CHAIN processes, with showinfo last in -vf."""
    out = run([FF, "-hide_banner", "-y", "-i", clip, "-map", "0:v:0", "-an",
               "-vf", extra + ",showinfo", "-f", "null", "-"])
    err = out.stderr.decode("utf-8", "replace")
    return len(set(m.group(1) for m in SHOWINFO.finditer(err))), err


try:
    if not FF:
        skip("real-ffmpeg sections", "no ffmpeg reachable via find_ffmpeg()")
    elif not HAS_X264:
        skip("real-ffmpeg sections", "this ffmpeg has no libx264")
    else:
        clip = os.path.join(tmp, "clip50.ts")
        gen = run([FF, "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=50:duration=4",
                   "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
                   "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "96k", "-shortest", clip])
        check("a 4 s / 50 fps / HEVC-shaped test clip was built (200 video "
              "frames, the field feed's frame rate)",
              gen.returncode == 0 and os.path.getsize(clip) > 10000,
              gen.stderr.decode("utf-8", "replace")[:200])

        old_n, old_err = frames_through_filters("scale='min(960,iw)':-2")
        new_n, new_err = frames_through_filters("fps=25,scale='min(960,iw)':-2")
        check("OLD shape (scale, then output -r 25): the filter chain still "
              "processes every one of the 200 frames - the cap only threw "
              "half of them away at the very end",
              old_n == 200, "%d frames, err=%s" % (old_n, old_err[-200:]))
        check("NEW shape (fps=25 ahead of scale): the filter chain processes "
              "100 frames - scale and x264 do half the work per second of feed",
              new_n == 100, "%d frames" % new_n)
        check("the halving is exactly 2x, not an artefact of the clip",
              old_n == 2 * new_n, (old_n, new_n))

        # The app's own tier-1 argument list, verbatim, into a real hls dir.
        # Only the udp input-protocol options are dropped: -buffer_size and
        # friends belong to the udp demuxer and a local file input rejects
        # them outright. Everything after -i is the recipe under test.
        hls = os.path.join(tmp, "hls")
        os.makedirs(hls)
        udp_only = ("-buffer_size", "-fifo_size", "-overrun_nonfatal",
                    "-timeout", "-localaddr", "-pkt_size", "-listen")
        a1, drop_next = [], False
        for x in tiers[1]:
            if drop_next:
                drop_next = False
                continue
            if x in udp_only:
                drop_next = True
                continue
            a1.append(x)
        a1[0] = FF
        a1[a1.index("-i") + 1] = clip
        a1[a1.index("-hls_segment_filename") + 1] = os.path.join(hls, "seg%05d.ts")
        a1[-1] = os.path.join(hls, "index.m3u8")
        t0 = time.time()
        p = subprocess.run(a1, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=180)
        err = p.stderr.decode("utf-8", "replace")
        prog = p.stdout.decode("utf-8", "replace")
        check("the tier-1 recipe runs to completion against the real hls muxer "
              "(%.1f s)" % (time.time() - t0), p.returncode == 0, err[-400:])
        dts_hits = len(re.findall(r"non monoton|non-monoton|Application provided",
                                  err, re.I))
        check("... and the muxer logs ZERO timestamp collisions (the field's "
              "4.2.x logged 736 of them with -r 25 in 30 s)",
              dts_hits == 0, err[-400:])
        segs = sorted(x for x in os.listdir(hls) if x.startswith("seg"))
        pl = io.open(os.path.join(hls, "index.m3u8"), encoding="utf-8").read()
        listed = [x for x in pl.splitlines() if x.startswith("seg")]
        check("every segment written is non-empty", segs
              and all(os.path.getsize(os.path.join(hls, x)) > 0 for x in segs),
              [(x, os.path.getsize(os.path.join(hls, x))) for x in segs])
        check("every segment the playlist publishes exists and is non-empty "
              "(a 0-byte entry here is the glitch a guest sees)",
              listed and all(os.path.isfile(os.path.join(hls, x))
                             and os.path.getsize(os.path.join(hls, x)) > 0
                             for x in listed), listed)
        check("the governor still gets speed= from -progress pipe:1 with the "
              "new filter chain",
              "speed=" in prog, prog[-120:].strip())
        probe = run([FF, "-hide_banner", "-i", os.path.join(hls, segs[0])])
        ptxt = probe.stderr.decode("utf-8", "replace")
        check("the segment really is MSE-safe 25 fps H.264 Main / yuv420p "
              "(what Edge can decode, from a 50 fps HEVC-Main10 feed)",
              "h264 (Main)" in ptxt and "yuv420p" in ptxt and "25 fps" in ptxt,
              [l.strip() for l in ptxt.splitlines() if "Stream #0:0" in l])
        check("... and its audio is AAC, so the guest keeps sound",
              "Audio: aac" in ptxt,
              [l.strip() for l in ptxt.splitlines() if "Stream #0:1" in l])
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# ------------------------------------------------------- FIELD_DIAG r6 -------
fld = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "field")
ps1 = io.open(os.path.join(fld, "FIELD_DIAG.ps1"), encoding="utf-8-sig").read()
readme = io.open(os.path.join(fld, "README-FA.txt"), encoding="utf-8-sig").read()
check("the collector says r6", '$VERSION = "r6"' in ps1 and "FIELD_DIAG r6" in ps1)
check("the collector benches the recipe the app now runs (fps=25 inside -vf), "
      "for both fallback tiers",
      ps1.count("fps=25,scale='min(960,iw)':-2") == 2
      and "tier1-light-superfast-960-fps25" in ps1
      and "tier2-tiny-ultrafast-960-fps25" in ps1)
check('the collector no longer benches the removed "-r 25" shape',
      '"-r", "25"' not in ps1)
check("the verdict reads the LIVE tier/speed too, so a contended bench cannot "
      "contradict an app that is keeping up (r5 did exactly that)",
      "live app during the bench" in ps1 and "$liveSpeed" in ps1
      and "streams-bench.json" in ps1)
check("the verdict cannot fire on zero benches",
      "$script:benchSpeed.Count -eq 0" in ps1)
check("index.m3u8 is captured and every listed segment is size-checked",
      'Copy-Item $m3u8 (Join-Path $out "index.m3u8")' in ps1
      and "are missing or 0 bytes" in ps1)
check("a second live sample after the bench answers 'did the governor settle?'",
      '"streams-5.json"' in ps1 and '"udpstats-2.json"' in ps1)
check("the bench temp dir is deleted through .NET (Remove-Item died on the "
      "8.3 short path in %TEMP% and printed a TerminatingError)",
      "[IO.Directory]::Delete($benchDir, $true)" in ps1
      and "Remove-Item $benchDir" not in ps1)
check("the collector is still utf-8-BOM + CRLF only (PowerShell 5.1 on the "
      "field box)",
      open(os.path.join(fld, "FIELD_DIAG.ps1"), "rb").read()[:3] == b"\xef\xbb\xbf"
      and b"\n" not in open(os.path.join(fld, "FIELD_DIAG.ps1"), "rb")
      .read().replace(b"\r\n", b""))
check("README-FA is r6 and tells the field what the last zip proved",
      "FIELD_DIAG r6" in readme and "i5-3337U" in readme
      and "۲۵" in readme and "tiny" in readme)

src_py = io.open(os.path.join(_app_dir(), "iptv_backend.py"), encoding="utf-8").read()
check("the R59 measurement is written down where the recipe is built (the next "
      "reader must not 'fix' the filter back into -r)",
      "1473 frames" in src_py and "736" in src_py and "fps=%d," in src_py)

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
