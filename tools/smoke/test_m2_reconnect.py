#!/usr/bin/env python3
"""M2 (round 48) - http reconnect options are adopted from the APK, and are
gated to http inputs only.

The APK's own player asks ffmpeg for reconnect=1 / reconnect_at_eof=1 /
reconnect_delay_amx=2 (IjkVideoView.createPlayer(), extracted 2.7.2.06 source,
lines 633-680). The port passed none of them, so an http-served live .ts had no
recovery when the head-end dropped the connection mid-stream.

Three options are adopted, one is deliberately NOT:
  -reconnect 1            recovery before EOF only -> a finite source still ends
  -reconnect_streamed 1   without this, -reconnect covers seekable streams only
                          and a live .ts is not seekable, so it would do nothing
  -reconnect_delay_max 2  "give up after", so the window is bounded
  -reconnect_at_eof       NOT adopted: in this port EOF is a MEANINGFUL state
                          (H7 finalises the playlist, H8 names "the head-end
                          stopped sending this channel"). Reconnecting at EOF
                          would make a finished source never finish.

The safety gate matters more than the feature: an http-protocol option passed to
a udp/rtsp/file input makes ffmpeg reject the unknown option and refuse to start
at all, which would turn one reliability fix into an outage for every multicast
and RTSP channel. So the gate is the URL scheme, and these tests pin it.

Run:  IPTV_FFMPEG=/path/to/ffmpeg python3 tools/smoke/test_m2_reconnect.py
"""
import os
import sys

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


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


class Captured(object):
    """Stand-in for subprocess.Popen: records argv, never spawns ffmpeg."""

    last = None

    def __init__(self, argv, **kw):
        Captured.last = list(argv)
        self.argv = list(argv)
        self.returncode = None

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0


def argv_for(source, protocol, mode="copy"):
    """Build the real ffmpeg command StreamSession.start() would spawn."""
    Captured.last = None
    key = "m2-%s-%s" % (protocol, abs(hash(source)) % 10000)
    s = B.StreamSession(key, source, protocol, mode=mode, clean=True)
    real_popen = B.subprocess.Popen
    B.subprocess.Popen = Captured
    try:
        s.start()
    finally:
        B.subprocess.Popen = real_popen
    if Captured.last is None:
        raise AssertionError("start() never spawned ffmpeg for %s (%s)"
                             % (source, s.error))
    return Captured.last, s


HTTP_TS = "http://10.21.0.10:8030/iptv2/live/7/index.ts"
UDP_SRC = "udp://@224.3.0.1:10001"
RTSP_SRC = "rtsp://10.21.0.10:554/live/7.sdp"
ADOPTED = ["-reconnect", "-reconnect_streamed", "-reconnect_delay_max"]

# ---------------------------------------------------------------------------
# 0. the probe itself: only names this ffmpeg documents are ever offered
# ---------------------------------------------------------------------------
opts = B.http_reconnect_opts()
check("http_reconnect_opts() offers at least one option on a real build",
      len(opts) > 0, repr(opts))
check("every offered option is a documented ffmpeg name (no guessed flag)",
      all(o in ADOPTED for o in opts if o.startswith("-")), repr(opts))
check("reconnect_at_eof is NEVER offered (it would break H7/H8)",
      "-reconnect_at_eof" not in opts, repr(opts))
check("the probe result is cached, not re-spawned per session",
      B.http_reconnect_opts() == opts and B._HTTP_RECONNECT is not None)

# an ffmpeg that documents none of them must yield [] rather than bogus flags
saved = B._HTTP_RECONNECT
B._HTTP_RECONNECT = None
_real_run = B.subprocess.run
B.subprocess.run = lambda cmd, **kw: type(
    "F", (), {"stdout": b"  -unrelated_option  <int>\n"})()
check("an ffmpeg build documenting none of them gets no reconnect flags",
      B.http_reconnect_opts() == [], repr(B.http_reconnect_opts()))
B.subprocess.run = _real_run
B._HTTP_RECONNECT = saved

# ---------------------------------------------------------------------------
# 1. http source: the recovery options are present
# ---------------------------------------------------------------------------
argv, sess = argv_for(HTTP_TS, "hls")
check("http .ts session carries -reconnect",
      "-reconnect" in argv, " ".join(a for a in argv if "reconnect" in a))
check("http .ts session carries -reconnect_streamed (else -reconnect is inert "
      "on a live feed)", "-reconnect_streamed" in argv)
check("http .ts session caps the window with -reconnect_delay_max 2",
      "-reconnect_delay_max" in argv
      and argv[argv.index("-reconnect_delay_max") + 1] == "2")
check("http .ts session never carries -reconnect_at_eof",
      "-reconnect_at_eof" not in argv)
check("the reconnect options land BEFORE -i, as input options must",
      argv.index("-reconnect") < argv.index("-i"))
check("http .ts session still copies video and re-encodes audio (MSE-safe)",
      "-c:v" in argv and argv[argv.index("-c:v") + 1] == "copy"
      and argv[argv.index("-c:a") + 1] == "aac")
check("http .ts session still writes an HLS playlist",
      "-f" in argv and argv[argv.index("-f") + 1] == "hls")
check("http .ts session did not error out", not sess.error, str(sess.error))

# ---------------------------------------------------------------------------
# 2. THE SAFETY GATE: non-http inputs must never see an http-protocol option
# ---------------------------------------------------------------------------
argv_u, sess_u = argv_for(UDP_SRC, "udp")
check("udp session carries NO reconnect option (ffmpeg would refuse to start)",
      not any(a.startswith("-reconnect") for a in argv_u),
      " ".join(a for a in argv_u if "reconnect" in a))
check("udp session keeps the P2 buffer/fifo/overrun set intact",
      "-buffer_size" in argv_u and "-fifo_size" in argv_u
      and "-overrun_nonfatal" in argv_u)
check("udp session keeps the P3 socket timeout",
      "-timeout" in argv_u and argv_u[argv_u.index("-timeout") + 1] != "")

argv_r, sess_r = argv_for(RTSP_SRC, "rtsp")
check("rtsp session carries NO reconnect option",
      not any(a.startswith("-reconnect") for a in argv_r))
check("rtsp session keeps TCP-interleaved transport",
      argv_r[argv_r.index("-rtsp_transport") + 1] == "tcp")
check("rtsp session keeps the version-verified socket-timeout option name",
      B.rtsp_timeout_opt() in argv_r, B.rtsp_timeout_opt())

# ---------------------------------------------------------------------------
# 3. transcode escalation is undisturbed by M2
# ---------------------------------------------------------------------------
argv_t, _ = argv_for(HTTP_TS, "hls", mode="transcode")
if B.ffmpeg_has_x264():
    check("http transcode session still escalates to libx264",
          argv_t[argv_t.index("-c:v") + 1] == "libx264")
else:
    check("http transcode session falls back to copy without libx264",
          argv_t[argv_t.index("-c:v") + 1] == "copy")
check("http transcode session still carries the reconnect options",
      "-reconnect" in argv_t)

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
