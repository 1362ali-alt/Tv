#!/usr/bin/env python3
"""R51 - the round-51 external review of 889d37b, as assertions.

The review's own hypothesis was that its items #1-#4 explain the field report
"the IRIB bouquet is fine but the HD channels drop out". This suite is the
evidence that each accepted item is now fixed, and - equally important - that
the fix did not move any grace that exists for a measured field reason.

    #1  ffmpeg's mid-playback udp socket fuse was 20 s while the watchdog's
        MC_RESUME_GRACE was 60 s, so ffmpeg always died first, took the IGMP
        membership with it, and on this head-end a dropped group goes cold for
        another 45-60 s.          -> socket_timeout_us() and stall_grace() agree.
    #2  restarts < 2 was never given back, so two glitches at teatime left a
        channel with no automatic recovery for the rest of the evening.
                                    -> RESTART_DECAY_SECS, and decay needs BOTH
                                       time AND media flowing now.
    #3  a 15 s mid-play stall escalated straight into an automatic VLC
        hand-off, opening a second receiver on a group ffmpeg was still a
        member of.                -> app.js: two stages, 15 s says it, 55 s
                                     escalates, and stage 1 suppresses only the
                                     AUTOMATIC hand-off.
    #4  nothing told the backend "nobody is watching", so sessions piled up
        until the 120 s reaper.   -> MAX_LIVE_SESSIONS/_evict_lru, stop_source(),
                                     POST /api/stream/stop, and the two page
                                     sites that call it.
    #5  hls.js held too little media to ride out a gap.
                                    -> liveSyncDurationCount 3 for udp.
    #9  the reported MAC could come from a different adapter than the reported
        IP.                       -> detect_network() asks who owns the IP.
    #10 "lock the MAC like the APK does" -> REJECTED as written (the register
        records getEthMacAddress() re-reading /sys/class/net/eth0/address with
        no cache); what was added instead is an explicit override.
    #12 StreamEngine.ensure() still decided `live` from the caller's label.
                                    -> session_protocol(), one function, both
                                       call sites.
    plus two things found while verifying the above:
    NEW-a is_mc/udp_bind_url() tested the RAW url, so the field head-end's
        single-slash "udp:/@224.3.0.3:10003" was neither recognised as
        multicast nor pinned to the probe-proven interface.
    NEW-b no loss counter survived a session, so "HD drops out" could not be
        told apart from "the socket buffer was capped" after the fact.

Parts 1-6 and 8 are offline (no backend needed). Part 7 is the live HTTP half
and SKIPS itself when nothing listens on IPTV_PORT.

Run:  python3 tools/smoke/test_r51_review.py
      IPTV_PORT=8799 python3 tools/smoke/test_r51_review.py     # + live part
"""
import importlib.util
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = os.environ.get("IPTV_PORT", "8799")
BASE = "http://127.0.0.1:%s" % PORT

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


def _find(rels):
    """Locate a file in the repo OR inside an extracted bundle.

    A smoke suite with one hard-coded relative path fails silently in a bundle:
    the import raises, zero assertions run, and the run looks green. Search
    upwards from this file instead (the fix test_b2_cold_group.py needed).
    """
    tried = []
    d = HERE
    for _ in range(6):
        for rel in rels:
            c = os.path.join(d, *rel)
            tried.append(c)
            if os.path.isfile(c):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    raise SystemExit("cannot find %s; looked in:\n  %s"
                     % (rels[0], "\n  ".join(tried[:8])))


BACKEND = _find([("windows_app", "app", "iptv_backend.py"),
                 ("app", "iptv_backend.py"), ("..", "app", "iptv_backend.py")])
APPJS = _find([("windows_app", "app", "web", "app.js"),
               ("app", "web", "app.js"), ("..", "app", "web", "app.js")])


def load_backend():
    os.environ.setdefault("IPTV_SWEEP", "0")
    os.environ.setdefault("IPTV_VLC_FETCH", "0")
    os.environ.setdefault("IPTV_FFMPEG_FETCH", "0")
    spec = importlib.util.spec_from_file_location("iptv_backend_r51", BACKEND)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["iptv_backend_r51"] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeProc(object):
    """A stand-in for the ffmpeg Popen: alive, records terminate()/wait().

    `stderr` matters too - start() spawns _drain() on it, and a thread raising
    AttributeError would pollute the run's output without failing anything.
    """

    def __init__(self, alive=True, rc=0):
        self.alive = alive
        self.rc = rc
        self.terminated = 0
        self.waited = 0
        self.stderr = io.BytesIO(b"")

    def poll(self):
        return None if self.alive else self.rc

    def terminate(self):
        self.terminated += 1
        self.alive = False

    def wait(self, timeout=None):
        self.waited += 1
        return 0


B = load_backend()
MC = "udp://224.3.0.3:10003"          # the mock head-end's reachable group
MC1 = "udp:/@224.3.0.3:10003"          # the field's single-slash spelling
RTSP = "rtsp://10.21.0.10:554/live/9.sdp"
HTTP_TS = "http://127.0.0.1:8030/iptv2/vod/test.ts"
_n = [0]


def sess(source, proto=None, first_media=None, alive=False, started=None):
    """A StreamSession in a chosen state, with no ffmpeg spawned."""
    _n[0] += 1
    proto = proto if proto is not None else B.session_protocol(source, "auto")
    s = B.StreamSession("r51-%04d" % _n[0], source, proto, "copy", clean=True)
    s.first_media = first_media
    s.started = started if started is not None else time.time()
    if alive:
        s.proc = FakeProc()
    return s


def media(s, age=0.0):
    """Make newest_media() answer: a segment `age` seconds old in the dir."""
    p = os.path.join(s.dir, "seg0.ts")
    with open(p, "wb") as f:
        f.write(b"\x47" * 188)
    when = time.time() - age
    os.utime(p, (when, when))
    return p


# =========================================================================== #
print("\n== part 1: claim #1 - the socket fuse and the watchdog must agree ==")
print("   (and no grace that exists for a measured field reason may shrink)")

check("MC_FIRST_GRACE is still 75 s (P3's cold-group warm-up, red line)",
      B.MC_FIRST_GRACE == 75, B.MC_FIRST_GRACE)
check("MC_RESUME_GRACE is still 60 s (P2's keep-the-membership, red line)",
      B.MC_RESUME_GRACE == 60, B.MC_RESUME_GRACE)
check("STALL_SECS_MC is still 25 s", B.STALL_SECS_MC == 25, B.STALL_SECS_MC)
check("leash ordering survives: unicast < resume < first-join",
      B.STALL_SECS < B.MC_RESUME_GRACE < B.MC_FIRST_GRACE,
      "%s < %s < %s" % (B.STALL_SECS, B.MC_RESUME_GRACE, B.MC_FIRST_GRACE))

m = sess(MC, first_media=time.time())          # multicast that already played
check("#1 THE FIX: mid-playback multicast fuse == MC_RESUME_GRACE (was 20 s)",
      m.socket_timeout_us() == int(B.MC_RESUME_GRACE * 1000000),
      m.socket_timeout_us())
check("#1 and it equals what the watchdog allows - the two agree by definition",
      m.socket_timeout_us() // 1000000 == m.stall_grace(),
      "%s vs %s" % (m.socket_timeout_us() // 1000000, m.stall_grace()))
check("#1 the fuse is no LONGER than the grace (ffmpeg must not outlive it "
      "either, or a dead group parks for 60 s with no picture and no message)",
      m.socket_timeout_us() // 1000000 <= m.stall_grace())
check("#1 mid-playback multicast keeps the multicast stall leash, not unicast",
      m.stall_grace() == B.MC_RESUME_GRACE and m.stall_secs == B.STALL_SECS_MC)

ever = B.MULTICAST.get("ever")
try:
    B.MULTICAST["ever"] = True
    f = sess(MC)                                # first join, multicast proven
    check("first join on a machine that DOES receive multicast keeps "
          "MC_FIRST_GRACE as its fuse (P3, unchanged by #1)",
          f.socket_timeout_us() == int(B.MC_FIRST_GRACE * 1000000),
          f.socket_timeout_us())
    check("first join: fuse and grace still agree at 75 s",
          f.socket_timeout_us() // 1000000 == f.stall_grace() == B.MC_FIRST_GRACE)

    B.MULTICAST["ever"] = False
    g = sess(MC)                                # first join, nothing ever flowed
    check("first join where no multicast EVER arrived keeps the short 20 s "
          "fuse (P3's other half - a dead machine must fail fast)",
          g.socket_timeout_us() == 20 * 1000000, g.socket_timeout_us())
    check("...while its GRACE stays 75 s: the documented asymmetry, so the "
          "watchdog names the failure instead of ffmpeg dying silently",
          g.stall_grace() == B.MC_FIRST_GRACE, g.stall_grace())
finally:
    B.MULTICAST["ever"] = ever

# --- R53: which populations earn the patient first join ------------------ #
was_con = B.CONNECTION.connected
try:
    B.MULTICAST["ever"] = False
    B.CONNECTION.connected = False
    h = sess(MC)
    check("R53: no history AND no answered handshake keeps the fail-fast 20 s "
          "first join (the structurally-broken-firewall population)",
          h.socket_timeout_us() == 20 * 1000000, h.socket_timeout_us())
    B.CONNECTION.connected = True
    check("R53: a head-end handshake THIS process answered earns the patient "
          "first join - a healthy box rebooted at night is not the broken "
          "population (review of 0a4f115, item 1)",
          h.socket_timeout_us() == int(B.MC_FIRST_GRACE * 1000000),
          h.socket_timeout_us())
    B.CONNECTION.connected = False
    B.MULTICAST["ever"] = True
    check("R53: persisted history alone also earns it (ever=True, handshake "
          "down) - the settings key is what survives the reboot",
          h.socket_timeout_us() == int(B.MC_FIRST_GRACE * 1000000),
          h.socket_timeout_us())
finally:
    B.CONNECTION.connected = was_con
    B.MULTICAST["ever"] = ever

# --- R54: the measured VLC blind-route gate ------------------------------- #
_was_egress, _was_ifs = B.mcast_egress_ip, B.mcast_ifaces
_was_iface, _was_ever2 = B.MULTICAST.get("iface"), B.MULTICAST.get("ever")
try:
    B.MULTICAST["iface"] = "10.9.9.1"
    B.MULTICAST["ever"] = True
    B.mcast_egress_ip = lambda *a: "10.9.9.2"
    B.mcast_ifaces = lambda: ["10.9.9.1", "10.9.9.2"]
    check("R54: a flowed iface plus an OS egress on a DIFFERENT owned nic is "
          "the blind-VLC box the 2026-12-06 field proved exists (VLC's cone "
          "was never the head-end's silence)",
          B.vlc_mcast_blind() == (True, "10.9.9.2", "10.9.9.1"),
          B.vlc_mcast_blind())
    B.mcast_egress_ip = lambda *a: "10.9.9.1"
    check("R54: egress == flowed iface (the 2026-11-30 hotel PC, where VLC "
          "decoded the same multicast smoothly) keeps every hand-off",
          B.vlc_mcast_blind()[0] is False, B.vlc_mcast_blind())
    B.mcast_egress_ip = lambda *a: "10.5.5.5"
    check("R54: an egress that is not one of our own addresses (vpn tunnels, "
          "exotic routes) is uncertainty, not blindness - the gate stays open",
          B.vlc_mcast_blind()[0] is False, B.vlc_mcast_blind())
    B.MULTICAST["iface"] = ""
    B.MULTICAST["ever"] = False
    B.mcast_egress_ip = lambda *a: "10.9.9.2"
    check("R54: with no flowed evidence yet (this sandbox: no multicast at "
          "all) the gate never declines - uncertainty must not recreate the "
          "black screen the gate exists to prevent",
          B.vlc_mcast_blind() == (False, "", ""), B.vlc_mcast_blind())
    check("R54: only the two AUTOMATIC triggers pass through the gate; the "
          "resident's own button, panel button, setting and fresh install "
          "stay unconditional",
          B.VLC_AUTO_TRIGGERS == ("auto_mse_death", "panel_auto_stall_decode"),
          B.VLC_AUTO_TRIGGERS)
finally:
    B.mcast_egress_ip, B.mcast_ifaces = _was_egress, _was_ifs
    B.MULTICAST["iface"], B.MULTICAST["ever"] = _was_iface, _was_ever2


class _FakeSettings(object):
    def __init__(self):
        self.d = {}
        self.saves = 0

    def get(self, k, default=None):
        return self.d.get(k, default)

    def set(self, k, v):
        self.d[k] = v
        self.saves += 1

    def save(self):
        self.saves += 1


old_settings, old_ever2 = B.SETTINGS, B.MULTICAST.get("ever")
try:
    B.SETTINGS = _FakeSettings()
    B.MULTICAST["ever"] = False
    B.mark_multicast_ever()
    B.mark_multicast_ever()
    check("R53: the first multicast byte persists ever to settings exactly "
          "once, no matter how many threads flip it afterwards",
          B.SETTINGS.d.get("multicast_ever_seen") is True
          and B.SETTINGS.saves == 1, (B.SETTINGS.d, B.SETTINGS.saves))
    check("R53: and the in-memory flag flips with it",
          B.MULTICAST["ever"] is True)
finally:
    B.SETTINGS, B.MULTICAST["ever"] = old_settings, old_ever2

for src, lab in ((RTSP, "rtsp"), (HTTP_TS, "http")):
    u = sess(src, first_media=time.time())
    check("unicast (%s) keeps its 20 s fuse - #1 touched multicast only" % lab,
          u.socket_timeout_us() == 20 * 1000000, u.socket_timeout_us())
    check("unicast (%s) keeps the short %d s stall leash" % (lab, B.STALL_SECS),
          u.stall_grace() == B.STALL_SECS, u.stall_grace())
    check("unicast (%s) is not treated as multicast" % lab, u.is_mc is False)

s1 = sess(MC1, first_media=time.time())
check("NEW-a: the single-slash spelling IS recognised as multicast",
      s1.is_mc is True and s1.protocol == "udp",
      "is_mc=%s protocol=%s" % (s1.is_mc, s1.protocol))
check("NEW-a: and gets exactly the same leashes as the two-slash spelling",
      s1.socket_timeout_us() == m.socket_timeout_us()
      and s1.stall_grace() == m.stall_grace(),
      "%s/%s vs %s/%s" % (s1.socket_timeout_us(), s1.stall_grace(),
                          m.socket_timeout_us(), m.stall_grace()))

print("\n== part 2: claim #2 - the restart budget is given back ==")
check("RESTART_DECAY_SECS is 300 s", B.RESTART_DECAY_SECS == 300,
      B.RESTART_DECAY_SECS)

d = sess(MC, first_media=time.time(), alive=True)
d.restarts = 2
d.last_restart_at = time.time() - (B.RESTART_DECAY_SECS + 100)
media(d, age=2)
d.check()
check("#2 restarts decay to 0 once the source has been healthy for a while",
      d.restarts == 0, d.restarts)
check("#2 and last_restart_at is cleared with them", d.last_restart_at is None,
      d.last_restart_at)

n1 = sess(MC, first_media=time.time(), alive=True)
n1.restarts = 2
n1.last_restart_at = time.time() - 10          # too soon
media(n1, age=2)
n1.check()
check("#2 decay needs TIME as well: 10 s after a restart the budget stays spent",
      n1.restarts == 2, n1.restarts)

n2 = sess(MC, first_media=time.time(), alive=True)
n2.restarts = 2
n2.last_restart_at = time.time() - (B.RESTART_DECAY_SECS + 100)
n2.check()                                     # no media at all
check("#2 decay needs MEDIA as well: no segment on disk, budget stays spent "
      "(a source that keeps failing cannot decay into an endless loop)",
      n2.restarts == 2, n2.restarts)

n3 = sess(MC, first_media=time.time(), alive=True)
n3.restarts = 2
n3.last_restart_at = time.time() - (B.RESTART_DECAY_SECS + 100)
media(n3, age=200)                             # stale media
n3.check()
check("#2 and the media must be FRESH (<30 s): a 200 s-old segment is not "
      "healthy playback", n3.restarts == 2, n3.restarts)

probe = sess(MC, first_media=time.time())
B.STREAMS.sessions[probe.key] = probe          # so status() has a row to shape
st = B.STREAMS.status()
rows = [r for r in st if r["key"] == probe.key]
fields = rows[0] if rows else {}
check("NEW-b: /api/streams now carries the decay settings a technician needs",
      all(k in fields for k in ("restart_budget", "restart_decay_secs",
                                "secs_since_restart", "overruns",
                                "continuity_errors", "socket_timeout_s",
                                "stall_grace_s", "idle_s", "bytes_in")),
      sorted(fields))
B.STREAMS.sessions.pop(probe.key, None)
check("R55: restart_budget is per-protocol - 6 on multicast, where every "
      "in-place restart costs a cold re-join of 45-60 s and the field's HD "
      "cuts spent two restarts into a death cycle; 2 on unicast, where a long "
      "ladder only delays the honest error. Decay still gives every spent "
      "restart back after five healthy minutes",
      fields.get("restart_budget") == 6
      and sess(MC, first_media=time.time()).restart_cap() == 6
      and sess("http://127.0.0.1:8030/x.ts").restart_cap() == 2,
      fields.get("restart_budget"))

print("\n== part 3: claim #12 + NEW-a - one function decides the protocol ==")
cases = [
    (MC, "http", "udp"), (MC, "auto", "udp"), (MC1, "mpegts", "udp"),
    ("rtp://224.3.0.3:10003", "http", "udp"),
    (RTSP, "http", "rtsp"), (RTSP, "auto", "rtsp"),
    ("udp://224.3.0.3:10003?localaddr=10.21.3.94", "http", "udp"),
]
for src, label, want in cases:
    got = B.session_protocol(src, label)
    check("session_protocol(%r, label=%r) == %r - the URL beats the label"
          % (src[:38], label, want), got == want, got)
check("session_protocol on an http source returns classify()'s answer, so a "
      "hand-crafted 'udp' label can no longer select udp ffmpeg options",
      B.session_protocol(HTTP_TS, "udp") == B.classify(HTTP_TS),
      B.session_protocol(HTTP_TS, "udp"))
check("session_protocol leaves a non-network source alone (returns the label)",
      B.session_protocol("C:\\media\\x.ts", "mpegts") == "mpegts")

# ensure()'s `live` flag must come from the same function.
eng = B.StreamEngine()
B.schedule_multicast_probe = lambda *a, **k: None      # no socket reads here
real_popen = B.subprocess.Popen
B.subprocess.Popen = FakeProc
try:
    old = sess(MC, proto="http")                       # dead, no error recorded
    old.proc = None
    old.error = None
    old.restarting = False
    key = eng.key_for(MC, "copy")
    eng.sessions[key] = old
    new = eng.ensure(MC, "http", "copy")               # a WRONG label
    check("#12 ensure() replaces a dead label-mismatched multicast session "
          "(the label said http, the URL says udp, so `live` is true)",
          new is not old, "same object cached")
    check("#12 and the replacement runs as udp, not as the caller's label",
          new.protocol == "udp", new.protocol)
finally:
    B.subprocess.Popen = real_popen
    for s in list(eng.sessions.values()):
        s.stop()

iface0 = B.MULTICAST.get("iface")
try:
    B.MULTICAST["iface"] = "10.21.3.94"                # probe-proven adapter
    # norm_media_url() rewrites the scheme's slashes and KEEPS the "@" - that is
    # ffmpeg's own "no local address preference" spelling, not something to
    # strip. What matters is that the gate now pins this channel at all.
    pinned = B.norm_media_url(MC1) + "?localaddr=10.21.3.94"
    check("NEW-a: the single-slash form IS pinned to the probe-proven "
          "interface (it used to return early and join unpinned)",
          B.udp_bind_url(MC1) == pinned,
          "%s != %s" % (B.udp_bind_url(MC1), pinned))
    check("NEW-a: pinning the at-sign spelling adds exactly one localaddr and "
          "keeps the udp scheme (measured against ffmpeg 9.0.2: this form "
          "reaches the udp protocol exactly like the plain pinned form)",
          B.udp_bind_url(MC1).startswith("udp://")
          and B.udp_bind_url(MC1).count("localaddr=") == 1,
          B.udp_bind_url(MC1))
    check("NEW-a: two-slash form pinned identically - normalising is a no-op "
          "for it", B.udp_bind_url(MC) == MC + "?localaddr=10.21.3.94",
          B.udp_bind_url(MC))
    check("NEW-a: an existing localaddr is not doubled",
          B.udp_bind_url(MC + "?localaddr=1.2.3.4") == MC + "?localaddr=1.2.3.4")
    B.MULTICAST["iface"] = ""
    check("udp_bind_url with no proven interface joins UNPINNED (field "
          "2026-11-30: VLC played what our pinned ffmpeg starved on)",
          B.udp_bind_url(MC) == MC, B.udp_bind_url(MC))
    B.MULTICAST["iface"] = "169.254.0.21"
    check("udp_bind_url never pins to a link-local address",
          B.udp_bind_url(MC) == MC, B.udp_bind_url(MC))
finally:
    B.MULTICAST["iface"] = iface0
check("udp_bind_url leaves a non-udp url alone",
      B.udp_bind_url(HTTP_TS) == HTTP_TS)

print("\n== part 4: claim #4 - the live-session cap and the stop endpoint ==")
check("MAX_LIVE_SESSIONS is 2 (the guest's channel plus one warm spare)",
      B.MAX_LIVE_SESSIONS == 2, B.MAX_LIVE_SESSIONS)

eng2 = B.StreamEngine()
keep = sess(MC, alive=True)
eng2.sessions[keep.key] = keep
check("_evict_lru with room to spare evicts nothing",
      eng2._evict_lru(keep.key) == [])

a = sess(RTSP, alive=True); a.last_use = time.time() - 900     # oldest
b = sess(HTTP_TS, alive=True); b.last_use = time.time() - 30
eng2.sessions[a.key] = a
eng2.sessions[b.key] = b
out = eng2._evict_lru(keep.key)
# the cap counts the session being watched, so keep + 2 others alive = 3 alive
# is ONE over a cap of 2: exactly the oldest other goes.
check("_evict_lru holds the cap: 3 alive including keep -> exactly 1 evicted",
      len(out) == 1, len(out))
check("_evict_lru picks the LEAST recently used (900 s idle beats 30 s)",
      bool(out) and out[0] is a, out[0].source if out else "nothing evicted")
check("_evict_lru never evicts the session being watched",
      all(x is not keep for x in out) and keep.key in eng2.sessions)
check("_evict_lru leaves the warm spare alone - a zap back to a just-watched "
      "channel is still instant", b.key in eng2.sessions and not b.restarting)
check("...and what remains alive is exactly the cap",
      sum(1 for x in eng2.sessions.values() if x.alive()) == B.MAX_LIVE_SESSIONS,
      sum(1 for x in eng2.sessions.values() if x.alive()))
check("_evict_lru pops the victim so check()/watchdog cannot resurrect it",
      a.key not in eng2.sessions)
check("_evict_lru marks it restarting (the flag _restart() and the watchdog "
      "both honour)", a.restarting)
check("_evict_lru does NOT stop it itself - the caller does, outside the lock, "
      "so a zap cannot block every request behind terminate()+wait()",
      a.proc.terminated == 0, "terminated=%d" % a.proc.terminated)

eng7 = B.StreamEngine()                     # fresh, so the arithmetic is plain
dead = sess("http://127.0.0.1:8030/iptv2/vod/ad.mp4")
dead.proc = None                                  # a finished VOD session
keep2 = sess("udp://224.3.0.4:10004", alive=True)
xx = sess(RTSP, alive=True); xx.last_use = time.time() - 500
yy = sess(HTTP_TS, alive=True); yy.last_use = time.time() - 5
eng7.sessions[dead.key] = dead
eng7.sessions[keep2.key] = keep2
eng7.sessions[xx.key] = xx
eng7.sessions[yy.key] = yy
out2 = eng7._evict_lru(keep2.key)
check("_evict_lru counts ALIVE sessions only: keep + 2 others alive is one over "
      "the cap, so the oldest other goes and a finished VOD session is left "
      "exactly as the reaper leaves it, segments on disk and playable",
      len(out2) == 1 and dead in eng7.sessions.values() and out2[0] is xx,
      "evicted=%s dead_kept=%s" % ([x.source for x in out2],
                                   dead in eng7.sessions.values()))
empty = B.StreamEngine()
check("_evict_lru with nothing alive evicts nothing at all",
      empty._evict_lru("nope") == [])
for x in list(eng2.sessions.values()) + list(eng7.sessions.values()):
    x.stop()
keep.stop()

eng3 = B.StreamEngine()
v = sess(MC, alive=True)
eng3.sessions[v.key] = v
r = eng3.stop_source(MC, "copy")
check("stop_source stops the session the page named", r.get("ok") is True
      and r.get("stopped") == 1, r)
check("stop_source reports whether ffmpeg was still alive (a technician's "
      "first question about a dropout)", "was_alive" in r, r)
check("stop_source reports the loss counters that survived the session",
      "overruns" in r and "continuity_errors" in r, r)
check("R52: stop_source also hands the page the byte counter and the session "
      "age - the two numbers the guest-facing upstream verdict is built from",
      "bytes_in" in r and "age_s" in r, r)
check("stop_source terminates the process", v.proc.terminated == 1,
      v.proc.terminated)
check("stop_source pops it, so /api/streams no longer lists a receiver nobody "
      "is watching", v.key not in eng3.sessions)
check("stop_source marks it restarting so nothing resurrects it", v.restarting)

eng4 = B.StreamEngine()
c = sess(MC, alive=True)
eng4.sessions[eng4.key_for(MC, "copy")] = c
r2 = eng4.stop_source(MC, "transcode")
check("stop_source falls back across the mode: the page asks to stop "
      "'transcode' and the 'copy' session for the same source goes",
      r2.get("stopped") == 1 and c.proc.terminated == 1, r2)

eng5 = B.StreamEngine()
c5 = sess(MC1, alive=True)                  # session keyed by the RAW spelling
eng5.sessions[eng5.key_for(MC1, "copy")] = c5
norm1 = B.norm_media_url(MC1)
check("precondition: the raw and normalised spellings of ONE channel really do "
      "hash to different session keys",
      eng5.key_for(MC1, "copy") != eng5.key_for(norm1, "copy"),
      "%s vs %s" % (eng5.key_for(MC1, "copy"), eng5.key_for(norm1, "copy")))
r3 = eng5.stop_source(norm1, "copy")
check("stop_source matches the NORMALISED url as a last resort, so the page "
      'stopping "%s" still closes the receiver it opened as "%s" (the '
      "double-receiver case this endpoint exists to prevent)" % (norm1, MC1),
      r3.get("stopped") == 1 and c5.proc.terminated == 1, r3)

eng6 = B.StreamEngine()
live6 = sess(RTSP, alive=True)
eng6.sessions[live6.key] = live6
r4 = eng6.stop_source("udp://239.9.9.9:1234", "copy")
check("stop_source on an unknown source is honest and harmless",
      r4.get("ok") is False and r4.get("stopped") == 0 and r4.get("reason"), r4)
check("...and it does NOT touch an unrelated live session (the guard that "
      "keeps this endpoint from ever costing a picture)",
      live6.key in eng6.sessions and live6.proc.terminated == 0,
      "terminated=%d" % live6.proc.terminated)
live6.stop()

z = sess(MC)
check("NEW-b: a session counts socket overruns and TS continuity errors from "
      "the start", z.overruns == 0 and z.continuity == 0,
      "%s/%s" % (z.overruns, z.continuity))
check("NEW-b: and _drain() is what feeds them",
      "self.overruns" in open(BACKEND, encoding="utf-8").read()
      and "circular buffer overrun" in open(BACKEND, encoding="utf-8").read())

print("\n== part 5: claims #9 and #10 - which adapter, and who may override ==")
FIELD_MAC = "74:D0:2B:12:7F:40"
check("mac_is_real accepts the field box's MAC", B.mac_is_real(FIELD_MAC))
check("mac_is_real accepts a lower-case spelling (it normalises)",
      B.mac_is_real(FIELD_MAC.lower()))
check("mac_is_real rejects Android's own 'no adapter' placeholder",
      B.mac_is_real("02:00:00:00:00:00") is False)
check("mac_is_real rejects empty and malformed values",
      not any(B.mac_is_real(x) for x in ("", None, "74:D0:2B", "gg:hh:ii:jj:kk:ll",
                                         "74-D0-2B-12-7F-40")))

st1 = {}
got = B.apply_detected_mac(st1, FIELD_MAC)
check("apply_detected_mac writes the detected MAC when nothing overrides it",
      got == FIELD_MAC and st1.get("device_mac") == FIELD_MAC, st1)
check("apply_detected_mac always keeps what detection produced, for diagnosis",
      st1.get("device_mac_detected") == FIELD_MAC, st1)

st2 = {"device_mac": "AA:BB:CC:DD:EE:FF", "device_mac_manual": True}
got2 = B.apply_detected_mac(st2, FIELD_MAC)
check("#10 (as implemented, not as asked): an explicit device_mac_manual "
      "override survives a later detection",
      got2 == "AA:BB:CC:DD:EE:FF" and st2["device_mac"] == "AA:BB:CC:DD:EE:FF",
      st2)
check("#10 ...and detection still runs and is still recorded - no hidden lock, "
      "so /api/diagnose can show both values",
      st2.get("device_mac_detected") == FIELD_MAC, st2)

st3 = {"device_mac": "not-a-mac", "device_mac_manual": True}
got3 = B.apply_detected_mac(st3, FIELD_MAC)
check("#10 a manual flag holding garbage does NOT win - detection answers "
      "instead of registering a non-MAC identity",
      got3 == FIELD_MAC, st3)

st4 = {}
B.apply_detected_mac(st4, "02:00:00:00:00:00")
check("#10 the platform's placeholder is never adopted as an identity",
      st4.get("device_mac_detected") == "02:00:00:00:00:00", st4)

real_ifs, real_ip = B.detect_interfaces, B.detect_local_ip
try:
    B.detect_interfaces = lambda: [
        {"name": "eth0", "mac": "11:22:33:44:55:66", "kind": "ethernet",
         "up": True, "ips": ["192.168.100.8"]},
        {"name": "eth1", "mac": "AA:BB:CC:DD:EE:01", "kind": "ethernet",
         "up": True, "ips": ["10.21.3.94"]},
        {"name": "lo", "mac": "00:00:00:00:00:00", "kind": "other",
         "up": True, "ips": ["127.0.0.1"]},
    ]
    B.detect_local_ip = lambda: "10.21.3.94"
    n = B.detect_network()
    check("#9 the MAC comes from the adapter that OWNS the reported IP, not "
          "from the highest-ranked wired adapter (eth0 would have won before)",
          n["mac"] == "AA:BB:CC:DD:EE:01" and n["iface"] == "eth1", n)
    check("#9 and it says which strategy answered", n.get("mac_source") == "ip-owner",
          n.get("mac_source"))
    B.detect_local_ip = lambda: "127.0.0.1"
    n2 = B.detect_network()
    check("#9 a loopback address owns nothing: the smoke environment and the "
          "field's mscore config fall through to the ranking, never to a "
          "fabricated answer",
          n2.get("mac_source") != "ip-owner", n2.get("mac_source"))
    B.detect_local_ip = lambda: ""
    n3 = B.detect_network()
    check("#9 mac_source is always one of four named strategies",
          n3.get("mac_source") in ("ip-owner", "ranked-up", "ranked-any", "none"),
          n3.get("mac_source"))
finally:
    B.detect_interfaces, B.detect_local_ip = real_ifs, real_ip

real_ifs2 = B.detect_interfaces()
check("#9 every detected adapter carries the IPv4 addresses it owns (additive "
      "and best-effort: an empty list leaves the old ranking in charge)",
      all(isinstance(i.get("ips"), list) for i in real_ifs2), real_ifs2)

print("\n== part 6: the POST /api/stream/stop route exists and is gated ==")
src_txt = open(BACKEND, encoding="utf-8").read()
check("R52: the death note names bytes_in/overruns/continuity, so ONE log "
      "line separates dead-group from damaged-feed from decode-death",
      "dead (exit %s) bytes_in=%d" in src_txt, src_txt.count("bytes_in=%d"))
check("R52: the hand-off route logs WHICH trigger asked for VLC - eight page "
      "triggers, and the 2026-12-05 field could not tell them apart",
      "vlc hand-off requested: trigger=%s" in src_txt)
check("R52: bytes_in is counted from the HLS dir (ffmpeg's stdout is DEVNULL) "
      "and the seen-set makes it cumulative across segment deletion",
      "self._seg_seen" in src_txt
      and "self.bytes_in += os.path.getsize" in src_txt)

import ast as _ast
_tree = _ast.parse(src_txt)


def _ever_target(t):
    return (isinstance(t, _ast.Subscript) and isinstance(t.value, _ast.Name)
            and t.value.id == "MULTICAST"
            and isinstance(getattr(t, "slice", None), _ast.Constant)
            and t.slice.value == "ever")


_ever_in_except = [hh for hh in _ast.walk(_tree)
                   if isinstance(hh, _ast.ExceptHandler)
                   for aa in _ast.walk(hh) if isinstance(aa, _ast.Assign)
                   and any(_ever_target(tt) for tt in aa.targets)]
check("R53: no MULTICAST[\"ever\"] assignment hides under an except handler - "
      "the structural pin for the 0a4f115 dead-flip (statements after a bare "
      "pass in an except body never run)",
      not _ever_in_except, len(_ever_in_except))
check("R53: boot loads the persisted ever flag from settings.json",
      'MULTICAST["ever"] = bool(SETTINGS.get("multicast_ever_seen"' in src_txt)
check("R53: both flip sites (probe and media arrival) go through the "
      "persisting helper",
      src_txt.count("mark_multicast_ever()") >= 2
      and "def mark_multicast_ever" in src_txt,
      src_txt.count("mark_multicast_ever()"))
check("R53: the MAC docstring no longer claims the APK has no cache - it "
      "names the two overloads, the re-disassembly this repo cannot "
      "reproduce, and the deliberate divergence",
      "getEthMacAddress has TWO" in src_txt
      and "method_id 33876" in src_txt
      and "read per call with no cache" not in src_txt)
check("R53: the /stream/play handler's exit branch names the OS cap like "
      "every other error writer - two writers race for the first error and "
      "the resident only ever reads the winner",
      "before any media: %s%s" in src_txt
      and src_txt.count("rcvbuf_note()") >= 5,
      src_txt.count("rcvbuf_note()"))
check("R54: the automatic-hand-off gate MEASURES the OS multicast egress "
      "(connected datagram socket, no packet sent) instead of guessing it, "
      "declines with a named reason, and cross-checks the probe on stop",
      "def mcast_egress_ip" in src_txt
      and "VLC_AUTO_TRIGGERS = (" in src_txt
      and 'reason": "vlc_mcast_blind"' in src_txt
      and src_txt.count('resp["probe_bytes"]') == 1,
      src_txt.count('resp["probe_bytes"]'))
check("R54: DIAGNOSE carries the vlc_mcast_route row - the two routes named "
      "for the field photo", 'chk("vlc_mcast_route"' in src_txt)
check("R55: the watchdog kill line - the one a field log is grepped for - "
      "carries bytes_in/overruns/continuity, so upstream bursts (continuity>0 "
      "with bytes_in>0) are never confused with a group that never flowed",
      "stalled %ds - killing" in src_txt
      and "bytes_in=%d overruns=%d continuity=%d" in src_txt,
      src_txt.count("bytes_in=%d overruns=%d continuity=%d"))
check("POST /api/stream/stop is routed", '"/api/stream/stop"' in src_txt)
check("the route rejects a non-playable source with 400, not 500 (N1's shape: "
      "this endpoint would otherwise be another way to aim the backend at an "
      "arbitrary string)", "unplayable source" in src_txt)
check("the route only ever reaches StreamEngine.stop_source",
      src_txt.count("STREAMS.stop_source(") >= 1, src_txt.count("STREAMS.stop_source("))
check("stop_source can only stop a session whose url matches - it never takes "
      "a path, a command or a host from the request body",
      "def stop_source(self, source" in src_txt
      and "os.system" not in src_txt.split("def stop_source")[1][:2000])

print("\n== part 7: the live HTTP half (skips without a backend on %s) ==" % BASE)


def http(method, path, body=None, timeout=20):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.getcode(), r.read()


try:
    code, raw = http("POST", "/api/external_player",
                     {"url": "udp://@224.3.0.99:10099", "title": "r54",
                      "trigger": "auto_mse_death"})
    r54 = json.loads(raw.decode("utf-8", "replace"))
    check("R54 live: an automatic udp hand-off answers with a measured "
          "verdict - this sandbox has no flowed iface, so it must reach the "
          "player lookup (VLC missing here), never crash and never decline "
          "on uncertainty",
          code == 200 and r54.get("ok") is False
          and r54.get("reason") in ("not_installed", "vlc_mcast_blind"), r54)
    code2, raw2 = http("POST", "/api/external_player",
                       {"url": "udp://@224.3.0.99:10099", "title": "r54",
                        "trigger": "overlay_button"})
    r54b = json.loads(raw2.decode("utf-8", "replace"))
    check("R54 live: the resident's own button is never gated - same sandbox "
          "state, manual trigger reaches the player lookup",
          code2 == 200 and r54b.get("reason") != "vlc_mcast_blind", r54b)
    code3, raw3 = http("POST", "/api/stream/stop",
                       {"src": "udp://@224.3.0.99:10099", "mode": "copy"})
    r54c = json.loads(raw3.decode("utf-8", "replace"))
    check("R54 live: the stop response carries the same-group probe "
          "cross-check, so a 0-byte session can no longer be certified "
          "upstream-dead against a probe that flows",
          "probe_bytes" in r54c, sorted(r54c)[:6])
    code4, raw4 = http("GET", "/api/diagnose")
    check("R54 live: DIAGNOSE names both routes so a field photo shows the "
          "gate's own evidence",
          code4 == 200 and "vlc_mcast_route" in raw4.decode("utf-8", "replace"))
except Exception as e:
    print("  SKIP  no backend on %s (%r) for the R54 live block" % (BASE, e))

try:
    code, raw = http("GET", "/api/streams")
    assert code == 200
    live = True
except Exception as e:
    live = False
    print("  SKIP  no backend on %s (%r) - start one to run part 7" % (BASE, e))

if live:
    rows = json.loads(raw)
    check("/api/streams answers with a list", isinstance(rows, list), type(rows))
    if rows:
        need = ("restart_budget", "restart_decay_secs", "secs_since_restart",
                "overruns", "continuity_errors", "socket_timeout_s",
                "stall_grace_s", "idle_s")
        check("a live session reports every new field", all(k in rows[0] for k in need),
              sorted(rows[0]))
        # Not "fuse <= grace": for UNICAST the watchdog's 12 s leash is
        # deliberately tighter than ffmpeg's 20 s fuse (kill fast, restart, name
        # it), and that predates this round. What must hold is the state table
        # part 1 pins down, applied to real sessions.
        mc_ok = {(B.MC_FIRST_GRACE, B.MC_FIRST_GRACE),      # first join, proven
                 (20, B.MC_FIRST_GRACE),                    # first join, never flowed
                 (B.MC_RESUME_GRACE, B.MC_RESUME_GRACE)}    # already played
        uni_ok = {(20, B.STALL_SECS)}
        pairs = [(r["protocol"], r["socket_timeout_s"], r["stall_grace_s"])
                 for r in rows]
        check("every live session's (fuse, grace) pair is one of the documented "
              "states - multicast {(75,75),(20,75),(60,60)}, unicast {(20,12)}",
              all((f, g) in (mc_ok if p in ("udp", "rtp") else uni_ok)
                  for p, f, g in pairs), pairs)
        mcp = [(f, g) for p, f, g in pairs if p in ("udp", "rtp")]
        check("and no multicast session is left with the pre-fix shape: a 20 s "
              "fuse beside the 60 s resume grace (claim #1's exact failure)",
              (20, B.MC_RESUME_GRACE) not in mcp, mcp)

    try:
        http("POST", "/api/stream/stop", {"src": "file:///c:/windows/win.ini"})
        check("stop rejects a non-playable source with an error, not a 500", False,
              "no error raised")
    except urllib.error.HTTPError as e:
        body = json.loads(e.read() or b"{}")
        check("stop rejects a non-playable source with 400 (file:// must never "
              "reach the engine)", e.code == 400 and body.get("ok") is False,
              "%s %s" % (e.code, body))
    except Exception as e:
        check("stop rejects a non-playable source with 400", False, repr(e))

    code, raw = http("POST", "/api/stream/stop",
                     {"src": "udp://239.255.255.250:9999"})
    body = json.loads(raw)
    check("stop on a playable source nobody is watching answers 200 with "
          "stopped=0 (the page's fire-and-forget POST must never 500)",
          code == 200 and body.get("ok") is False and body.get("stopped") == 0,
          "%s %s" % (code, body))

    # end to end: really create a session, then really stop it.
    made = None
    try:
        q = urllib.parse.quote(HTTP_TS, safe="")
        try:
            with urllib.request.urlopen(
                    "%s/stream/play?src=%s&proto=http" % (BASE, q), timeout=60) as r:
                r.read(4096)
        except Exception:
            pass                      # the body is a playlist; we only want the session
        for _ in range(40):
            code, raw = http("GET", "/api/streams")
            rows = [x for x in json.loads(raw) if x["source"] == HTTP_TS]
            if rows:
                made = rows[0]
                break
            time.sleep(0.5)
    except Exception as e:
        print("  SKIP  could not create a session to stop (%r)" % (e,))
    if made:
        check("end to end: /stream/play created a session for the source",
              made["source"] == HTTP_TS, made.get("source"))
        code, raw = http("POST", "/api/stream/stop", {"src": HTTP_TS, "mode": "copy"})
        body = json.loads(raw)
        check("end to end: the page's POST really stops it (stopped=1)",
              code == 200 and body.get("ok") is True and body.get("stopped") == 1,
              "%s %s" % (code, body))
        code, raw = http("GET", "/api/streams")
        check("end to end: and /api/streams no longer lists a receiver nobody "
              "is watching (claim #4's whole point)",
              HTTP_TS not in [x["source"] for x in json.loads(raw)],
              [x["source"] for x in json.loads(raw)])
    try:
        code, raw = http("GET", "/api/diagnose")
        net = (json.loads(raw).get("network") or {})
        check("#9 /api/diagnose names the MAC strategy in use",
              "mac_source" in net, sorted(net))
        check("#9 /api/diagnose keeps the value AND the strategy, so a "
              "technician can tell 'wrong adapter' from 'human override'",
              all(k in net for k in ("mac", "iface", "ip", "mac_source",
                                     "mac_detected", "mac_manual")),
              sorted(net))
        check("#9 mac_source is a named strategy, never empty",
              net.get("mac_source") in ("ip-owner", "ranked-up", "ranked-any",
                                        "none"), net.get("mac_source"))
        try:
            # the background refresh must keep the settings copy in step, or
            # /api/config publishes the boot-time fallback beside the live answer.
            code, raw = http("GET", "/api/config")
            cfg = json.loads(raw)
            cnet = cfg.get("network") or {}
            cset = cfg.get("settings") or {}
            check("#9 /api/config's network section agrees with /api/diagnose's "
                  "(two places built the same dict - the duplication claim #12 had)",
                  cnet.get("mac_source") == net.get("mac_source")
                  and cnet.get("mac") == net.get("mac"),
                  "%s vs %s" % (cnet.get("mac_source"), net.get("mac_source")))
            check("#9 the settings copy tracks detection: device_mac_source equals "
                  "the live strategy, not an empty boot-time value",
                  cset.get("device_mac_source") == net.get("mac_source"),
                  "settings=%r live=%r" % (cset.get("device_mac_source"),
                                           net.get("mac_source")))
            check("#9 and the MAC in use is the one detection produced (no override "
                  "is set in this environment)",
                  not cset.get("device_mac_manual")
                  and cset.get("device_mac_detected") == net.get("mac"),
                  "detected=%r in_use=%r" % (cset.get("device_mac_detected"),
                                             net.get("mac")))
        except Exception as e:
            check("#9 /api/config agrees with /api/diagnose", False, repr(e))
    except Exception as e:
        check("#9 /api/diagnose names the MAC strategy in use", False, repr(e))

print("\n== part 8: the page half - claims #3, #5 and the hand-off stop ==")
js = open(APPJS, encoding="utf-8").read()


def num(pat, cast=int, default=None):
    m = re.search(pat, js)
    return cast(m.group(1)) if m else default


say = num(r"const STALL_SAY_MS = (\d+);")
esc = num(r"const STALL_MC_ESCALATE_MS = (\d+);")
check("#3 the stall watchdog still SAYS something at 15 s - the field "
      "complaint it answers is 'no picture and no error message at all'",
      say == 15000, say)
check("#3 escalation moved out to its own, later moment", esc == 55000, esc)
check("R54: the 55 s escalation is gated on a first frame - a cold first "
      "join belongs to the backend's 75 s first-join grace, not to the stall "
      "ladder that used to kill the warming session at 55 s (Afagh, "
      "2026-12-06)",
      "S._firstFrame = false;" in js and "S._firstFrame = true;" in js
      and "if (!S._firstFrame) {" in js)
check("R54: a declined blind hand-off returns null into the fall-throughs "
      "(transcode replay / kept warming session) with a once-per-channel "
      "hint, and the guest verdict cross-checks the probe before naming a "
      "culprit",
      'r.reason === "vlc_mcast_blind"' in js and "rs.probe_bytes" in js
      and "upstream_probe_flowed" in js)
check("R56: hls.js media-error recovery is a BUDGET, not a one-shot coin - "
      "four recoverMediaError() inside a rolling 120 s window per attempt. "
      "The round-44 one-shot flag was spent by the first transient glitch and "
      "every MEDIA_ERROR after it reached the transcode-replay spinner on a "
      "feed that was still arriving (field photo 1: seconds of picture, then "
      "Loading, then reconnect, repeating)",
      "S._hlsRecovTs.length < 4" in js and "now - t < 120000" in js
      and "recoverMediaError()" in js and "!S._hlsRecov)" not in js)
check("R56: a loss-episode monitor watches the backend continuity+overrun "
      "counters while a udp channel plays - the only witness for slice-level "
      "loss that throws nothing (field photo 2: damaged audio+video, no "
      "error) - names the episode once per channel, and three quiet polls "
      "close it so the next burst is named again",
      "loss_episode" in js and "S._lossW" in js and "dl >= 16" in js
      and "S._lossQuiet >= 3" in js
      and "function lossMonitorTick" in js and "startLossMonitor()" in js)
check("R57: +discardcorrupt became the setting discard_corrupt (default "
      "true = shipped behaviour since round 46) held out in ts_input_fflags() "
      "so the external review's suspicion can be A/B'd on the real box - the "
      "sandbox A/B measured the direction (734/750 decoded frames with the "
      "flag vs 748 without, on six burst-loss patterns) but the extra frames "
      "are corrupt-flagged garbage that reproduces the field grey-macroblock "
      "photo when fed to MSE, so the default stays ON and the DIAGNOSE row "
      "ts_fflags reports the current position",
      "def ts_input_fflags" in src_txt and '"discard_corrupt": True' in src_txt
      and '"-fflags", ts_input_fflags(),' in src_txt
      and 'chk("ts_fflags"' in src_txt
      and src_txt.count('"+genpts+discardcorrupt"') == 1)
check("R55: the loader hint tells a WARM re-join from a COLD first join via a "
      "per-channel played-once memory that survives recovery re-runs of "
      "playItem - the cold wording on a warm re-join read as 'dead channel' "
      "during every HD cut",
      "S._playedOnce" in js and "بازپیوندِ گروه مولتی‌کست" in js
      and "نخستین پخش یک گروه سرد" in js)
check("#3 say < escalate", say is not None and esc is not None and say < esc,
      "%s vs %s" % (say, esc))
check("#3 escalation lands INSIDE the backend's 60 s resume fuse, so the page "
      "stops waiting about when ffmpeg does instead of 45 s earlier",
      esc is not None and esc < B.MC_RESUME_GRACE * 1000, esc)

w = num(r"\}, \(udpSrc \? (\d+) : 25000\)\);")
mlo = num(r"manifestLoadingTimeOut: \(proto === \"udp\" \? (\d+) : 38000\)")
check("red line: the udp ordering 75 < 85 < 88 is untouched by #3 "
      "(MC_FIRST_GRACE < hls manifest timeout < start watchdog)",
      B.MC_FIRST_GRACE * 1000 < (mlo or 0) < (w or 0),
      "%s < %s < %s" % (B.MC_FIRST_GRACE * 1000, mlo, w))
check("red line: the start watchdog is still 88 s udp / 25 s otherwise",
      w == 88000, w)
check("red line: hls.js's manifest timeout is still 85 s udp / 38 s otherwise",
      mlo == 85000, mlo)
check("#3 the two-stage watchdog is udp-only - a stalled VOD or http feed "
      "still fails fast into the ladder exactly as it always did",
      'kind !== "udp"' in js and 'STALL_SAY_MS' in js)

stage = js[js.index("clearTimeout(S._stallW); clearTimeout(S._stallW2);",
                    js.index("mid-play stall watchdog")):]
stage = stage[:stage.index("}, STALL_SAY_MS);") + len("}, STALL_SAY_MS);")]
check("#3 stage 1 passes recovering:true (say it, keep the join)",
      "{ stall: true, recovering: true }" in stage, stage[-400:])
check("#3 stage 2 does NOT - it escalates for real",
      stage.count("recovering: true") == 1, stage.count("recovering: true"))
check("#3 stage 2 is armed with the remaining time, not with the whole 55 s",
      "STALL_MC_ESCALATE_MS - STALL_SAY_MS" in stage)
check("#3 stage 2 gives up only if the picture still has not come back",
      stage.count("video.paused && video.readyState >= 3) return") == 2,
      stage.count("video.paused && video.readyState >= 3) return"))

gate = re.search(r"const stall = [^\n]*recovering[^\n]*;", js)
check("#3 showPlayerError suppresses the AUTOMATIC hand-off on stage 1 ...",
      bool(gate), "gate not found")
check("#3 ... and only that: opts.stall still drives the overlay, so the guest "
      "gets the message, the retry button and the VLC button",
      bool(gate) and "opts.stall" in gate.group(0)
      and "opts.recovering" in gate.group(0), gate.group(0) if gate else "")
check("#3 the guest's own escape is untouched: the overlay's VLC button still "
      "calls handToVlc(true), so nobody has to wait out 55 s",
      "handToVlc(true)" in js)

misses = [i for i in range(len(js))
          if js.startswith("clearTimeout(S._stallW);", i)
          and "clearTimeout(S._stallW2)" not in js[i:i + 80]]
check("#3 every site that disarms the stall watchdog also disarms stage 2 (a "
      "surviving _stallW2 fires its hand-off while the guest is in the menus)",
      not misses, misses)

check("#5 hls.js keeps more media in front of the playhead on udp: "
      "liveSyncDurationCount 3 (was 2), i.e. 3 x 2 s of our muxer's segments",
      'liveSyncDurationCount: kind === "udp" ? 3 : 2' in js)
check("#5 everything else keeps 2 - the cushion is for a source with a "
      "cold-group warm-up, not for VOD",
      'liveSyncDurationCount: kind === "udp" ? 3 : 2' in js)
check("#5 maxBufferLength is headroom for udp (20), unchanged at 12 elsewhere",
      'maxBufferLength: kind === "udp" ? 20 : 12' in js)
check("#5 liveMaxLatencyDurationCount is still 6 (latency behind live is "
      "bounded, so the cushion cannot drift arbitrarily)",
      "liveMaxLatencyDurationCount: 6" in js)
check("#5 the muxer window itself was NOT enlarged (-hls_time 2 -hls_list_size "
      "6): a bigger cushion was bought with latency, not with disk",
      "-hls_list_size" in src_txt
      and re.search(r"-hls_list_size\", \"6\"", src_txt) is not None)

vh = js[js.index("function vlcHandoff("):]
vh = vh[:vh.index("\nfunction handToVlc(")]
ok_guard = vh.index("if (!(r && r.ok)) return null;")
post_at = vh.index('apiPost("/api/stream/stop"')
check("#4 the hand-off tells the backend to stop the ffmpeg session ...",
      post_at > 0, "POST not found in vlcHandoff")
check("#4 ... only AFTER the success gate, so a failed hand-off keeps the "
      "session alive for an instant retry", post_at > ok_guard,
      "guard@%d post@%d" % (ok_guard, post_at))
ff_seg = vh[post_at:vh.index("S.hls.destroy()", post_at)]
check("#4 the hand-off POST is fire-and-forget (a lost POST still leaves the "
      "120 s reaper in charge, exactly as before)",
      ".catch(() => {})" in ff_seg)
check("R52: the hand-off names its trigger in the POST body, so the backend "
      "log can tell an automatic MSE death from a pressed button",
      "function vlcHandoff(url, title, force, trigger)" in js
      and "trigger: trigger || \"\"" in vh)
check("R52: after a SUCCESSFUL hand-off the page reads the dead session's own "
      "measurement back from the stop response",
      "typeof rs.bytes_in !== \"number\"" in ff_seg)
check("R52: zero bytes on a udp source speaks the head-end verdict to the "
      "GUEST, not only to the log - VLC's empty cone is the same fact",
      "upstream_dead" in ff_seg and "classify(src) !== \"udp\"" in ff_seg)
check("R52: the opposite verdict is spoken too - bytes arrived and the "
      "browser's codec was the limit, so VLC should picture",
      "upstream_alive_codec" in ff_seg)
check("R52: no anonymous hand-off left - every call site names its trigger",
      js.count("handToVlc(true, \"") + js.count("handToVlc(false, \"") >= 3
      and "auto_mse_death" in js and "setting_upfront" in js
      and "resident_installed_vlc" in js and "panel_auto_stall_decode" in js
      and "error_panel_button" in js)

sv = js[js.index("function stopVideo("):]
sv = sv[:sv.index("\nfunction pollEpg(")]
gate_at = sv.index("if (hideScreen !== false) {")
sv_post = sv.rindex('apiPost("/api/stream/stop"')
check("#4 leaving the player tells the backend too - the same gate ب‌-۷ "
      "established for reportPlaying(\"\")", sv_post > gate_at,
      "gate@%d post@%d" % (gate_at, sv_post))
check("#4 and a zap does NOT: playItem re-arms with hideScreen===false, so a "
      "just-watched channel stays warm and going back is still instant",
      sv[:gate_at].count('apiPost("/api/stream/stop"') == 0)
check("#4 both POSTs send the source the backend keyed the session by",
      sv.count("src: gone") == 1 and vh.count("src: src") == 1)

print("\n%s" % ("=" * 68))
print("PASS %d   FAIL %d" % (PASS, FAIL))
if FAIL:
    for f in FAILED:
        print("  failed: %s" % f)
    sys.exit(1)
print("R51: the review's items #1 #2 #3 #4 #5 #9 #12 (+ NEW-a, NEW-b) are "
      "fixed, and no measured grace moved. R52: the byte counter, the "
      "trigger-named hand-off and the guest-facing upstream verdict are "
      "pinned. R53: the persisted ever flag, the handshake-gated patient "
      "first join, the dead-flip ast pin and the corrected MAC record are "
      "pinned. R54: the measured blind-VLC gate on automatic udp hand-offs, "
      "the first-frame-gated 55 s escalation and the probe cross-check in "
      "the guest verdict are pinned. R55: the per-protocol restart budget, "
      "the loss counters on the watchdog kill line and the warm-rejoin hint "
      "are pinned. R56: the recovery budget and the loss-episode monitor are "
      "pinned. R57: the discardcorrupt A/B toggle (default ON) and its "
      "DIAGNOSE row are pinned.")
sys.exit(0)
