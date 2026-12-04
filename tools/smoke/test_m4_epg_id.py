#!/usr/bin/env python3
"""M4 (round 48) - GetLiveEPG is only ever asked about a head-end channel id.

In the APK the parameter is typed: `private void getEpgInfoData(int p4, boolean
p5)`, called with `((LiveTV) programsList.get(currentPosition)).getId()`. A
non-numeric liveId is therefore something the APK cannot even express.

This port could express it. parse_m3u() gives locally imported channels ids like
"m3u-7", and setupEpg() forwarded item.id verbatim to GetLiveEPG. The building
head-end has no such channel, so the request could never succeed - and the mock
head-end raised an unhandled ValueError on int("m3u-7") and answered 500, which
hid the finding behind a harness traceback for as long as the mock stayed up.

Two independent guards are asserted here:
  * the backend Api.get_live_epg() returns [] for anything that is not a
    positive integer, WITHOUT contacting the head-end at all;
  * the mock's GetLiveEPG route answers an empty guide with HTTP 200 instead of
    crashing, so a stray non-numeric id degrades the way a real head-end would.

The page hides the EPG button for such a channel (windows_app/app/web/app.js,
setupEpg); that half is a regex mirroring the backend's and is covered by the js
harnesses, which assert the button's visibility on real channels.

EPG is metadata shown beside the picture, never part of the stream path, so
nothing here can affect playback - but the assertions below pin that the guard
does not over-reach and swallow the EPG of a genuine head-end channel.

Usage: python3 tools/smoke/test_m4_epg_id.py
"""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "windows_app", "app"))

import iptv_backend as B  # noqa: E402

FAILS = []
PASSES = []


def check(name, ok, detail=""):
    (PASSES if ok else FAILS).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  -> " + detail) if detail else ""))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ---------------------------------------------------------------------------
# 1. the backend guard: spy on api_get so a forwarded call cannot be missed
# ---------------------------------------------------------------------------
calls = []
_real_api_get = B.api_get


def spy(tag, params=None):
    calls.append((tag, params))
    return [{"program": "spy", "playing": True}]


B.api_get = spy
api = B.Api.__new__(B.Api)          # no __init__: the guard must not need state

for bad in ("m3u-7", "m3u-1", "0", "-3", "", "abc", None, 3.9, "  "):
    calls[:] = []
    got = B.Api.get_live_epg(api, bad)
    check("backend skips liveId=%r and returns an empty guide" % (bad,),
          got == [] and calls == [], "returned %r, forwarded %r" % (got, calls))

for good in ("7", 7, "42", 1):
    calls[:] = []
    B.Api.get_live_epg(api, good)
    check("backend still forwards the real head-end id %r" % (good,),
          len(calls) == 1 and calls[0][0] == "GetLiveEPG"
          and int(calls[0][1]["liveId"]) == int(good), repr(calls))

calls[:] = []
B.Api.get_live_epg(api, "7")
check("a forwarded call sends liveId as an int, not a string",
      isinstance(calls[0][1]["liveId"], int), repr(calls[0][1]))
B.api_get = _real_api_get

# ---------------------------------------------------------------------------
# 2. the mock route: it used to raise ValueError and answer 500
# ---------------------------------------------------------------------------
port = free_port()
env = dict(os.environ)
env.update({"MOCK_PORT": str(port), "MOCK_PROTOCOL": "mscore", "MOCK_TSM": "1"})
proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools",
                                                      "mock_iptv_server.py")],
                        env=env, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL)
base = "http://127.0.0.1:%d" % port
up = False
for _ in range(60):
    try:
        urllib.request.urlopen(base + "/iptv2/manager/GetClient?mac=x", timeout=2)
        up = True
        break
    except Exception:
        time.sleep(0.25)

try:
    if not up:
        check("the mock head-end started on port %d" % port, False, "never answered")
    else:
        check("the mock head-end started on port %d" % port, True)

        def epg(lid):
            u = base + "/iptv2/manager/GetLiveEPG?liveId=" + urllib.parse.quote(str(lid))
            try:
                with urllib.request.urlopen(u, timeout=10) as r:
                    return r.status, json.loads(r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as e:
                return e.code, None

        st, body = epg("m3u-7")
        check("mock answers 200 (not 500) for a non-numeric liveId", st == 200,
              "status %s" % st)
        check("mock answers an EMPTY guide for a non-numeric liveId", body == [],
              repr(body)[:120])

        st2, body2 = epg("0")
        check("mock treats liveId=0 as no such channel", st2 == 200 and body2 == [],
              "status %s body %r" % (st2, str(body2)[:60]))

        st3, body3 = epg("1")
        check("mock STILL returns a real guide for a genuine numeric id",
              st3 == 200 and isinstance(body3, list) and len(body3) > 0,
              "status %s, %d programme(s)" % (st3, len(body3 or [])))
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()

print("\n%d passed, %d failed" % (len(PASSES), len(FAILS)))
for f in FAILS:
    print("  FAILED: " + f)
sys.exit(1 if FAILS else 0)
