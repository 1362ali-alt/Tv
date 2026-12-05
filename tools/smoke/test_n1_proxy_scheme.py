#!/usr/bin/env python3
"""N1/N2 (round 49 audit) - the fetch proxy had no scheme allowlist.

N1. `GET /proxy?url=` and `GET /stream/play?src=` passed a caller-supplied URL
straight to urllib (and to ffmpeg). classify() has no file:// branch, so such a
URL falls through to its "http" default and is fetched anyway - and Python's
default opener ships FileHandler, DataHandler and FTPHandler next to the HTTP
one. Measured against a live backend before the fix:

    /proxy?url=file:///tmp/canary.m3u8   -> 200, THE FILE'S OWN BYTES
    /proxy?url=data:text/plain,hello     -> reached the reader, echoed back

The listener is loopback-only in the field (launch.ps1:330 pins
IPTV_HOST=127.0.0.1), so this was never LAN-exposed. It was still a confused
deputy: the kiosk browser renders head-end-pushed ad content, and that content
can ask OUR backend to read the local disk on its behalf - settings, MAC and
backend.log all live there. `/stream/play` additionally handed the URL to
ffmpeg, which reads file:// just as happily.

N2. The same probes on a non-.m3u8 file returned 500 with
"%d format: a real number is required, not NoneType": `http_get()` and
`_proxy_http()` both read the status as
`r.status if hasattr(r, "status") else ...`, and hasattr() only covers a MISSING
attribute. A file:// addinfourl HAS .status but it is None (FileHandler passes no
code), so None reached send_response()/%d. N2 was what accidentally blocked the
non-playlist file reads - which is exactly why the two had to be fixed together:
hardening N2 alone would have turned N1 into a working disclosure.

Nothing legitimate is lost by the allowlist. The app contains ZERO file://
references, iptvUrl() always yields http(s), local assets are served by the
separate /assets/img/ route, and the gate runs AFTER norm_media_url() so the
field head-end's single-slash "udp:/@224.3.0.3:10003" - the very case that
normalisation was written to rescue - still passes.

Usage: python3 tools/smoke/test_n1_proxy_scheme.py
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


def serve(handler):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def get(url, timeout=25):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except Exception as e:
        return None, ("EXC " + str(e)).encode()


def enc(u):
    return urllib.parse.quote(u, safe="")


# ---------------------------------------------------------------- N2, in-process
# A canary that MUST NOT be readable through the proxy once the fix is in.
tmp = tempfile.mkdtemp(prefix="n1canary-")
canary_txt = os.path.join(tmp, "canary.txt")
canary_m3u8 = os.path.join(tmp, "canary.m3u8")
CANARY = "AUDIT-CANARY-MUST-NOT-LEAK"
open(canary_txt, "w").write(CANARY + "\n")
open(canary_m3u8, "w").write("#%s-1\n#%s-2\n" % (CANARY, CANARY))

st = B.http_get("file://" + canary_txt, binary=True)[2]
check("N2: http_get(binary) on file:// returns an INT status, not None",
      isinstance(st, int), "got %r (%s)" % (st, type(st).__name__))

# A legitimate origin server: this is the path that MUST keep working.
media = tempfile.mkdtemp(prefix="n1media-")
open(os.path.join(media, "index.m3u8"), "w").write(
    "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n#EXTINF:4.0,\nseg1.ts\n")
SEG = b"\x47" + os.urandom(187) * 4          # TS sync byte, realistic size
open(os.path.join(media, "seg0.ts"), "wb").write(SEG)


class _Origin(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


orig_srv, orig = serve(functools.partial(_Origin, directory=media))

# a real channel list, so the import test exercises parse_m3u() as the field does
open(os.path.join(media, "list.m3u"), "w").write(
    "#EXTM3U\n#EXTINF:-1 tvg-id=\"1\",Test Channel One\n" + orig + "/seg0.ts\n"
    "#EXTINF:-1,Test Channel Two\n" + orig + "/index.m3u8\n")

data, ctype, st2 = B.http_get(orig + "/index.m3u8", binary=True)
check("N2: http_get on a real HTTP 200 still reports 200", st2 == 200,
      "status %r" % (st2,))

try:
    B.http_get(orig + "/definitely-missing", binary=True)
    got404 = None
except urllib.error.HTTPError as e:
    got404 = e.code
check("N2 regression guard: an HTTP 404 still surfaces as 404", got404 == 404,
      "got %r" % (got404,))

# ------------------------------------------------------- the scheme gate itself
LEGIT = ["http://10.21.0.10:8030/iptv2/x.ts",
         "https://cdn.example.com/live/index.m3u8",
         "udp://224.3.0.3:10003",
         "udp://@224.3.0.3:10003",
         "udp:/@224.3.0.3:10003",       # the field single-slash case
         "rtp://239.1.1.1:5000",
         "rtsp://10.21.0.10:554/live/1.sdp",
         "HTTP://10.21.0.10/a.m3u8",
         "  http://10.21.0.10/a.ts  "]
bad = [u for u in LEGIT if not B.playable_scheme(u)]
check("gate: every legitimate playback scheme is still allowed", not bad,
      "blocked: %s" % bad)

HOSTILE = ["file://" + canary_m3u8, "file:///etc/passwd", "file:///c:/windows/win.ini",
           "data:text/plain,x", "ftp://127.0.0.1/x", "", "   ",
           "javascript:alert(1)", "../etc/passwd", "gopher://127.0.0.1:25/"]
leak = [u for u in HOSTILE if B.playable_scheme(u)]
check("gate: file/data/ftp/empty/relative/javascript/gopher are all refused",
      not leak, "allowed: %s" % leak)

over = [u for u in ("udp://224.3.0.3:10003", "rtsp://h/p")
        if B.playable_scheme(u, B.PROXY_SCHEMES)]
check("gate: /proxy is narrower than /stream - udp and rtsp are refused there",
      not over, "allowed: %s" % over)

# ------------------------------- N1b: the playlist-import URL (second entry)
_real_save = B.save_m3u
B.save_m3u = lambda d: d            # never touch the box's real m3u config
try:
    d = B.refresh_m3u({"enabled": True, "url": "file://" + canary_m3u8,
                       "path": "", "text": "", "channels": []})
    check("N1b: a file:// playlist URL is refused, not read",
          "blocked" in (d.get("error") or ""), "error=%r" % d.get("error"))
    check("N1b: no canary reached the parsed playlist or the cached text",
          CANARY not in (d.get("text") or "") and not d.get("channels"),
          "%d channel(s), text=%r" % (len(d.get("channels") or []),
                                      (d.get("text") or "")[:40]))

    d2 = B.refresh_m3u({"enabled": True, "url": orig + "/list.m3u",
                        "path": "", "text": "", "channels": []})
    check("N1b NO REGRESSION: an http playlist URL still imports both channels",
          not d2.get("error") and len(d2.get("channels") or []) == 2,
          "error=%r, %d channel(s)" % (d2.get("error"),
                                       len(d2.get("channels") or [])))

    # `path` is the documented local-file field and must keep working
    d3 = B.refresh_m3u({"enabled": True, "url": "", "path": canary_m3u8,
                        "text": "", "channels": []})
    check("N1b: the local `path` field is untouched by the gate",
          CANARY in (d3.get("text") or ""), "text=%r" % (d3.get("text") or "")[:40])
finally:
    B.save_m3u = _real_save

# ------------------- N7: the two head-end path parameters (/api/raw, /api/img)
# Neither can change the HOST - that was tested, not assumed: urlsplit() really
# does read "http://<headend>@evil/" as host=evil, but http.client does not strip
# userinfo, so the request dies on "Name or service not known". What they could do
# is walk off the /iptv2/ prefix with ".." (urllib sends dot-segments verbatim)
# and inject a query string. Both are refused now.
for rel, why in [("../../../../etc/passwd", "traversal"),
                 ("@127.0.0.1:1/stolen", "leading @ (userinfo)"),
                 ("//127.0.0.1:1/x", "leading //"),
                 ("a#frag", "fragment"), ("", "empty"), ("   ", "blank")]:
    s, note = B.safe_headend_path(rel)
    check("N7: /api/img refuses %s (%r)" % (why, rel[:24]), s is None, note)

s, note = B.safe_headend_path("res/adv/a113.png?x=1")
check("N7: /api/img refuses a query string in an asset path", s is None, note)

# the page's own imgUrl() values must produce a BYTE-IDENTICAL url to before
for rel in ["res/adv/a113.png", "res/adv/a122.png", "res/img/weather/1.png"]:
    s, _ = B.safe_headend_path(rel)
    check("N7 NO REGRESSION: imgUrl(%r) builds the same head-end url" % rel,
          ("/iptv2/manager" + s) == ("/iptv2/manager/" + rel),
          "now=%r was=%r" % ("/iptv2/manager" + s, "/iptv2/manager/" + rel))

# /api/raw is a diagnostic: a query string is its whole point, so it stays legal
s, _ = B.safe_headend_path("/iptv2/GetLiveTV?mac=AA:BB", allow_query=True)
check("N7: /api/raw still allows a real API path with a query string",
      s == "/iptv2/GetLiveTV?mac=AA:BB", "got %r" % s)
s, _ = B.safe_headend_path("/iptv2/../../etc", allow_query=True)
check("N7: /api/raw still refuses to escape the head-end prefix", s is None,
      "got %r" % s)

# ------------------------------------------------- end to end, through Handler
srv, base = serve(B.Handler)
try:
    st, body = get(base + "/proxy?url=" + enc("file://" + canary_m3u8))
    check("E2E: the .m3u8 file:// read that used to answer 200 is now 403",
          st == 403, "status %s" % st)
    check("E2E: no canary bytes in that response", CANARY.encode() not in body,
          "%d bytes" % len(body))

    st, body = get(base + "/proxy?url=" + enc("file://" + canary_txt))
    check("E2E: a plain file:// through /proxy is refused", st == 403,
          "status %s" % st)
    check("E2E: ...and leaks nothing", CANARY.encode() not in body)

    st, body = get(base + "/proxy?url=" + enc("data:text/plain," + CANARY))
    check("E2E: data: URLs are refused", st == 403, "status %s" % st)
    check("E2E: data: payload is not echoed back", CANARY.encode() not in body)

    st, body = get(base + "/stream/play?src=" + enc("file://" + canary_txt))
    check("E2E: /stream/play refuses a file:// source before ffmpeg sees it",
          st == 400, "status %s" % st)
    check("E2E: ...and leaks nothing", CANARY.encode() not in body)

    st, _ = get(base + "/stream/play?src=")
    check("E2E: an empty src is an honest 400, not a 502 from urlopen('')",
          st == 400, "status %s" % st)

    st, _ = get(base + "/api/raw?path=" + enc("../../../../etc/passwd"))
    check("E2E: /api/raw refuses a traversal path", st == 400, "status %s" % st)
    st, _ = get(base + "/api/raw?path=" + enc("@127.0.0.1:1/stolen"))
    check("E2E: /api/raw refuses a leading '@' (userinfo trick)", st == 400,
          "status %s" % st)
    st, body = get(base + "/api/img?path=" + enc("../../../etc/passwd"))
    check("E2E: /api/img answers 404 for a traversal path", st == 404,
          "status %s" % st)
    # a legitimate asset path must reach the head-end, not the gate. The status
    # depends on whether a head-end is up when this test runs, so the assertion
    # is "not refused by us" - smoke.js is what proves the image really loads.
    st, body = get(base + "/api/img?path=" + enc("res/adv/a113.png"))
    check("E2E NO REGRESSION: a real adv image path is not refused by the gate",
          st != 400 and b"blocked" not in body, "status %s" % st)

    st, _ = get(base + "/stream/play?src=" + enc("http://127.0.0.1:1/nope"))
    check("E2E over-reach guard: a legitimate http scheme still reaches the "
          "fetch (502 = refused upstream, not blocked by us)", st == 502,
          "status %s" % st)

    # the legitimate HLS proxy path, unchanged in behaviour
    st, body = get(base + "/proxy?url=" + enc(orig + "/index.m3u8"))
    check("NO REGRESSION: an http(s) playlist still proxies with 200", st == 200,
          "status %s" % st)
    check("NO REGRESSION: its segments are rewritten to /proxy?url=",
          b"/proxy?url=" in body and b"seg0.ts" in body,
          body[:90].decode("utf-8", "replace"))

    st, body = get(base + "/proxy?url=" + enc(orig + "/seg0.ts"))
    check("NO REGRESSION: an http(s) segment still proxies byte-for-byte",
          st == 200 and body == SEG,
          "status %s, %d/%d bytes" % (st, len(body), len(SEG)))
finally:
    srv.shutdown()
    orig_srv.shutdown()

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
