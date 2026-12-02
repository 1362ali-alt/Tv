/* SLIM (round 47): measure what the app actually asks the head-end for, and
   what it costs.

   The port is a faithful copy of a HOTEL APK, so a residential install still
   pays for room-service menus, lobby scenery, wake-up calls, folios, pre-roll
   advertising, weather and background music. This script does not guess which
   of those are dead weight: it boots the real page, plays one real channel, and
   records every head-end call with its own latency, then classifies each one as

     PLAY   the head-end needs it, or it delivers content the resident watches
     HOTEL  a hotel-only concern - billing, ordering, lobby decoration, adverts

   so the cost of the hotel half is a measured number rather than an opinion.
   Run before and after a change to see the difference.

   Run: BASE=http://127.0.0.1:8799 node tools/smoke/test_slim_boot.js
*/
const { JSDOM } = require("jsdom");

const BASE = process.env.BASE || "http://127.0.0.1:8799";
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

/* PLAY = needed for the head-end relationship or for content the resident
   actually watches. Everything else the hotel APK asks for is HOTEL. */
const PLAY = new Set([
  "settings", "settings_from_server", "client", "client_from_server",
  "live_packages", "live_tv", "live_status", "live_epg", "live_start",
  "vod_types", "vod", "vod_url", "rec_tv", "rec_program", "epg_rec_program",
  "apk", "version", "time", "time_from_server", "update_client", "ping",
]);

const calls = [];      // {ep, ms, kind}
const imgs = [];       // every image/asset request
const errors = [];

function epOf(url, init) {
  let body = {};
  try { body = JSON.parse(String((init && init.body) || "{}")); } catch (e) {}
  if (body && body.ep) return String(body.ep);
  const m = /[?&]ep=([^&]+)/.exec(url);
  return m ? decodeURIComponent(m[1]) : "";
}

async function main() {
  const t0 = Date.now();
  console.log("phase: fetching index from", BASE);
  const html = await (await fetch(BASE + "/")).text();
  console.log("phase: index ok", html.length, "bytes; constructing jsdom");
  const d = new JSDOM(html, {
    url: BASE + "/", runScripts: "dangerously", resources: "usable",
    pretendToBeVisual: true,
    beforeParse(window) {
      window.fetch = async (input, init) => {
        const url = String((typeof input === "string") ? input
                                                       : (input && input.url) || "");
        const s = Date.now();
        const r = await fetch(new URL(url, BASE), init);
        const ms = Date.now() - s;
        if (/\/api\/(call|post)/.test(url)) {
          const ep = epOf(url, init);
          if (ep) calls.push({ ep: ep, ms: ms, kind: PLAY.has(ep) ? "PLAY" : "HOTEL" });
        } else if (/\/(api\/img|assets\/|api\/adv)/.test(url)) {
          imgs.push({ url: url.split("?")[0] + (url.indexOf("path=") >= 0 ? "?" + url.split("path=")[1].slice(0, 40) : ""), ms: ms });
        }
        return r;
      };
      window.HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
      window.HTMLMediaElement.prototype.pause = function () {};
      window.HTMLMediaElement.prototype.load = function () {};
      Object.defineProperty(window.HTMLMediaElement.prototype, "volume",
        { get() { return 1; }, set(v) {} });
      window.confirm = () => true;
      window.alert = () => {};
      window.console.error = (...a) => errors.push(String(a.join(" ")));
    },
  });
  const w = d.window, doc = w.document;
  const active = () => (doc.querySelector(".screen.active") || {}).id;

  for (let i = 0; i < 60; i++) {
    const a = active();
    if (a !== "scr-boot" && a !== "scr-bootvideo") break;
    await sleep(400);
  }
  const bootMs = Date.now() - t0;
  if (active() === "scr-bootvideo") {
    doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(1500);
  }
  /* WelcomeStyleZeroActivity waits for the guest: the exit is a click on
     tv_chinese / tv_english (initListener), not a key. Only skipWelcomePage
     walks straight through. */
  if (active() === "scr-welcome") {
    const pick = doc.querySelector("#wel-zh") || doc.querySelector("#wel-en");
    console.log("welcome: clicking", pick ? pick.id : "(no language button!)");
    if (pick) pick.click(); else doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(3500);
  }
  const bootCalls = calls.length, bootImgs = imgs.length;
  /* captured here, before the test walks into live TV: by the end the page is
     legitimately on scr-player */
  const reachedHome = active();
  console.log("boot settled on:", reachedHome, "| boot screen took", bootMs, "ms");

  const tiles = Array.from(doc.querySelectorAll("#home-menu .mm-item"))
                     .map(n => n.textContent.trim());
  console.log("home tiles (" + tiles.length + "):", JSON.stringify(tiles));

  /* play one channel so the pre-roll advert and the EPG/status polls are
     counted too - that is the path the resident actually takes */
  const live = Array.from(doc.querySelectorAll("#home-menu .mm-item"))
                    .find(n => /زنده|LIVE|直播/i.test(n.textContent));
  if (live) {
    live.click(); await sleep(3000);
    const rows = () => Array.from(doc.querySelectorAll("#pkg-list .pkg-item"));
    /* the mock head-end publishes three bouquets, so the first list is all
       pkg-menu rows: open one before a channel exists to click */
    const pkg = rows().find(n => n.classList.contains("pkg-menu"));
    if (pkg && !rows().some(n => !n.classList.contains("pkg-menu"))) {
      console.log("opening bouquet:", pkg.textContent.trim());
      pkg.click(); await sleep(3500);
    }
    const ch = rows().find(n => !n.classList.contains("pkg-menu"));
    if (ch) { console.log("playing channel:", ch.textContent.trim().slice(0, 40)); ch.click(); await sleep(7000); }
    else console.log("no channel row reached (screen:", active(), ")");
    const ad = doc.querySelector("#ad-countdown");
    console.log("pre-roll advert shown:", !!(ad && !ad.hidden));
    if (ad && !ad.hidden) {
      doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await sleep(4000);
    }
  }

  /* ------------------------------------------------------------- report */
  const sum = (k) => calls.filter(c => c.kind === k);
  const ms = (a) => a.reduce((x, c) => x + c.ms, 0);
  const byEp = {};
  calls.forEach(c => {
    byEp[c.ep] = byEp[c.ep] || { n: 0, ms: 0, kind: c.kind };
    byEp[c.ep].n++; byEp[c.ep].ms += c.ms;
  });

  console.log("\n================ head-end calls ================");
  console.log("  %-24s %5s %8s  %s", "");
  console.log("  endpoint                     n      ms   class");
  Object.keys(byEp).sort((a, b) => byEp[b].ms - byEp[a].ms).forEach(ep => {
    const v = byEp[ep];
    console.log("  %-28s %3d %8d   %s", ep, v.n, v.ms, v.kind);
  });
  const P = sum("PLAY"), H = sum("HOTEL");
  console.log("\n  TOTAL   calls %d   head-end time %d ms", calls.length, ms(calls));
  console.log("  PLAY    calls %d   head-end time %d ms", P.length, ms(P));
  console.log("  HOTEL   calls %d   head-end time %d ms", H.length, ms(H));
  console.log("  HOTEL share of calls: %s%%   of head-end time: %s%%",
    calls.length ? Math.round(100 * H.length / calls.length) : 0,
    ms(calls) ? Math.round(100 * ms(H) / ms(calls)) : 0);
  console.log("  boot only: %d calls, %d image requests", bootCalls, bootImgs);
  console.log("  image/asset requests total: %d (%d ms)", imgs.length, ms(imgs));
  const adImgs = imgs.filter(i => /adv|watermark/i.test(i.url));
  console.log("  ...of which advert/watermark images: %d", adImgs.length);
  console.log("  home tiles: %d", tiles.length);
  if (errors.length) console.log("  console errors: %d", errors.length);
  console.log("===============================================");

  /* ------------------------------------------------------- pass / fail
     The assertions are the reason this file exists. The numbers above are the
     measurement; these are what a future change is not allowed to break. */
  const fail = [];
  const ck = (ok, why) => { if (!ok) fail.push(why); };

  /* the page must actually reach the home screen - this is the L2 guard. When
     initMainWeather() recursed without a stop, the microtask spin starved every
     timer and the app froze on the way in, so nothing below would even run. */
  ck(reachedHome === "scr-home", "never reached scr-home (stuck on " + reachedHome + ")");

  /* no hotel-only tile may survive in residential mode */
  const HOTEL_WORDS = ["صحنه", "مناظر", "شام", "غذا", "خدمت", "هتل", "موسیقی",
                       "scenery", "dinner", "service", "hotel", "music"];
  tiles.forEach(x => ck(!HOTEL_WORDS.some(w => x.indexOf(w) >= 0),
                        "hotel tile still on the menu: " + x));
  /* ...and the tiles a resident needs must still be there */
  ck(tiles.length >= 3, "too few tiles left (" + tiles.length + ")");
  ck(tiles.some(x => /زنده|live/i.test(x)), "the live-TV tile disappeared");

  /* no hotel-only endpoint may be called at all */
  H.forEach(c => ck(false, "hotel-only endpoint still called: " + c.ep));
  /* ...and the playback path must still be exercised */
  ["client", "live_packages", "live_tv"].forEach(ep =>
    ck(calls.some(c => c.ep === ep), "playback endpoint no longer called: " + ep));
  /* the advert carousel was the single biggest offender: five calls a boot */
  ck(!calls.some(c => /adv/.test(c.ep)), "an advert endpoint is still called");

  console.log(fail.length ? "\nFAIL (" + fail.length + ")" : "\nALL PASS");
  fail.forEach(f => console.log("  - " + f));
  process.exit(fail.length ? 1 : 0);
}

main().catch(e => { console.log("FATAL", (e && e.stack) || e); process.exit(2); });
