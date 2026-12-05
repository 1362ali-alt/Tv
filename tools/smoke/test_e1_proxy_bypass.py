#!/usr/bin/env python3
"""External review item ج‑۱ (round 50) - the media proxy bypassed nothing.

`http_get()` and the three big downloads all used `_NO_PROXY`, whose policy is
written in the module itself:

    OkHttp in the APK never consults the Windows system proxy; urllib does, and
    a machine behind a PAC/proxy would otherwise send every head-end call (even
    to 10.x LAN addresses) into the proxy and time out. Pin the opener to direct.

Three sites never followed it: `_proxy_http()` - the route that carries HLS
segments and VOD - and the two fetches in `probe_timeshift_background()`. A raw
`urlopen()` builds a fresh opener per call, and that opener *does* read
`getproxies()`, so on any machine with a system proxy or a PAC file configured,
all proxied video was handed to the proxy.

Measured, with a recording proxy in front of a live origin:

    urllib.request.urlopen(...)  -> proxy saw an absolute-URI GET, caller got 502
    _NO_PROXY.open(...)          -> origin saw /real, caller got the bytes

That is the worst failure mode this product has: the head-end API calls all go
through `_NO_PROXY` and succeed, so the app looks connected, lists channels and
shows EPG - while the picture never arrives.

This test asserts BOTH directions, and the negative control is the part that
matters. Without it, "the proxy saw nothing" would also be the result on a
machine where no proxy was ever configured, and the test would pass vacuously.
So the raw path is exercised first and MUST be seen by the proxy.

Usage: python3 tools/smoke/test_e1_proxy_bypass.py
"""
import functools
import http.server
import os
import socketserver
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

HITS = []


class _RecordingProxy(http.server.BaseHTTPRequestHandler):
    """A proxy sees an ABSOLUTE uri; a direct server sees only the path. That
    difference is the whole measurement, so it is recorded verbatim."""

    def do_GET(self):
        HITS.append(("PROXIED", self.path))
        self.send_response(502)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


def serve(handler, cls=socketserver.ThreadingTCPServer):
    srv = cls(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


FAILS = []
PASSES = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


# ---- the system proxy must be configured BEFORE the module is imported -------
proxy_srv, proxy = serve(_RecordingProxy)
for k in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
    os.environ[k] = proxy

# ---- a real origin serving one TS-shaped body --------------------------------
media = tempfile.mkdtemp(prefix="e1media-")
SEG = b"\x47" + os.urandom(187) * 6
open(os.path.join(media, "seg0.ts"), "wb").write(SEG)
open(os.path.join(media, "index.m3u8"), "w").write(
    "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n")


class _Origin(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        HITS.append(("DIRECT", self.path))
        super().do_GET()

    def log_message(self, *a):
        pass


origin_srv, origin = serve(functools.partial(_Origin, directory=media))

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

print("system proxy = %s | origin = %s" % (proxy, origin))
check("precondition: the system proxy IS configured in this process",
      urllib.request.getproxies().get("http") == proxy,
      repr(urllib.request.getproxies()))
check("precondition: _NO_PROXY holds no ProxyHandler at all (that is what makes "
      "it direct - an empty ProxyHandler registers no *_open method, so "
      "add_handler drops it and the default is skipped)",
      not [h for h in B._NO_PROXY.handlers
           if isinstance(h, urllib.request.ProxyHandler)],
      "%d handlers" % len(B._NO_PROXY.handlers))

# ---- NEGATIVE CONTROL: the raw path must be caught by the proxy --------------
n = len(HITS)
try:
    urllib.request.urlopen(origin + "/seg0.ts", timeout=5).read()
    raw_status = 200
except urllib.error.HTTPError as e:
    raw_status = e.code
except Exception as e:
    raw_status = type(e).__name__
new = HITS[n:]
check("NEGATIVE CONTROL: a raw urlopen() really is routed into the system proxy",
      any(h[0] == "PROXIED" for h in new) and raw_status == 502,
      "hits=%r status=%r" % (new, raw_status))
check("NEGATIVE CONTROL: and it never reaches the origin",
      not any(h[0] == "DIRECT" for h in new), repr(new))

# ---- THE FIX: through the real Handler route ---------------------------------


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def get(url, timeout=25):
    # The CLIENT must go direct, or it is the test that gets proxied rather than
    # the backend: with http_proxy set in this process, a raw urlopen() here sent
    # "GET http://127.0.0.1:<backend>/proxy?url=..." to the recording proxy and
    # the Handler never saw the request at all. What is under measurement is what
    # the BACKEND does when it fetches the media, not this hop.
    try:
        with _DIRECT.open(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, ("EXC " + str(e)).encode()


enc = lambda u: urllib.parse.quote(u, safe="")  # noqa: E731
srv, base = serve(B.Handler)
try:
    n = len(HITS)
    st, body = get(base + "/proxy?url=" + enc(origin + "/seg0.ts"))
    new = HITS[n:]
    check("ج‑۱: a media segment through /proxy returns the real bytes",
          st == 200 and body == SEG,
          "status=%s %d/%d bytes" % (st, len(body), len(SEG)))
    check("ج‑۱: ...and it went DIRECT, never through the system proxy",
          not any(h[0] == "PROXIED" for h in new)
          and any(h[0] == "DIRECT" for h in new),
          repr(new))

    n = len(HITS)
    st, body = get(base + "/proxy?url=" + enc(origin + "/index.m3u8"))
    new = HITS[n:]
    check("ج‑۱: an HLS playlist through /proxy still rewrites its segments",
          st == 200 and b"/proxy?url=" in body and b"seg0.ts" in body,
          body[:70].decode("utf-8", "replace"))
    check("ج‌‑۱: ...also direct, never proxied",
          not any(h[0] == "PROXIED" for h in new), repr(new))

    n = len(HITS)
    st, body = get(base + "/stream/play?src=" + enc(origin + "/index.m3u8"))
    check("ج‑۱: /stream/play on an http source is direct too",
          not any(h[0] == "PROXIED" for h in HITS[n:]), repr(HITS[n:]))
finally:
    srv.shutdown()
    origin_srv.shutdown()
    proxy_srv.shutdown()

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
