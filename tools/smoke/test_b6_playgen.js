/* External review items ب‌-۶ and ب‌-۷ (round 50).

   ب‌-۶: playItem() awaits three times - the /api/mcast race, mscoreActivate()
   (the field head-end runs protocol=mscore) and the forced vlcHandoff() - and
   only afterwards destroys S.hls, re-shows the spinner and assigns video.src.
   Two zaps inside one of those windows ran both invocations to completion and
   the OLDER one finished last, so the guest pressed one channel and got the
   previous one. A monotonic generation token now aborts any invocation that is
   no longer the newest. The newest can never abort itself, which is the
   property that keeps this from costing a picture.

   ب‌-۷: stopVideo() reported name="" on every call, including the two that do
   not mean "the guest left" (playItem re-arming, playAd's pre-roll). A zap
   therefore sent two fire-and-forget POSTs, "" then "<channel>", with nothing
   ordering them - arrive in the other order and the panel shows an empty "now
   playing" for a box that is playing.

   Same harness idiom as test_picker.js: app.js is one big IIFE, so the functions
   under test are lifted verbatim out of the shipped file by brace matching and
   run against stubs. Nothing here is a copy of the production logic. */
const fs = require("fs");
const path = require("path");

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

let fail = 0, pass = 0;
function ok(m) { pass++; console.log("PASS " + m); }
function bad(m, d) { fail++; console.log("FAIL " + m + (d ? "  -> " + d : "")); }
function check(m, cond, d) { if (cond) ok(m); else bad(m, d); }

/* ------------------------------------------------------------------------ */
/* the lifted functions, wired to recording stubs                            */
/* ------------------------------------------------------------------------ */
const POSTS = [];
const EXTERNAL = [];
const SEEN = {};
function $(id) {
  if (!SEEN[id]) {
    SEEN[id] = {
      id: id, style: { display: "" }, hidden: false, textContent: "",
      calls: [],
      pause() { this.calls.push("pause"); },
      load() { this.calls.push("load"); },
      removeAttribute(a) { this.calls.push("removeAttribute:" + a); }
    };
  }
  return SEEN[id];
}
function apiPost(url, body) { POSTS.push({ url: url, body: body }); return Promise.resolve({}); }
function stopExternalPlayer(why) { EXTERNAL.push(why); }

const S = { curPlaying: null, _playW: 0, _stallW: 0, hls: null, _playGen: 0 };
/* eslint-disable no-new-func */
const mod = new Function("S", "$", "apiPost", "stopExternalPlayer",
  [lift("playStale"), lift("reportPlaying"), lift("stopVideo")].join("\n\n") +
  "\nreturn { playStale, reportPlaying, stopVideo };")(
  S, $, apiPost, stopExternalPlayer);

/* ------------------------------------------------------------------------ */
/* 1. the generation token itself                                            */
/* ------------------------------------------------------------------------ */
function nextGen() { return (S._playGen = (S._playGen || 0) + 1); }  // playItem's 1st line
S._playGen = 0;
const g1 = nextGen();
check("ب‌-۶: the newest invocation is never stale to itself - the property that " +
      "keeps this fix from costing a picture", mod.playStale(g1) === false,
  "gen=" + g1 + " S._playGen=" + S._playGen);
const g2 = nextGen();
check("ب‌-۶: an older invocation IS stale once a newer one starts",
  mod.playStale(g1) === true && mod.playStale(g2) === false,
  "g1=" + g1 + " g2=" + g2);
const g3 = nextGen();
check("ب‌-۶: the counter is monotonic, so a third zap supersedes both",
  g3 > g2 && g2 > g1 && mod.playStale(g1) && mod.playStale(g2) && !mod.playStale(g3),
  [g1, g2, g3].join(","));
check("ب‌-۶: the token survives an uninitialised S (a fresh page load)",
  (function () { const s = { _playGen: undefined };
    const g = (s._playGen = (s._playGen || 0) + 1); return g === 1; })());

/* ------------------------------------------------------------------------ */
/* 2. reportPlaying / stopVideo - ب‌-۷                                        */
/* ------------------------------------------------------------------------ */
function reset() { POSTS.length = 0; EXTERNAL.length = 0; S.curPlaying = null;
  S.hls = { destroyed: 0, destroy() { this.destroyed++; } };
  $("#video").calls.length = 0; }

reset();
mod.reportPlaying("شبکه یک");
check("reportPlaying posts the channel name once", POSTS.length === 1 &&
      POSTS[0].body.name === "شبکه یک", JSON.stringify(POSTS));
mod.reportPlaying("شبکه یک");
check("reportPlaying de-dupes a repeat (unchanged behaviour)", POSTS.length === 1,
  JSON.stringify(POSTS));

reset();
mod.reportPlaying("العالم");
const hlsBefore = S.hls;
mod.stopVideo(false);                       // playItem re-arming / playAd
check("ب‌-۷: a re-arm (hideScreen===false) no longer posts an empty name - this " +
      "is the POST that could overtake the real one", POSTS.length === 1 &&
      POSTS[0].body.name === "العالم", JSON.stringify(POSTS));
check("ب‌-۷: ...but it still tears the player down: hls.js destroyed",
  hlsBefore.destroyed === 1 && S.hls === null, "destroyed=" + hlsBefore.destroyed);
check("ب‌-۷: ...and the video element is still reset (pause/removeAttribute/load)",
  ["pause", "removeAttribute:src", "load"].every(c => $("#video").calls.includes(c)),
  $("#video").calls.join(","));
check("ب‌-۷: P1 preserved - a re-arm must NOT close the external player",
  EXTERNAL.length === 0, JSON.stringify(EXTERNAL));

reset();
mod.reportPlaying("تی‌آر‌تی ورلد");
mod.stopVideo();                            // the guest really left the player
check("ب‌-۷: leaving the player still reports the empty name",
  POSTS.length === 2 && POSTS[1].body.name === "", JSON.stringify(POSTS));
check("ب‌-۷: and still closes the external player (P1, round 46)",
  EXTERNAL.length === 1 && EXTERNAL[0] === "left player", JSON.stringify(EXTERNAL));

reset();
mod.reportPlaying("A"); mod.stopVideo(false); mod.reportPlaying("B");
check("ب‌-۷: a whole zap is now ONE name transition (A -> B) with no empty " +
      "state in between to arrive out of order",
  POSTS.length === 2 && POSTS[0].body.name === "A" && POSTS[1].body.name === "B",
  JSON.stringify(POSTS.map(p => p.body.name)));

/* ------------------------------------------------------------------------ */
/* 3. playItem's structure: every await is guarded, and no await can be added */
/*    without this test noticing                                            */
/* ------------------------------------------------------------------------ */
const piStart = src.indexOf("\nasync function playItem(");
if (piStart < 0) bad("cannot find playItem");
let piEnd = -1, depth = 0;
for (let k = src.indexOf("{", piStart); k < src.length; k++) {
  if (src[k] === "{") depth++;
  else if (src[k] === "}") { depth--; if (!depth) { piEnd = k; break; } }
}
const body = src.slice(piStart, piEnd);
/* Line-anchored on purpose: the first draft used body.indexOf("stopVideo(false)")
   and matched the sentence in this round's OWN explanatory comment ("stopVideo(false)
   below calls S.hls.destroy()"), reporting a mutation before its guard when the
   real statement was after it. Only a statement at the start of a line counts. */
function at(needle) {
  const esc = needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = body.match(new RegExp("^\\s*" + esc, "m"));
  return m ? m.index : -1;
}

const awaits = [];
for (let i = 0; (i = body.indexOf("await ", i)) >= 0; i += 6) awaits.push(i);
const guards = [];
for (let i = 0; (i = body.indexOf("playStale(gen)", i)) >= 0; i += 12) guards.push(i);

check("ب‌-۶: playItem takes the token as its very first statement",
  body.split("\n").map(s => s.trim()).filter(Boolean)[1] ===
    "const gen = (S._playGen = (S._playGen || 0) + 1);",
  body.split("\n").map(s => s.trim()).filter(Boolean)[1]);
check("ب‌-۶: playItem has exactly 3 awaits and exactly 3 guards - if a fourth " +
      "await is ever added, this fails until it is guarded too",
  awaits.length === 3 && guards.length === 3,
  awaits.length + " await(s), " + guards.length + " guard(s)");
check("ب‌-۶: each await is followed by its own guard, in order",
  awaits.length === guards.length && awaits.every((a, i) => a < guards[i]),
  "awaits=" + awaits.join(",") + " guards=" + guards.join(","));

const MUT = ["stopVideo(false)", "S.hls = new Hls(", "S.hls.attachMedia", "video.src = playUrl"];
check("ب‌-۶: nothing that touches the player happens before the first guard",
  MUT.every(m => at(m) < 0 || at(m) > guards[0]),
  MUT.map(m => m + "@" + at(m)).join(" "));
check("ب‌-۶: (sanity on the finder itself) all four player mutations were located " +
      "as real statements, not as prose in a comment",
  MUT.every(m => at(m) > 0), MUT.map(m => m + "@" + at(m)).join(" "));
check("ب‌-۶: the hls.js construction and video.src assignment come after the LAST " +
      "await's guard (nothing yields between them)",
  at("S.hls = new Hls(") > guards[2] && at("video.src = playUrl") > guards[2] &&
  at("S.hls.attachMedia") > guards[2],
  "guards[2]=" + guards[2]);
check("ب‌-۶: stopVideo(false) - the call that destroys the newer channel's " +
      "player - comes after the mscoreActivate guard",
  at("stopVideo(false)") > guards[1], "stopVideo@" + at("stopVideo(false)") +
  " guard@" + guards[1]);

/* ------------------------------------------------------------------------ */
/* 4. cross-file invariant: the backend's dead-group verdict must still land  */
/*    before the page's own timers, or the overlay loses its diagnosis        */
/* ------------------------------------------------------------------------ */
let grace = null, pySrc = "";
try {
  pySrc = fs.readFileSync(path.join(path.dirname(APP), "..", "iptv_backend.py"), "utf8");
  const m = pySrc.match(/^MC_FIRST_GRACE\s*=\s*(\d+)/m);
  if (m) grace = parseInt(m[1], 10);
} catch (e) { /* reported below */ }
const manifest = src.match(/manifestLoadingTimeOut:\s*\(proto === "udp" \? (\d+)/);
const startW = src.match(/\}, \(udpSrc \? (\d+) : 25000\)\);/);
check("ب‌-۲ invariant: MC_FIRST_GRACE was readable from the shipped backend",
  grace !== null, "path tried: " + path.join(path.dirname(APP), "..", "iptv_backend.py"));
check("ب‌-۲ invariant: the page's udp manifest leash is still 85 s and its start " +
      "watchdog 88 s", !!manifest && manifest[1] === "85000" && !!startW &&
      startW[1] === "88000",
  "manifest=" + (manifest && manifest[1]) + " startW=" + (startW && startW[1]));
if (grace !== null && manifest && startW) {
  check("ب‌-۲ invariant: backend verdict (" + grace + " s) < manifest leash (" +
        (manifest[1] / 1000) + " s) < start watchdog (" + (startW[1] / 1000) +
        " s), so the overlay still arrives with the specific diagnosis attached",
    grace * 1000 < parseInt(manifest[1], 10) &&
    parseInt(manifest[1], 10) < parseInt(startW[1], 10),
    [grace * 1000, manifest[1], startW[1]].join(" < "));
}
check("ب‌-۲: the stale 'dead group ~10 s via probe' claim is gone from app.js",
  src.indexOf("dead group ~10 s") < 0, "still present");
/* ب‌-۳ is DOCUMENTED, NOT APPLIED: stopping the previous session on a channel
   change would drop its IGMP membership, and P2 measured that a dropped
   membership makes the group cold again (45-60 s to re-warm) - so the "waste"
   is what makes zap-back instant. What is NOT fine is that nothing bounds it:
   these two assertions pin the current state so adding a cap is a deliberate
   act, and so the register's claim stays true. */
/* ب‌-۳, as R51 left it: the round-51 review applied a cap AFTER this suite
   pinned the capless state - MAX_LIVE_SESSIONS=2 with LRU eviction, measured
   and registered as O5. What the field needs from the old wording survives:
   BELOW the cap the previous session keeps running (its IGMP membership is
   the zap-back warm spare; P2 measured a dropped group re-warming in 45-60 s),
   and the reaper's 120 s idle rule still collects the rest. The pin therefore
   names the cap, the eviction, the warm-spare behaviour and the reaper, so
   moving any of the four is a deliberate act again. */
check("ب‌-۳ (R51): concurrent sessions are bounded by MAX_LIVE_SESSIONS=2 with " +
      "LRU eviction, and the reaper's 120 s idle rule still collects the rest",
  /MAX_LIVE_SESSIONS = 2/.test(pySrc) && /def _evict_lru/.test(pySrc) &&
  /now - s\.last_use > 120/.test(pySrc),
  "looked for MAX_LIVE_SESSIONS, _evict_lru and the reaper's 120 s rule");
check("ب‌-۳: below the cap the previous session is left running - ensure() " +
      "stops nothing itself, and its live gate reads the protocol through " +
      "session_protocol() (R51 O13), not a bare classify()",
  /live = session_protocol\(source, protocol\) in \("rtsp", "udp"\)/.test(pySrc),
  "ensure()'s live gate");

console.log(fail ? "\n=== " + fail + " FAILURE(S) ===" : "\n=== ALL ب‌-۶/ب‌-۷ TESTS PASS ===");
console.log("(" + pass + " passed, " + fail + " failed)");
process.exit(fail ? 1 : 0);
