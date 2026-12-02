#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1 (round 46) - backend half: ONE external player, never several.

Field report: "sometimes several VLC windows open for no reason". The page has
four hand-off sites and eight triggers that reach showPlayerError(), so the UI
asks for VLC several times for one channel. play_with_vlc() used to Popen on
every call with no record of the process it started, so each request became one
more window on the resident's screen.

This test drives the real function with a fake vlc.exe (a script that ignores
its arguments and stays alive, which is what a playing VLC looks like) and
counts the ACTUAL Popen calls, because that count is exactly the number of
windows the resident sees:

  1. five rapid requests for the same url spawn ONE process; the repeats answer
     ok=True with reused=True so no caller's success path changes
  2. a request for a DIFFERENT channel replaces the player instead of adding
     one: still exactly one alive
  3. force=True is an explicit replay and does replace it
  4. a request after the respawn window replaces the still-alive player
  5. vlc_stop() closes our player and is honest when there is none
  6. the udp sourceless-group normalisation the APK uses survives the change

Run:  python3 tools/smoke/test_p1_vlc_dedupe.py
"""
import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _find(rels):
    """Locate a file in BOTH layouts this harness ships in (repository and
    source bundle), so a reviewer who unzips the bundle can run this as-is."""
    tried = []
    d = HERE
    for _ in range(5):
        for rel in rels:
            c = os.path.join(d, *rel)
            tried.append(c)
            if os.path.isfile(c):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    raise SystemExit("cannot find iptv_backend.py; looked in:\n  %s"
                     % "\n  ".join(tried))


BACKEND = _find([("windows_app", "app", "iptv_backend.py"),
                 ("app", "iptv_backend.py")])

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


class PopenSpy:
    """Counts real Popen calls; everything else delegates to subprocess."""

    def __init__(self, real):
        self._real = real
        self.argv = []          # one entry per window the resident would see

    def Popen(self, *a, **k):
        p = self._real.Popen(*a, **k)
        self.argv.append(list(a[0]) if a else [])
        return p

    def __getattr__(self, n):
        return getattr(self._real, n)


def load_backend():
    os.environ.setdefault("IPTV_SWEEP", "0")
    os.environ.setdefault("IPTV_VLC_FETCH", "0")
    os.environ.setdefault("IPTV_FFMPEG_FETCH", "0")
    spec = importlib.util.spec_from_file_location("iptv_backend_p1", BACKEND)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["iptv_backend_p1"] = mod
    spec.loader.exec_module(mod)
    return mod


def main():
    mod = load_backend()

    # a "vlc.exe" that ignores --play-and-exit and stays up, like a real player
    tmp = tempfile.mkdtemp(prefix="p1vlc")
    fake = os.path.join(tmp, "vlc.exe")
    with open(fake, "w") as f:
        f.write("#!/bin/sh\nexec sleep 120\n")
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    mod.find_vlc = lambda: fake
    spy = PopenSpy(subprocess)
    mod.subprocess = spy

    A = "udp://224.3.0.3:10003"
    B = "udp://224.3.0.2:10002"

    print("\n--- 1. five rapid requests for ONE channel ---")
    rs = [mod.play_with_vlc(A, "العالم") for _ in range(5)]
    check("first request spawns a player", rs[0].get("ok") and rs[0].get("spawned") is True,
          rs[0])
    check("requests 2-5 are no-ops that still answer ok",
          all(r.get("ok") is True and r.get("reused") is True
              and r.get("reason") == "already_playing" for r in rs[1:]),
          [r.get("reason") for r in rs[1:]])
    check("exactly ONE process was started for five requests",
          len(spy.argv) == 1, "spawned %d: %s" % (len(spy.argv), spy.argv))
    first = mod.VLC_PROC
    check("the owned player is alive", first is not None and first.poll() is None)

    print("\n--- 2. zapping to a DIFFERENT channel replaces, never adds ---")
    r = mod.play_with_vlc(B, "Multicast Test")
    check("the new channel spawns a player", r.get("ok") and r.get("spawned") is True, r)
    check("two processes were started in total", len(spy.argv) == 2, spy.argv)
    check("the FIRST player was terminated", first.poll() is not None,
          "poll()=%s" % first.poll())
    check("exactly ONE player is alive now",
          mod.VLC_PROC is not None and mod.VLC_PROC.poll() is None
          and mod.VLC_PROC is not first)
    # VLC_URL holds the NORMALISED form because the sourceless-group rewrite
    # runs before the dedupe. That ordering is load-bearing: had the raw url
    # been stored, "udp://224.3.0.2:10002" and "udp://@224.3.0.2:10002" would
    # compare unequal and open two windows for the same channel.
    check("the player tracks the current channel (normalised)",
          mod.VLC_URL == "udp://@224.3.0.2:10002", mod.VLC_URL)
    n = len(spy.argv)
    r = mod.play_with_vlc("udp://@224.3.0.2:10002", "Multicast Test")
    check("both spellings of one group dedupe to the same player",
          r.get("reused") is True and len(spy.argv) == n, r)

    print("\n--- 3. force=True is an explicit replay ---")
    cur = mod.VLC_PROC
    n = len(spy.argv)
    r = mod.play_with_vlc(B, "Multicast Test", force=True)
    check("force spawns a replacement", r.get("ok") and r.get("spawned") is True, r)
    check("the forced replay terminated the previous player", cur.poll() is not None)
    check("one more process, still one alive",
          len(spy.argv) == n + 1 and mod.VLC_PROC.poll() is None)

    print("\n--- 4. the same url AFTER the respawn window replaces it ---")
    check("the respawn window is short enough not to feel stuck",
          0 < mod.VLC_RESPAWN_SECS <= 15, mod.VLC_RESPAWN_SECS)
    saved = mod.VLC_RESPAWN_SECS
    mod.VLC_RESPAWN_SECS = 0.0            # simulate the window having expired
    try:
        cur = mod.VLC_PROC
        n = len(spy.argv)
        r = mod.play_with_vlc(B, "Multicast Test")
        check("an aged player is replaced rather than duplicated",
              r.get("ok") and r.get("spawned") is True, r)
        check("the aged player was terminated", cur.poll() is not None)
        check("still exactly one alive", len(spy.argv) == n + 1
              and mod.VLC_PROC.poll() is None)
    finally:
        mod.VLC_RESPAWN_SECS = saved

    print("\n--- 5. vlc_stop() ---")
    cur = mod.VLC_PROC
    r = mod.vlc_stop("test")
    check("stopping our player reports ok", r.get("ok") is True, r)
    cur.wait(timeout=6)
    check("the player really exited", cur.poll() is not None, cur.poll())
    check("ownership is released", mod.VLC_PROC is None and mod.VLC_URL == "")
    r = mod.vlc_stop("again")
    check("stopping with nothing owned is honest, not an error",
          r.get("ok") is False and r.get("reason") == "not_running", r)

    print("\n--- 6. regressions around the edit ---")
    n = len(spy.argv)
    r = mod.play_with_vlc(A, "x")
    check("a fresh request after stop spawns again", r.get("ok") and len(spy.argv) == n + 1)
    argv = spy.argv[-1]
    joined = " ".join(argv)
    check("the APK's sourceless-group form is preserved (udp://@group:port)",
          "://@224.3.0.3:10003" in joined, joined)
    check("no option VLC 3.0 rejects is passed (--no-autoupdate killed it in the field)",
          "--no-autoupdate" not in joined and "--miface-addr" not in joined, joined)
    check("--play-and-exit is still passed", "--play-and-exit" in argv, argv)
    mod.vlc_stop("cleanup")

    r = mod.play_with_vlc("", "empty")
    check("an empty url never spawns", r.get("ok") is False and len(spy.argv) == n + 1, r)
    mod.find_vlc = lambda: None
    # Round 47: a missing VLC now also starts the self-heal, so ensure_vlc() is
    # spied here - the real one would begin downloading a 121 MB portable VLC in
    # the middle of a unit test whenever IPTV_VLC_FETCH is not 0.
    seen = []
    real_ensure = mod.ensure_vlc
    mod.ensure_vlc = lambda reason="": (seen.append(reason), {"running": True})[1]
    try:
        r = mod.play_with_vlc(A, "no vlc")
        check("a missing VLC reports not_installed without spawning",
              r.get("ok") is False and r.get("reason") == "not_installed"
              and r.get("installed") is False, r)
        check("a missing VLC starts the self-heal and reports its state",
              len(seen) == 1 and (r.get("vlc_fetch") or {}).get("running") is True,
              "seen=%r r=%r" % (seen, r))
        del seen[:]
        r = mod.play_with_vlc("", "empty url, no vlc")
        check("an empty url does not trigger a 121 MB download",
              r.get("ok") is False and not seen and "vlc_fetch" not in r, r)
    finally:
        mod.ensure_vlc = real_ensure

    print("\n%s" % ("=" * 62))
    print("PASS %d   FAIL %d" % (PASS, FAIL))
    if FAIL:
        for f in FAILED:
            print("  failed: %s" % f)
        return 1
    print("P1 backend: one external player, however often the page asks.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        time.sleep(0)
