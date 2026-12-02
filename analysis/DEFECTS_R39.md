# Defect register — Windows port vs the real APK source (round 39)

Every item below cites the evidence: the decompiled APK class (from
`analysis/apk_full/PARDIK-APK-SOURCE-2.7.2.06/java_all/`, sha256 of the source
APK `0d3913303f4e5b333e618e02b5fe89df1f1c45131eee7ffebc8d1a6d1609bc84`) and the
line in our own port. Severity: **C** critical (breaks playback), **H** high,
**M** medium, **L** low.

## A. Playback source selection — the 40–60 s delays of the field report

### A1 [C] the head-end's `protocol` never reaches the picker
`ConnectionEngine.get_settings_from_server()` (iptv_backend.py:1078) reads
`data.get("protocol")` **only to log it**. Nothing ever writes
`SETTINGS["_server_protocol"]`, which is the only key
`choose_play_source()` (iptv_backend.py:3282) and `/api/config`
(iptv_backend.py:3662) read. So the port always believes `protocol = "rtsp"`.

APK: `Settings.getProtocol()` (bean default `"rtsp"`, real value from
`GetSettings`) drives every play decision —
`WebTag.buildUrl(LiveTV)` and `StyleOneTvLiveFragment$1.getPlayAddress()`.

### A2 [C] no `mscore` branch → a dead RTSP URL is tried first
`pickSourceAll()` (app.js:1884) handles `hls`, `http` and "multicast proven",
then falls through to `order = [rtsp, hls, http, url]`. The field head-end
answers `protocol=mscore` (captured 2026-11-21, and iptv_backend.py:1835 says
so), which hits that fall-through. `rtsp` here is the **synthesized**
`rtsp://10.21.0.10:554/live/N.sdp`, and the field proved port 554 is filtered
— so every zap burns the rtsp timeout first and only the retry chain
(M1a/M1b/M2) reaches the working `udp://@224.3.x.x` source. That is the
40–60 s "error screen, then it plays" of the field report.

APK `getPlayAddress()` switch on protocol:
`mscore → getUrl()`, `udp → getUrl()`, `hls → getHlsUrl()`,
`http → getHttpUrl()`, default → `getHttpUrl()`. There is **no rtsp branch at
all** in the fragment picker, and `WebTag.buildUrl` uses `getUrl()` for rtsp.

### A3 [H] the synthesized RTSP feed is our invention
`IptvSP.getLiveRtspUrl(int)` (`rtsp://{ip}:554/live/{n}.sdp`) has **zero call
sites** in all 23,325 classes of 2.7.2.06 — and zero in 2.7.1.71. The shipped
app never builds it. Our port synthesized it for every bean without an
`rtspUrl` and put it **first**, and the field proved `10.21.0.10:554` does not
answer, so the guess cost a full connect timeout before the real feed was
tried — a self-inflicted slice of the 40–60 s zap delay.

**RESOLVED — stronger than first planned.** The initial wording allowed the
synthesized form "when the head-end orders `protocol=rtsp`"; the test suite
caught that this still fires, because `bean.Settings`' own constructor defaults
`protocol="rtsp"`, i.e. a head-end that sends no `protocol` at all is read as
`rtsp`. The synthesis is now removed outright: `rtsp` comes only from the
bean's own `rtspUrl`, and with `protocol=rtsp` and no bean `rtspUrl` the order
follows the APK's `default:` branch (`getHttpUrl()`).
`Settings.live_rtsp_url()` stays in the backend as a faithful port of the APK
builder — documented as having no call site on either side, and never used to
fabricate a play URL.

### A4 [H] multicast liveness is stale at play time
`MULTICAST.bytes` is filled by the probe that `/api/call?ep=live_tv`
schedules (iptv_backend.py:3747), but the UI reads it from `S.config`, which
is fetched at boot. On the first zap after opening a channel list the value is
still the boot-time one, so the `mcLive` branch of A2 cannot fire.

### A5 [M] two dead, contradictory pickers
`choose_play_source()` (iptv_backend.py:3278, no callers) and
`pickSourceLegacy()` (app.js:1917, no callers) encode a third and fourth
variant of the same rule. Removed so one implementation remains.

## B. mscore transmit handshake

### B1 [M] handshake is not gated on `trafficSaveMode`
APK `StyleOneTvLiveFragment.playTV()`:254 /
`LivePlayerActivity`:597 — the handshake runs **only** when
`isTrafficSaveMode() && getProtocol().equals("mscore")`; otherwise the player
starts immediately. `playItem()` (app.js:2025) gates on protocol only, so a
head-end that publishes `trafficSaveMode=false` still pays a POST plus up to
ten 2 s polls per zap.

### B2 [H] `ready` defaults to 1 in the APK bean — ours fails closed
`TransmitTvResulrBean` (bean) is `private int ready = 1;`. Gson leaves the
default when the body has no `ready` field, so **an empty or unexpected answer
means "go ahead and play"**. `mscore_call()` (iptv_backend.py:2489) computes
`int((raw or {}).get("ready") or 0) != 0` → a missing field reads as *not
ready* and burns the whole poll loop. Fixed to fail open exactly like the bean
default.

### B3 [L] poll cadence already matches
APK `$3.onResponse`: `Thread.sleep(2000)` then either play (ready≠0) or
increment `getProgramStatusTimes` and poll again; `mscoreActivate()`
(app.js:2008) sleeps 2000 ms per poll and 2000 ms after ready. No change.

## C. Endpoints the APK has and the port lacks (16 of 69 WebTag values)

`WebTag` lists 69 endpoints; 53 exist in `class Api`. The first draft of this
register listed 16 candidates "to add". **A call-site census over both
decompiled trees rejected 14 of them**: they are string constants in
`WebTag.java` that no class in either version ever references, so their
parameter shapes are unknowable from the source and inventing them would only
add 404 noise against a real head-end.

Verified with (per tag, both versions):
`grep -rl "<Tag>" java_all | grep -v WebTag.java` → **0 files**.

| # | endpoint | call sites in 2.7.2.06 / 2.7.1.71 | port action |
|---|---|---|---|
| C1 | `GetEmergencyBroadcast` | 0 / 0 | **rejected** — dead constant (added, then reverted) |
| C2 | `getCentralServerIp` | 0 / 0 | **rejected** — dead constant |
| C3 | `GetFavorite` / `AddFavorite` / `RemoveFavorite` | 0 / 0 | **rejected** — keep the local ★ list |
| C4 | `GetCurrentTimeMillis` | 0 / 0 | **rejected** — `GetCurrentTimeAndZone` is the live one |
| C5 | `UpdateRoomInfo` | **1** (`SettingsActivity:294`, `?mac=&roomNumber=`) / 1 | **implemented** → `Api.update_room_info()` |
| C6 | `GetClientCheckOutOrder` | 0 / 0 | **rejected** — dead constant |
| C7 | `apk/getClientBackgroundImages`, `res/adv/music/` | 0 / 0 (9 static `res/adv/music` files exist but no tag reference) | **rejected** |
| C8 | `GetAlbum` | **1** (`MusicActivity:89`, `?typeId=`) / 1 | **implemented** → `Api.get_album()` |
| C8b | `GetCheckInInfo`, `GetProduct`, `GetCommodity`, `GetCommodityType`, `GetHuaXi` | 0 / 0 | **rejected** — dead constants |

### C8c [M] non-getter endpoints were unreachable from the UI
`/api/call` resolved `ep` only as `Api.get_<ep>`, so `UpdateRoomInfo` — the
one C-item with a real call site — could not be invoked at all. Added
`dispatch_api_call(ep, params)`, shared by a GET and a new POST `/api/call`,
resolving `get_<ep>` first and then a bare name from an explicit
`API_WRITE_EPS` allow-list (`update_room_info`, `update_client`,
`add_vod_record`, `update_vod_click`, `add_adv_history`, `add_food_order`,
`add_goods_order`, `add_checkout_order`, `add_consume`) — exactly the
non-getter WebTag calls of the decompiled app. Helpers such as `Api.mac()`
stay unreachable (verified: `?ep=mac` → 404 after the allow-list tightened).

### C9 [M] recorded-programme URL is guessed instead of built
APK `RecPlayerActivity.playRecProg()`:307 builds
`http://<Settings.timeshiftServerIp>:<Settings.timeshiftServerPort>/<RecordType.url>`.
Our `probe_timeshift_background()` only probes a list of candidate path
templates. `rec_url()` now builds the APK form from the head-end's own
settings and is what `/api/call?ep=rec_tv` results are enriched with.

## D. `GetSettings` fields the port dropped

`bean/Settings.java` publishes 60+ fields. We stored `language`,
`defaultLanguage`, `pmsType` and the VLC switch only. Now the whole bean is
kept (namespaced `_srv_*`) and the ones with behaviour attached are honoured:

| field | APK default | use in the port |
|---|---|---|
| `protocol` | `rtsp` | A1/A2 — source ordering |
| `trafficSaveMode` | — | B1 — handshake gate |
| `playerFlag` / `tfPlayerFlag` | 0 | `LivePlayerActivity`:766 `if (getPlayerFlag() != 1)` picks the internal player path → surfaced in the overlay and used as a transcode hint |
| `timeout` | 1 | surfaced (the head-end's own player timeout) |
| `streamMediaIp` / `streamMediaPort` | — | field capture `127.0.0.1:8261` = the MStar middleware on the Android box; surfaced so "why mscore cannot work on Windows" is self-explanatory |
| `timeshiftServerIp` / `Port`, `timeshiftPlay*`, `timeshiftDays/Hours` | — | C9 |
| `epg`, `showPackage`, `enterLivePage`, `skipWelcomePage`, `pictureInterval`, `apkUpdateType`, `changeChannelType`, `recordMode`, `chargeMode`, `vodFreeMinutes`, `activeAdv`, `advVideoEM`, `menu*Visible`, `showLogo`, `showWaterMark*`, `showWeather`, `city`, `hotelName*`, `timeZone`, `timeFormat`, `operatorNumber`, `phone`, `symbol`, `iconBg*` | — | stored; `epg`/`showPackage`/`enterLivePage`/`skipWelcomePage` already had UI paths, the rest are now readable from `/api/config` instead of being lost |

## E. Player UX defects behind the field complaints

### E1 [H] the error panel shows while the queue still has candidates
`showError()` (app.js:2297) is reached as soon as one source fails. With a
3–4 entry queue the user sees "decoding failed" and then, seconds later,
picture — exactly what the field described for Ofogh (~50 s), TV3-T (~60 s),
BBC (~50 s), Iran International (~40 s), CNN (~60 s).

Root cause was narrower than first written: only **one** automatic fallback
was allowed (`S.playerCtx.autoTried`), so with a 3–4 entry queue the second
dead source went straight to the panel while a later candidate would have
played. Now the whole queue is walked (`S.playerCtx.falls`, hard cap 4; the
queue shrinks on every attempt so it cannot loop), the handshake is not
repeated for the same channel (`keepHandshake: true`), and the panel is
reached only once the queue is exhausted.

### E2 [M] the cold-multicast hint fired for non-multicast sources
The 12 s "first play may take ~1 minute" hint (app.js:2049) is now armed only
for a genuinely cold `udp://` source, and the wording names the group.

### E3 [L] VLC hand-off gate
`playItem()` uses `S.vlc` (the head-end's `use_vlc_paly_live_prg`, i.e.
`IptvSP.getUseVlcPlayLiveTV()`) — correct per `LivePlayerActivity`:684. The
*recovery* paths must instead gate on `S.config.vlc_installed` (fixed in
round 37, commit 2f13813); this register records the distinction so the two
gates are not merged again by accident.

## Not defects (verified against the source, do not "fix")

- **MAC case**: `IptvUtil.getEthMacAddress()` upper-cases
  `/sys/class/net/eth0/address` and takes 17 chars, so the APK sends
  `74:D0:2B:12:7F:40` too. Our uppercase MAC matches.
- **`GetLiveStart` / `GetLiveStatus` shape**: form POST of `name` + `mac` to
  `{addr}/iptv2/{tag}` (`IptvSP.getUrl`) — `api_post_form` already does
  exactly this, with the `/iptv2/manager/` fallback. The field head-end
  answers 404 for both, which is a property of that build, not of our URL.
- **`GetLiveTV` params**: `mac` + `packageId`, default `packageId = -1`
  (`StyleOneTvLiveFragment`:36) — matches `Api.get_live_tv`.
- **`GetLiveEPG` param**: `?liveId=` (`LivePlayerWithEpgActivity`:599) — matches.
- **OkHttp timeouts**: 60 s for the form POSTs, OkHttp defaults (10 s) for
  GETs (`HttpUtil`) — our TIMEOUT values are in the same range.

## Resolution log (final state of every item)

| item | verdict | where the fix lives |
|---|---|---|
| A1 | **fixed** | `iptv_backend.py` `get_settings_from_server()` writes `SETTINGS["_server_protocol"]`; `/api/config.server.protocol` and the new `/api/mcast` publish it |
| A2 | **fixed** | `app.js` `pickSourceAll()` gained explicit `mscore` and `udp` branches → `getUrl()` (the bean's `url`), per `getPlayAddress()` |
| A3 | **fixed, stronger than planned** | synthesis deleted from `pickSourceAll()`; `rtsp` only from the bean, else the APK `default:` branch (`httpUrl`) |
| A4 | **fixed** | new `GET /api/mcast`; `playItem()` fetches it (700 ms race) and passes the snapshot to the picker |
| A5 | **fixed** | `choose_play_source()` (backend) and `pickSourceLegacy()` (app.js, 56 lines) deleted, both replaced by a comment naming the single implementation |
| A6 | **fixed** | candidates labelled by `classify()`; `StreamSession.__init__` also re-derives `protocol` from the URL scheme as a second line of defence |
| B1 | **fixed** | `mscore_call()` skips the handshake unless head-end `trafficSaveMode`; the skip reason is recorded in `MSCORE` and the CONNECTION note |
| B2 | **fixed** | absent/unparseable `ready` ⇒ `ready=1` (fail open), matching `TransmitTvResulrBean` |
| B3 | **no change needed** | 2 s cadence already matches `Thread.sleep(2000)`; verified by poll test |
| C1–C4, C6, C7, C8b | **rejected** | dead `WebTag` constants, 0 call sites in both versions |
| C5, C8 | **implemented** | `Api.update_room_info()`, `Api.get_album()`, `PARAM_ALIAS["roomNumber"]` |
| C8c | **fixed** | `dispatch_api_call()` + `API_WRITE_EPS`, GET and POST `/api/call` |
| C9 | **fixed** | `rec_url()` / `enrich_rec()` wired into `/api/call` for `rec_tv|rec_program|epg_rec_program` |
| D | **fixed** | ~39 `_srv_*` keys stored; `/api/config.server` exposes protocol, traffic_save_mode, player_flag, tf_player_flag, timeout, stream_media, timeshift_server, epg, show_package, settings_keys |
| E1 | **fixed** | whole fallback queue walked (`falls < 4`, `keepHandshake`) |
| E2 | **fixed** | 12 s cold-multicast hint armed only for `proto === "udp"`, wording names the group |
| E3 | **documented only** | the two VLC gates must stay separate |

### Verification

`tools/smoke/test_picker.js` (new, 18 assertions, all pass) lifts
`beanSources`/`classify`/`pickSourceAll`/`pickSource` verbatim out of the
shipped `app.js` — the file is one big IIFE, so nothing is reachable from
`window`/`eval` — and runs them against a stub `S`:

- 10 ordering cases across `mscore|udp|hls|http|rtsp|""` × warm/dead probe ×
  with/without ffmpeg, each asserting the first candidate's URL **and** label;
- an exhaustive sweep proving **no candidate is ever labelled `"auto"`**
  (7 protocols × 3 probe states × 2 ffmpeg × 4 beans) — that label was the
  root cause of A6;
- source-level assertions that `pickSourceLegacy` is gone, `/api/mcast` is
  fetched in `playItem`, the handshake is gated on `trafficSaveMode`, and the
  queue walk exists.

Handshake tests against `tools/mock_iptv_server.py` (new fixtures
`MOCK-NOREADY`, `MOCK_PROTOCOL`, `MOCK_TSM`): `ready=1` → immediate;
`{"status":200}` with no `ready` → fail open; clean `ready:0` → ready on the
4th poll at 2 s spacing; 404 → cached `no_route`, next channel answered in
<0.05 s with no HTTP. With `trafficSaveMode=0` the handshake is skipped
entirely and the reason is logged.

`tools/smoke/smoke.js` reports the **same 6 errors before and after** the
change (verified by stashing the three edited files and re-running): all six
are environmental — the sandbox has no `ffmpeg.exe`, so nothing can play.
No regression.

## F. VOD / recorded-programme audit (second pass, same method)

The first pass covered live playback. This pass audited the VOD and record
paths against `bean/VideoPosterBean`, `bean/VodVideoBean`, `bean/RecordType`,
`VodDetailActivity`, `VodPlayerActivity`, `RecPlayerActivity` and the two
record adapters.

### F1 [H] `AddVodRecord` sent the MAC instead of the client id
`VodPlayerActivity:492-501` builds
`AddVodRecord?clientId={BaseApplication.getClient().getId()}&vodName=&duration=`.
The port sent `clientId = Api.mac()`, so every watch record was attributed to a
MAC string the head-end does not key its client table by. Added
`Api.client_id()` (reads the stored `GetClient`/`GetRoomInfo` bean, falls back
to the MAC only when the head-end publishes no id).

### F1c [M] `/api/post` resolved arbitrary `Api` attributes
`getattr(API, ep)` with no allow-list meant `ep=mac` and `ep=_m` were callable
from the page — the same hole closed in `/api/call` (C8c). `/api/post` now goes
through `dispatch_api_call()` too. Verified: `mac`/`_m`/`nope` → 404, while all
five `ep` values the UI really posts (`update_vod_click`, `add_adv_history`,
`add_food_order`, `add_goods_order`, `add_checkout_order`) still answer 200.

### F2 [H] `AddVodRecord` was never called at all
The port reported `UpdateVodClickRate` (the click counter) but never filed the
watch record, so the head-end's per-room VOD history stayed empty. Added
`reportVodWatch()` next to the existing `reportLiveWatch()`: armed by
`startPlayer()` for `kind === "vod"`, fired from `onEnter()` when the player is
left, reporting `vodName` + elapsed ms — the web equivalent of
`myMediaPlayer.getCurrentPosition()`.

### F3 [L] record cover art was not resolved
The APK builds **two** URLs from `timeshiftServerIp:Port`: the play URL
(`RecordType.getUrl()`, `RecPlayerActivity:307`) and the cover art
(`RecordType.getBgImg()`, `RecRecordListAdapter.convert():20-25` and
`StyleThreeProgramRecAdapter:10-11`, loaded with Glide). Only the first was
ported. `rec_url()` was split into a shared `ts_url(rel)` and `enrich_rec()`
now attaches `playUrl` **and** `bgImgUrl`.

### F5 [H] the VOD screens read fields `VideoPosterBean` does not have
The bean's getters are `name`, `name_1`, `posterImage`, `introduction`,
`screenTime`, `director`, `actors`, `area`, `year`, `language`, `typeName`,
`keyword`, `price`, `id`, `typeId`, `clickRate`. The port asked for `videoName`,
`imagePath`/`cover`/`icon`/`poster`, `synopsis`/`description` and `duration` —
**none of which exist** — so against a real head-end the grid caption, the
poster, the detail title, the synopsis and the runtime were all blank. Added
`vodName()` (through `nm()`, i.e. `getName()`/`getName_1()` per
`IptvSP.getSelectLanguage()`, default 1), `vodPoster()`, `vodSynopsis()`,
`vodRuntime()` and `vodPrice()` (prefixed with `Settings.getSymbol()` per
`VodDetailActivity.initData():436` / `showSubmitDialog():407`). The old keys
remain as fallbacks for the synthetic items this UI builds itself.

### F6 [C] the VOD play URL was never resolved — no film could start
`VideoPosterBean` carries **no url field**. The APK flow is
`playVodVideoData(vodId)` → `GetVodUrl?vodId={id}` → `List<VodVideoBean>`
`{id, number, url, videoName, vodId}` → `selectOrPlay():382` plays index 0 for
a single episode, or shows the number dialog for several. The port handed the
**poster bean** straight to `startPlayer("vod", v)`, so every VOD click reached
the player with nothing to play. `Api.get_vod_url()` existed but had **zero
callers in the UI**. Added `playVod(v)`: fetch the list, drop beans with no
source, sort by `number`, play the first and pass the whole list as the
player's side list, opening it immediately when there is more than one episode
(the APK's number dialog, without inventing new chrome).

### F4 / F7 — not defects (verified, do not "fix")
- **`vodFreeMinutes`**: zero call sites outside `bean.Settings`. Dead field —
  there is no trial-minute logic to port.
- **`timeshiftDays` / `timeshiftHours`**: zero call sites. Dead.
- **`timeshiftPlayIp` / `Port` / `Path` / `Protocol`**: zero call sites
  (already recorded above). Dead.
- **There is no pause-live timeshift feature in this APK.** `isTimeshift()` is
  read only by another bean (`LiveProgEpgDataBean`); `getTsStartTime()`,
  `isTimeshifting()` and `setTimeshifting()` have **zero** non-bean readers.
  "Timeshift" here means recorded-programme playback only, which is what C9/F3
  cover. Do not add a live-pause buffer on the strength of those field names.
- **`tfPlayerFlag` vs `playerFlag`**: `VodDetailActivity.openPlayer():344`
  chooses `VodPlayerIjkActivity` when `getTfPlayerFlag() == 1`, while live uses
  `getPlayerFlag()`. Both are now stored (`_srv_tfPlayerFlag`) and surfaced in
  `/api/config.server`; the port has one MSE/VLC player, so there is no second
  activity to select — recorded, no code change.

---

## G. Round-43 audit — parameter shapes and the remote-control WebSockets

Third pass with the same method (read the decompiled call site, then read our
call site, then reconcile). Two findings changed the method itself:

**Method correction 1 — the "zero call sites" test had a blind spot.**
Round 41 counted call sites with `getUrl("Tag")`. The APK also builds tags by
*concatenation*: `getUrl("GetWelcomWord?mac=" + mac)`
(`WelcomeStyleOtherActivity.getWelcomeWordData():332-338`). A regex anchored on
the closing quote misses those. Every tag previously rejected as dead was
re-tested against a substring scan (any string literal containing the tag name,
both versions). Result: all 13 still have **zero** references — the C-section
rejections stand. `GetWelcomWord` and `GetSubtitleStyle` were already
implemented, so nothing was missed in the shipped code.

**Method correction 2 — a parameter census over a fixed text tail over-reports.**
Extracting `[?&]name=` from a ~1000-char window after `getUrl(...)` bleeds into
the next statement, and dict-built parameters on our side are invisible to it.
Of 19 flagged tags, most were artifacts. Every row below was confirmed by
reading both sides in full.

### G1 — `GetAdvImage` had no `languageCode` support
`StyleOneHomePageFragment.getWifiBgPic():112-128` (and the StyleTwo twin) send
`?mac=&type=15&languageCode={getSelectLanguage() != 0 ? 1 : 2}`. Every other
call site sends only `mac` and `type`. `Api.get_adv_image()` could not express
the third parameter, so that screen could never be ported faithfully.
**Fix:** optional `language_code` argument, omitted unless a caller passes it;
`PARAM_ALIAS["languageCode"]` added so `/api/call` can reach it.
**Census of all 13 `type` values** (each verified at its call site): 0 main PPT,
1 welcome PPT, 2 title, 3 live watermark, 5 `BaseActivity`, 9 home picture ad,
11 boot/city lookup, 12 manager signature, 13 service picture, 14 wakeup
picture, 15 wifi background, 17 welcome-word title, 18 home-page picture. The
six our UI uses (0, 1, 2, 3, 12, 17) are all genuine — no invented types.

### G2 — `apk/getClientBackgroundVideos` sent a parameter that does not exist
`MainStyleThirdActivity.getBgVideo():958` builds `?mac=` only. Our
`get_bg_videos(type_=0)` always appended `type=0`. A strict head-end may reject
an unknown parameter or answer differently.
**Fix:** `type` defaults to `None` and is sent only when a caller asks.

### G3 — `apk/getWeatherDays` sent `mac`
`BaseApplication.getWeather():518-524` and both welcome activities call
`getUrl("apk/getWeatherDays")` with **no parameter at all** — the head-end
answers for the city already held in `Settings.city`.
**Fix:** no parameters.

### G4 — `GetHotel` sent `mac` and could not send `typeId`
`HotelIntroduceActivity:87` sends nothing; `HotelIntroAlbumActivity:64` sends
`.params("typeId", getIntent().getIntExtra("ALBUM_TYPE_ID", -1))`. Neither
sends `mac` — ours was invented.
**Fix:** optional `type_id`; `mac` dropped.

### G5 — `GetMusicList` hardcoded the wrong language (real user-visible bug)
`MusicDetailActivity.getAlbumMusicList():124-129` sends
`?albumId=&tvType=0&languageType={IptvSP.getSelectLanguage()}`, and
`getSelectLanguage()` is `kv.decodeInt("select_language_flag", 1)` — **default
1**. Our backend defaulted `language_type=0` and `app.js:3413` passed `0`
explicitly, so the port always requested the *other* language's track list.
**Fix:** the backend now defaults to the stored `select_language_flag`; the UI
no longer overrides it.
*Not a defect:* `StyleThreeMusicActivity:113` keys the same tag by
`musicCategoryId` (intent `MUSIC_TYPE_ID`). That is a different screen; its
variant is recorded here rather than ported, since our UI follows Style One.

### G6 — `GetSubtitleStyle` sent `mac`
`MyService.getSubtitleStytle():118-123` passes the bare `getUrl(...)` to
`HttpUtil` with no query. **Fix:** no parameters.

### G7 — the control WebSockets never acknowledged (dead channel)
`WebSocketService$1.onOpen():33-40` calls `sendMsg()`, and
`onMessage():19-28` calls `sendMsg()` **before** dispatching. `sendMsg():187-197`
sends `WebSocketSendDataBean{status:200, msg:"成功", hotelId:"201",
roomNumber:"8688"}` — note the literals `201`/`8688`, which are *not* the
request headers' `1001`/`1001` (`initSocketClient():150-151`). Our client sent
`{"type":"ping"}` every 20 s instead, a shape the head-end does not define, and
never acknowledged a single message.
**Fix:** `WsClient` gained an `on_open` hook; `WsManager.ACK` is the exact bean
JSON, sent on open and after every inbound frame. Verified over a real socket:
the mock records two acks per exchange.

### G8 — the room-volume socket parsed the wrong bean
`VolumeWebSocketService.initSocketClient():81-95` opens
`ws://{ser}/iptv2/websocket/{URLEncoder.encode(roomNumber)}` and decodes
**`VolWebSocketBean{mute:boolean, roomNumber:String, type:int}`**
(`VolumeWebSocketService$1.onMessage():13-31`), applying it only when it differs
from the current mute flag. Our `_on_vol` parsed `control_type`/`value` — the
*other* socket's schema — so **no message ever matched** and the whole room
socket was inert.
**Fix:** `_on_vol` now decodes `mute`, ignores repeats, remembers the pre-mute
level, and restores it on unmute.

### G9 — `type` is a String, and pings were answered with empty text frames
`WebSocketRecvDataBean.type` is `String` and `dealPrgData():70-82` dispatches
with `contentEquals("1")`/`"2"`/`"3"`. Our comparison was numeric, so a
spec-compliant head-end sending `"1"` never dispatched. Separately,
`WsClient.run()` answered a server **ping** with a zero-length **TEXT** frame
instead of a **PONG** (opcode `0xA`), which a strict peer reads as garbage.
**Fix:** `type` is normalised via `str()`; `_send_frame()` added and ping →
`0x8A` pong; inbound pongs now reset the heartbeat timer.

### G10 — every control message was dropped on the floor
`_on_prg` re-emitted raw JSON to `self.listeners`, and **`add_listener()` had
zero callers** in the whole repository. There was also no path from the backend
to the browser, so a head-end "force channel change" could never reach the UI.
`dealPrgData():70-102` semantics now implemented in full:
- `type "1"` → live change. `LivePlayerActivity:774-791` reads `value` as
  `dest_prg_info`: an **integer is a 1-based channel number**, converted to a
  0-based position with `-1` clamped to `0`; anything else is a **channel
  name** (`isEnterPrgStr = 1`).
- `type "2"` → VOD control; the APK only logs it (`:76-78`). Surfaced as
  `prg_other` for diagnostics rather than silently swallowed.
- `type "3"` → volume, dispatched by **`control_type`**, not `type`.

**Fix:** a bounded 100-entry event queue with a monotonic `seq`, drained by
`GET /api/ws/events?after=N`, plus `drainWsEvents()`/`startWsPoller()`/
`jumpToChannelIndex()`/`jumpToChannelName()`/`setVolumePct()` in `app.js`
(1.2 s poll, wired into `boot()`).
**Route-placement bug found while verifying:** the endpoint was first added
inside `do_POST`, so every browser GET returned `{"error":"not found"}`. Moved
into `do_GET` and re-verified end to end.

### G11 — the handshake over-read swallowed the first frame (data loss)
`WsClient._connect()` looped `recv(4096)` until it saw `\r\n\r\n` and discarded
everything after it. A head-end that pushes a command immediately after the
upgrade delivers the 101 response **and the first frame in one segment** — those
bytes were thrown away, so the first control message vanished and the reader
then blocked until timeout. Reproduced live: the mock sent
`{"mute":true,...}` straight after the handshake and the client logged
`TimeoutError` with an empty event queue.
**Fix:** the remainder is kept in `self._rbuf` and `_recv_exact()` drains it
before touching the socket. Covered by deterministic tests (a scripted socket
returning both in one `recv`, plus a 126-length frame split across the
boundary).

### G12 — an explicit volume left the room muted
After G8/G10 were wired, an end-to-end run showed `{"volume": 55,
"muted": true}` — the level changed but the mute flag did not, so `applyVolume()`
in the UI would have kept the player silent while reporting 55.
`dealVolumeData():104-134` keeps no separate mute flag: muting *is* volume 0
with the old level remembered, and it always ends in `setStreamVolume(...)`.
**Fix:** for `control_type` 1/2/4, a resulting level > 0 clears `muted` and
refreshes the remembered pre-mute level. `control_type` 3 (`on`/`off`) is
exempt so it still mutes.

### Verified end to end against the mock head-end
`tools/mock_iptv_server.py` now answers the WebSocket upgrade on both paths and
exposes `GET /mock/ws?kind=prg|vol&...` to inject a control message and
`?log=1` to dump what it received. Observed with the real backend running:
force-channel `value=9` → `channel_number: 8`; `value="GEM SPORT HD"` →
`channel_name`; `type=3&control_type=4&value=55` → volume 55 and unmuted;
room `mute=1` → volume 0, `mute=0` → level restored; two acks per exchange.

### Tests
`tools/smoke/test_ws.py` — **58 assertions, 0 failures**, in three layers:
unit (bean schemas, all volume cases, malformed payloads, the event queue, the
ack JSON), wire (a real TCP server: handshake, request line, both literal
headers, ack-on-open, ack-after-message, PONG opcode, decoded event), and a
deterministic G11 regression. `tools/smoke/test_picker.js` still passes
(35 assertions) — no regression in the round-39/42 playback work.

### Not defects (round 43)
- `GetWelcomWord?mac=` and `GetSubtitleStyle` were already implemented; only
  the latter's spurious `mac` was wrong (G6).
- The 13 remaining unreferenced WebTag values stay unimplemented — re-verified
  with the corrected substring method on **both** versions (2.7.2.06 and
  2.7.1.71), still zero references. Their parameter shapes are unknowable, and
  inventing them is what produced G2/G3/G4/G6 in the first place.
- `type=15` wifi-background screen and the StyleThree `musicCategoryId` music
  variant are absent from our UI by design (round 41: no visual parity
  required); the backend can now express both if they are ever added.

### G13 — the source bundle shipped no evidence, and its tests could not run
Two defects in the delivery itself, found by unzipping the artifact and
following its own instructions:

1. `MODE=source` in `tools/build_package.sh` is documented as "the whole
   program source, for review", but it copied only two build scripts from
   `tools/`. It omitted `analysis/DEFECTS_R39.md` (the register every fix cites)
   and the whole test harness, so a reviewer received code with no way to check
   a single claim made about it. **Fix:** the bundle now carries
   `DEFECTS_R39.md`, `mock_iptv_server.py`, `extract_headend.py`, `mock_img.png`,
   `smoke/{test_ws.py,test_picker.js,smoke.js,package.json,package-lock.json}`
   and a new `TESTING.txt` giving the exact commands. `node_modules` is
   deliberately excluded — it is regenerable from `package.json` and would dwarf
   the source. 525 → 536 entries, +65 KB.

2. Shipping them exposed a second defect: **both harnesses hardcoded the
   repository layout.** `test_ws.py` walked up three levels to
   `windows_app/app/iptv_backend.py` and `test_picker.js` did the same for
   `app/web/app.js`; inside the flat bundle (`PARDIK-SOURCE/smoke/` →
   `../app/`) both died — `FileNotFoundError` and an unread `app.js`. The first
   bundle built with the new files therefore shipped tests that could not run,
   which is worse than not shipping them. **Fix:** each harness now walks up
   from its own directory trying `windows_app/app/…` and `app/…` at every level,
   so one copy works in both layouts. Verified by extracting the bundle to a
   clean directory and running both: 35 and 58 assertions, 0 failures.
