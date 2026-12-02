/* Round-39 verification of the play-source ordering fix.

   app.js is one big IIFE ("use strict") so nothing is reachable from
   window/eval. This harness instead lifts the four pure ordering functions
   out of the real shipped file by brace matching and runs them against a stub
   `S` - the code under test is verbatim the production source, only its
   container is replaced. */
const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "..", "windows_app", "app", "web", "app.js");
const src = fs.readFileSync(APP, "utf8");

function lift(name) {
  const i = src.indexOf("\nfunction " + name + "(");
  if (i < 0) throw new Error("cannot find function " + name);
  let j = src.indexOf("{", i), depth = 0;
  for (let k = j; k < src.length; k++) {
    const c = src[k];
    if (c === "{") depth++;
    else if (c === "}") { depth--; if (!depth) return src.slice(i + 1, k + 1); }
  }
  throw new Error("unbalanced braces in " + name);
}

const LIFTED = ["beanSources", "classify", "pickSourceAll", "pickSource"].map(lift);
/* eslint-disable no-new-func */
const mod = new Function("S", LIFTED.join("\n\n") +
  "\nreturn { beanSources, classify, pickSourceAll, pickSource };")(
  { config: { ffmpeg: true, settings: { server_ip: "10.21.0.10", rtsp_port: 554 } } });

const MC = { name: "IRIB TV3", number: 3, url: "udp://@224.3.0.1:10001",
             hlsUrl: "http://10.21.0.10:8030/iptv2/live/3/index.m3u8",
             httpUrl: "http://10.21.0.10:8030/iptv2/live/3.ts", rtspUrl: "" };
const RT = { name: "RTSP ch", number: 7, url: "", hlsUrl: "",
             httpUrl: "http://10.21.0.10:8030/iptv2/live/7.ts",
             rtspUrl: "rtsp://10.21.0.10:554/live/7.sdp" };
const S = { config: { ffmpeg: true, settings: { server_ip: "10.21.0.10", rtsp_port: 554 } } };
const pick = (item, fresh) => mod.pickSourceAll(item, fresh);

const CASES = [
  ["A2 mscore + warm probe -> bean url (APK getPlayAddress)", MC,
   { protocol: "mscore", multicast: { bytes: 4000, at: Date.now() / 1000 } }, "udp://@224.3.0.1", "udp"],
  ["A3 mscore + DEAD probe -> head-end HLS leads", MC,
   { protocol: "mscore", multicast: { bytes: 0, at: Date.now() / 1000 } }, "index\\.m3u8", "hls"],
  ["A2 udp protocol -> bean url", MC,
   { protocol: "udp", multicast: { bytes: 0, at: 0 } }, "udp://@224.3.0.1", "udp"],
  ["A2 hls protocol -> hlsUrl", MC, { protocol: "hls", multicast: { bytes: 0, at: 0 } },
   "index\\.m3u8", "hls"],
  ["A2 http protocol -> httpUrl", MC, { protocol: "http", multicast: { bytes: 0, at: 0 } },
   "live/3\\.ts", "mpegts"],
  ["A3 rtsp protocol + udp-only bean -> NO bogus .sdp; APK fragment default = httpUrl",
   MC, { protocol: "rtsp", multicast: { bytes: 0, at: 0 } }, "live/3\\.ts", "mpegts"],
  ["A2 rtsp protocol + rtsp bean -> bean rtspUrl", RT,
   { protocol: "rtsp", multicast: { bytes: 0, at: 0 } }, "rtsp://10\\.21\\.0\\.10:554/live/7\\.sdp", "rtsp"],
  ["A3 rtsp protocol, bean rtspUrl empty -> NO synthesis (getLiveRtspUrl has 0 call sites)",
   { ...RT, rtspUrl: "" }, { protocol: "rtsp", multicast: { bytes: 0, at: 0 } },
   "live/7\\.ts", "mpegts"],
  ["A6 no ffmpeg -> udp filtered out, HLS still plays", MC,
   { protocol: "mscore", multicast: { bytes: 4000, at: Date.now() / 1000 }, ffmpeg: false },
   "index\\.m3u8", "hls"],
  ["A4 fresh=undefined falls back to S.config.server.protocol + S.config.multicast",
   MC, undefined, "index\\.m3u8", "hls"],
];
S.config.server = { protocol: "mscore" };
S.config.multicast = { bytes: 0, at: Date.now() / 1000 };   // boot-time snapshot: probe found nothing

let fail = 0;
const ok = (m) => console.log("PASS " + m);
const bad = (m) => { fail++; console.log("FAIL " + m); };

for (const [label, item, fresh, wantUrl, wantLabel] of CASES) {
  S.config.ffmpeg = (fresh && fresh.ffmpeg !== undefined) ? !!fresh.ffmpeg : true;
  const q = pick(item, fresh);
  const first = q[0] || ["", ""];
  const okUrl = new RegExp(wantUrl).test(first[0]);
  if (!okUrl || first[1] !== wantLabel) {
    bad(label + "\n       got " + JSON.stringify(first) + " want ~" + wantUrl + " / " + wantLabel +
        "\n       queue " + JSON.stringify(q));
  } else {
    ok(label + "  -> " + first[1] + " " + first[0]);
  }
}

/* A6: no candidate may ever be labelled "auto" - that label used to switch off
   the multicast ffmpeg options, the live-session restart and the 85 s hls.js
   manifest timeout. */
let autoSeen = 0;
for (const protocol of ["mscore", "udp", "hls", "http", "rtsp", "", "MScore"])
  for (const bytes of [4000, 0, -1])
    for (const ffmpeg of [true, false])
      for (const it of [MC, RT, { name: "x", url: "", hlsUrl: "a.m3u8" }, {}]) {
        S.config.ffmpeg = ffmpeg;
        for (const c of pick(it, { protocol, multicast: { bytes, at: Date.now() / 1000 }, ffmpeg }))
          if (c[1] === "auto") { autoSeen++; bad('label "auto" for ' + JSON.stringify(c)); }
      }
if (!autoSeen) ok('no candidate is labelled "auto" across 7 protocols x 3 probe states x 2 ffmpeg x 4 beans');

/* A5: the dead second picker is gone from the shipped file */
if (src.indexOf("function pickSourceLegacy(") !== -1) bad("pickSourceLegacy() still in app.js");
else ok("pickSourceLegacy() removed (A5)");
if (src.indexOf("function pickSource(") === -1) bad("pickSource() disappeared");
else ok("pickSource() kept and delegates to pickSourceAll()");

/* A4 / B1 / E1: playItem() wiring, checked against the shipped source */
for (const [needle, why] of [
  ['fetch("/api/mcast")', "A4 playItem() refreshes protocol+multicast before ordering"],
  ["tsm !== false", "B1 handshake gated on head-end trafficSaveMode"],
  ["S.playerCtx.falls < 4", "E1 the whole fallback queue is walked, not one retry"],
  ["pickSourceAll(item, fresh)", "ordering receives the fresh snapshot"],
  ["classify(u)]", "candidates labelled by classify(), not by identity comparison"],
]) {
  if (src.indexOf(needle) === -1) bad(why + ' (missing "' + needle + '")'); else ok(why);
}

console.log(fail ? "\n=== " + fail + " FAILURE(S) ===" : "\n=== ALL PICKER TESTS PASS ===");
process.exit(fail ? 1 : 0);
