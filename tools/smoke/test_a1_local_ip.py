#!/usr/bin/env python3
"""External review item آ‑۱ (round 50) - detect_local_ip() asked the wrong question.

The UDP-connect idiom was already judged clean in round 49 (§M8): connect() on a
DGRAM socket transmits nothing, it only asks the routing table which source
address it would use. What §M8 did NOT settle is the choice of DESTINATION, and
that is the reviewer's actual point. The code asked about 10.255.255.255, i.e.
"which NIC owns the default route", while detect_network() takes the MAC from
the highest-ranked WIRED adapter - so on a two-NIC machine the reported `ip` and
the reported `mac`/`iface` can describe different adapters. The 2026-11-30 field
box was that shape.

It now asks about the head-end first. Measured in a network namespace with no
default route but a route to the head-end's subnet pinned to src 10.99.1.5 (the
isolated-IPTV-VLAN shape - `unshare -rn`, `ip addr add 10.99.1.5/24 dev lo`,
`ip route add 10.21.0.0/24 dev lo src 10.99.1.5`):

    connect(("10.255.255.255", 1))  -> OSError, no route      (the old question)
    connect(("10.21.0.10", 1))      -> 10.99.1.5              (the new question)
    shipped detect_local_ip(), before the fix -> 127.0.1.1    (hostname fallback)
    shipped detect_local_ip(), after  the fix -> 10.99.1.5

On such a box the old value was worse than useless: GetRoomInfo/UpdateClient told
the platform ip=127.0.1.1, local_subnet() swept 127.0.1.1-254 instead of the LAN,
and mcast_ifaces() dropped its first candidate - all while looking plausible.
That netns run is the end-to-end evidence for this file; it cannot be reproduced
inside a normal test run because it needs CAP_NET_ADMIN, so the selection logic
is pinned here against a recorded fake socket instead.

The two guards are the part most likely to be "simplified" away later, so both
are asserted: a loopback DESTINATION is skipped (server_ip is 127.0.0.1 in the
smoke environment and in the field's mscore config, and connect(("127.0.0.1", 1))
really does return 127.0.0.1 - measured - so without the guard this fix would
turn a wrong NIC into a loopback), and a loopback RESULT is rejected for the same
reason. Also asserted: the function stays additive, i.e. every case that used to
fall through to the old chain still gets exactly the old answer, and a hostname
in server_ip never reaches a DNS lookup.

Usage: python3 tools/smoke/test_a1_local_ip.py
"""
import os
import socket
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


# ---------------------------------------------------------------------------
# 1. the real function, unpatched: whatever this machine's routing says
# ---------------------------------------------------------------------------
real_now = B.detect_local_ip()
check("detect_local_ip() returns a usable string on this machine",
      isinstance(real_now, str) and real_now.count(".") == 3, repr(real_now))
check("it is stable across repeated calls (no side effect per call)",
      real_now == B.detect_local_ip(), repr(real_now))

# ---------------------------------------------------------------------------
# 2. a recorded fake socket: proves WHICH destination is asked, in what order
# ---------------------------------------------------------------------------
SRCS = {}        # destination -> source address the "routing table" would give
ASKED = []       # every destination connect() was handed
DNS_HOSTS = []   # every host getaddrinfo/gethostbyname was asked about

_real_getaddrinfo = socket.getaddrinfo
_real_gethostbyname = socket.gethostbyname


def spy_getaddrinfo(host, *a, **k):
    DNS_HOSTS.append(str(host))
    return _real_getaddrinfo(host, *a, **k)


def spy_gethostbyname(host):
    DNS_HOSTS.append(str(host))
    return _real_gethostbyname(host)


class FakeSock(object):
    def __init__(self, *a, **k):
        self._ip = None

    def connect(self, addr):
        dest = addr[0]
        ASKED.append(dest)
        if dest not in SRCS:
            raise OSError(101, "Network is unreachable")   # what a missing route
        self._ip = SRCS[dest]                              # really raises

    def getsockname(self):
        return (self._ip, 0)

    def close(self):
        pass


def run(server_ip, srcs):
    """Call the real detect_local_ip() with a recorded socket layer."""
    global SRCS
    SRCS = dict(srcs)
    del ASKED[:]
    del DNS_HOSTS[:]
    B.SETTINGS.d["server_ip"] = server_ip
    real_sock, real_gai, real_ghbn = (socket.socket, socket.getaddrinfo,
                                      socket.gethostbyname)
    socket.socket = FakeSock
    socket.getaddrinfo = spy_getaddrinfo
    socket.gethostbyname = spy_gethostbyname
    try:
        return B.detect_local_ip()
    finally:
        socket.socket = real_sock
        socket.getaddrinfo = real_gai
        socket.gethostbyname = real_ghbn


HEAD = "10.21.0.10"
TWO_NIC = {HEAD: "10.99.1.5", "10.255.255.255": "192.168.1.50"}

got = run(HEAD, TWO_NIC)
check("آ‑۱: the head-end is the FIRST destination asked (the whole point of the fix)",
      ASKED and ASKED[0] == HEAD, repr(ASKED))
check("آ‑۱: with two NICs it returns the address that reaches the head-end, not "
      "the default-route one", got == "10.99.1.5", "%r (default route said %r)"
      % (got, TWO_NIC["10.255.255.255"]))

got = run(HEAD, {"10.255.255.255": "192.168.1.50"})
check("آ‑۱: when the head-end has no route it falls back to the OLD question and "
      "gets the OLD answer (additive, never a regression)",
      got == "192.168.1.50" and ASKED == [HEAD, "10.255.255.255"],
      "%r after %r" % (got, ASKED))

got = run("", {"10.255.255.255": "192.168.1.50"})
check("آ‑۱: an empty server_ip asks only the old question",
      ASKED == ["10.255.255.255"] and got == "192.168.1.50", "%r %r" % (ASKED, got))

# --- the load-bearing guards -------------------------------------------------
got = run("127.0.0.1", {"127.0.0.1": "127.0.0.1", "10.255.255.255": "192.168.1.50"})
check("GUARD: a loopback server_ip is never used as a destination (the field's "
      "mscore config and the whole smoke environment set 127.0.0.1)",
      "127.0.0.1" not in ASKED and got == "192.168.1.50", "%r %r" % (ASKED, got))

got = run(HEAD, {HEAD: "127.0.0.1", "10.255.255.255": "192.168.1.50"})
check("GUARD: a loopback RESULT from the head-end question is rejected and the "
      "old question is asked instead", got == "192.168.1.50",
      "%r after %r" % (got, ASKED))

got = run("head-end.local", {"10.255.255.255": "192.168.1.50"})
check("GUARD: a hostname in server_ip is rejected by inet_aton and never reaches "
      "connect() - this path must stay instant, no DNS",
      "head-end.local" not in ASKED and got == "192.168.1.50", "%r" % (ASKED,))
check("GUARD: and no DNS lookup was made for it at all",
      "head-end.local" not in DNS_HOSTS, repr(DNS_HOSTS))

got = run("0.0.0.0", {"10.255.255.255": "192.168.1.50"})
check("GUARD: server_ip 0.0.0.0 cannot smuggle a loopback answer in",
      got != "127.0.0.1" and got == "192.168.1.50", "%r after %r" % (got, ASKED))

got = run(HEAD, {})
check("GUARD: no route to anything at all still yields the old tail behaviour "
      "(hostname, then 127.0.0.1) instead of raising",
      isinstance(got, str) and got.count(".") == 3, repr(got))

# ---------------------------------------------------------------------------
# 3. the consumers must keep working with whatever it returns
# ---------------------------------------------------------------------------
B.SETTINGS.d["server_ip"] = HEAD

# local_subnet(): the loopback guard is new (see the module docstring there);
# these numbers are the measured ones - 253 neighbours for a routable /24, and 0
# for both APIPA and loopback.
for ip, want in (("10.21.3.94", 253), ("10.99.1.5", 253),
                 ("169.254.0.21", 0), ("127.0.1.1", 0), ("127.0.0.1", 0)):
    base, hosts = B.local_subnet(ip)
    check("local_subnet(%s) yields %d neighbour(s) - discovery of a real LAN is "
          "unchanged while loopback/APIPA are refused" % (ip, want),
          len(hosts) == want, "base=%s n=%d" % (base, len(hosts)))

_, hosts = B.local_subnet("127.0.1.1")
check("a hostname-fallback box no longer sweeps 253 loopback addresses",
      not any(h.startswith("127.") for h in hosts), repr(hosts[:3]))

ifaces = B.mcast_ifaces()
check("mcast_ifaces() offers no loopback/APIPA candidate, so a bad detected ip "
      "cannot become a multicast join interface",
      not [c for c in ifaces if c.startswith(("127.", "169.254."))], repr(ifaces))

B.MULTICAST["iface"] = ""
check("udp_bind_url() joins UNPINNED until the probe proves a flowing interface - "
      "the آ‑۱ fix must not have handed it NETWORK['ip'] back (that is what lost "
      "the picture on the two-NIC field box, 2026-11-30)",
      "localaddr=" not in B.udp_bind_url("udp://@224.3.0.1:10001"),
      repr(B.udp_bind_url("udp://@224.3.0.1:10001")))
B.MULTICAST["iface"] = "10.99.1.5"
check("...and pins only to that proven address",
      B.udp_bind_url("udp://@224.3.0.1:10001").endswith("localaddr=10.99.1.5"),
      repr(B.udp_bind_url("udp://@224.3.0.1:10001")))
B.MULTICAST["iface"] = ""

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
