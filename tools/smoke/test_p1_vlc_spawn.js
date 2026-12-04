/* P1 (round 46): field report - "sometimes several VLC windows open for no
   reason". The HANDOFF report had already predicted this as open question #6
   ("is there a state where the hand-off happens TWICE, or a hand-off to a dead
   group happens for no reason?"). This test reproduces it in the real page.

   Why several windows appear: play_with_vlc() in the backend is an
   unconditional subprocess.Popen with no process tracking, so N calls = N VLC
   windows. On the UI side FOUR independent sites POST /api/external_player,
   and eight separate triggers call showPlayerError():
       2242 hls.js fatal detail      2262 stall watchdog
       2249 player setup exception   2274 audio-only detector
       2281 video element error      2297 stream ended (H8)
       2308 udp no-data              2560 window js error
   The M1-new udp hand-off (PATH 2, ~2345) sits EARLIER in showPlayerError()
   than the once-per-channel guard S._vlcHanded (~2549) and carries no guard of
   its own - so a real failing multicast channel, where hls.js keeps retrying
   and the element keeps erroring, spawns one VLC per trigger.

   Proof method: count the POSTs. jsdom never really plays media, so the only
   observable is the network call the hand-off makes. Every POST is one VLC
   window on the resident's screen.

   Run: BASE=http://127.0.0.1:8799 node tools/smoke/test_p1_vlc_spawn.js
*/
const { JSDOM } = require("jsdom");

const BASE = process.env.BASE || "http://127.0.0.1:8799";
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

/* one entry per POST /api/external_player == one VLC window on screen */
const spawns = [];
const stops = [];
const errors = [];

async function main() {
  const html = await (await fetch(BASE + "/")).text();
  const d = new JSDOM(html, {
    url: BASE + "/", runScripts: "dangerously", resources: "usable",
    pretendToBeVisual: true,
    beforeParse(window) {
      const realFetch = (input, init) => fetch(new URL(input, BASE), init);
      /* jsdom exposes neither Response nor fetch, so a constructed Response
         would throw inside the catch and hand app.js an already-consumed body
         ("Body is unusable"). Duck-type the two members it actually reads. */
      const jsonRes = (obj, status) => ({
        ok: status >= 200 && status < 300, status: status,
        json: async () => obj, text: async () => JSON.stringify(obj),
        headers: { get: () => "application/json" },
      });
      window.fetch = async (input, init) => {
        const url = String((typeof input === "string") ? input : (input && input.url) || "");
        const method = String(((init && init.method) || "GET")).toUpperCase();

        /* the sandbox has no VLC; pretend a machine that does, because the
           field machine has it and that is what makes the hand-off fire. */
        /* "/api/external_player_stop" CONTAINS "/api/external_player", so match
           the hand-off exactly - counting a stop as a spawn would report the fix
           as a failure. Stops are counted on their own: they are the proof that
           the page closes the player it no longer needs. */
        if (url.indexOf("/api/external_player_stop") >= 0) {
          if (method === "POST") stops.push(Date.now());
          return jsonRes({ ok: true }, 200);
        }
        if (url.indexOf("/api/external_player") >= 0 && method === "POST") {
          let body = "";
          try { body = String((init && init.body) || ""); } catch (e) {}
          spawns.push({ at: Date.now(), body: body.slice(0, 200) });
          return jsonRes({ ok: true, installed: true,
            player: "C:\\Program Files\\VideoLAN\\VLC\\vlc.exe" }, 200);
        }

        const r = await realFetch(input, init);
        /* force vlc_installed:true in the boot config without touching the
           backend, so the test stays honest about the rest of the config. */
        if (url.indexOf("/api/config") >= 0 && r.ok) {
          try {
            const j = await r.json();
            j.vlc_installed = true;
            return jsonRes(j, 200);
          } catch (e) { return r; }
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
      window.console.error = (...a) => errors.push("console.error: " + a.join(" "));
    },
  });
  const w = d.window, doc = w.document;
  const active = () => (doc.querySelector(".screen.active") || {}).id;
  const vid = () => doc.querySelector("#video");

  /* boot -> welcome -> home (TWO boot screens exist: scr-boot, scr-bootvideo) */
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

  /* live -> bouquet 3 -> the "خبری" submenu -> channel 95 (العالم), whose url
     is udp://224.3.0.3:10003. renderNav() renders bouquets AND channels into
     #pkg-list as .pkg-item, and a menu row also carries .pkg-menu, so drilling
     must always prefer the .pkg-menu row when one exists. */
  const tiles = () => Array.from(doc.querySelectorAll("#home-menu .mm-item"));
  const live = tiles().find(n => /زنده|LIVE|直播/i.test(n.textContent));
  if (!live) { console.log("FAIL: no live tile"); process.exit(1); }
  live.click(); await sleep(2500);
  const rows = () => Array.from(doc.querySelectorAll("#pkg-list .pkg-item"));
  const isUdpRow = n => /مولتی‌کست|مولتي|Multicast|العالم/i.test(n.textContent)
                     && !n.classList.contains("pkg-menu");
  let chan = rows().find(isUdpRow);
  for (let depth = 0; depth < 4 && !chan; depth++) {
    /* drill: prefer the bouquet/submenu whose subtree holds the udp channel.
       Bouquet 3 is the news one, so try it first, then the others. */
    const menus = rows().filter(n => n.classList.contains("pkg-menu"));
    const next = menus.find(n => /خبری|news/i.test(n.textContent)) || menus[depth] || menus[0];
    if (!next) break;
    next.click(); await sleep(2600);
    chan = rows().find(isUdpRow);
  }
  if (!chan) { console.log("FAIL: no multicast channel row"); process.exit(1); }
  console.log("playing channel:", JSON.stringify(chan.textContent.trim().slice(0, 30)));
  chan.click();

  /* let it sit: the sandbox has no 224.3.0.2 traffic, so ffmpeg times out and
     the real cascade fires on its own - exactly like a dead group in the
     field. Wait long enough for the start-watchdog and the session probe. */
  await sleep(30000);
  console.log("after the natural cascade, spawns:", spawns.length);
  const natural = spawns.length;

  /* now add the triggers the field produces while a resident watches a channel
     that keeps failing: hls.js retries fire repeated element errors, and the
     global js-error handler also routes into showPlayerError(). */
  console.log("\n--- firing the repeated-failure cascade ---");
  for (let i = 0; i < 4; i++) {
    try {
      const v = vid();
      if (v) {
        Object.defineProperty(v, "error",
          { configurable: true, get() { return { code: 3, message: "MEDIA_ERR_DECODE" }; } });
        v.dispatchEvent(new w.Event("error", { bubbles: false }));
      }
    } catch (e) { console.log("  element error dispatch threw:", e.message); }
    await sleep(1200);
    console.log("  trigger", i + 1, "-> spawns:", spawns.length);
  }
  try {
    w.dispatchEvent(new w.ErrorEvent("error", { message: "js: hls fatal" }));
  } catch (e) { console.log("  window error dispatch threw:", e.message); }
  await sleep(2500);
  console.log("  window js-error trigger -> spawns:", spawns.length);

  /* a second zap to the SAME dead channel: the per-channel guard is keyed on
     the channel id, so re-selecting it must not open a second VLC either. */
  console.log("\n--- re-selecting the same channel ---");
  doc.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await sleep(1500);
  const again = rows().find(isUdpRow);
  if (again) { again.click(); await sleep(8000); }
  else console.log("  (channel row no longer visible; skipped re-select)");
  console.log("  after re-select, spawns:", spawns.length);

  console.log("\n=== RESULT ===");
  console.log("  VLC windows from the natural cascade:", natural);
  console.log("  VLC windows total                   :", spawns.length);
  console.log("  external-player STOP calls          :", stops.length);
  spawns.forEach((s, i) => console.log("    spawn " + (i + 1) + ": " + s.body.slice(0, 120)));

  /* Two attempts were made (the initial selection and the deliberate
     re-selection), so two windows is the honest ceiling - one per attempt. The
     defect was the CASCADE: five failure triggers on one attempt each opened a
     window of their own, which is what the resident saw as "several VLC windows
     open for no reason". Assert both, because the first alone would pass even
     if the cascade were still unguarded. */
  const perAttemptCeiling = 2;
  if (spawns.length > perAttemptCeiling) {
    errors.push("P1: " + spawns.length + " VLC windows were spawned across " +
                "2 attempts on ONE channel (ceiling " + perAttemptCeiling + ") - " +
                "the field report 'several VLC windows open for no reason'");
  }
  const cascadeAdded = spawns.length - natural;
  console.log("  windows added by the 5-trigger cascade:", cascadeAdded);
  if (cascadeAdded > 1) {
    errors.push("P1: the failure cascade opened " + cascadeAdded + " extra windows " +
                "on one attempt (ceiling 1) - the automatic hand-off paths are " +
                "still overlapping");
  }
  if (errors.length) {
    console.log("\nERRORS (" + errors.length + ")");
    errors.forEach(e => console.log("  - " + e));
    process.exit(1);
  }
  console.log("\nERRORS (0) - at most one VLC hand-off per channel");
  // M3 (round 48): the SUCCESS path used to fall out of main() without exiting.
  // The failure branch above calls process.exit(1), but a green run left jsdom's
  // window and its timers alive, so node never returned: every caller had to
  // wrap this in `timeout`, and `timeout` reports 124 for a run that actually
  // PASSED - so a green result was indistinguishable from a hang by exit code
  // alone. The other harnesses in this directory all exit explicitly
  // (test_h8_ended.js, test_slim_boot.js, test_picker.js); this one was the
  // outlier. Test-only change, no effect on the app or on playback.
  process.exit(0);
}

main().catch(e => { console.log("FATAL", e && e.stack || e); process.exit(2); });
