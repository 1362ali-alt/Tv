#!/usr/bin/env python3
"""External review item ب‌-۵ (round 50) - a protocol LABEL must never choose ffmpeg options.

StreamSession.start() gates its option blocks on `self.protocol`, and
/stream/play builds that label from the query string:

    proto = (q.get("proto", [""])[0] or classify(src)).lower()

so the label is caller-controlled while the source is the fact. The constructor
already corrected one direction - a udp://, rtp:// or rtsp:// source overrides
whatever label arrived - but not the other: an http(s) source labelled "udp" or
"rtsp" kept the label, and start() then passed udp/rtsp PROTOCOL options to an
http input.

That is not a cosmetic mismatch, and it was measured rather than assumed. A real
TS (tools/mock_media/safe.ts) served over http to ffmpeg 9.0.2 with
`-c copy -f mpegts /dev/null`:

    no extra options          -> exit 0 (clean)
    + the udp option set      -> exit 8, "Option buffer_size not found."
    + -rtsp_transport tcp     -> exit 8, "Option rtsp_transport not found."
    + the http reconnect opts -> exit 0 (clean)

i.e. ffmpeg refuses to open the input at all. No picture, and an error string no
viewer can act on. This is exactly the failure M2 (round 48) was written to
prevent - "the gate is the URL scheme, not the caller's idea of the protocol" -
reached from the other side; M2 fixed the reconnect options and left these.

The shipped page cannot trigger it: beanSources() pairs every candidate url with
classify(url) (`out.push([u, classify(u)])`), so proto always agrees with src.
What can trigger it is a hand-crafted request to this 127.0.0.1 listener, the
same confused-deputy shape round 49 gated - plus any future caller that passes a
service-level protocol (the field head-end reports protocol=mscore) instead of a
per-source one.

Every assertion below is two-sided: the mislabelled cases must lose the options
they never should have had, and the correctly-labelled cases must keep byte-for
byte what they have today, so this cannot silently strip buffering from a real
multicast channel.

Usage: IPTV_FFMPEG=/path/to/ffmpeg python3 tools/smoke/test_b5_protocol_label.py
"""
import os
import subprocess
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
SKIPS = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


def skip(name, why):
    SKIPS.append(name)
    print("SKIP " + name + "  -> " + why)


UDP_OPTS = ("-buffer_size", "-fifo_size", "-overrun_nonfatal")
RECONNECT = ("-reconnect", "-reconnect_streamed", "-reconnect_delay_max")


class Captured(object):
    last = None

    def __init__(self, argv, **kw):
        Captured.last = list(map(str, argv))
        self.argv = list(argv)
        self.returncode = None

    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0


# find_ffmpeg() caches into a module global, so warm it BEFORE stubbing Popen -
# otherwise every "-version" discovery probe hits the stub and start() bails with
# error="ffmpeg-missing" before it ever builds argv.
FF = B.find_ffmpeg()


def argv_for(source, label, mode="copy"):
    Captured.last = None
    s = B.StreamSession("b5-%s-%s" % (label, B.mc_url_key(source) or "http"),
                        source, label, mode=mode, clean=True)
    real = B.subprocess.Popen
    B.subprocess.Popen = Captured
    try:
        s.start()
    finally:
        B.subprocess.Popen = real
    return (Captured.last or []), s


HTTP_TS = "http://10.21.0.10:8030/iptv2/live/7/index.ts"
HTTP_M3U8 = "https://cdn.example/live/index.m3u8"
UDP_SRC = "udp://@224.3.0.1:10001"
UDP_NOSLASH = "udp:/@224.3.0.3:10003"     # the single-slash shape the field sends
RTP_SRC = "rtp://239.1.1.1:5000"
RTSP_SRC = "rtsp://10.21.0.10:554/live/7.sdp"

# ---------------------------------------------------------------------------
# 1. THE GAP: an http source must never inherit udp/rtsp options, whatever the
#    label says
# ---------------------------------------------------------------------------
for src in (HTTP_TS, HTTP_M3U8):
    for bad in ("udp", "rtp", "rtsp", "mscore", "UDP"):
        av, s = argv_for(src, bad)
        leaked = [o for o in UDP_OPTS + ("-rtsp_transport",) if o in av]
        check("http source labelled %-7r gets NO udp/rtsp protocol option "
              "(ffmpeg would exit 8 'Option ... not found')" % bad,
              not leaked and not s.error, "leaked=%r error=%r" % (leaked, s.error))
        check("http source labelled %-7r still gets its http reconnect options"
              % bad, all(o in av for o in RECONNECT) or not B.http_reconnect_opts(),
              " ".join(a for a in av if a.startswith("-reconnect")))
    av, s = argv_for(src, "http")
    check("http source labelled 'http' is unchanged by the fix (no udp/rtsp "
          "option, reconnect present)", not [o for o in UDP_OPTS if o in av]
          and "-rtsp_transport" not in av, "error=%r" % (s.error,))

# the protocol attribute itself now follows the URL
for src, want in ((HTTP_TS, B.classify(HTTP_TS)), (HTTP_M3U8, B.classify(HTTP_M3U8))):
    _, s = argv_for(src, "udp")
    check("self.protocol is derived from the URL, not kept from the bad label "
          "(%s -> %s)" % (os.path.basename(src.split("?")[0]) or src, want),
          s.protocol == want, "protocol=%r want=%r" % (s.protocol, want))

# ---------------------------------------------------------------------------
# 2. THE OTHER SIDE: real multicast/rtsp must KEEP their options under any label
# ---------------------------------------------------------------------------
for src, label in ((UDP_SRC, "udp"), (UDP_SRC, "hls"), (UDP_SRC, "http"),
                   (UDP_SRC, "mscore"), (UDP_NOSLASH, "udp"),
                   (RTP_SRC, "rtp"), (RTP_SRC, "http"), (RTSP_SRC, "rtsp"),
                   (RTSP_SRC, "hls")):
    av, s = argv_for(src, label)
    is_udpish = B.classify(src) == "udp"
    is_rtsp = B.classify(src) == "rtsp"
    has_udp = all(o in av for o in UDP_OPTS)
    check("%-24s labelled %-7r keeps the buffering set it needs%s"
          % (src[:24], label, "" if is_udpish else " (n/a)"),
          (has_udp if is_udpish else not has_udp) and not s.error,
          "udp_opts=%s error=%r" % (has_udp, s.error))
    check("%-24s labelled %-7r gets -rtsp_transport tcp %s"
          % (src[:24], label, "only if it really is rtsp" ),
          ("-rtsp_transport" in av) == is_rtsp,
          "rtsp_transport=%s" % ("-rtsp_transport" in av))
    check("%-24s labelled %-7r never gets an http reconnect option (M2's gate is "
          "the URL scheme)" % (src[:24], label),
          not any(a.startswith("-reconnect") for a in av),
          " ".join(a for a in av if a.startswith("-reconnect")))

# ---------------------------------------------------------------------------
# 3. the measurement itself: prove ffmpeg really rejects those options on http
# ---------------------------------------------------------------------------
ASSET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                     "mock_media", "safe.ts")
if not FF:
    skip("real-ffmpeg confirmation", "no ffmpeg resolved (IPTV_FFMPEG unset?)")
elif not os.path.isfile(ASSET):
    skip("real-ffmpeg confirmation",
         "tools/mock_media/safe.ts missing - start tools/mock_iptv_server.py once "
         "to regenerate the assets")
else:
    import functools
    import http.server
    import socketserver
    import threading

    d = os.path.dirname(os.path.abspath(ASSET))

    class _Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0),
                                 functools.partial(_Quiet, directory=d))
    srv.daemon_threads = True
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    real_src = "http://127.0.0.1:%d/%s" % (srv.server_address[1],
                                           os.path.basename(ASSET))
    try:
        def ff_run(extra):
            args = ([FF, "-hide_banner", "-loglevel", "warning", "-y"] + extra
                    + ["-i", real_src, "-t", "0.4", "-c", "copy",
                       "-f", "mpegts", os.devnull])
            p = subprocess.run(args, capture_output=True, timeout=90)
            err = " ".join(l for l in p.stderr.decode("utf-8", "replace")
                           .splitlines() if l.strip())
            return p.returncode, err

        rc_bare, _ = ff_run([])
        rc_udp, err_udp = ff_run(["-buffer_size", "8388608", "-fifo_size", "65536",
                                  "-overrun_nonfatal", "1", "-timeout", "20000000"])
        rc_rtsp, err_rtsp = ff_run(["-rtsp_transport", "tcp"])
        rc_rec, _ = ff_run(list(B.http_reconnect_opts()))
        check("MEASURED: an http TS opens cleanly with no extra options "
              "(the baseline this whole argument needs)", rc_bare == 0,
              "exit=%s" % rc_bare)
        check("MEASURED: udp protocol options on an http input make ffmpeg refuse "
              "to open it - this is the outage the ب‑۵ gap caused",
              rc_udp != 0 and "not found" in err_udp,
              "exit=%s %s" % (rc_udp, err_udp[:90]))
        check("MEASURED: -rtsp_transport on an http input is refused the same way",
              rc_rtsp != 0 and "not found" in err_rtsp,
              "exit=%s %s" % (rc_rtsp, err_rtsp[:90]))
        check("MEASURED: the http reconnect options are accepted (M2's set is safe)",
              rc_rec == 0 or not B.http_reconnect_opts(), "exit=%s" % rc_rec)

        # and the shipped code path itself, end to end: a mislabelled request
        av, s = argv_for(real_src, "udp")
        check("the shipped argv for a mislabelled http request is one ffmpeg "
              "accepts", not [o for o in UDP_OPTS + ("-rtsp_transport",) if o in av]
              and not s.error, "argv leaked=%r" % [o for o in UDP_OPTS if o in av])
    finally:
        srv.shutdown()

print("\n%d passed, %d failed, %d skipped" % (len(PASSES), len(FAILS), len(SKIPS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
