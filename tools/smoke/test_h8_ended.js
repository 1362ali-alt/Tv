/* H8 (round 44): the main player had no onended handler, so a live channel
   whose stream reached its end froze on the last frame with no message and no
   recovery. This proves the fix in the real page:

     1. after a channel starts, #video.onended is a function again
        (finishAd() sets it to null, so playItem() must re-arm it)
     2. firing "ended" routes into the recovery ladder instead of doing nothing
     3. the ladder either replays the source or shows the honest panel - and the
        panel text must not be the generic "decoding failed" blame

   Run: BASE=http://127.0.0.1:8799 node tools/smoke/test_h8_ended.js
*/
const { JSDOM } = require("jsdom");

const BASE = process.env.BASE || "http://127.0.0.1:8799";
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const errors = [];
const counts = { play: 0 };

async function main() {
  const html = await (await fetch(BASE + "/")).text();
  const d = new JSDOM(html, {
    url: BASE + "/", runScripts: "dangerously", resources: "usable",
    pretendToBeVisual: true,
    beforeParse(window) {
      /* Count media play() calls, NOT /stream/play fetches: jsdom never really
         fetches a <video> src (load() is stubbed), so a network counter stays
         at zero even though the player re-armed the source. playItem() ends in
         tryPlay() -> el.play(), so a play() call is the reliable proof that the
         recovery ladder re-ran the channel - and it is the only proof available,
         because H8 replays the SAME source, leaving #video.src unchanged. */
      window.fetch = (input, init) => fetch(new URL(input, BASE), init);
      window.HTMLMediaElement.prototype.play = function () { counts.play++; return Promise.resolve(); };
      window.HTMLMediaElement.prototype.pause = function () {};
      window.HTMLMediaElement.prototype.load = function () {};
      Object.defineProperty(window.HTMLMediaElement.prototype, "volume",
        { get() { return 1; }, set(v) {} });
      window.confirm = () => true;
      window.console.error = (...a) => errors.push("console.error: " + a.join(" "));
    },
  });
  const w = d.window, doc = w.document;
  const active = () => (doc.querySelector(".screen.active") || {}).id;
  const vid = () => doc.querySelector("#video");

  /* boot -> welcome -> home (there are TWO boot screens: scr-boot and, when
     settings.advVideoEM is true, scr-bootvideo) */
  for (let i = 0; i < 60; i++) {
    const a = active();
    if (a !== "scr-boot" && a !== "scr-bootvideo") break;
    await sleep(500);
  }
  if (active() === "scr-bootvideo") {
    doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(1500);
  }
  if (active() === "scr-welcome") {
    doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(2000);
  }
  console.log("boot settled on:", active());

  /* live -> bouquet -> channel. renderNav() renders bouquets AND channels into
     #pkg-list as .pkg-item; a bouquet row also carries .pkg-menu. */
  const tiles = () => Array.from(doc.querySelectorAll("#home-menu .mm-item"));
  const live = tiles().find(n => /زنده|LIVE|直播/i.test(n.textContent));
  if (!live) { console.log("FAIL: no live tile"); process.exit(1); }
  live.click(); await sleep(2000);
  const rows = () => Array.from(doc.querySelectorAll("#pkg-list .pkg-item"));
  const menu = rows().find(n => n.classList.contains("pkg-menu")) || rows()[0];
  if (menu) { menu.click(); await sleep(2500); }
  const chan = rows().find(n => !n.classList.contains("pkg-menu"));
  if (!chan) { console.log("FAIL: no channel row in the bouquet"); process.exit(1); }
  console.log("playing channel:", JSON.stringify(chan.textContent.trim().slice(0, 26)));
  chan.click();

  /* channel 1 carries a pre-roll advert: let it run, then skip it with a key
     (BootVideoActivity-style keydown -> finishAd(2) -> playItem again) */
  for (let i = 0; i < 25; i++) {
    const box = doc.querySelector("#ad-countdown");
    if (box && !box.hidden) break;
    await sleep(300);
  }
  const adBox = doc.querySelector("#ad-countdown");
  if (adBox && !adBox.hidden) {
    console.log("pre-roll advert is up:", JSON.stringify(adBox.textContent.trim().slice(0, 26)));
    doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(3000);
  } else {
    console.log("no pre-roll advert appeared (channel carries none)");
    await sleep(3000);
  }

  console.log("\n--- assertion 1: onended is armed on the main player ---");
  console.log("  active screen :", active());
  console.log("  #video src    :", ((vid() && (vid().currentSrc || vid().src)) || "(empty)").slice(0, 84));
  const armed = typeof (vid() && vid().onended) === "function";
  console.log("  #video.onended is a function:", armed);
  if (!armed) errors.push("H8: the main player left #video.onended unarmed after finishAd() cleared it");

  console.log("\n--- assertion 2: firing 'ended' enters the recovery ladder ---");
  const before = {
    src: ((vid() && (vid().currentSrc || vid().src)) || ""),
    errHidden: doc.querySelector("#player-error").hidden,
    play: counts.play,
  };
  console.log("  media play() calls so far:", before.play);
  try {
    if (armed) vid().onended();
    else vid().dispatchEvent(new w.Event("ended", { bubbles: true }));
  } catch (e) { console.log("  calling onended threw:", e.message); }
  await sleep(4000);

  const after = {
    src: ((vid() && (vid().currentSrc || vid().src)) || ""),
    errHidden: doc.querySelector("#player-error").hidden,
    errTxt: ((doc.querySelector("#player-error-txt") || {}).textContent || "").trim(),
    detail: ((doc.querySelector("#player-error-detail") || {}).textContent || "").trim(),
  };
  console.log("  error panel hidden before:", before.errHidden, "| after:", after.errHidden);
  console.log("  src before:", before.src.slice(0, 70));
  console.log("  src after :", after.src.slice(0, 70));
  console.log("  panel title :", JSON.stringify(after.errTxt.slice(0, 70)));
  console.log("  panel detail:", JSON.stringify(after.detail.slice(0, 150)));

  /* The ladder either replays the source (a fresh /stream/play request - the
     src STRING is unchanged because H8 replays the SAME source) or shows the
     panel. Doing NEITHER is the H8 bug. */
  const newReqs = counts.play - before.play;
  const replayed = newReqs > 0 && after.errHidden;
  const reported = !after.errHidden && after.errTxt.length > 0;
  console.log("  new media play() calls:", newReqs);
  console.log("  replayed the source:", replayed, "| reported honestly:", reported);
  if (!replayed && !reported) {
    errors.push("H8: firing 'ended' neither replayed the channel nor reported anything");
  }
  if (reported && /decoding video failed|کدگشایی ویدئو ناموفق/i.test(after.errTxt)) {
    errors.push("H8: an ended stream was blamed on the decoder: " + after.errTxt);
  }

  /* Assertion 3: the ladder must be BOUNDED and must end in an honest panel.
     The first 'ended' replays the same source (endRetried); the next ones walk
     the source queue (falls < 4, and the queue shrinks each time), so it takes
     several events to exhaust it. Firing 'ended' repeatedly must therefore
     reach the panel - never loop silently for ever. */
  console.log("\n--- assertion 3: repeated 'ended' must be bounded and end honestly ---");
  if (replayed) {
    let seen = 0, hidden = true, t2 = "", d2 = "";
    for (let i = 0; i < 8; i++) {
      if (typeof (vid() && vid().onended) !== "function") {
        console.log("  onended was disarmed at attempt", i, "- stopping");
        break;
      }
      try { vid().onended(); } catch (e) { console.log("  onended threw:", e.message); break; }
      seen++;
      await sleep(2600);
      hidden = doc.querySelector("#player-error").hidden;
      t2 = ((doc.querySelector("#player-error-txt") || {}).textContent || "").trim();
      d2 = ((doc.querySelector("#player-error-detail") || {}).textContent || "").trim();
      console.log("  attempt %d -> panel hidden = %s%s", i + 1, hidden,
        hidden ? "" : " | title = " + JSON.stringify(t2.slice(0, 56)));
      if (!hidden) break;
    }
    console.log("  total 'ended' events fired:", seen + 1, "| extra play() calls:", counts.play - before.play);
    if (hidden) {
      errors.push("H8: 8 repeated 'ended' events never produced a message (unbounded silent retry)");
    } else {
      console.log("  detail:", JSON.stringify(d2.slice(0, 170)));
      if (/decoding video failed|کدگشایی ویدئو ناموفق/i.test(t2)) {
        errors.push("H8: an ended stream was blamed on the decoder: " + t2);
      }
      if (!/تمام شد|ended|no longer sending/i.test(t2 + d2)) {
        errors.push("H8: the panel does not say the stream ended: " +
          JSON.stringify((t2 + " " + d2).slice(0, 140)));
      }
    }
  } else {
    console.log("  skipped (the first 'ended' did not replay)");
  }

  console.log("\n--- console errors during the run ---");
  console.log("  ", errors.length ? errors.slice(0, 6).join(" | ") : "(none)");
  console.log("\n=== H8 %s ===", errors.length ? "FAIL" : "PASS");
  errors.forEach(e => console.log("  ! " + e));
  d.window.close();
  process.exit(errors.length ? 1 : 0);
}

main().catch(e => { console.error("HARNESS ERROR", e); process.exit(1); });
