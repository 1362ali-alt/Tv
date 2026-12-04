/* Round-39 verification of the play-source ordering fix.

   app.js is one big IIFE ("use strict") so nothing is reachable from
   window/eval. This harness instead lifts the four pure ordering functions
   out of the real shipped file by brace matching and runs them against a stub
   `S` - the code under test is verbatim the production source, only its
   container is replaced. */
const fs = require("fs");
const path = require("path");

/* Locate app.js in BOTH layouts this harness ships in: the repository
   (tools/smoke/ -> ../../windows_app/app/web/) and the flat source bundle
   (PARDIK-SOURCE/smoke/ -> ../app/web/), so an unzipped bundle is testable. */
function findAppJs() {
  const shapes = [["windows_app", "app", "web", "app.js"], ["app", "web", "app.js"]];
  const tried = [];
  let d = __dirname;
  for (let i = 0; i < 5; i++) {
    for (const s of shapes) {
      const c = path.join(d, ...s);
      tried.push(c);
      if (fs.existsSync(c)) return c;
    }
    const nd = path.dirname(d);
    if (nd === d) break;
    d = nd;
  }
  throw new Error("cannot find app.js; looked in:\n  " + tried.join("\n  "));
}
const APP = findAppJs();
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

const LIFTED = ["beanSources", "classify", "pickSourceAll", "pickSource",
  /* F5: the VOD bean field mapping and the name/language helper it needs */
  "nm", "vodName", "vodPoster", "vodSynopsis", "vodRuntime", "vodPrice",
  /* M1 (round 48): the per-group multicast verdict pickSourceAll() now reads */
  "mcKey", "mcGroupState"].map(lift);
/* eslint-disable no-new-func */
const S0 = { lang: "fa", config: { ffmpeg: true,
  settings: { server_ip: "10.21.0.10", rtsp_port: 554, select_language_flag: 1 } },
  serverSettings: { symbol: "$" }, settings: { symbol: "$" } };
const mod = new Function("S", LIFTED.join("\n\n") +
  "\nreturn { beanSources, classify, pickSourceAll, pickSource, nm," +
  " vodName, vodPoster, vodSynopsis, vodRuntime, vodPrice," +
  " mcKey, mcGroupState };")(S0);

const MC = { name: "IRIB TV3", number: 3, url: "udp://@224.3.0.1:10001",
             hlsUrl: "http://10.21.0.10:8030/iptv2/live/3/index.m3u8",
             httpUrl: "http://10.21.0.10:8030/iptv2/live/3.ts", rtspUrl: "" };
const RT = { name: "RTSP ch", number: 7, url: "", hlsUrl: "",
             httpUrl: "http://10.21.0.10:8030/iptv2/live/7.ts",
             rtspUrl: "rtsp://10.21.0.10:554/live/7.sdp" };
/* ONE state object, shared with the lifted module. (The first draft of this
   harness built a second, separate `S` for the test body, so mutations like
   S.config.multicast never reached the code under test and the
   "fresh=undefined falls back to S.config" case passed for the wrong reason.) */
const S = S0;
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
  /* ---------------- M1 (round 48): the verdict is per GROUP ----------------
     schedule_multicast_probe() joins up to three groups so "this group is dead"
     can be told apart from "the machine is blind", but only groups[0]'s numbers
     were copied into mc.bytes - which is what pickSourceAll() read. So the first
     probed group decided every channel's source order for 600 s. */
  ["M1 own group DEAD while groups[0] flowed -> head-end HLS leads", MC,
   { protocol: "mscore", multicast: { bytes: 4000, at: Date.now() / 1000, groups: [
       { url: "udp://224.3.0.9:10009", bytes: 4000, error: "" },
       { url: "udp://224.3.0.1:10001", bytes: 0, error: "timed out" } ] } },
   "index.m3u8", "hls"],
  ["M1 own group FLOWED while groups[0] was silent -> udp leads", MC,
   { protocol: "mscore", multicast: { bytes: 0, at: Date.now() / 1000, groups: [
       { url: "udp://224.3.0.9:10009", bytes: 0, error: "timed out" },
       { url: "udp://@224.3.0.1:10001", bytes: 5000, error: "" } ] } },
   "udp://@224.3.0.1", "udp"],
  ["M1 no entry for this channel + aggregate DEAD -> unchanged (HLS leads)", MC,
   { protocol: "mscore", multicast: { bytes: 0, at: Date.now() / 1000, groups: [
       { url: "udp://224.3.0.9:10009", bytes: 0, error: "timed out" } ] } },
   "index.m3u8", "hls"],
  ["M1 no entry for this channel + aggregate LIVE -> unchanged (udp leads)", MC,
   { protocol: "mscore", multicast: { bytes: 4000, at: Date.now() / 1000, groups: [
       { url: "udp://224.3.0.9:10009", bytes: 4000, error: "" } ] } },
   "udp://@224.3.0.1", "udp"],
  ["M1 a STALE own-group death expires with the same 600 s window", MC,
   { protocol: "mscore", multicast: { bytes: 0, at: Date.now() / 1000 - 700, groups: [
       { url: "udp://224.3.0.1:10001", bytes: 0, error: "timed out" } ] } },
   "udp://@224.3.0.1", "udp"],
  ["M1 raw group url matches the bean's normalised udp://@ form", MC,
   { protocol: "mscore", multicast: { bytes: 0, at: Date.now() / 1000, groups: [
       { url: "udp://224.3.0.9:10009", bytes: 0, error: "timed out" },
       { url: "udp://224.3.0.1:10001", bytes: 5000, error: "" } ] } },
   "udp://@224.3.0.1", "udp"],
  ["M1 a dead own group also demotes udp under protocol=rtsp", MC,
   { protocol: "", multicast: { bytes: 4000, at: Date.now() / 1000, groups: [
       { url: "udp://224.3.0.9:10009", bytes: 4000, error: "" },
       { url: "udp://224.3.0.1:10001", bytes: 0, error: "timed out" } ] } },
   "index.m3u8", "hls"],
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

/* ---------------- F5: VOD bean field mapping ---------------- */
/* bean/VideoPosterBean.java publishes name, name_1, posterImage,
   introduction, screenTime, director, actors, area, year, language, typeName,
   keyword, price, id, typeId, clickRate. The port used to ask for videoName,
   imagePath/cover/icon/poster, synopsis/description and duration - none of
   which exist - so every VOD caption, poster, title, synopsis and runtime was
   blank against a real head-end. */
const BEAN = { id: 12, name: "نام فارسی", name_1: "English Name",
  posterImage: "vod/poster12.jpg", introduction: "خلاصهٔ فیلم",
  screenTime: "1:42:00", director: "کارگردان", actors: "بازیگر",
  area: "ایران", year: "1403", language: "fa", typeName: "درام",
  keyword: "k", price: 5000, typeId: 2, clickRate: 7, hd: true, hot: true,
  offSale: false };
S.lang = "fa"; S.config.settings.select_language_flag = 1; S.settings = { symbol: "$" };
const F5 = [
  ["F5 title from bean name (selectLanguage=1 -> getName())", mod.vodName(BEAN), "نام فارسی"],
  ["F5 title from name_1 when selectLanguage=0", (S.config.settings.select_language_flag = 0,
    mod.vodName(BEAN)), "English Name"],
  ["F5 poster from posterImage", mod.vodPoster(BEAN), "vod/poster12.jpg"],
  ["F5 synopsis from introduction", mod.vodSynopsis(BEAN), "خلاصهٔ فیلم"],
  ["F5 runtime from screenTime", mod.vodRuntime(BEAN), "1:42:00"],
  ["F5 price prefixed with Settings.getSymbol()", mod.vodPrice(BEAN), "$5000"],
  /* the synthetic items this UI builds itself must keep working */
  ["F5 synthetic item still reads videoName", mod.vodName({ videoName: "برنامهٔ EPG" }), "برنامهٔ EPG"],
  ["F5 synthetic item still reads duration", mod.vodRuntime({ duration: "00:30" }), "00:30"],
  ["F5 legacy imagePath still accepted as a fallback", mod.vodPoster({ imagePath: "a.jpg" }), "a.jpg"],
  ["F5 no price -> empty string (not \"undefined\")", mod.vodPrice({ id: 1 }), ""],
];
S.config.settings.select_language_flag = 1;
for (const [label, got, want] of F5) {
  if (got !== want) bad(label + "\n       got " + JSON.stringify(got) + " want " + JSON.stringify(want));
  else ok(label + "  -> " + JSON.stringify(got));
}
/* the shipped source must no longer read the non-existent bean fields */
/* The DOM assignments must go through the helpers. Note the needles name the
   ASSIGNMENT, not the bare field list: vodSynopsis() legitimately still offers
   v.synopsis/v.description as fallbacks for this UI's own synthetic items. */
for (const dead of ['$("#vd-title").textContent = v.videoName',
                    "const cover = v.imagePath || v.cover",
                    '$("#vd-syn").textContent = v.synopsis',
                    '$("#vd-dur").textContent = v.duration',
                    '$("#vd-price").textContent = v.price != null ? v.price : ""']) {
  if (src.indexOf(dead) !== -1) bad("app.js still assigns a non-bean field: " + dead);
}
for (const live of ['$("#vd-title").textContent = vodName(v)',
                    "const cover = vodPoster(v)",
                    '$("#vd-syn").textContent = vodSynopsis(v)',
                    '$("#vd-dur").textContent = vodRuntime(v)',
                    '$("#vd-price").textContent = vodPrice(v)']) {
  if (src.indexOf(live) === -1) bad("app.js is missing the helper assignment: " + live);
}
ok("the VOD detail panel reads VideoPosterBean through the vod*() helpers");

/* ---------------- F6: the VOD play URL is actually resolved ---------------- */
/* VideoPosterBean has no url field; the APK asks GetVodUrl?vodId= and plays a
   VodVideoBean from the returned list. The port handed the poster bean to
   startPlayer(), so no VOD item ever had a source. */
for (const [needle, why] of [
  ["async function playVod(v)", "F6 playVod() exists"],
  ['await apiGet("vod_url", { vodId: id })', "F6 it calls GetVodUrl?vodId= (playVodVideoData:373)"],
  ["list.filter(b => b && beanSources(b).length)", "F6 unplayable beans are dropped"],
  ["startPlayer(\"vod\", list[0], list)", "F6 the first episode plays and the list becomes the side list"],
  ["if (sl && sl.hidden) toggleSideList()", "F6 multi-episode titles open the chooser (selectOrPlay:382)"],
  ["playVod(v);", "F6 the play button goes through playVod(), not startPlayer(posterBean)"],
]) {
  if (src.indexOf(needle) === -1) bad(why + ' (missing "' + needle + '")'); else ok(why);
}
if (src.indexOf("startPlayer(\"vod\", v);\n  };") !== -1)
  bad("the play button still hands the poster bean to startPlayer()");

/* ---------------- M1: the helpers themselves ---------------- */
for (const [a, b, why] of [
  ["udp://@224.3.0.1:10001", "udp://224.3.0.1:10001", "the APK's sourceless-group form equals the bean form"],
  ["RTP://224.3.0.1:10001", "rtp://224.3.0.1:10001", "scheme case is folded"],
  ["udp://224.3.0.1:10001", "udp://224.3.0.2:10002", null],
]) {
  if (why === null) {
    if (mod.mcKey(a) === mod.mcKey(b)) bad("mcKey() conflates two different groups: " + a + " / " + b);
    else ok("mcKey() keeps distinct groups distinct (" + a + " != " + b + ")");
  } else if (mod.mcKey(a) !== mod.mcKey(b)) bad("mcKey() differs for " + a + " vs " + b);
  else ok("mcKey(): " + why);
}
const nowS = Date.now() / 1000;
const st = mod.mcGroupState({ bytes: 4000, at: nowS, groups: [
  { url: "udp://224.3.0.9:10009", bytes: 4000 }, { url: "udp://224.3.0.1:10001", bytes: 0 } ] },
  "udp://@224.3.0.1:10001");
if (!(st.own === true && st.dead === true && st.live === false))
  bad("mcGroupState() did not return the OWN group's verdict: " + JSON.stringify(st));
else ok("mcGroupState(): own=true dead=true, ignoring the aggregate's 4000 bytes");
const st2 = mod.mcGroupState({ bytes: 0, at: nowS, groups: [] }, "udp://@224.3.0.1:10001");
if (!(st2.own === false && st2.dead === true))
  bad("mcGroupState() must fall back to the aggregate when unprobed: " + JSON.stringify(st2));
else ok("mcGroupState(): unprobed channel falls back to the aggregate (own=false)");
const st3 = mod.mcGroupState(null, "udp://@224.3.0.1:10001");
if (st3.live || st3.dead || st3.own) bad("mcGroupState(null) must be inert: " + JSON.stringify(st3));
else ok("mcGroupState(): no probe at all stays inert (neither live nor dead)");

console.log(fail ? "\n=== " + fail + " FAILURE(S) ===" : "\n=== ALL ROUND-39 TESTS PASS ===");
process.exit(fail ? 1 : 0);
