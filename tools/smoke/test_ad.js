/* Round-44 instrumented probe: why does the v2.7.2.06 pre-roll advert never
   play in the jsdom smoke run?

   app.js is one IIFE, so its internals (S.settings, startAdCheck's guards) are
   unreachable from window. Instead this harness records every fetch the page
   makes AND the response bodies it receives, then plays channel 1 and reports
   exactly how far the advert chain got:

     1. did the UI receive server_settings.activeAdv = true?   (guard 1)
     2. was GetNextAdv requested at all?                       (guards 1-3)
     3. did it answer status 200 with a resource url?          (bean shape)
     4. did #ad-countdown become visible?                      (playAd)

   Run: BASE=http://127.0.0.1:8799 node tools/smoke/test_ad.js
*/
const { JSDOM } = require("jsdom");

const BASE = process.env.BASE || "http://127.0.0.1:8799";
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const calls = [];       // {url, ep, params}
const bodies = {};      // marker -> parsed response

async function main() {
  const html = await (await fetch(BASE + "/")).text();
  const d = new JSDOM(html, {
    url: BASE + "/",
    runScripts: "dangerously",
    resources: "usable",
    pretendToBeVisual: true,
    beforeParse(window) {
      window.fetch = async (input, init) => {
        const u = new URL(input, BASE);
        const rec = { url: u.pathname + u.search };
        if (u.pathname === "/api/call") {
          rec.ep = u.searchParams.get("ep");
          rec.params = Object.fromEntries(u.searchParams.entries());
        }
        const r = await fetch(u, init);
        try {
          const clone = r.clone();
          const j = await clone.json();
          if (u.pathname === "/api/connection" && !bodies.connection) bodies.connection = j;
          if (rec.ep === "next_adv" && !bodies.next_adv) bodies.next_adv = j;
          rec.status = r.status;
        } catch (e) { /* not json */ }
        calls.push(rec);
        return r;
      };
      window.HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
      window.HTMLMediaElement.prototype.pause = function () {};
      window.HTMLMediaElement.prototype.load = function () {};
      Object.defineProperty(window.HTMLMediaElement.prototype, "volume",
        { get() { return 1; }, set(v) {} });
      window.confirm = () => true;
    },
  });
  const w = d.window, doc = w.document;
  const active = () => (doc.querySelector(".screen.active") || {}).id;

  /* Let the boot phase settle. NOTE: there are TWO boot screens - scr-boot
     (PingServerActivity) and scr-bootvideo (BootVideoActivity, shown when
     settings.advVideoEM is true). Waiting only on scr-boot exits at once and
     every later assertion then runs against a page that is still on the boot
     advert. playBootVideo() has a two-stage stall net of 3500 ms + 2500 ms, so
     a clip that never starts leaves the screen after ~6 s. */
  for (let i = 0; i < 60; i++) {
    const a = active();
    if (a !== "scr-boot" && a !== "scr-bootvideo") break;
    await sleep(500);
  }
  await sleep(1500);
  console.log("after boot: active =", active());

  /* BootVideoActivity.onKeyDown: any key except the volume keys leaves the boot
     advert, so if the stall net has not fired yet, force the transition. */
  if (active() === "scr-bootvideo") {
    console.log("  still on the boot advert - pressing a key (BootVideoActivity.onKeyDown)");
    doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(1500);
    console.log("  active:", active());
  }

  /* skip the welcome screen the way the APK does: any key stores the language
     and calls openMain() */
  if (active() === "scr-welcome") {
    doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(2000);
    console.log("after welcome key: active =", active());
  }

  /* guard 1: what did the UI actually receive? */
  const ss = (bodies.connection && bodies.connection.server_settings) || null;
  console.log("\n--- guard 1: server_settings as the UI received it ---");
  console.log("  server_settings present :", !!ss);
  console.log("  activeAdv               :", ss ? JSON.stringify(ss.activeAdv) : "(n/a)");
  console.log("  advVideoEM              :", ss ? JSON.stringify(ss.advVideoEM) : "(n/a)");

  /* open LIVE and play channel 1 */
  const tiles = () => Array.from(doc.querySelectorAll("#home-menu .mm-item"));
  const liveBtn = tiles().find(n => /زنده|LIVE|直播/i.test(n.textContent));
  console.log("\n--- navigating to live ---");
  console.log("  live tile found:", !!liveBtn, liveBtn ? JSON.stringify(liveBtn.textContent.trim().slice(0, 24)) : "");
  if (liveBtn) { liveBtn.click(); await sleep(2000); }
  console.log("  active:", active());
  /* renderNav() puts BOTH bouquets and channels into #pkg-list as .pkg-item;
     a bouquet/menu row also carries .pkg-menu. So drilling in is: click a
     .pkg-menu row, then click a plain .pkg-item, which is a channel. */
  const rowsOf = () => Array.from(doc.querySelectorAll("#pkg-list .pkg-item"));
  const menusOf = () => rowsOf().filter(n => n.classList.contains("pkg-menu"));
  console.log("  rows at root:", rowsOf().length, "| menus:", menusOf().length);
  console.log("  first row:", rowsOf()[0] ? JSON.stringify(rowsOf()[0].textContent.trim().slice(0, 30)) : "(none)");

  const firstMenu = menusOf()[0] || rowsOf()[0];
  if (firstMenu) { firstMenu.click(); await sleep(2500); }
  console.log("  active after drilling in:", active());
  console.log("  rows now:", rowsOf().length, "| menus now:", menusOf().length);

  /* a channel row is a .pkg-item WITHOUT .pkg-menu */
  const chans = rowsOf().filter(n => !n.classList.contains("pkg-menu"));
  console.log("  channel rows found:", chans.length);
  const ch1 = chans[0];
  if (ch1) {
    console.log("  clicking channel:", JSON.stringify(ch1.textContent.trim().slice(0, 30)));
    ch1.click();
  } else {
    console.log("  no channel row - dumping every row for triage");
    rowsOf().slice(0, 6).forEach((n, i) =>
      console.log("    [%d] menu=%s %s", i, n.classList.contains("pkg-menu"),
        JSON.stringify(n.textContent.trim().slice(0, 40))));
  }
  await sleep(5000);

  console.log("\n--- guard 2/3: was GetNextAdv called, and what did it answer? ---");
  const advCalls = calls.filter(c => c.ep === "next_adv");
  console.log("  next_adv calls:", advCalls.length, JSON.stringify(advCalls.map(c => c.params)));
  console.log("  next_adv body :", bodies.next_adv ? JSON.stringify(bodies.next_adv).slice(0, 180) : "(never requested)");
  const advImg = calls.filter(c => c.ep === "adv_image");
  console.log("  adv_image calls (loadAdImage proof that playItem ran):", advImg.length,
    JSON.stringify(advImg.map(c => c.params.type)));

  console.log("\n--- guard 4: did playAd run? ---");
  const box = doc.querySelector("#ad-countdown");
  console.log("  #ad-countdown exists:", !!box, "| hidden:", box ? box.hidden : "(n/a)",
    "| text:", box ? JSON.stringify(box.textContent.trim()) : "");
  const vid = doc.querySelector("#video");
  console.log("  #video src:", ((vid && (vid.currentSrc || vid.src)) || "(empty)").slice(0, 100));
  console.log("  active screen:", active());

  console.log("\n--- every /api/call the page made ---");
  const eps = {};
  calls.filter(c => c.ep).forEach(c => { eps[c.ep] = (eps[c.ep] || 0) + 1; });
  console.log("  ", JSON.stringify(eps));

  d.window.close();
}

main().catch(e => { console.error("HARNESS ERROR", e); process.exit(1); });
