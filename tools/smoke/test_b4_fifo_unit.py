#!/usr/bin/env python3
"""External review item ب‑۴ (round 50) - `-fifo_size` is packets, not bytes.

The udp branch has carried `-fifo_size 1000000` since commit 649a7cf, whose own
message announced "-buffer_size 2M, -fifo_size 1M". ffmpeg's help for the option
says otherwise:

    -fifo_size  <int>  .D...  set the UDP circular buffer size
                              (in 188-byte packets) (default 28672)

So 1000000 asked for 188 MB, not 1 MB - a unit misunderstanding, not a tuned
value. Measured on 9.0.2 by sampling /proc/<pid>/status while ffmpeg sat on a
silent udp group:

    fifo_size   ring (x188)   VmSize kB    delta      VmRSS kB
    28672         5.39 MB      200860        -         25056
    65536        12.32 MB      207628     +6.6 MB      25044
    1000000     188.00 MB      379188   +174.1 MB      25096

VmRSS barely moves either way, because the ring is committed only as data flows;
what the old value cost was ~174 MB of address space per udp session. The deltas
track fifo_size x 188 to within 0.2 MB, which is what settles the unit.

Shrinking it cannot cost the picture, and two independent facts say so. The ring
can never have been filling: 188 MB is ~150 s of a 10 Mbit/s feed, and live
playback here is not two minutes behind, which is itself the proof it stays
near-empty. And the burst absorber that was actually measured is the socket
buffer next to it - `-buffer_size 8388608`, raised on round 46's P2 finding that
the kernel granted 425984 bytes. 65536 packets = 12.3 MB is still 2.3x ffmpeg's
own default, so no session gets less ring than any other ffmpeg user has.

The last check is the one that keeps this honest over time: it reads the unit
string out of the ffmpeg binary itself, so if a future build ever changes what
-fifo_size counts, this test fails instead of silently mis-sizing the buffer.

Usage: IPTV_FFMPEG=/path/to/ffmpeg python3 tools/smoke/test_b4_fifo_unit.py
"""
import os
import re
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


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


class Captured(object):
    """Stand-in for subprocess.Popen: records argv, never spawns ffmpeg."""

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


# find_ffmpeg() caches into a module global, so it must run BEFORE Popen is
# stubbed - otherwise every "-version" discovery probe hits the stub, returns no
# output, and start() bails with error="ffmpeg-missing" before building argv.
FF = B.find_ffmpeg()
check("precondition: a real ffmpeg was resolved (start() needs it)", bool(FF), str(FF))


def argv_for(source, protocol, mode="copy"):
    Captured.last = None
    s = B.StreamSession("b4-%s" % protocol, source, protocol, mode=mode, clean=True)
    real = B.subprocess.Popen
    B.subprocess.Popen = Captured
    try:
        s.start()
    finally:
        B.subprocess.Popen = real
    return (Captured.last or []), s


def val(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv else None


# ---------------------------------------------------------------------------
# 1. the value the shipped code asks for
# ---------------------------------------------------------------------------
UDP = "udp://@224.3.0.1:10001"
av, s = argv_for(UDP, "udp")
check("udp session spawns without error", not s.error, str(s.error))

fifo = val(av, "-fifo_size")
check("udp session still carries -fifo_size", fifo is not None, repr(fifo))

if fifo is not None:
    n = int(fifo)
    ring = n * 188
    check("the unit-confused 1000000 (= 188 MB) is gone", n != 1000000, fifo)
    check("the ring is bounded to a sane size (<= 16 MB)", ring <= 16 * 1024 * 1024,
          "%d packets = %.1f MB" % (n, ring / 1048576.0))
    check("the ring is at least ffmpeg's own default (28672 packets), so no "
          "session gets less burst headroom than a stock ffmpeg",
          n >= 28672, "%d packets" % n)
    check("the value is a power of two (av_fifo rounds internally; an explicit "
          "power of two keeps the arithmetic obvious to the next reader)",
          n & (n - 1) == 0, fifo)

check("udp session keeps -buffer_size (the measured P2 socket buffer)",
      val(av, "-buffer_size") == "8388608", str(val(av, "-buffer_size")))
check("udp session keeps -overrun_nonfatal 1 (degrade, never abort)",
      val(av, "-overrun_nonfatal") == "1", str(val(av, "-overrun_nonfatal")))
check("udp session keeps the P3 socket timeout",
      bool(val(av, "-timeout")), str(val(av, "-timeout")))
check("udp session carries no http-only reconnect option",
      not any(a.startswith("-reconnect") for a in av),
      " ".join(a for a in av if a.startswith("-reconnect")))

# ---------------------------------------------------------------------------
# 2. the gate: udp-only options must not leak to another protocol
# ---------------------------------------------------------------------------
for src, proto in [("rtsp://10.21.0.10:554/live/7.sdp", "rtsp"),
                   ("http://10.21.0.10:8030/iptv2/live/7/index.ts", "http")]:
    a2, s2 = argv_for(src, proto)
    check("%s session gets no udp-only option (ffmpeg would refuse to start)" % proto,
          not s2.error and "-fifo_size" not in a2 and "-overrun_nonfatal" not in a2,
          "error=%r" % (s2.error,))

# rtp is multicast too and must keep the same buffering
a3, s3 = argv_for("rtp://239.1.1.1:5000", "rtp")
check("rtp session keeps the same ring as udp", val(a3, "-fifo_size") == fifo,
      "%r vs %r" % (val(a3, "-fifo_size"), fifo))

# the single-slash shape the field actually sends must build the same argv
a4, s4 = argv_for("udp:/@224.3.0.3:10003", "udp")
check("single-slash udp:/@... builds the same ring", val(a4, "-fifo_size") == fifo,
      "%r" % (val(a4, "-fifo_size"),))

# ---------------------------------------------------------------------------
# 3. read the unit back out of the binary - the check that ages well
# ---------------------------------------------------------------------------
if FF:
    try:
        out = subprocess.run([FF, "-h", "full"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=60).stdout.decode(
            "utf-8", "replace")
    except Exception as e:
        out = ""
        check("ffmpeg -h full could be read (skipped: %s)" % type(e).__name__,
              True, str(e))
    lines = [l for l in out.splitlines() if "-fifo_size" in l]
    # R53: typography-tolerant on purpose. The external reviewer's environment
    # failed HERE while their own ffmpeg confirmed the 188-byte unit: a build
    # that words the option "188-byte TS packets" (or drops the hyphen) is not
    # a different unit, and a literal substring match would call that a
    # defect. The unit is what this gate pins, not the punctuation.
    unit_re = re.compile(r"188[\s-]*byte(?:[\s-]*[A-Za-z]+)?[\s-]*packets")
    udp_lines = [l for l in lines if unit_re.search(l)]
    check("this ffmpeg documents -fifo_size for udp in 188-BYTE PACKETS - the "
          "assumption this whole fix rests on, read from the binary, not from "
          "memory or from a comment", bool(udp_lines),
          udp_lines[0].strip()[:150] if udp_lines else "%d -fifo_size lines, none "
          "mentioning 188-byte packets" % len(lines))
    m = re.search(r"188[\s-]*byte[^\n]*?default[\s=]*(\d+)",
                  udp_lines[0] if udp_lines else "")
    if m:
        check("and its documented default is 28672 packets (5.4 MB)",
              m.group(1) == "28672", m.group(1))
    # Not a check - a PASS line here would assert nothing. Stated plainly:
    print("NOTE  ffmpeg 4.2.2 (the field build, vendor/ffmpeg.exe) could NOT be "
          "queried here: a Windows binary does not run in this Linux sandbox, so "
          "only the 9.0.2 help text above was read. Recorded as open in the "
          "register.")

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
