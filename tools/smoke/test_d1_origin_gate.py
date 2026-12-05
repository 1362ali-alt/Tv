#!/usr/bin/env python3
"""External review item د‑۱ (round 50) - the local API granted cross-origin writes.

The listener is loopback-only (IPTV_HOST defaults to 127.0.0.1 and
install/launch.ps1:330 pins it), which keeps the LAN out but not the browser on
the same machine - and on a hotel box that browser belongs to a guest and is
pointed at the open internet. Two things turned "any page can reach
127.0.0.1:8787" into "any page can reconfigure the box":

  * do_OPTIONS answered EVERY preflight with `Access-Control-Allow-Origin: *`
    and `Access-Control-Allow-Headers: *`. That is a grant: it is what let a
    cross-origin page POST `application/json` here at all.
  * do_POST ran `json.loads(body)` whatever the Content-Type, so even a "simple"
    text/plain POST - which needs no preflight - reached every state-changing
    route, /api/settings included.

Reading responses was already impossible (`_send()` sets no
Access-Control-Allow-Origin), so only the write half was open - and the write
half is the one that can move the box to a rogue head-end, i.e. take the picture
away and replace it.

The rule now applied is the narrow one this deployment can prove: the page is
served by this same listener, the launcher opens it as http://127.0.0.1:<port>/
in Edge --app mode, so a real request either has no Origin (same-origin GET, a
media element, VLC, PowerShell's Invoke-LocalApi, curl) or a loopback one. An
Origin whose host equals the Host we were reached by is also accepted, so a
proxied or previewed deployment keeps working.

Both directions are asserted, because a gate that quietly breaks playback is
worse than the hole it closes: the hostile Origin is refused on GET, POST and
OPTIONS, while the media path (/proxy, /stream/play) and the ordinary API keep
answering with no Origin header at all - exactly what a <video> element, VLC or
hls.js sends.

Usage: python3 tools/smoke/test_d1_origin_gate.py
"""
import functools
import http.client
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import urllib.parse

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


# ---- a media origin, so "the picture still works" is measurable --------------
media = tempfile.mkdtemp(prefix="d1media-")
SEG = b"\x47" + os.urandom(187) * 8
open(os.path.join(media, "seg0.ts"), "wb").write(SEG)
open(os.path.join(media, "index.m3u8"), "w").write(
    "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n")


class _Origin(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve(handler):
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    srv.allow_reuse_address = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


origin_srv, origin_port = serve(functools.partial(_Origin, directory=media))
api_srv, api_port = serve(B.Handler)
enc = lambda u: urllib.parse.quote(u, safe="")  # noqa: E731


def req(method, path, headers=None, body=None):
    """A real request to the real Handler, with whatever headers we choose."""
    c = http.client.HTTPConnection("127.0.0.1", api_port, timeout=25)
    try:
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        data = r.read()
        return r.status, dict(r.getheaders()), data
    finally:
        c.close()


MEDIA = "http://127.0.0.1:%d/seg0.ts" % origin_port
PLAYLIST = "http://127.0.0.1:%d/index.m3u8" % origin_port

try:
    # ------------------------------------------------------------------
    # 1. HOSTILE: a cross-origin page must not reach anything
    # ------------------------------------------------------------------
    EVIL = {"Origin": "http://evil.example", "Host": "127.0.0.1:%d" % api_port}
    st, hd, body = req("GET", "/api/build", EVIL)
    check("د‑۱: a cross-origin GET is refused (403)", st == 403,
          "%s %r" % (st, body[:80]))
    check("د‑۱: and the refusal names the Origin, so a field log explains itself",
          b"evil.example" in body, body[:120].decode("utf-8", "replace"))

    st, hd, body = req("POST", "/api/settings",
                       dict(EVIL, **{"Content-Type": "application/json"}),
                       json.dumps({"server_ip": "10.9.9.9"}).encode())
    check("د‌-۱: a cross-origin JSON POST to /api/settings is refused - this is "
          "the preflight the wildcard CORS used to grant", st == 403,
          "%s %r" % (st, body[:80]))

    st, hd, body = req("POST", "/api/settings",
                       dict(EVIL, **{"Content-Type": "text/plain"}),
                       json.dumps({"server_ip": "10.9.9.9"}).encode())
    check("د‌-۱: and so is the 'simple' text/plain POST that needs no preflight "
          "at all (do_POST parses the body whatever the Content-Type)",
          st == 403, "%s" % st)

    st, hd, body = req("OPTIONS", "/api/settings", EVIL)
    check("د‑۱: a cross-origin preflight is refused", st == 403, "%s" % st)

    st, hd, body = req("GET", "/api/build", {"Origin": "null",
                                             "Host": "127.0.0.1:%d" % api_port})
    check("د‑۱: Origin: null is refused - any website can produce it from a "
          "sandboxed iframe, and nothing here is ever a file:// page",
          st == 403, "%s %r" % (st, body[:60]))

    st, hd, body = req("GET", "/api/build",
                       {"Origin": "http://127.0.0.1.evil.example",
                        "Host": "127.0.0.1:%d" % api_port})
    check("د‑۱: a lookalike host is not mistaken for loopback", st == 403, "%s" % st)

    # the setting must really be untouched, not merely answered with a 403
    st, hd, body = req("GET", "/api/build", {})
    check("د‑۱: the refused POSTs changed nothing - the head-end address is "
          "still the configured one",
          B.SETTINGS.get("server_ip") != "10.9.9.9",
          "server_ip=%r" % B.SETTINGS.get("server_ip"))

    # ------------------------------------------------------------------
    # 2. LEGITIMATE: our own page, and every non-browser client
    # ------------------------------------------------------------------
    st, hd, body = req("GET", "/api/build", {"Host": "127.0.0.1:%d" % api_port})
    check("د‑۱: a request with NO Origin still works (a media element, VLC, "
          "PowerShell's Invoke-LocalApi, curl, and every same-origin GET)",
          st == 200, "%s" % st)

    st, hd, body = req("GET", "/api/build",
                       {"Origin": "http://127.0.0.1:%d" % api_port,
                        "Host": "127.0.0.1:%d" % api_port})
    check("د‑۱: our own page's loopback Origin is accepted", st == 200, "%s" % st)

    for org in ("http://localhost:%d" % api_port, "http://[::1]:%d" % api_port):
        st, hd, body = req("GET", "/api/build", {"Origin": org,
                                                 "Host": "127.0.0.1:%d" % api_port})
        check("د‑۱: %s is accepted as loopback" % org.split("//")[1],
              st == 200, "%s" % st)

    st, hd, body = req("GET", "/api/build",
                       {"Origin": "https://8787-preview.example",
                        "Host": "8787-preview.example"})
    check("د‑۱: an Origin equal to the Host we were reached by is accepted, so a "
          "reverse-proxied or previewed deployment keeps working", st == 200, "%s" % st)

    st, hd, body = req("OPTIONS", "/api/settings", {})
    check("د‑۱: a same-origin OPTIONS still answers 204 with Allow",
          st == 204 and "GET" in (hd.get("Allow") or ""),
          "%s Allow=%r" % (st, hd.get("Allow")))

    # ------------------------------------------------------------------
    # 3. no response may grant CORS to anybody, ever
    # ------------------------------------------------------------------
    leaky = []
    for m, p, h in (("GET", "/api/build", {}),
                    ("GET", "/api/build", {"Origin": "http://evil.example"}),
                    ("OPTIONS", "/api/settings", {}),
                    ("GET", "/proxy?url=" + enc(MEDIA), {}),
                    ("POST", "/api/nothing-here", {"Content-Type": "text/plain"})):
        st, hd, body = req(m, p, h)
        for k, v in hd.items():
            if k.lower().startswith("access-control-allow"):
                leaky.append("%s %s -> %s: %s" % (m, p, k, v))
    check("د‑۱: no response anywhere carries an Access-Control-Allow-* header "
          "(the wildcard grant is gone, not just narrowed)", not leaky,
          "; ".join(leaky))

    # ------------------------------------------------------------------
    # 4. THE PICTURE: playback must be untouched by the gate
    # ------------------------------------------------------------------
    st, hd, body = req("GET", "/proxy?url=" + enc(MEDIA), {})
    check("د‑۱: a media segment through /proxy still returns the real bytes with "
          "no Origin header (what a <video> element and hls.js send)",
          st == 200 and body == SEG, "%s %d/%d bytes" % (st, len(body), len(SEG)))

    st, hd, body = req("GET", "/proxy?url=" + enc(MEDIA),
                       {"Origin": "http://127.0.0.1:%d" % api_port,
                        "Host": "127.0.0.1:%d" % api_port})
    check("د‑۱: and still plays for our own page's loopback Origin",
          st == 200 and body == SEG, "%s %d bytes" % (st, len(body)))

    st, hd, body = req("GET", "/proxy?url=" + enc(PLAYLIST), {})
    check("د‑۱: an HLS playlist is still rewritten for the player",
          st == 200 and b"/proxy?url=" in body, body[:60].decode("utf-8", "replace"))

    st, hd, body = req("GET", "/stream/play?src=" + enc(PLAYLIST), {})
    check("د‑۱: /stream/play is still reachable without an Origin (hls.js never "
          "sends one same-origin)", st != 403, "%s" % st)

    st, hd, body = req("GET", "/web/app.js", {})
    check("د‑۱: the page itself is still served", st == 200 and len(body) > 10000,
          "%s %d bytes" % (st, len(body)))

    st, hd, body = req("GET", "/proxy?url=" + enc("file:///etc/passwd"), {})
    check("د‑۱: round 49's N1 scheme gate is unaffected by this one (file:// "
          "still 403)", st == 403, "%s" % st)
finally:
    api_srv.shutdown()
    origin_srv.shutdown()

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
