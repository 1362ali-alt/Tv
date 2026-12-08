#!/usr/bin/env python3
"""R60 - interlaced head-end feeds: deinterlace on every tier, and never
let an interlaced source ride the copy path.

Born from the field photos of 2026-12-08 (DESKTOP-BI5U935, SLIM 53812f8):
GEM Classic/Life/Film/Fit HD and Persiana Sport (ch 39) show interlace
COMBING - static areas clean, every moving edge doubled with horizontal
teeth one field line apart - while GEM Rubix/Entertainment and Persiana
Irania do not play at all. Both symptoms are one cause: an interlaced
feed reaching Edge's MSE untouched. MSE does not deinterlace, so a
copied 1080i stream is displayed as interlaced frames (combing), and a
field-coded (PAFF) H.264 stream can fail decode outright (dead channel).
Before R60 the deinterlacer lived only in tier 0, as a guess: the R58
comment said the probe "cannot tell interlaced from progressive
reliably". ffmpeg's own stream banner can - the field order sits in the
pixel-format parenthesis of the very line _drain() already parses:
    yuv420p(tv, bt709, top first)      -> interlaced
    yuv420p(tv, bottom coded first (swapped))  -> interlaced (x264 encode)
    yuv420p(tv, bt709, progressive)    -> progressive
so R60 reads it from the banner (no second probe) and:
  * a copy-mode session whose banner says interlaced escalates to
    transcode, next to the BAD_VIDEO_RE escalation;
  * every transcode tier carries a deinterlacer for an interlaced source
    (bwdif - the cheaper one - with yadif as the build fallback);
  * a transcode recipe built before the banner arrived is rebuilt ONCE
    when the banner then says interlaced (_maybe_deint_fix);
  * /api/streams reports interlaced + deint per session, list shape kept.

Usage: python3 tools/smoke/test_r60_interlace.py
(env: same IPTV_* smoke env as the rest of the chain)
"""
import io
import os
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
    print(("PASS " if ok else "FAIL ") + name + ((("  -> " + str(detail))
                                                  if detail else "")))


# ------------------------------------------------- banner field order ------
I, P = B.INTERLACED_RE, B.PROGRESSIVE_RE
SHAPES = [
    ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(tv, bt709, top "
     "first), 1920x1080 [SAR 1:1 DAR 16:9], 25 fps, 25 tbr, 90k tbn", 1, 0),
    ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(bottom first), "
     "1920x1080, 25 fps", 1, 0),
    ("  Stream #0:0: Video: h264, yuv420p(tv, bottom coded first "
     "(swapped)), 640x360 [SAR 1:1 DAR 16:9], q=2-31, 50 fps, 90k tbn", 1, 0),
    ("  Stream #0:0: Video: h264, yuv420p(tv, top coded first (swapped)), "
     "640x360", 1, 0),
    ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(progressive), "
     "1920x1080 [SAR 1:1 DAR 16:9], 25 fps", 0, 1),
    ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(tv, bt709, "
     "progressive), 1920x1080", 0, 1),
    ("  Stream #0:0[0x100]: Video: hevc (Main 10), yuv420p10le(tv, bt709, "
     "progressive), 1920x1080, 50 fps", 0, 1),
    ("  Stream #0:0[0x100]: Video: hevc (Main 10), yuv420p10le(tv, bt709, "
     "top first), 1920x1080, 50 fps", 1, 0),
    ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(unknown), "
     "1920x1080, 25 fps", 0, 0),
    ("  Stream #0:0[0x100]: Video: mpeg2video, yuv420p(tv, bottom first), "
     "720x576", 1, 0),
]
bad = [s for s, wi, wp in SHAPES
       if (bool(I.search(s)), bool(P.search(s))) != (bool(wi), bool(wp))]
check("INTERLACED_RE/PROGRESSIVE_RE classify 10 banner shapes (top/bottom "
      "first, coded-first-swapped, progressive, unknown) with no overlap",
      not bad, bad)
check("a banner that says neither leaves the session undecided (None), so "
      "tier 0's yadif stays the safety net",
      I.search(SHAPES[8][0]) is None and P.search(SHAPES[8][0]) is None)

# ------------------------------------------- capability probes, prewarmed --
# Both probes shell out (subprocess.run -> Popen); warm them BEFORE the
# fake Popen goes in or the transcode branch would test nothing.
HAS_X264 = B.ffmpeg_has_x264()
HAS_BWDIF = B.ffmpeg_has_bwdif()
DEINT = "bwdif" if HAS_BWDIF else "yadif"
check("ffmpeg_has_bwdif() caches one answer and the sandbox ffmpeg carries "
      "it (vendor ffmpeg9 lists bwdif V->V)",
      HAS_BWDIF is B.ffmpeg_has_bwdif() and HAS_BWDIF, HAS_BWDIF)

# ------------------------------------------------ recipe matrix (no spawn) -
captured = []


class _FakeProc(object):
    def __init__(self):
        self.stderr = io.BytesIO(b"")
        self.stdout = io.BytesIO(b"")
        self.pid = 4242

    def poll(self):
        return None

    def terminate(self):
        pass

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


def _fake_popen(args, **kw):
    captured.append(list(args))
    return _FakeProc()


def _vf_of(args):
    return args[args.index("-vf") + 1] if "-vf" in args else ""


_real_popen = B.subprocess.Popen
B.subprocess.Popen = _fake_popen
try:
    def mk(tier, interlaced, mode="transcode"):
        s = B.StreamSession("r60-%s-%s" % (tier, interlaced),
                            "udp://@224.3.0.78:10078", "udp", mode=mode)
        s.tier = tier
        s.interlaced = interlaced
        ok = s.start()
        return s, ok, (captured[-1] if captured else [])

    s, ok, a = mk(1, True)
    vf = _vf_of(a)
    check("tier 1 + interlaced: -vf opens with the deinterlacer, ahead of "
          "the fps cap and the scale (R60)",
          ok and vf.startswith(DEINT + "=0:-1:1,fps=25,scale='min(960,iw)':-2"),
          vf)
    check("tier 1 + interlaced: bwdif chosen when the build has it, yadif "
          "otherwise, and no output -r (R59 red line)",
          vf.startswith(DEINT + "=0:-1:1,") and "-r" not in a, vf)
    check("tier 1 + interlaced records deint_on/deint_name for /api/streams",
          s.deint_on is True and s.deint_name == DEINT,
          (s.deint_on, s.deint_name))
    s.proc = None

    s, ok, a = mk(1, False)
    vf = _vf_of(a)
    check("tier 1 + progressive: EXACTLY the R59 chain (fps cap then scale), "
          "no deinterlacer paid for a progressive feed",
          ok and vf == "fps=25,scale='min(960,iw)':-2" and not s.deint_on, vf)
    s.proc = None

    s, ok, a = mk(2, True)
    vf = _vf_of(a)
    check("tier 2 (the rung the field box actually sits on) + interlaced: "
          "deinterlacer survives the governor's step-down",
          ok and vf.startswith(DEINT + "=0:-1:1,fps=25,")
          and a[a.index("-preset") + 1] == "ultrafast", vf)
    s.proc = None

    s, ok, a = mk(2, None)
    vf = _vf_of(a)
    check("tier 2 + banner not arrived yet (None): no deinterlacer yet - "
          "_maybe_deint_fix adds it when the banner speaks, no hiccup paid "
          "up front",
          ok and vf == "fps=25,scale='min(960,iw)':-2" and not s.deint_on, vf)
    s.proc = None

    s, ok, a = mk(0, False)
    vf = _vf_of(a)
    check("tier 0 keeps a deinterlacer even for a progressive banner (the "
          "pre-banner half-second safety net, unchanged shipped behaviour)",
          ok and vf.startswith(("bwdif" if HAS_BWDIF else "yadif")
                               + "=0:-1:1,scale='min(1280,iw)'"), vf)
    s.proc = None

    s, ok, a = mk(0, True)
    vf = _vf_of(a)
    check("tier 0 + interlaced: deinterlacer present, width cap 1280, no "
          "fps cap (unchanged tier-0 shape)",
          ok and vf.startswith(DEINT + "=0:-1:1,scale='min(1280,iw)'")
          and "fps=" not in vf, vf)
    s.proc = None

    sc = B.StreamSession("r60-copy", "udp://@224.3.0.5:10005", "udp",
                         mode="copy")
    ok = sc.start()
    ac = captured[-1]
    check("copy path unchanged: -c:v copy, no -vf, deint state cleared",
          ok and "-c:v" in ac and ac[ac.index("-c:v") + 1] == "copy"
          and "-vf" not in ac and sc.deint_on is False
          and sc.deint_name == "", ac[-8:])
    check("copy path keeps the R52/R50 red lines: socket buffer + fifo + "
          "overrun flags still on the udp input",
          "-buffer_size" in ac and "-fifo_size" in ac
          and "-overrun_nonfatal" in ac, ac[:14])
    sc.proc = None
finally:
    B.subprocess.Popen = _real_popen

# ------------------------------------- copy -> transcode on interlaced -----
def esc(mode, interlaced, banner, x264=True):
    s = B.StreamSession("r60e-%s" % interlaced, "udp://@224.3.0.9:10099",
                        "udp", mode=mode)
    s.interlaced = interlaced
    old = B._X264["has"]
    B._X264["has"] = x264
    try:
        s._maybe_escalate(banner)
    finally:
        B._X264["has"] = old
    return s


H264_I = ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(tv, bt709, top "
          "first), 1920x1080 [SAR 1:1 DAR 16:9], 25 fps, 25 tbr, 90k tbn")
H264_P = ("  Stream #0:0[0x100]: Video: h264 (High), yuv420p(tv, bt709, "
          "progressive), 1920x1080 [SAR 1:1 DAR 16:9], 25 fps, 25 tbr, 90k tbn")
HEVC_P = ("  Stream #0:0[0x100]: Video: hevc (Main 10), yuv420p10le(tv, "
          "bt709, progressive), 1920x1080, 50 fps, 50 tbr, 90k tbn")

s = esc("copy", None, H264_I)   # banner parse sets interlaced first in _drain
s.interlaced = True
s._maybe_escalate(H264_I)
check("copy + interlaced H.264 banner escalates to transcode (MSE would "
      "show it combed)",
      s.mode == "transcode" and s.escalated, (s.mode, s.escalated))
time.sleep(1.0)   # the escalate thread relaunches through the real Popen? no:
# _restart_transcode -> _relaunch -> start() -> subprocess.Popen (real here);
# in the sandbox the udp bind fails fast, which is fine: the decision under
# test is the mode flip above, and the recipe matrix covered the args.
s2 = esc("copy", False, H264_P)
check("copy + progressive H.264 banner stays copy (no needless transcode on "
      "a weak box - the R44 behaviour)",
      s2.mode == "copy" and not s2.escalated, s2.mode)
s3 = esc("copy", False, HEVC_P)
check("copy + HEVC banner still escalates on BAD_VIDEO_RE (regression: the "
      "R44 MSE-death path)",
      s3.mode == "transcode" and s3.escalated, s3.mode)
s4 = esc("copy", True, H264_I, x264=False)
check("interlaced escalation is skipped honestly when ffmpeg lacks libx264 "
      "(same guard as the codec escalation)",
      s4.mode == "copy" and not s4.escalated, s4.mode)
# the s3 escalation thread relaunches through whatever Popen is current half
# a second later - let it finish on the REAL Popen before the fake one goes
# in, or its capture lands in captured2 and the one-shot count lies.
time.sleep(1.2)

# --------------------------------------------------- _maybe_deint_fix -----
captured2 = []


def _fake_popen2(args, **kw):
    captured2.append(list(args))
    return _FakeProc()


def n_vf():
    # count only SESSION recipes: a stray capability probe (ffmpeg -version)
    # or a late escalation relaunch must not move the one-shot count
    return sum(1 for a in captured2 if "-vf" in a)


tmp = tempfile.mkdtemp(prefix="r60deint")
s = B.StreamSession("r60d", "udp://@224.3.0.78:10078", "udp",
                    mode="transcode")
s.tier = 1
s.dir = tmp
s.playlist = os.path.join(tmp, "index.m3u8")
B.subprocess.Popen = _fake_popen2
try:
    s.start()
    before = n_vf()
    check("a tier-1 recipe built before the banner carries no deinterlacer "
          "(the hole _maybe_deint_fix closes)",
          _vf_of(captured2[-1]) == "fps=25,scale='min(960,iw)':-2")
    s.interlaced = True          # the banner arrives: _drain sets this
    s._maybe_deint_fix()
    time.sleep(1.0)              # the relaunch thread sleeps 0.5 s in stop()
    check("banner says interlaced -> one relaunch, recipe rebuilt WITH the "
          "deinterlacer",
          s.deint_fixed and n_vf() == before + 1
          and _vf_of(captured2[-1]).startswith(DEINT + "=0:-1:1,fps=25,"),
          _vf_of(captured2[-1]) if captured2 else "")
    n = n_vf()
    s._maybe_deint_fix()
    s._maybe_deint_fix()
    time.sleep(0.8)
    check("the deint relaunch is ONE-SHOT (deint_fixed guards it; a banner "
          "re-read or a second stream line cannot loop relaunches)",
          n_vf() == n, n_vf() - n)
    s.proc = None
    s2 = B.StreamSession("r60d2", "udp://@224.3.0.78:10078", "udp",
                         mode="transcode")
    s2.tier = 1
    s2.dir = tmp
    s2.playlist = os.path.join(tmp, "index.m3u8")
    s2.start()
    s2.interlaced = False
    m = n_vf()
    s2._maybe_deint_fix()
    time.sleep(0.8)
    check("a progressive banner never triggers the deint relaunch",
          n_vf() == m and not s2.deint_fixed)
    s2.proc = None
finally:
    B.subprocess.Popen = _real_popen
shutil.rmtree(tmp, ignore_errors=True)

# ---------------------------------------------------- /api/streams shape ---
eng = B.StreamEngine.__new__(B.StreamEngine)
eng.sessions = {}
eng.lock = B.threading.RLock()
eng.tier_hint = {}
eng._udp_last = eng._udp_delta = eng._udp_rate = eng._udp_at = None
sess = B.StreamSession("r60api", "udp://@224.3.0.78:10078", "udp",
                       mode="transcode")
sess.interlaced = True
sess.deint_name = DEINT
eng.sessions[sess.key] = sess
st = B.StreamEngine.status(eng)
check("/api/streams is STILL a list of dicts (app.js loss monitor + five "
      "suites depend on the shape)",
      isinstance(st, list) and isinstance(st[0], dict), type(st))
check("each row now carries interlaced + deint next to mode/escalated",
      st[0].get("interlaced") is True and st[0].get("deint") == DEINT
      and "mode" in st[0] and "escalated" in st[0], st[0].get("deint"))
check("the new keys did not displace the R58/R52 counters the page sums",
      all(k in st[0] for k in ("overruns", "continuity_errors",
                               "corrupt_lines", "corrupt_detail",
                               "transcode_tier_name", "speed_last",
                               "bytes_in", "log"))
      and isinstance(st[0]["log"], list))

# ----------------------------------------- real ffmpeg: deinterlace E2E ---
FF = B.FFMPEG or B.find_ffmpeg()
if not (HAS_X264 and FF):
    print("SKIP real-ffmpeg section: no libx264/ffmpeg in this environment")
else:
    d = tempfile.mkdtemp(prefix="r60ff")
    fix = os.path.join(d, "interlaced.ts")
    r = subprocess.run([FF, "-hide_banner", "-y", "-f", "lavfi",
                        "-i", "testsrc2=size=640x360:rate=50:duration=2",
                        "-c:v", "libx264", "-flags", "+ildct+ilme",
                        "-pix_fmt", "yuv420p", "-f", "mpegts", fix],
                       capture_output=True, timeout=120)
    banner = (r.stderr or b"").decode("utf-8", "replace")
    line = [l for l in banner.splitlines() if "Video: h264" in l]
    check("a REAL interlaced encode (x264 +ildct+ilme) prints a field-order "
          "parenthesis INTERLACED_RE matches - the regex is tested against "
          "ffmpeg's own words, not a hand-made string",
          r.returncode == 0 and line and B.INTERLACED_RE.search(line[-1])
          and not B.PROGRESSIVE_RE.search(line[-1]),
          line[-1].strip()[:90] if line else "")
    out = os.path.join(d, "index.m3u8")
    vf = DEINT + "=0:-1:1,fps=25,scale='min(960,iw)':-2"
    r2 = subprocess.run([FF, "-hide_banner", "-y", "-i", fix,
                         "-map", "0:v:0", "-sn", "-dn",
                         "-progress", "pipe:1",
                         "-c:v", "libx264", "-preset", "ultrafast",
                         "-tune", "zerolatency", "-profile:v", "main",
                         "-pix_fmt", "yuv420p", "-crf", "23",
                         "-vf", vf,
                         "-g", "50", "-keyint_min", "50",
                         "-sc_threshold", "0",
                         "-force_key_frames", "expr:gte(t,n_forced*2)",
                         "-f", "hls", "-hls_time", "2",
                         "-hls_list_size", "6", "-hls_flags",
                         "delete_segments+append_list+independent_segments",
                         "-hls_segment_filename",
                         os.path.join(d, "seg%05d.ts"), out],
                        capture_output=True, timeout=180)
    segs = [e for e in os.listdir(d)
            if e.startswith("seg") and e.endswith(".ts")]
    prog = ""
    if segs:
        r3 = subprocess.run([FF, "-hide_banner", "-i",
                             os.path.join(d, sorted(segs)[0])],
                            capture_output=True, timeout=60)
        prog = (r3.stderr or b"").decode("utf-8", "replace")
    pline = [l for l in prog.splitlines() if "Video: h264" in l]
    check("the R60 tier-1 interlaced recipe verbatim: rc=0, segments "
          "written, and the OUTPUT banner says progressive (the deinterlacer "
          "did its job end to end)",
          r2.returncode == 0 and segs and pline
          and B.PROGRESSIVE_RE.search(pline[0])
          and not B.INTERLACED_RE.search(pline[0]),
          pline[0].strip()[:90] if pline else r2.returncode)
    check("no colliding-timestamp lines from the deinterlaced chain (R59's "
          "dts defect stays fixed with bwdif ahead of fps)",
          b"non monotonically increasing dts" not in (r2.stderr or b"")
          and b"non-monotonous dts" not in (r2.stderr or b""))
    shutil.rmtree(d, ignore_errors=True)

print("")
print("R60 interlace suite: %d passed, %d failed"
      % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
