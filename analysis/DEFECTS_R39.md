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

## H. Round-44 audit — the first pass with a real ffmpeg executing the code

Rounds 39-43 read the APK and reconciled it against our source, and ran the
protocol/UI harnesses. None of them ever executed a frame of video: the sandbox
had no `ffmpeg`, so `find_ffmpeg()` failed, every playback path short-circuited
and the six `smoke.js` errors were written off as environmental. Round 44 put a
real ffmpeg on PATH (`vendor/ffmpeg`, Linux n9.0.2 extracted from the
`imageio-ffmpeg` 0.8.2 manylinux wheel) and ran the whole app against the mock
head-end with actual media.

**Method correction — "the six smoke errors are environmental" was false, and
it was recorded as a do-not-chase instruction in three consecutive rounds.**
With a real ffmpeg present the same six failures reproduced exactly. Root
causes: four were a genuine dialog-timing defect in the app (H4) plus a fixed
4 s sleep in the test, and two were the test clicking a bouquet row and then
asserting that a channel had started (H6). A test failure that survives the
removal of its suspected environmental cause is not environmental. The shipped
`TESTING.txt` repeated the false claim verbatim ("Six errors are expected … they
are environmental"); it now says **expect zero errors** and explains why the
earlier claim was wrong.

### H1 — the escalation regex could not see a 4:4:4 source
`BAD_VIDEO_RE` (`windows_app/app/iptv_backend.py`, ~2298) is what decides that a
stream cannot be handed to the browser's MSE and must be re-encoded. It listed
profile *names* (`High 10`, `Hi422`, `4:2:2`, `hevc`, `mpeg2video` …) but not
`High 4:4:4 Predictive` / `Hi444`, and no pixel format at all. A 4:4:4 source
therefore took the `-c:v copy` path into HLS, the browser failed with
`MEDIA_ERR_DECODE` and `_maybe_escalate` stayed silent — a black screen with the
decoder blamed for a container/codec mismatch.

Reproduced with real ffmpeg against `tools/mock_media/test.ts`, which the mock
generates as **h264 (High 4:4:4 Predictive), yuv444p(progressive), 640x360,
25 fps** (libx264 keeps lavfi's 4:4:4 input when no `-pix_fmt` is given). The
copy-mode segment served to the browser was 535,424 B, decoded cleanly in ffmpeg
(`Duration 00:00:10.04`, byte 0 = 0x47 with a sync byte every 188 B) and was
simply not MSE-safe.

**Fix:** added `Hi444|4:4:4|yuv422p|yuv444p|yuv420p1[02]le|yuv422p1[02]le|yuv444p1[02]le`.
`yuvj420p` is deliberately *not* matched — it is 8-bit 4:2:0 full range and it
plays. **Verified end to end:** the same `/stream/play` request now reports
`mode=transcode escalated=True`, the backend notes `codec '…High 4:4:4
Predictive…' not MSE-safe - restarting in transcode mode`, and the
post-escalation playlist (`TARGETDURATION:2`, `MEDIA-SEQUENCE:5`) serves
`seg00005.ts` → HTTP 200, 103,964 B, probing as **h264 (Main), yuv420p(progressive),
640x360, 25 fps** + **aac (LC), 48000 Hz, stereo**. Regression table run against
the imported `BAD_VIDEO_RE`: **8/8 correct, 0 problems** — flags the 4:4:4 repro,
High 10, 4:2:2, hevc and mpeg2video; passes Constrained Baseline/yuv420p, plain
Main/yuv420p and `yuvj420p`.

### H2 — the comment above that regex was factually wrong, and it is why H1 survived
The comment claimed the ffmpeg banner carries **no** `pix_fmt`, so the `yuv*`
alternatives in the pattern were dead code. That premise is false. `_drain`
(line ~3146) passes `_maybe_escalate(txt)` the **whole stderr line**, which does
contain the pixel format:

    Stream #0:0[0x100]: Video: h264 (High 4:4:4 Predictive) ([27][0][0][0] / 0x001B), yuv444p(progressive), 640x360 [SAR 1:1 DAR 16:9], 25 fps, …

Only the separate `self.codec` capture (which stops at the first comma) lacks
it. A wrong comment next to a regex is how the regex stays wrong: it told the
next reader that the obvious fix was pointless. **Fix:** the comment now records
which string each consumer actually receives, so the `yuv*` alternatives cannot
be "simplified" away again.

### H3 — `package-lock.json` was git-ignored, so `npm ci` could not run
`.gitignore:14` ignored `tools/smoke/package-lock.json`. Consequences: a fresh
clone could not run `npm ci` at all (no lock file), even though the source
bundle's own generated `TESTING.txt` instructs the reviewer to run exactly that;
and `build_package.sh` copies the lock with `|| true`, so the shipped bundle was
non-deterministic — it contained a lock only if the build machine happened to
have one. **Fix:** replaced the ignore line with a comment explaining why the
lock is committed. `npm install` produced a 28,037 B lock (63 packages);
`rm -rf node_modules && npm ci` → exit 0, jsdom loads.

### H4 — the live-playback check opened its dialog only after it had finished
`runDiagnose()` in `windows_app/app/web/app.js` awaited `/api/diagnose` and only
then opened `#input-modal`. That endpoint blocks: measured **6.013 s on three
consecutive runs** locally, because `_multicast_probe(secs=3.0)` makes two passes
(a blind bind and a group bind). In the field it is far worse — RTSP is 4 s
connect + 3 s read, `media_ports` is 3 × 0.8 s and the head-end TCP probe is 4 s,
so ~20 s. For all of that time the only feedback was a "…" in one settings row:
the guest had no idea whether the app was working, hung, or broken, and the
natural response is to close it.

**Fix:** the dialog now opens **immediately** with a pending `diag-item`
("در حال بررسی…" plus an explicit do-not-close hint) and pending ok/cancel
handlers; a fetch failure fills the dialog with a bad row instead of returning
silently. Four new i18n keys (`diag_running`, `diag_running_hint`, `diag_failed`,
`close`) in all three locales — 279 keys total. **Verified:** `[diag] opened
within 400 ms = true | pending row = …در حال بررسی…`, then 18 result rows.

The test side had the same defect in miniature: `smoke.js:463` did
`diagRow.click(); await sleep(4000)` against a 6.013 s endpoint, so it asserted
on an empty dialog. A fixed sleep in a test is itself a bug — it now polls until
the rows appear, and asserts the immediate open **separately** from the eventual
content so the two failures stay distinguishable.

### H5 — the diagnose hints named a machine nobody had probed
The `timeshift_http` failure hint told the user to open
`http://10.21.0.10:8060/` — a **literal**, while `probe_timeshift_background()`
resolves the host from `server_settings.timeshiftServerIp` (falling back to
`SETTINGS.server_ip`) and the port from `timeshiftServerPort` (falling back to
8060). On any install that is not the factory default the hint sent the user to
a different machine *and* a different port than the one just tested. The
`media_ports` hint had the same habit, hardcoding "control port 8030".

**Fix:** a single `timeshift_base()` helper is now the source of truth for both
the probe and the hint, so they cannot drift again; the recorded base is kept in
`TIMESHIFT["base"]` and the hint prints it. `media_ports` prints the configured
`server_port`. `RecPlayerActivity.playRecProg:307` is the APK authority for the
`timeshiftServer*` precedence. **Verified with a non-default port on purpose:**
the mock advertises `timeshiftServerPort=9090`, and the hint now reads
`http://127.0.0.1:9090/` — the old code would have printed `10.21.0.10:8060`,
wrong on both halves.

### H6 — the smoke test never actually played a channel (test defect, 2 errors)
`renderNav()` renders **both** bouquets and channels into the same `#pkg-list` as
`.pkg-item`; a bouquet row additionally carries `.pkg-menu`. Two places in
`smoke.js` clicked a single `#pkg-list .pkg-item` — which is always a bouquet at
that point — and then asserted that playback had started:

* the live-flow check asserted a pre-roll advert, and reported
  `expected a pre-roll advert on channel 1 (GetNextAdv)`;
* the m3u check asserted `active()==="scr-player"` and reported
  `a playlist channel did not start` with `src = ` empty.

The advert feature itself was never broken. An instrumented harness
(`tools/smoke/test_ad.js`, which records every request the page makes) proves the
full chain works: `GetNextAdv?liveId=1` → `status:200` with
`resource{url:/iptv2/vod/ad.mp4, allowSkip:true, countTime:"6"}` →
`#ad-countdown` visible ("۶ ثانیه │ شمارش معکوس آگهی") → `#video.src` =
`/stream/play?src=…ad.mp4` → screen `scr-player`. **Fix:** both places now drill
into the bouquet first and then click a `.pkg-item` *without* `.pkg-menu`.
`smoke.js` reports **ERRORS (0)**.

### H7 — a clean ffmpeg exit was a state the watchdog could not represent
`StreamSession.check()` guarded its dead-path with `poll() not in (None, 0)` —
it only ever looked at **non-zero** exits. A clean exit (code 0) then fell
through *both* branches: the first was skipped by the `!= 0` test, and the
`elif self.alive()` stall watchdog cannot run once `poll()` returns any number.
Nothing at all happened. The session sat `alive=false / error=null /
restarts=0` indefinitely, so a viewer whose channel stopped got no message, no
retry and no recovery except picking another channel by hand.

**Measured, not reasoned.** The pre-fix backend was extracted from HEAD
(`git show HEAD:…`), run on a separate port with its own `IPTV_DATA_DIR`, and
driven by `tools/smoke/test_h7_eof.py` against a finite MSE-safe source while
re-requesting the playlist exactly as a player would. Old code:
`alive=False restarts=0 error=None`, unchanged for the whole 55 s window. New
code on the same input: `restarts=0 → 1 → 2`, then
`error='source ended: the stream reached end-of-file (ffmpeg exit 0) - the
head-end stopped sending this channel'`, and `/stream/play` returns HTTP 500
with that same text as JSON, which is what drives the UI panel.

**Correction to my own first claim about this item.** I initially reported that
the playlist was left open-ended, so an HLS client would poll a manifest that
can never advance. That part is **wrong**: measured on the *old* backend's data
directory, `#EXT-X-ENDLIST` was present — ffmpeg's HLS muxer writes it itself
when it finishes cleanly. The observable symptom is therefore a stream that
simply stops with no explanation, not an infinite poll. The added
`finalise_playlist()` is kept as a defensive measure for the case ffmpeg is
*killed* rather than finishing (watchdog kill, GC, abrupt source death — where
no ENDLIST is written); it is idempotent and checks for an existing tag.

`safe.ts` is now generated by the mock's `ensure_media()` (h264 Main/yuv420p,
10 s) because `/stream/play` only opens an HLS session for `rtsp`/`udp`/`mpegts`
kinds — an http `.mp4` is proxied raw and creates no session at all, so it
cannot exercise this path.

### H8 — the player never listened for a stream ending, then blamed the decoder
Every `onended` in `app.js` belonged to the boot video, the welcome video, the
background videos, the background music or the advert (`playAd`) — and
`finishAd()` sets `video.onended = null`. The **main player had no `onended`
handler**, so when a live channel's stream ended (which is exactly the H7
condition, and which ffmpeg signals by writing `#EXT-X-ENDLIST`) the element
fired `ended`, nothing listened, and the guest was left on a frozen last frame.

**Fix:** `playItem` now arms `video.onended`, guarded by `S.ad` (the advert owns
that case) and `S.cur === "scr-player"` (the guest may have left), and routes
into `showPlayerError(…, { ended: true })`, which already owns the whole
recovery ladder. A new rung replays the *same* source once — on a continuous
live feed a clean end usually means the head-end hiccupped — before spending a
source fallback. `endRetried` is reset in the same place as `mcRetried`/`falls`
(the `keepRetry` branch of `playItem`) so zapping to another channel gets its own
replay and the manual retry button restores the full ladder.

Following that rung exposed a second, smaller defect: the panel's headline was
chosen by a regex that only distinguished "no data" from everything else, so an
ended stream was titled **"کدگشایی ویدئو ناموفق بود"** ("Decoding video
failed!") while its own detail line correctly said the stream had ended — the
same "blame the decoder for the network's sin" mistake the adjacent comment
already complained about, now for a third cause. **Fix:** an explicit
`ended` case sets the headline to `stream_ended` ("جریان این کانال تمام شد؛
سرچشمه دیگر داده نمی‌فرستد"), matched on `opts.ended` *or* the backend's own
wording, since the panel can also be reached from a later rung that no longer
carries `opts.ended`.

**Verified** by `tools/smoke/test_h8_ended.js`: `#video.onended` is armed after
`finishAd()` cleared it; the first `ended` produces exactly one new `play()`
call (the replay — note that `#video.src` is *unchanged*, because the fix
replays the same source, so a network counter cannot observe it in jsdom); and
repeated events are bounded, reaching the panel on the third attempt with the
honest headline. No console errors.

### H9 — `.gitignore` un-ignored the two build outputs
`dist/*` was followed by `!dist/*.zip` so the committed APK code/diff bundles
would survive — but that also un-ignored **every** zip in `dist/`, including the
two build outputs: a 99,710,252 B portable bundle and a 12,604,224 B source
bundle. `MANIFEST.json` records both as `in_git: false` with the reason "at the
100 MB single-file limit of both GitHub and Drive", yet nothing enforced it. Any
`git add -A` run after a build would have committed ~112 MB of binaries.

**Fix:** two explicit patterns after the un-ignore rule —
`dist/PARDIK-IPTV-PORTABLE-*.zip` and `dist/PARDIK-SOURCE-*.zip`. **Verified:**
both new outputs report IGNORED, while all three APK evidence bundles (which the
register cites by name) remain tracked, and `git add -A` stages only
`.gitignore` and `dist/MANIFEST.json`.

### Environment and verification for this round
Real ffmpeg `n9.0.2` at `vendor/ffmpeg` (git-ignored), mock head-end on :8030
(`MOCK_PROTOCOL=mscore MOCK_TSM=1`), backend on :8799 with `IPTV_FFMPEG` set.

| check | result |
|---|---|
| `node tools/smoke/test_picker.js` | 35 assertions, all pass |
| `python3 tools/smoke/test_ws.py` | **58 PASS / 0 FAIL** |
| `BASE=… node tools/smoke/smoke.js` (180 s, real ffmpeg) | **ERRORS (0)** — was 6 |
| `python3 tools/smoke/test_h7_eof.py` | **PASS** (twice, stable) |
| `node tools/smoke/test_h8_ended.js` | **PASS** |
| `node tools/smoke/test_ad.js` | advert chain proven end to end |
| `/api/diagnose` | 10 PASS / 6 FAIL — unchanged from before the fixes |
| `py_compile` / `node --check` / `bash -n` | all OK |

The six remaining `/api/diagnose` failures are environmental and were verified
not to be regressions (identical before and after): `ip_address` (the sandbox
adapter holds 169.254.0.21), `firewall_rules` (a Windows-only marker),
`media_ports` (the mock does not listen on 554/8060/8080), `timeshift_http`
(it does not listen on 9090 either), `headend_protocol` (`protocol=mscore` with
no MStar middleware on this machine) and `multicast_recv` (0 bytes — no
multicast in the sandbox).

---

## I. Round 46 — the execution/playback path, re-reconciled against the field

Field report driving this round, verbatim in substance: the news channels are
good; **sometimes several VLC windows open for no reason**; the IRIB bouquet is
good but **HD channels drop out** (the resident's own diagnosis: a weak cable);
**some channels still do not run at all**; start-up of the working channels
improved but **must improve further**.

Every item below was reproduced or measured before it was changed. The
`analysis/HANDOFF_REPORT.md` open question #6 had already predicted P1 in round
30 ("is there a state where the hand-off happens twice, or a hand-off to a dead
group happens for no reason?"); the field confirmed it.

### P1 — four VLC hand-off sites, no dedupe anywhere: several windows per channel
`play_with_vlc()` did an unconditional `subprocess.Popen` with **no record of
the process it had just started**, so every call opened one more window. On the
page there were **four** independent `POST /api/external_player` sites (the
`use_vlc_paly_live_prg` hand-off in `playItem`, the M1-new udp path in
`showPlayerError`, the once-per-channel path, and the error-panel button) and
**eight** triggers that reach `showPlayerError()` (hls.js fatal detail, setup
exception, stall watchdog, audio-only detector, element error, H8 stream-ended,
udp no-data, window js error). The udp path sat **earlier in the function than
the `S._vlcHanded` guard** and had no guard of its own, and nothing tore the
internal player down after a successful hand-off — so it kept failing and kept
asking.

**Measured before the fix:** `tools/smoke/test_p1_vlc_spawn.js` drove a real udp
channel through the cascade and counted **four identical spawns**
(`{"url":"udp://224.3.0.3:10003","title":"العالم"}` ×4) — four windows for one
channel, exactly the field symptom.

Separately, `S._vlcHanded` was set and **never cleared**, so a channel handed to
VLC once could never be recovered again for the rest of the process even after
the resident closed that window.

**Fix, two layers.** Backend (the choke point every caller must pass): a
`VLC_LOCK`-guarded single owned process — the same url inside
`VLC_RESPAWN_SECS = 8` returns `ok/reused` without spawning; a different channel
**terminates** the previous player instead of adding one; `force=true` is an
explicit replay; a new `/api/external_player_stop` closes only the process *we*
spawned. Page: one funnel `vlcHandoff()` that carries the shared
once-per-channel guard and, on success, **destroys hls.js, clears the watchdogs
and detaches `onended`/`onerror`** so no further trigger can fire from a stream
VLC already owns; the guard is cleared on a fresh user-initiated play (the same
lifetime H8's `endRetried` has); `stopExternalPlayer()` runs when the internal
player is committed and when the resident leaves the player screen.
`tools/smoke/test_p1_vlc_dedupe.py` counts **real `Popen` calls** with a fake
`vlc.exe`, because that count is precisely the number of windows on screen.

**Verified:** 27/27 backend assertions (five requests → one process; a different
channel replaces rather than adds; both spellings `udp://224.3.0.2:10002` and
`udp://@224.3.0.2:10002` dedupe to the same player — the sourceless-group
rewrite runs *before* the comparison, which is load-bearing); and the page test
now reports **1 window total**, with the 5-trigger cascade adding exactly one
and two stop calls proving the page closes what it no longer needs.

### P2 — a dropout cost the IGMP membership, and a capped socket was invisible
Two things in our own code made an HD dropout worse than the cable did.

**(a) Killing the join.** For a multicast session that had already delivered
media the stall leash was `STALL_SECS_MC = 25`: 25 s without a new segment and
the watchdog killed ffmpeg — which **drops the IGMP membership**, and on this
head-end a dropped group goes cold again, so recovery costs another ~45-60 s. A
transient glitch became a permanent outage, by the watchdog meant to report it.
Worse, `_restart()` left `first_media` set, so the rejoin took the **20 s socket
timeout and the short leash of an already-warm source** — three fast failures
and a dead channel.

**Fix:** `MC_RESUME_GRACE = 60` for a multicast session that already played (a
first join keeps `MC_FIRST_GRACE = 75`, unicast keeps `STALL_SECS = 12`);
`_restart()` clears `first_media` for multicast because a rejoin *is* a fresh
join. The page still reacts at 15 s with its own stall watchdog, so the resident
gets an immediate honest message and the VLC option while the backend holds the
join. Both decisions are now methods (`socket_timeout_us()`, `stall_grace()`) so
they can be asserted per state instead of trusted in a comment.

**(b) The socket buffer.** ffmpeg asks for 8 MB and the OS silently grants what
it likes — on Windows the ceiling is system-wide (AFD / `MaxUserUdpBuff`). An HD
feed overruns a small socket and drops packets while a lower-bitrate news channel
on the *same* cable plays fine: that is precisely "news is good, HD drops out",
and it is **not** the cable. The warning was sitting unread in the log tail.

**Fix:** `RCVBUF_RE` parses ffmpeg's own line, the session records
`{"want", "got"}`, `/api/streams` exposes it, and `rcvbuf_note()` names it in the
failure text on both the pre-media exit branch and the stopped-mid-watch branch,
so the two causes can be told apart instead of both reading "no data".

**Verified:** `tools/smoke/test_p2_hd_dropout.py` 21/21 — the leash for every
state, the rejoin-is-fresh rule, the regex, the no-false-alarm cases (a
full-size grant says nothing), and **end to end against a real ffmpeg run**: the
cap was captured as `asked 8388608, granted 425984` and the resident-visible
error names it.

### P3 — a dead channel took 80.24 s to admit it
Measured, not estimated: `tools/smoke/test_p3_start_latency.py` timed
`/stream/play` for `udp://224.3.0.3:10003` at **80.24 s**. The cause was
arithmetic: `-timeout 20000000` (20 s) kills ffmpeg on a silent group, the
restart ladder ran twice more, and each attempt paid the same 20 s — three
waits plus tick alignment. Two consequences beyond the delay: `MC_FIRST_GRACE =
75` on the *alive* branch was **unreachable dead code** for a silent group
(ffmpeg always died at 20 s first), and every `start()` re-ran
`schedule_multicast_probe(force=True)`, so one channel produced **three probe
passes** over three groups, up to 6 s each (blind pass then group-bind), of
socket reads competing with the very feed being received.

**Fix:** the restart ladder is for a source that **stopped mid-watch** — a
session that never delivered a byte has already served its whole first-join
grace, so the failure is named at once (`had_media` gate); the first join on a
machine that *does* receive multicast is held for the full warm-up grace instead
of being killed and re-joined (one join, held, so the picture appears the instant
the head-end starts transmitting, with no gap to miss); a machine where nothing
has ever flowed keeps the short 20 s fuse rather than being told a 75 s lie
(`MULTICAST["ever"]`, set by the probe **and** by media actually arriving, since
the list-load probe only visits three groups); the probe runs only on the first
attempt; and the death note is written **once** instead of on every 5 s
maintenance tick (minutes of identical `CONNECTION` lines were captured during
the measurement).

**Verified:** the same channel now answers in **21.5–24.6 s** (was 80.24 s),
with `restarts = 0` (was 2), **one** probe pass (was three) and **one** death
note. A working source still starts in **0.25–1.0 s** with its first segment at
0.25 s — so the remux pipeline was never the bottleneck and was left alone.

### P4 — a recorded failure was cached forever
`StreamEngine.ensure()` replaced a session only when `s.error is None`, so once
a source had recorded **any** error the engine returned that same dead session
for the rest of the process: every later `/stream/play` answered the identical
HTTP 500 and the only way back was restarting the app. On this head-end that is
the common case, not a corner case — a channel selected during the cold-group
warm-up records `no-data`, an HD feed that glitches once records a stall, and
both stayed dead afterwards even once the group was flowing. It also feeds P1: a
channel that can only ever answer 500 drives the page's error ladder on every
attempt.

Found by accident and then kept as the repro: `tools/mock_media/` had been wiped,
`safe.ts` 404'd once, and it kept answering the **stale 404** after the file was
regenerated.

**Fix:** `error` became a property that stamps `error_at` on the first recorded
failure (a property because `error` is assigned from five places and a rule that
misses one silently keeps that failure cached); `ensure()` replaces a dead,
errored session once its failure is older than `ERROR_RETRY_SECS = 20`, and that
retry constructs the session with `clean=True`. The constant is published in
`/api/config` so the test and the overlay follow the shipped value instead of
hardcoding one that can drift.

**Verified:** `tools/smoke/test_p4_stale_error.py` 11/11 — a missing source fails
loudly in ~12 s, an immediate repeat is the *same* cached failure in 0.0 s (so a
page polling a dead group cannot respawn ffmpeg in a tight loop), a retry inside
the window still fails by design, and **after** it the same source answers
**200 in 0.3 s** with a real playlist and a real 2,487,804-byte segment.

### P5 — a stale playlist from a previous run was served as if fresh
`playlist_for()` stops waiting the moment `index.m3u8` **exists**, and a session
dir outlives the process that wrote it. So after any restart, the first request
for a previously watched channel was served the *previous run's* playlist without
waiting for ffmpeg at all.

**Measured:** session dir `155d10c94a1de5fb` held a playlist with mtime
**17:17:24** while the serving process started at **17:24:32** — 478 s stale —
and `seg000.ts` answered in **0.02 s**. hls.js then requests segments
`delete_segments` removed long ago, 404s, and the page walks its error ladder:
one more way a VLC window appeared "for no reason", and one more way a working
channel looked broken. It also silently falsified the P3 measurement until the
0.02 s gave it away.

**Fix:** `PROCESS_START` plus a purge of any inherited dir whose playlist
predates this process. The in-process cases are untouched — a watchdog live
restart and the reaper's deliberately-kept finished VOD sessions reuse the
session **object**, so they never construct one over a dir they still own, and
the media-sequence continuity that restart depends on survives.

**Verified:** the same sources now answer in 0.25–0.27 s with the first segment
at 0.25 s (real remux), and the P3 test's "first segment inside 5 s" assertion
went from FAIL to PASS.

### Method correction for this round
Two of these were found only by **running** the code, and both would have
survived review: the `shutil.rmtree` call added for P4 raised
`NameError: name 'shutil' is not defined` at runtime, because `shutil` was
imported *locally* inside the self-heal helper only — `py_compile` cannot see
that, and neither can reading the diff. It was caught by
`test_p4_stale_error.py` and fixed with a module-level import; `pyflakes` now
reports **0 undefined names** across `iptv_backend.py`. Likewise P5 was found
because a measurement came back *too fast* to be true (0.02 s), which is the same
lesson as the retracted H7 sub-claim: a number that is not measured is a guess,
and a guess about stream behaviour has already been wrong once in this register.

### Environment and verification for this round
Real ffmpeg `n9.0.2` at `vendor/ffmpeg` (restored from the `imageio-ffmpeg`
wheel; git-ignored), mock head-end on :8030 with `MOCK_PROTOCOL=mscore
MOCK_TSM=1` **and ffmpeg on PATH** so `ensure_media()` really generates
`test.ts` / `safe.ts` / `seg000.ts` (starting it without ffmpeg silently serves
no media and every playback test then 404s), backend on :8799.

| check | result |
|---|---|
| `python3 tools/smoke/test_p1_vlc_dedupe.py` | **27 PASS / 0 FAIL** |
| `BASE=… node tools/smoke/test_p1_vlc_spawn.js` | **1 VLC window** (was 4), ERRORS (0) |
| `python3 tools/smoke/test_p2_hd_dropout.py` | **21 PASS / 0 FAIL** |
| `python3 tools/smoke/test_p3_start_latency.py` | **7 PASS / 0 FAIL** — 24.6 s (was 80.24 s) |
| `python3 tools/smoke/test_p4_stale_error.py` | **11 PASS / 0 FAIL** |
| `python3 tools/smoke/test_ws.py` | **58 PASS / 0 FAIL** |
| `python3 tools/smoke/test_h7_eof.py` | **PASS**, `restarts = 2` — the mid-watch ladder survives |
| `BASE=… node tools/smoke/test_picker.js` | all pass |
| `BASE=… node tools/smoke/test_h8_ended.js` | **PASS**, no console errors |
| `BASE=… node tools/smoke/test_ad.js` | exit 0, `next_adv` chain proven |
| `BASE=… node tools/smoke/smoke.js` (180 s) | **ERRORS (0)** |
| `py_compile` / `node --check` / `bash -n` / `pyflakes` | all clean, 0 undefined names |

`test_h7_eof.py` still reporting `restarts = 2` is the load-bearing regression
guard for P3: the ladder was narrowed to sources that **delivered media**, and a
finite source that plays and then ends is exactly that, so the weak-cable
mid-watch restart the resident depends on was not traded away for the faster
failure.

**Not fixed here, and why.** The 45-60 s cold-group warm-up is a property of the
head-end/switch, not of this code; what changed is that we no longer spend it
three times over, and no longer step out of the group while it warms. Pre-warming
groups in the background was considered and rejected: once the head-end starts
transmitting, every warmed group is real bandwidth on the cable the resident
already suspects, and with no multicast route in this sandbox it could not be
measured — an unmeasured change to the thing most likely to cause HD dropouts is
the one change this round should not make. The MStar middleware the original APK
relied on (`streamMediaIp/Port = 127.0.0.1:8261`) is still absent on Windows, so
channels whose only source was that local streamer remain unplayable here; that
is the R36 finding and it is unchanged.


## J. Round 47 — making the app lighter, given the base is a hotel platform

The question was what can be done to lighten the program, given that the code
base is hotel-oriented and has nothing to do with the residential deployment in
use. "Lighter" turned out to mean two different things with two completely
different answers, so both were measured separately rather than conflated.

### J0. The honest size census first, because it kills the obvious plan

The portable bundle is 953 entries, **221.4 MB uncompressed / 99.5 MB stored**:

| component | MB | files |
| --- | --- | --- |
| `tools/vlc` | **121.26** | 339 |
| `tools/ffmpeg.exe` | **64.65** | 1 |
| `runtime/python` | 22.12 | 44 |
| `app_assets/img` | 12.07 | 491 |
| `app/web` | 0.91 | 8 |
| `app` (the backend) | 0.23 | 2 |

**84% of the bundle is two third-party binaries. All of the app's own code is
1.14 MB — 0.5%.** So the plan the question implies, "delete the hotel code", is
worth about one megabyte of two hundred and twenty-one. That had to be said
before anything else, because it is the difference between a real answer and a
satisfying one.

Also worth recording as a trap: `APP_MODE` (`iptv_backend.py:88`) looked like a
feature switch but is **purely textual**. It is read at nine places, all of them
branding, log lines and the `/api/config` payload, and `app.js` never reads it at
all. `residential` was therefore a re-brand, not a slimming: switching mode
removed nothing. Any reduction had to be built, not configured.

### J1. L1 — a residential gate on the head-end traffic

Measured what a boot actually costs before changing anything
(`tools/smoke/test_slim_boot.js`, real page against the mock head-end, one
channel played):

| | before | after |
| --- | --- | --- |
| head-end calls | 14 | **6** |
| of which hotel-only | **11 (79%)** | **0 (0%)** |
| head-end time | 226 ms | **53 ms** |
| hotel share of that time | **184 ms (81%)** | 0 ms |
| home-menu tiles | 8 | **5** |

The eleven were `adv_image` **five separate times** (the lobby carousel is
fetched once per surface that wants it), `bg_musics` twice, `weather_days`,
`homepage_icon`, `welcome_word` and `adv_video_em`. None of it is visible to a
resident: it paints lobby decoration, background music and a weather strip.

Implemented as one choke point rather than fourteen edits — `HOTEL_ONLY` plus a
guard at the top of `apiGet()`. In `residential` mode those endpoints are
answered locally with the same empty shape each caller already tolerates, so the
request never leaves the machine and the caller's own fallback (the built-in
mipmap, the branding welcome text) is what shows. No caller needed changing,
because every one of them already handled an empty answer: a head-end may
legitimately have no adverts configured. **In `hotel` mode nothing is gated.**

The tiles went through a second choke point, `residentialMenu()` inside
`renderMainMenu()`, because there are two menu builders (`addDefaultMenu()` and
the server-driven `addMenuItemData()` switch) and filtering where the array is
consumed covers both and keeps the index `onMainMenuItem(i)` reads consistent
with what is on screen. This needed `MainMenu()` to keep its tile kind, which it
previously only used to derive the mipmap filenames.

**Method note, because the measurement caught an error the code review did not:**
the first run of the filter left **6** tiles, not 4. `HOTEL_TILES` had
`"hotelService"`, which is the tile's `appName`; the `mip` value — the field
actually stored — is `"service"`. Reading the code had looked unambiguous. Only
counting the tiles on the screen showed it.

### J2. L2 — the gate exposed a real freeze: `initMainWeather()` recursed forever

With the gate in place the app stopped reaching the home screen at all. A
watchdog harness settled it: the event loop was not blocked synchronously (there
is not one `while`, `do` or `for(;;)` in the whole of `app.js`) — the timers had
simply **stopped firing**, which is the signature of an unbounded *async*
recursion monopolising the microtask queue.

```js
if (!d) {                                   // S.weatherToday never filled
  box.hidden = true;
  if (st.showWeather !== false) getWeatherWelcome().then(() => initMainWeather());
  return;
}
```

`getWeatherWelcome()` returns early whenever the answer carries no data, so
`S.weatherToday` stays empty, so `initMainWeather()` calls it again, forever,
with nothing to stop it and no delay between turns.

This is **not** an artefact of the gate — it is a defect that was already there
and had been pacing itself into invisibility. Against a real head-end every turn
cost one HTTP round-trip, so the loop spun at roughly **40 requests a second,
indefinitely**, while still yielding to the macrotask queue often enough that the
page worked. That is why it survived four rounds of review: it never looked
broken, it just never stopped asking. Answered instantly, the same loop became a
pure microtask spin that starved every timer in the page — the EPG poll, the
connection poll, the UI stall watchdog — and the app looked dead.

Fixed by making the fetch happen **once** per entry to main (`S.weatherTried`,
cleared in `enterMain()` so a weather push that does arrive later still paints),
and by only re-entering when data actually appeared. Same class as P4: a retry
with no termination condition.

The other seven self-recursive functions were audited for the same shape. All are
safe: `mainBgMusic`, `loadBgMusic`, `mainBgVideo` and `mainPpt` return on an
empty list, `mainLiveBackground` retries only from `onerror` and is bounded to
three, and the rest are event-driven. `initMainWeather()` was the only unbounded
one.

### J3. The parity suite had to become mode-aware, not quieter

`smoke.js` went red with ten errors, and every one was a hotel surface the gate
deliberately removes: the boot advert video, the welcome slideshow, the manager
signature, welcome background music, four weather assertions, the `indexArea 1`
banner and the pre-roll advert on channel entry.

The wrong fix would have been deleting the assertions. They were replaced with
`hotelErr()`, which pushes to `errors` in hotel mode and to a reported `skips`
list otherwise, and the run now prints a `SKIPPED in residential mode (10)`
block naming each one and saying how to assert it. Coverage is unchanged in hotel
mode and the residential skips are visible rather than silent.

### J4. Verification

Both modes were run, because "hotel is untouched" is a claim that needs its own
evidence:

| run | result |
| --- | --- |
| `test_slim_boot.js` (new) | **ALL PASS** — reaches `scr-home`, 0 hotel calls, 0 hotel tiles, playback endpoints still called |
| `smoke.js`, residential | **ERRORS (0)**, 10 skips reported |
| `smoke.js`, `IPTV_MODE=hotel` | **ERRORS (0)**, **no skips** — all ten hotel assertions ran and passed; `boot screen = scr-bootvideo` is back |
| `test_ws.py` | **58 / 0** |
| `test_p1_vlc_dedupe.py` | **27 / 0** |
| `test_p2_hd_dropout.py` | **21 / 0** |
| `test_p3_start_latency.py` | **7 / 0** |
| `test_p4_stale_error.py` | **11 / 0** |
| `test_h7_eof.py` | **PASS**, `restarts = 2` (the P3 guard) |
| `test_h8_ended.js` | **PASS**, no console errors |
| `test_ad.js` | exit 0; its call census is exactly the six playback endpoints |
| `test_picker.js` | **ALL ROUND-39 TESTS PASS** |
| `py_compile` / `node --check` / `bash -n` / `pyflakes` | clean (the one `clen` warning at `iptv_backend.py:4890` predates this round) |

Boot wall-clock was **not** compared between runs and is not claimed: the two
runs advanced the welcome screen differently (a key in the first, the language
click the screen actually waits for in the second), so the numbers measure
different things. The welcome screen waiting for the guest is by design — the
exit is a click on `tv_chinese`/`tv_english`, and only `skipWelcomePage` walks
straight through.

### J5. What the size options actually are, measured

**Tier A — done, zero bytes.** L1 and L2 above. This is the runtime weight: fewer
requests on the cable at boot, four fewer tiles to render and navigate, no
unbounded retry loop, and no pre-roll advert between pressing a channel and
watching it. It does not make the download smaller and it was never going to.

**Tier B — about 30 MB of 221 (13.5%), low risk, not applied.** Of VLC's
113.65 MB of plugins, the ones a broadcast IPTV client cannot reach: the
**encoders** (`x264`, `x26410b`, `x265`, `vpx`, `aom` — 11.3 MB; this app only
ever decodes), screensavers and visualisations (`goom`, `projectm`,
`glspectrum`, `spatialaudio`), video filters (`sharpen`, `sepia`, `posterize`,
`motionblur`, `hqdn3d`, `antiflicker`, `scene`, `erase`, `logo`, `marq`,
`subsdelay`, `remoteosd`), disc and archive access (`dvdnav`, `dvdread`,
`libbluray` + its two jars, `dcp`, `folder`, `zip`, `rar`, `7zip`), and services
(`upnp`, `podcast`, `sap`, `vnc`, `srt`, `gnutls`, `taglib`).
Two cautions recorded so nobody repeats them: **`libwasapi` and
`libaccess_wasapi` are the Windows audio output and must stay** — a name-based
filter matching `wav` catches them; and `libass`, `freetype`, `adaptive` and
`mkv` should stay for VOD subtitles, HLS played inside VLC and Matroska.
This prune **cannot be functionally verified in this sandbox** (the binaries are
Windows PE and cannot execute here), so it is deliberately not applied to the
shipped bundle; it needs one MPEG-2/AC3 channel played on the field box first.

**Tier C — 121 MB of 221 (55%), the real lever, and already supported by the
code.** `find_vlc()` does not require the bundled copy: it searches
`%ProgramFiles%\VideoLAN\VLC\vlc.exe`, `%ProgramFiles(x86)%`, `%LOCALAPPDATA%`
and the portable tree, in that order, and there is a pinned self-heal download
(`VLC_PINNED = get.videolan.org/vlc/3.0.21/win64/vlc-3.0.21-win64.zip`,
`IPTV_VLC_FETCH` defaulting to **on**, `_vlc_fetch_loop()`) that unpacks into
`FF_DIR/vlc` if no VLC is found. A bundle without `tools/vlc` therefore still
plays on any box with VLC installed, and fetches the pinned 3.0.21 on any box
without one — which also matches the field's VLC 3.0. Only the packaging would
change, not the app.

**Rejected.** Stripping the Python runtime (22.12 MB, of which `python312.dll`
6.92 and `python312.zip` 3.50 are not removable, and `libcrypto-3` /
`libssl-3` / `sqlite3` are load-bearing for the settings store and any https
head-end) for a few megabytes against the risk of a runtime that fails on the
field box; and dropping `ffmpeg.exe` (64.65 MB), which is the transcode path
itself.

### J6. Not done here, and why

The four hotel tiles are hidden from the menu but their screens, handlers and the
~22 hotel-only `get_*` endpoints behind them are **still in the code**. Deleting
them would save roughly 1 MB of a 221 MB bundle while making the hotel build
impossible and the diff unreviewable, so the gate was chosen over the excision:
the traffic and the menu are the parts the resident actually pays for, and both
are now zero. If a hotel-mode-free fork is ever wanted, `HOTEL_ONLY` and
`HOTEL_TILES` are the complete inventory of what to cut.


## K. Round 47, second part — Tier C built: `MODE=slim`

Section J measured three ways to make the program lighter and applied only the
one that cost nothing (L1/L2). The user asked for the big one, so it was built.

### K1. What ships and what does not

`MODE=slim` is the portable staging path with one line removed: `cp -r vendor/vlc`.

| | portable | slim |
| --- | --- | --- |
| download | 99,720,775 B | **45,804,125 B (-54%)** |
| entries | 953 | **583** (-370, all of them VLC) |
| `runtime/python` | shipped | **shipped** |
| `tools/ffmpeg.exe` | shipped | **shipped** |
| `tools/vlc` (121.26 MB unpacked) | shipped | **not shipped** |

Keeping python and ffmpeg is the whole difference from `MODE=lite`, which shipped
**no runtime at all** on the assumption that an earlier portable folder or the
updater's `%LOCALAPPDATA%` copy was already on the machine — and failed in the
field for exactly that reason. A slim bundle boots on a clean Windows install.

### K2. Why dropping only VLC is defensible

The app never required a *bundled* VLC. `find_vlc()` searches, in order,
`IPTV_VLC`, the portable self-heal directory `FF_DIR/vlc` (and its subfolders,
which is where an unpacked `vlc-3.0.21/` lands), every reuse root's `tools/vlc`,
and then `%ProgramFiles%\VideoLAN\VLC\vlc.exe`, `%ProgramFiles(x86)%` and
`%LOCALAPPDATA%`. And `ensure_vlc()` was already a complete self-heal: it lists
`get.videolan.org/vlc/last/win64/`, falls back to the pinned
`VLC_PINNED = vlc-3.0.21-win64.zip` (the field's own 3.0 line), streams to
`FF_DIR/vlc-portable.zip.tmp`, extracts, walks for `vlc.exe`, and then **verifies
its own work** by calling `find_vlc()` before reporting `done`. No installer, no
administrator rights.

`launch.ps1` was checked rather than assumed: its only reference to the bundled
VLC is an `Unblock-File` loop guarded by `if ($f -and (Test-Path $f))`, so a
missing `tools\vlc\vlc.exe` is skipped, not fatal. Python is required and
self-bootstraps via `bootstrap_runtime.ps1`; ffmpeg degrades to a logged warning.

### K3. The one real gap this exposed, and its fix

The self-heal was reachable **only** from a button. `ensure_vlc()` had exactly one
caller, the `POST /api/vlc/ensure` route behind the decode-failure panel's install
button, while every automatic hand-off in the page is gated on
`S.config.vlc_installed` (`app.js:2438`, `:2645`). So on a slim build with no
installed VLC, a channel MSE cannot decode showed an error panel and waited for
the resident to diagnose it — and `play_with_vlc()` answered a bare
`{"ok": false, "reason": "not_installed"}` without starting anything.

Being asked to hand a stream to VLC **is** the consent to go and get one, so
`play_with_vlc()` now starts `ensure_vlc("external player asked")` on that path
and returns its state alongside `not_installed`. Gated on `and url`, because an
empty url must not trigger a 121 MB download. The existing
`ok`/`installed`/`reason` contract is unchanged — `test_p1_vlc_dedupe.py` still
asserts it, now with `ensure_vlc()` **spied** so a unit test can never start a
real download, plus two new checks: the self-heal starts and reports state, and an
empty url does not. **29 / 0** (was 27).

### K4. What the bundle says about itself

Two things ship inside it, because a 54% smaller download must not be mistaken for
a free one:

- `README-SLIM-FA.md` — what was removed, where VLC comes from, how to disable the
  fetch (`IPTV_VLC_FETCH=0`), how to verify `SHA256SUMS.txt`, and the warning below.
- a corrected `PORTABLE.bat` banner. The shared launcher promises "FFmpeg and VLC
  are ALL bundled inside — nothing downloads, nothing installs, no internet is
  needed at any point", which for this flavour is false twice over.

**The warning, stated plainly:** if the LAN has no internet *and* the box has no
installed VLC, there is no VLC fallback. That is not a theoretical caveat —
`launch.ps1` records a field proof from 2026-11-23 in which **the bundled VLC
played the live channel while python/ffmpeg received 0 bytes**, because Windows had
granted VLC a firewall allowance it never granted our executables. On a machine
where the multicast firewall rules were never registered (UAC declined), VLC may be
the only path that works. The slim build is the right choice where VLC is installed
or the LAN has internet; otherwise keep the portable one.

A first attempt at the banner used a line-wise `sed`, which replaced the middle
line and left the sentence still claiming that no internet is needed — precisely the
promise a slim build must not make. The whole three-line sentence is now rewritten,
and the script **warns** if the anchor text ever drifts instead of silently shipping
a stale banner.

### K5. Verification

Built, then extracted and run from its own tree rather than trusted from the build
log:

| check | result |
| --- | --- |
| `unzip -t` | OK |
| `tools/vlc` entries / any `vlc.exe` | **0 / 0** |
| `runtime/python/python.exe`, `tools/ffmpeg.exe` | both present |
| `slim.flag`, `portable.flag`, `mode.txt` | `slim`, `portable`, `slim` |
| `SHA256SUMS.txt` mentions vlc | **0 lines** |
| `build_info.json` | `{"commit": "90ac7eb", "date": "20261202-2158"}` |
| L1/L2 markers in the bundle's own `app/web/app.js` | 8 |
| `ensure_vlc("external player asked")` in the bundle's own `iptv_backend.py` | 1 |
| **its own backend**, run from the extracted tree | `vlc_installed=false`, `vlc_fetch.enabled=true`, `/api/vlc/status` answers, `mode=residential`, page serves with `HOTEL_ONLY` |
| `test_p1_vlc_dedupe.py` | **29 / 0** |

`ffmpeg` reported **false** in that run and that is a sandbox artefact, not a slim
defect: `find_ffmpeg()` proves a candidate by running `-version`, and the bundled
`tools/ffmpeg.exe` is a Windows PE that cannot execute on Linux. It is the same file
the portable bundle ships.

### K6. Two things the reset cost, and how they were recovered

The sandbox was re-cloned mid-round: HEAD sat on the `6220c9c` base with **one**
tracked file, and `analysis/`, `tools/`, `windows_app/` and `.gitignore` were all
untracked. Recovery was `git fetch` + `git reset --mixed FETCH_HEAD` back to
`4fab8be`, then the 18 tracked deletions (`analysis/out/*`, `dist/MANIFEST.json`
and the three APK evidence zips) restored with
`git checkout -- $(git ls-files -d)` — **not** `git checkout -- .`, which would have
discarded this round's three uncommitted edits. `vendor/` was refetched with
`tools/fetch_portable_deps.sh`.

That surfaced a second, quieter gap: `fetch_portable_deps.sh` only ever provides
`vendor/ffmpeg.exe`. The Linux `vendor/ffmpeg` the whole media-dependent test suite
runs on was placed by hand in an earlier round, so the reset removed it and the
script did not put it back. It was re-fetched from the sha256-verified
`imageio_ffmpeg-0.4.9-py3-none-manylinux2010_x86_64.whl` (ffmpeg 4.2.2, the same
version the Windows build carries) so the workspace is whole again.

Also caught: `.gitignore` had `!dist/*.zip` (H9 un-ignores every zip in `dist/`)
with re-ignore rules for only the portable and source outputs, so the new
`dist/PARDIK-IPTV-SLIM-*.zip` showed up as untracked and a `git add -A` would have
committed 45.8 MB. The pattern is added, and the redundant `PORTABLE-LITE` variant
was not, since `PORTABLE-*` already matches it.

### K7. Not done

The ~30 MB VLC **plugin** prune (Tier B) is still unapplied, for the reason given in
J5: the binaries are Windows PE and cannot be functionally tested here, and a
name-based filter that looked safe caught `libwasapi` — the Windows audio output.
In a slim bundle the question is moot anyway, since VLC is not shipped. It only
matters for the portable bundle, and it needs one MPEG-2/AC3 channel played on the
field box before anyone trusts it.

## L. Round 48 — re-verified against the extracted APK source, size no longer the goal

The instruction for this round reversed the previous one: the size work was to be
disregarded as an objective ("the hotel parts you removed were negligible"), and
instead the whole port was to be matched once more against the extracted APK
source, defects fixed, and anything that genuinely improves it added — **provided
playback never breaks**. Growing the bundle became explicitly acceptable.

Nothing was reverted. `MODE=slim` stays available and L2 was a real freeze bug;
only the *goal* changed. Two defects were found and fixed here (M1, M2), plus one
in the harness itself (M3). All three are in the playback path or guard it.

### L1. M1 — one group's probe result decided every channel's source order

`HANDOFF_REPORT.md` §6 Q#3/Q4 asked why "some channels do not run at all" and
suspected the dead-group cache. It was right, and the mechanism was worse than a
stale cache.

`schedule_multicast_probe()` (iptv_backend.py) joins up to three groups: the
channel's own plus two `MC_SEEN` neighbours. It stores a **per-group** verdict —
`{url, bytes, error, mode}` for each — in `MULTICAST["groups"]`, and that part was
correct. But when it published the summary it copied only the *first* group:

```python
MULTICAST.update(bytes=groups[0]["bytes"], error=groups[0]["error"], groups=groups, ...)
```

and `pickSourceAll()` in app.js read exactly that summary:

```js
const mcLive = mc && mc.bytes > 0;
const mcDead = mc && mc.bytes === 0;
```

So `groups[0]` — whichever channel happened to be probed first — decided the
source order for **every** channel, for the whole 600 s freshness window:

* `groups[0]` flowed ⇒ `mcLive` for all ⇒ a channel whose *own* group is dead
  still led with `udp://`, joined a silent group, and failed. This is the second
  half of round 46's "some channels do not run at all", the half P1–P5 could not
  close: those fixes made the failure fast, honest and bounded, but they could not
  make the *choice* correct, because the choice was made from the wrong number.
* `groups[0]` was silent ⇒ `mcDead` for all ⇒ a perfectly working channel had
  `udp://` demoted behind hls/http for ten minutes, paying the head-end ladder for
  a stream it could have joined directly.

The field evidence in `HANDOFF_REPORT.md` §1 is consistent with this: a dead group
`GEM SPORT 2 HD = 224.3.0.29:10029` alongside a dual-NIC box where `192.168.100.8`
sees nothing and `10.21.3.94` flows. On such a box, whichever group is probed
first sets the verdict for all of them.

**Fix.** Two helpers in app.js, next to `pickSource()`:

* `mcKey(url)` normalises `udp|rtp://@?host:port` (scheme case folded, the
  optional `@` removed). Normalisation is not cosmetic: the probe collects urls
  from the raw bean `c["url"]` (`udp://224.3.0.1:10001`) while a replayed session
  carries the APK's normalised form (`udp://@224.3.0.1:10001`), and
  `schedule_multicast_probe()` mixes both when it appends `MC_SEEN` neighbours
  (compared against `self.source` at the neighbours step). Exact string matching
  would miss precisely the channel that needs a verdict.
* `mcGroupState(mc, url)` returns `{live, dead, own}`. A group counts as dead only
  when **its own** probe returned 0 bytes inside the same 600 s window. When the
  channel's group was never probed, it falls back to the old aggregate exactly as
  before, so unprobed channels and any backend that predates `groups` are
  unchanged.

`pickSourceAll()` now reads `const mcs = mcGroupState(mc, url)`, and the
user-facing diagnosis panel reports the channel's own group, labelled
«گروه همین کانال» rather than «گروه نخست پروب», so a resident's screenshot can no
longer show a number that describes a different channel.

Both helpers are declared as `function NAME(` rather than arrow consts, because
`test_picker.js`'s `lift()` matches only `"\nfunction NAME("`.

### L2. M2 — the APK asks ffmpeg to reconnect; the port asked nothing

Reading the extracted source rather than reasoning from the option names produced
this one. `IjkVideoView.createPlayer()`
(`com.dexin.wanchuan.iptv3.widget.live.ijkplayer.IjkVideoView.java`, lines
633–680 in the 2.7.2.06 extraction) configures the player with:

```java
setOption(1, "reconnect", 1);
setOption(1, "reconnect_at_eof", 1);
setOption(1, "reconnect_delay_amx", 2);   // sic — the typo is in the APK
setOption(1, "fflags", "fastseek");
setOption(2, "skip_loop_filter", 48);
setOption(4, "framedrop", 1);  setOption(4, "soundtouch", 1);
setOption(4, "max-buffer-size", 1048576);  setOption(4, "enable-accurate-seek", 1);
setOption(4, "mediacodec*", …);  setOption(4, "opensles", …);
setOption(4, "overlay-format", 842225234);
```

Category 1 is FORMAT, which in ffmpeg terms *is* the http protocol layer — so the
APK's own player asks for `-reconnect`, `-reconnect_at_eof` and
`-reconnect_delay_max` (its `reconnect_delay_amx` is a typo for `_max`; ffmpeg
would have ignored the misspelling silently, but the intent is unambiguous). The
port passed **none** of them. Category 4 (`mediacodec*`, `opensles`,
`overlay-format`, `framedrop`, `soundtouch`) is Android-specific and has no
meaning here; category 2's `skip_loop_filter` is a decoder option for a decoder we
do not run.

The affected path is real, not theoretical. `/stream/play` diverts an http source
to the proxy only when it is **not** a `.ts`:

```python
if kind == "http" and not src.lower().endswith(".ts"):
    return self._proxy_http(src, self.headers.get("Range"))
```

so `GetLiveTV`'s own `httpUrl` reaches `StreamSession` and ffmpeg — and had no
recovery at all when the head-end dropped the connection mid-stream.

**Adopted:** `-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 2`.

* `-reconnect` is documented by ffmpeg itself as "auto reconnect after disconnect
  **before EOF**", so a finite source still ends cleanly. This was read off the
  binary's own `-h full` output rather than assumed from the name, because H7/H8
  depend on EOF still meaning EOF.
* `-reconnect_streamed` is what makes the option apply to a live feed at all:
  without it `-reconnect` covers only *seekable* streams, and a streamed `.ts` is
  not seekable — so the adopted fix would have done nothing for precisely the case
  that motivated it. The APK did not need it because ijkplayer sets it internally.
* `-reconnect_delay_max` is "max delay in seconds **after which to give up**", not
  a retry count, so 2 bounds the window: a dead head-end still fails fast and the
  watchdog still names it.

**Deliberately not adopted:** `-reconnect_at_eof`. The APK sets it, but in this
port EOF is a *meaningful* state — H7 finalises the playlist with
`#EXT-X-ENDLIST` on a clean exit, and H8 tells the resident
«جریان این کانال تمام شد؛ سرچشمه دیگر داده نمی‌فرستد». Reconnecting at EOF would
make a finished source never finish: a recording or VOD item would replay forever
instead of ending. The APK could afford it because ijkplayer drives live TV only;
this pipeline also serves finite sources over the same code path. This is recorded
here so nobody "completes the port" later by adding it.

**The gate matters more than the feature.** An http-protocol option passed to a
udp/rtsp/file input makes ffmpeg reject the unknown option and refuse to start —
which would turn one reliability fix into an outage for *every* multicast and RTSP
channel. So the gate is the URL scheme, not the caller's idea of the protocol:

```python
if re.match(r"https?://", self.source or "", re.I):
    args += http_reconnect_opts()
```

**Version safety.** `http_reconnect_opts()` follows the pattern
`rtsp_timeout_opt()` already established in this file: ask the binary, cache the
answer, and pass only names it actually documents. An option ffmpeg does not know
is not ignored — it prevents startup — so a guessed name would have been an
outage, not a no-op. Measured across two builds:

| ffmpeg | `rtsp_timeout_opt()` | `http_reconnect_opts()` |
| --- | --- | --- |
| 4.2.2-static (the shipped `tools/ffmpeg.exe`) | `-stimeout` | all three |
| 9.0.2 (`n9.0.2-17-g2a571b6068-20260930`) | `-timeout` | all three |

The names are stable from ffmpeg 4 through 9, so the shipped Windows binary
accepts them. The 9.0.2 row also exercises the reason `rtsp_timeout_opt()` exists:
its version string is git-style, which defeats any parse of the major version, yet
the probe still picks the post-5.x name `-timeout` correctly.

### L3. M3 — the P1 harness could not report success by exit code

`tools/smoke/test_p1_vlc_spawn.js` called `process.exit(1)` on the failure branch
but fell out of `main()` on the success branch, leaving jsdom's window and timers
alive. Node never returned, so every caller had to wrap it in `timeout` — and
`timeout` reports **124 for a run that actually passed**. A green result was
indistinguishable from a hang by exit code alone; only by reading the log could
you tell. Every other harness in the directory exits explicitly
(`test_h8_ended.js:186`, `test_slim_boot.js:195`, `test_picker.js:282`); this one
was the outlier. Fixed with `process.exit(0)` on the success path: it now
self-terminates in 57 s with exit 0 and the same assertions
(`windows added by the 5-trigger cascade: 1`, `ERRORS (0)`). Test-only; no effect
on the app.

### L4. M4 — `GetLiveEPG` was asked about channels the head-end cannot know

Found by reading the backend's own console log after a full suite run: the mock
head-end raised an unhandled `ValueError` and answered **500** to

```
GET /iptv2/manager/GetLiveEPG?liveId=m3u-7
```

The APK types this parameter. `LivePlayerWithEpgActivity.getEpgInfoData` is
declared `private void getEpgInfoData(int p4, boolean p5)`, builds
`getUrl("GetLiveEPG") + "?liveId=" + p4`, and its caller passes
`((LiveTV) programsList.get(currentPosition)).getId()`. A non-numeric `liveId` is
therefore something the APK **cannot express** — the type system forbids it.

This port could express it. `parse_m3u()` gives channels imported from a local M3U
file ids of the form `"m3u-%d"`, and `setupEpg()` forwarded `item.id` verbatim, so
the backend sent `liveId=m3u-7` to a head-end that has no such channel. The request
could never succeed: it is malformed on arrival. The page's existing guard
(`S.playerCtx.kind === "live"`) did not exclude these, because an imported channel
*is* a live channel — it is simply not one of the building's.

Two effects, neither of them playback:
* a wasted, always-failing head-end request for every imported channel the
  resident opens;
* the mock answered it with a 500 and a traceback, which **hid the finding behind a
  harness error** for as long as the mock stayed up — the reason it was only caught
  now, on reading the log rather than a test result.

**Fix, in two independent places.** `Api.get_live_epg()` now parses `liveId` and
returns `[]` without contacting the head-end unless it is a positive integer,
logging `GetLiveEPG skipped: liveId=… is not a head-end channel id`. The backend is
the right place for the authoritative guard because it is the one point every
caller passes through. `setupEpg()` in app.js independently hides the EPG button
for such a channel (`/^\d+$/` on the id): an imported channel has no building
programme guide, and a button that always yields an empty panel is worse than no
button. The mock's route was hardened the same way, so a stray non-numeric id
degrades to an empty guide with HTTP 200 the way a real head-end would, instead of
crashing — and `PORT` became `MOCK_PORT`-overridable (default unchanged at 8030) so
a test can run its own instance on a free port.

`tools/smoke/test_m4_epg_id.py` pins both halves, including the direction that
matters most: the guard must not over-reach. It asserts nine non-integer forms are
skipped **without any forwarded call** (spying on `api_get`), four genuine ids are
still forwarded — and forwarded as an `int`, not a string — and that the mock still
returns a real six-programme guide for `liveId=1`.

EPG is metadata displayed beside the picture and is never part of the stream path,
so this cannot affect playback; the full suite was re-run anyway (§L6).

### L5. An environment artifact worth recording, because it looks like a bug

The Linux `vendor/ffmpeg` from imageio-ffmpeg 0.4.9 (4.2.2-static) **segfaults on
any MPEG-TS demux in this sandbox** — exit 139, with no banner printed. Scope
measured, not assumed:

| operation | 4.2.2-static | 7.0.2-static | 9.0.2 |
| --- | --- | --- | --- |
| `-version` | ok | ok | ok |
| demux mp4 / mp3 | ok | — | ok |
| **mux** mpegts | ok | — | ok |
| **demux** mpegts | **SIGSEGV** | **SIGSEGV** | **ok** |

It crashes on a `.ts` file it created itself one command earlier, so it cannot be
a defect in this repository. The johnvansickle-style static builds (4.2.2 and
7.0.2) both fail here; the 9.0.2 build from imageio-ffmpeg 0.8.2 works and writes
`#EXT-X-ENDLIST` correctly. Sandbox tests therefore run with
`IPTV_FFMPEG=vendor/ffmpeg9`. **This changes nothing that ships** — the Windows
bundle still carries `tools/ffmpeg.exe` 4.2.2 (imageio-ffmpeg 0.4.9), and M2's
options were verified present on that exact version.

The honest cost: end-to-end playback in this sandbox is now exercised by ffmpeg
9.0.2 while the field runs 4.2.2. The version-sensitive parts of the command line
(`rtsp_timeout_opt()`, `http_reconnect_opts()`) are probed from the binary at
runtime and were checked on both, which is why the gap is tolerable — but a
4.2.2-only behaviour would not be caught here, and cannot be, because 4.2.2 cannot
demux a `.ts` in this environment at all.

### L6. Verification

Regression run with the round-48 changes in place, backend on :8799 against the
mock head-end on :8030 (`protocol=mscore`, the field's own protocol). **The whole
suite was then re-run after M4**, which touched app.js, the backend and the mock:
every row below is the post-M4 result, and every test exited 0.

| test | result |
| --- | --- |
| `test_m2_reconnect.py` (new) | **21 PASS / 0 FAIL** |
| `test_m4_epg_id.py` (new) | **19 PASS / 0 FAIL** |
| `test_picker.js` (incl. 7 M1 ordering cases + 6 helper assertions) | **48 PASS**, exit 0 |
| `test_h7_eof.py` — finite http `.ts` still ends honestly | **PASS**, `restarts=2`, "source ended … (ffmpeg exit 0)" |
| `test_h8_ended.js` — bounded replay, Persian panel | **PASS** |
| `test_p2_hd_dropout.py` | **21 / 0** |
| `test_p3_start_latency.py` | **7 / 0** |
| `test_p4_stale_error.py` | **11 / 0** |
| `test_ws.py` | **58 / 0** |
| `test_p1_vlc_dedupe.py` | **29 / 0** |
| `test_p1_vlc_spawn.js` | **ERRORS (0)**, now exit 0 |
| `smoke.js` residential | **ERRORS (0)** + the same 10 named skips |
| `smoke.js` hotel | **ERRORS (0)**, no skips, `boot screen = scr-bootvideo` |
| `test_slim_boot.js` | **ALL PASS**, 5 tiles, HOTEL share 0 % |
| `test_ad.js` | exit 0, reached `scr-player` |
| `py_compile` / `node --check` / `bash -n` / `pyflakes` | clean (only the known unused `clen`) |

Three pieces of direct evidence that M2 is live and safe, beyond the argv capture:

1. **The spawned process.** Reading `/proc/<pid>/cmdline` of the real ffmpeg the
   backend started for `http://127.0.0.1:8030/iptv2/vod/safe.ts` showed
   `-reconnect` at argv[7], `-reconnect_streamed` at [9], `-reconnect_delay_max`
   at [11], `-i` at [19] and the url at [20] — the options are before `-i`, where
   input options belong.
2. **The udp path never saw them.** The multicast session failed with
   `attempted to set receive buffer to size 8388608 but it only ended up set as
   425984` (exit 251), *not* with "Option reconnect not found". Had the gate
   leaked, ffmpeg would have refused to start and the message would have been the
   unknown-option one.
3. **A 404 still fails fast.** `ffmpeg exit 8 … HTTP error 404 Not Found` —
   `-reconnect_delay_max 2` kept the window bounded instead of retrying forever,
   and P4's "a source that stays broken still fails loudly" still passes.

### L7. Not done

* `skip_loop_filter=48` (the APK's category-2 option) was not ported. It is a
  *decoder* option, and the port copies video rather than decoding it
  (`-c:v copy`, or libx264 only in transcode escalation). It would be inert on the
  copy path and would trade error resilience for picture quality on the transcode
  path, where the current settings were chosen deliberately in H1/H2.
* The APK's `fflags=fastseek` was not ported: the port already passes
  `-fflags +genpts+discardcorrupt`, which is what a live TS feed needs, and
  `fastseek` concerns seeking in a finite file — a VOD concern the browser's own
  player handles.
* The ~18 s of competing receivers from `_multicast_probe`'s two passes over three
  groups, and `playlist_for()` blocking up to 80 s for multicast, are unchanged.
  M1 makes the *verdict* per-channel correct, which was the actual bug; the probe
  cost is a separate performance question and touching it risks the warm-up
  behaviour that `MC_FIRST_GRACE` was written for.
* The round-46 field question is still open: whether the HD drop presents as
  freeze-then-self-recover (P2-A) or as an error screen until restart (P4). M1
  removes one cause of "this channel never works", but the field box is the only
  place the remaining one can be identified.

## M. Round 49 — a super-expert audit of the port's own code

The instruction was to review our own software as an outside expert would,
**list** what is wrong, and apply **only** the fixes that cannot harm execution.
Those are two different duties and they are kept apart below: every finding is
recorded, and each one says plainly whether it was applied or deliberately left
alone.

Defect ids this round are **N1–N7**. The prefix changed because round 48 used
M1–M4 for its defect ids and §M is this section; `N` keeps the two readable in
the same document.

Method, in the order it was run:

1. **Static baseline.** `node --check` over every tracked `.js`, `bash -n` over
   every tracked shell script, `pyflakes` over every tracked `.py`. All three
   were clean apart from the pyflakes findings listed in M5/M6.
2. **Boundary audit.** Every route that accepts a caller-supplied URL or path
   was traced to the syscall that finally consumes it. That is where N1, N1b
   and N7 live.
3. **Empirical proof, not reading.** Each claim below was reproduced against a
   live backend on :8799 with a canary file, or against a purpose-built
   attacker-controlled origin. Where a plausible attack did *not* work, that is
   recorded too (M6) — a negative result that was measured is worth as much as a
   positive one, because it stops the next auditor re-deriving it.
4. **Resource and concurrency audit**, then the same for the page (M8).
5. **Full regression** after every edit (M9).

The single most important structural fact found this round: **N1 and N2 had to
be fixed together.** N2's crash was the only thing preventing the non-playlist
half of N1 from disclosing files. Fixing N2 first, or alone, would have turned a
latent hole into a working one.

### M1. N1 — the fetch proxy had no scheme allowlist (applied)

`GET /proxy?url=` (`do_GET` → `_proxy`) and `GET /stream/play?src=` (`_stream`)
handed a caller-supplied URL straight to `urllib.request.urlopen`, and in the
`/stream/play` case also to ffmpeg. `classify()` has branches for `rtsp://`,
`udp://`/`rtp://`, `.m3u8` and `.ts` — and **no branch for `file://`**, so a
local-file URL falls through to its `"http"` default and is fetched anyway.
Python's default opener ships `FileHandler`, `DataHandler` and `FTPHandler` next
to the HTTP one, so the scheme decides which handler runs.

Measured on a live backend, before the fix:

| request | before | meaning |
| --- | --- | --- |
| `/proxy?url=file:///tmp/canary.m3u8` | **200 + the file's own bytes** | working local-file disclosure |
| `/proxy?url=file:///tmp/canary.txt` | 500 `%d format: … not NoneType` | read succeeded, crashed later (N2) |
| `/proxy?url=data:text/plain,hello` | 500, same | payload reached the reader |
| `/stream/play?src=file:///…` | 500, same | same path, via ffmpeg's branch too |

Confirmed separately, in-process on Python 3.11.2: `urlopen("file://…")` returns
an `addinfourl` with `status=None` **and** `code=None`, `urlopen("data:…")`
returns the payload bytes, and `FTPHandler` is present in
`build_opener().handlers`.

Severity, stated without inflation: the listener binds `127.0.0.1` by default
(`IPTV_HOST`, and `install/launch.ps1:330` pins it explicitly), so this was never
LAN-exposed. It is a **confused deputy**: the kiosk browser renders
head-end-pushed advertising, and anything able to make a same-origin fetch from
that browser could ask *our* backend to read the local disk — where the settings,
the device MAC and `backend.log` all live. `/stream/play` widened it, because
ffmpeg reads `file://` just as readily as urllib does.

Fix: `PROXY_SCHEMES` (`http`, `https`) and `PLAYBACK_SCHEMES` (plus `udp`,
`rtp`, `rtsp`) with a `playable_scheme()` gate at both entry points — 403 from
`/proxy`, 400 from `/stream/play`, each logged with the refused value.

Two details that decided the implementation:

* **The gate runs after `norm_media_url()`, never on the raw string.** The field
  head-end once sent `udp:/@224.3.0.3:10003` with one slash; gating the raw value
  would have rejected exactly the channel that normalisation exists to rescue.
  That case is an assertion in the test, not a comment.
* `/proxy` is deliberately **narrower** than `/stream/play`: a proxy has no
  business being asked for `udp://`, while the playback route must accept it.

Why this cannot break playback: the shipped app contains **zero** `file://`
references; `iptvUrl()` always yields `http://…` (it either passes an http(s) URL
through or builds one from `server_ip`/`server_port`); local assets go through
the separate `/assets/img/` route; and boot videos and adverts come from
`GetAdvVideoEM`/`GetAdvImage` through `iptvUrl()`.

### M2. N1b — the same hole through the playlist-import URL (applied)

`refresh_m3u()` is a second caller-supplied URL that reaches `http_get()`, which
has no scheme policy of its own. The function already separates the two cases on
purpose — `url` is the **network** playlist, `path` is the **local** file
(`os.path.expanduser`'d on the next branch) — so requiring http(s) for `url`
removes no capability: a local playlist belongs in `path`, and `path` is left
completely untouched. The refusal is reported in the playlist's own `error`
field, where the Settings page already shows it, and names the field to use
instead.

### M3. N2 — `hasattr` is not "has a value" (applied)

Two sites read a response status as

```python
code = r.status if hasattr(r, "status") else r.code      # _proxy_http
return data, ctype, r.status if hasattr(r, "status") else 200   # http_get
```

`hasattr()` only covers a **missing** attribute. For `file://` and `data:` URLs
the attribute is present and set to `None`, so `None` flowed on into
`send_response(None)` and into `%d`, producing
`"%d format: a real number is required, not NoneType"` — a 500 with a message
that describes Python's formatting, not the caller's mistake.

Both sites now use `getattr(r, "status", None) or getattr(r, "code", None) or 200`
and cast to `int`. Measured inputs and results: `file://` → 200, a real HTTP 200
→ 200, an `HTTPError` → 404 (it carries **both** `status` and `code` as 404, so
the old branch worked there and still does).

The dead `clen = r.headers.get("Content-Length")` next to it was removed. The
body is sent `Transfer-Encoding: chunked`, and RFC 7230 forbids sending
`Content-Length` alongside it, so the variable could never have been used — it
only implied otherwise. That was also pyflakes' complaint at the old line 5008.

### M4. N3 — an empty `src` produced a misleading 502 (applied, free with N1)

`/stream/play?src=` with nothing in it reached `urlopen(Request(""))` and
answered `502 <urlopen error …>`, which reads as "the head-end failed" when in
fact nothing was ever asked of it. The N1 gate turns it into an honest 400 that
names the reason. The page never sends an empty source — `mediaSrc()` is only
reached behind `if (!url) return;` / `if (!src) return;` guards — so this was a
probe-shaped input, but a 400 is the correct answer to it either way.

### M5. N4 — the multicast probe spawns an unbounded thread per call (**listed, NOT applied**)

`schedule_multicast_probe()` ends with
`threading.Thread(target=run, daemon=True, name="mc-probe").start()` and has **no
in-flight guard of any kind** — no lock, no "already running" flag, no cap on
concurrent probes. Worse for the exposure: its 120-second cache is skipped
whenever `force=True`, and one of its two callers (`StreamSession` startup) passes
`force=True`, so **every first attempt at a multicast channel spawns a fresh
probe**. Each probe runs `_multicast_probe(url, secs=3.0)` in **two** bind styles
over up to three groups — up to ~18 s per thread — and each one is a real IGMP
join competing for the same traffic. Rapid channel-zapping on a multicast
deployment therefore accumulates concurrent receivers, each stealing packets from
the others, which is precisely the condition that makes a marginal HD feed drop.

**Why it is not applied.** Any in-flight guard changes *when* a probe result
arrives, and two shipped behaviours are pinned to that timing: M1's per-group
verdict (`mcGroupState()` reads `MULTICAST["groups"]` inside a 600 s window) and
`MC_FIRST_GRACE`'s cold-group warm-up, which round 46 tuned against field
captures of a group that starts flowing 45–60 s after the first join. Suppressing
or serialising probes could make a channel look dead during warm-up — the exact
failure M1 was written to remove. The instruction was to apply only what cannot
harm execution; this one can. It is recorded here, it is the same cost noted in
L7, and the safe shape of a fix would be a single global `mc-probe` worker with a
queue and a coalescing key, validated against the warm-up captures on the field
box rather than in this sandbox.

### M6. N7 — `/api/raw` and `/api/img` append a caller string to the head-end address (applied)

`api_get_raw(path)` builds `SETTINGS.address() + path`, and both routes passed a
query parameter straight in. Since `address()` ends with `host:port`, the appended
string is a **URL fragment**, not a filename, and is interpreted as one.

The obvious escalation was tested and **does not work** — recorded so nobody has
to re-derive it. With an attacker-controlled origin listening on :47723:

```
GET /api/raw?path=@127.0.0.1:47723/stolen
  urlsplit("http://127.0.0.1:8030@127.0.0.1:47723/stolen")
      -> host='127.0.0.1' port=47723        # the host substitution IS real
  actual request -> 502 "<urlopen error [Errno -2] Name or service not known>"
```

`http.client`, unlike `urlsplit`, does **not** strip userinfo: it tries to resolve
the literal name `127.0.0.1:8030@127.0.0.1` and fails. Arbitrary-host SSRF is
therefore not reachable through this endpoint. `//host:port/x` likewise stays a
*path* on the configured head-end (404), because `address()` already contributed
the `//`. Control characters and spaces are refused by the stdlib itself
(`InvalidURL: URL can't contain control characters`), so header injection was
never open either.

What *was* open, and is now closed: `path=../../../etc/passwd` — urllib sends
dot-segments verbatim without normalising them, so this walks off
`/iptv2/manager/` on the head-end — and `path=x?admin=1`, which injects a query
string into that request. Both are confined to a server this box is already
configured to talk to, which is why this is hardening rather than an incident.

Fix: `safe_headend_path()` refuses an empty value, a leading `@`, a leading `//`,
a `#` fragment and any `..` segment. `/api/img` also refuses `?`, because the
page's `imgUrl()` only ever passes an asset path like `res/adv/a113.png`.
`/api/raw` keeps `?` — fetching `/iptv2/GetLiveTV?mac=…` is the entire point of a
raw diagnostic endpoint, and gutting it would be a regression in usefulness for
no security gain.

Two verification points that made this safe to apply:

* For every value the page actually sends, the built URL is **byte-identical** to
  the pre-fix string (`"/iptv2/manager" + safe == "/iptv2/manager/" + rel`),
  asserted per value in the test rather than assumed.
* `/api/raw` has **exactly one reference in the whole repository — its own route
  definition.** Nothing calls it: not the page, not a test, not `launch.ps1`, not
  the docs. Deleting it would have been provably harmless, but gating it was
  chosen as the strictly less destructive option, so a field technician keeps the
  diagnostic. It still returns 200 and 4337 bytes of real channel list for
  `/iptv2/manager/GetLiveTV?mac=…`.

### M7. N6 — dead and duplicated imports, and a discarded diagnostic (applied)

`tools/mock_iptv_server.py` imported `os` twice (a standalone `import os`
immediately above the grouped import that also names it) and re-imported
`base64` locally inside `__main__` where the module-level import was already in
scope. Both duplicates removed. The `base64` branch was then **executed** rather
than merely compiled — the literal decodes to 70 bytes with a valid PNG magic —
because that branch only runs when `mock_img.png` is absent, and `mock_img.png`
is a tracked file that the normal path never deletes.

`tools/smoke/test_p2_hd_dropout.py` captured the first 800 bytes of the
`/stream/play` response on both the success and the `HTTPError` branch and then
never used it: the one thing that explains an unexpected status was thrown away.
It is now printed, but only when the status is not 200, so the passing case stays
as quiet as it was.

pyflakes over the shipped code and the harness went from 15 findings to **0**.

That last count had to be corrected once, and the correction is worth keeping
because it is a trap in the *measuring*, not in the code. The first "0" was
produced by `python3 -m pyflakes $(git ls-files '*.py')` — and `git ls-files`
lists only **tracked** files. `test_n1_proxy_scheme.py` was still untracked at
that moment, so the gate silently skipped the one file written minutes earlier
and reported a clean bill of health over a set that excluded it. That file
carried an unused `import socket`, a leftover from a `free_port()` helper
replaced by binding port 0. Removed in `f2fbb29`, and the count re-measured with
`find` over all 12 python files under `windows_app/` and `tools/` — including
the copy **as published inside the source bundle**, which is the one a reviewer
will actually lint. A quality gate that enumerates its inputs from the index
cannot see new work; enumerate from the filesystem.

The 11 remaining findings all sit in `analysis/*.py` and were **deliberately left
alone**. Those scripts are the verbatim record of how the APK evidence was
produced (`analysis/java_src`, the ARSC dumps); they are not shipped, not run by
the regression, and not executed on any customer machine. `decompile.py` really
does leave `AnalyzeAPK`/`AnalyzeDex` unused — it works through `DEX` directly —
and `res_map.py` really does import `os, json, re` and use none of them, because
it is an exploratory probe that only prints. Rewriting an evidence record to
satisfy a linter trades a real property (provenance) for a cosmetic one.

### M8. Audited and found correct — so this ground is not re-walked

Each of these was checked because it is where this class of bug usually hides,
and each is **not** a defect:

* **Discovery threads.** `DISCOVERY_MAX_THREADS = 180` with the
  `thread N/180` log line is a deliberate port of the APK's own
  `BaseApplication.startServerIpThread()` bound (`serverIpTimes < 180`), not an
  unbounded leak.
* **Log growth.** `append_log()` rotates `backend.log` to `.old` past 900 KB.
* **Exception discipline.** Zero bare `except:` in the backend. 45
  `except …: pass` blocks are the documented "a dead console must not kill the
  thread" pattern, not swallowed errors.
* **Thread hygiene.** All 11 `threading.Thread(...).start()` sites pass
  `daemon=True`; nothing keeps the process alive on exit.
* **Session creation race.** `StreamEngine.ensure()` takes `self.lock` around the
  whole check-create-or-reuse sequence *including* `s.start()`, and
  `schedule_multicast_probe()` hands the slow work to its own thread — so holding
  the lock does not serialise startup behind an 18 s probe.
* **Segment traversal.** `/stream/seg/<key>/<name>` anchors the key to
  `[0-9a-f]{16}` and passes the rest through `os.path.basename()`. The 502 my
  first traversal probe returned was not a near-miss: the key failed the regex,
  so the request fell through to `/stream/play` with an empty `src` — which is
  how N3 was found.
* **Client disconnect.** `_pump()` swallows the write error and always terminates
  the chunked body in a `finally`.
* **Network timeouts.** Every `urlopen`/`create_connection` is bounded;
  `socket.create_connection((…), 0.4)` takes its timeout positionally. The one
  socket without `settimeout` is `detect_local_ip()`'s UDP `connect()` to
  `10.255.255.255:1` — the standard source-address-selection idiom, which sends
  no packets and cannot block, and is wrapped in `try/except/finally`.
* **Head-end scheme injection.** `SETTINGS.address()` hardcodes
  `"http://%s:%s"`, so a hostile `server_ip` cannot introduce a different scheme.
* **Page timers and listeners.** 11 `setInterval` against 23 `clearInterval`,
  every handle stored on `S.<name>`; the `keydown`, `error` and `load` listeners
  are all registered once at top level of the IIFE, not inside a repeatedly
  called function. (A first, indentation-blind pass appeared to place the
  `window.addEventListener("error", …)` inside `showPlayerError()`, which would
  have accumulated a handler per error on a 24/7 box — checked at column zero and
  rejected.)

### M9. Verification

New harness: **`tools/smoke/test_n1_proxy_scheme.py` — 39 assertions**, covering
the scheme gate as a unit (9 legitimate values that must pass, including the
single-slash `udp:/@…`; 10 hostile values that must be refused; the narrower
`/proxy` policy), N2's integer status for `file://`, a real 200 and a real 404,
N1b's three cases (refused `url`, still-working `url`, untouched `path`), N7's
refusals and its byte-identical URL reconstruction, and end-to-end HTTP through
the real `Handler`. The end-to-end half asserts **both** directions: canary bytes
must not appear in any response, and a legitimate http(s) playlist and segment
must still proxy — the segment byte-for-byte.

Full regression, all green, backend :8799 residential + :8800 hotel against the
mock head-end on :8030 with `protocol=mscore`:

| harness | result |
| --- | --- |
| `test_n1_proxy_scheme.py` | **39 passed, 0 failed** (new) |
| `test_picker.js` | **48 PASS, 0 FAIL** |
| `test_ws.py` | **58 PASS / 0 FAIL** |
| `test_p1_vlc_dedupe.py` | **PASS 29, FAIL 0** |
| `test_m2_reconnect.py` | **21 passed, 0 failed** |
| `test_p2_hd_dropout.py` | **PASS 21, FAIL 0** |
| `test_m4_epg_id.py` | **19 passed, 0 failed** |
| `test_p4_stale_error.py` | **PASS 11, FAIL 0** |
| `test_p3_start_latency.py` | **PASS 7, FAIL 0** |
| `test_h7_eof.py` | **H7 PASS** |
| `test_h8_ended.js` | **H8 PASS** |
| `test_ad.js` | exit 0 |
| `test_slim_boot.js` | **ALL PASS** |
| `test_p1_vlc_spawn.js` | **ERRORS (0)**, self-terminating |
| `smoke.js` residential | **ERRORS (0)**, the same 10 named skips |
| `smoke.js` hotel | **ERRORS (0)**, `boot screen = scr-bootvideo` |

Three pieces of evidence that the gates are precise rather than merely strict:

1. **Real playback.** The backend log records `mscore start name='شبکه یک'
   ready=True`, `'العالم' ready=True` and `'تی‌آر‌تی ورلد' ready=True` repeatedly
   across the run, and the hotel page reached `scr-player` with
   `src=…/stream/play?src=http%3A%2F%2F127.0.0.1%3A8030%2F…`.
2. **Real assets.** `/api/img?path=res/adv/a113.png` answered **200 with 2287
   bytes** and `a122.png` **200 with 1953 bytes** through the N7 gate on the live
   hotel backend.
3. **The audit trail itself.** Every `blocked` line written to `backend.log`
   during the whole final run names a canary file, a `data:` URL, an empty
   source, or one of my own traversal payloads. Filtering that log for any
   blocked entry containing a legitimate scheme, the head-end port, `res/adv` or
   `GetLiveTV` returns **0 matches**. Across two smoke suites, fourteen harnesses
   and real channel playback, the new gates never once fired on legitimate
   traffic. Zero tracebacks in the backend log and in all sixteen outputs.

### M10. Not done

* **N4 is listed, not fixed** — see M5 for the reason and for the shape a safe
  fix would take. It remains the largest known cost in the multicast path.
* No size cap on `http_get()`'s `r.read()`. A head-end that returned an
  enormous body would be buffered whole. A cap is plausible (the playlist cache
  already truncates at 200 000 characters, so real playlists are small) but the
  right number is a property of the largest playlist the field head-end actually
  serves, and guessing it low would break an import that works today. Left open
  deliberately, under the same rule that held N4 back.
* The `analysis/*.py` lint findings stay as they are (M7).
* The audit covered the backend, the page, the launcher and the harness. It did
  not re-derive the register coverage already closed in §A–§L, and it did not
  re-open any of the rejected hypotheses listed in `HANDOFF_REPORT.md` §5.

---

## N. Round 50 — an external review, triaged: two proxy defects, one origin gate, and the numbers that rejected the rest

Round 50 began from a review written outside this codebase, in Persian, with
items lettered الف (a-series), ب (b-series), ج (c-series) and د (d-series). The
review is not the register's own id scheme, so **its ids are kept verbatim** —
ج‑۱, ب‑۴, د‑۱ — because that is how the reviewer and the field will refer to
them, and because inventing a second name for the same hole is how a hole gets
fixed twice, badly. Each item below carries the Latin handle its test file uses.

The duty this round was the same split as round 49: **list everything, apply only
what cannot harm execution, and prove each verdict by measurement.** The table in
N1 carries **sixteen** items: fifteen from the review, plus one — **ج‑۱b** — that
was *not in the review at all* and was found while proving ج‑۱. It is the most
damaging defect discovered since round 46.

Of the sixteen: **nine were real and were fixed** (ج‑۱, ج‑۱b, ب‑۲, ب‑۴, ب‑۵,
ب‑۶, ب‑۷, آ‑۱, د‑۱); **two were rejected with measurements attached** (ب‑۱,
الف‑۲); **one was confirmed and deliberately left alone** (ب‑۳); **three turned
out to be already handled by earlier rounds** (الف‑۳, الف‑۴, د‑۲), which is
recorded so the ground is not re-walked; and **one is report-only** (ج‑۲), because
it asks for a change to `fw_live_rules()`, a function that writes firewall rules
on a customer machine and cannot be tested from this sandbox.

### N1. Triage, in one table

| report id | the claim | verdict | settled by |
| --- | --- | --- | --- |
| ج‑۱ | three fetches ignore `_NO_PROXY`, so a machine behind a proxy sends head-end calls into it | **real, applied** | a recording proxy + a live origin: raw → proxy saw an absolute URI and the caller got 502; direct → origin saw `/real` and the caller got `b'ok'` |
| **ج‑۱b** | *(not in the review)* ffmpeg inherits `http_proxy` from the environment and tunnels the media input through it | **real, applied** | `http_proxy=http://127.0.0.1:1` before starting the backend → `/stream/play` 500 `ffmpeg exit 145 … Connection to tcp://127.0.0.1:1 refused`, twice for one session key |
| ج‑۲ | the firewall rules for live playback are incomplete | **report-only** | `fw_live_rules()` is a standing red line; nothing was touched |
| ب‑۱ | the retry ladder wastes ~80 s on a dead multicast channel | **rejected** | `socket_timeout_us()` returns `(MC_FIRST_GRACE if patient else 20)*1e6`; P3/R46 measured three 20 s waits = **80.24 s** and `test_p2_hd_dropout.py` asserts it |
| ب‑۲ | a 10 s "dead group" verdict can kill a channel that is merely cold | **real, applied** | the deleted kill fired at `t>10 s` while `_multicast_probe(secs=3.0)` was still counting, and field captures show a group flowing **45–60 s after its first IGMP join** |
| ب‑۳ | nothing caps the number of concurrent ffmpeg sessions | **confirmed, not applied** | `_reaper()` drops only `now - s.last_use > 120`; `grep MAX_SESSION\|max_sessions\|len(self.sessions)` → nothing. The cap would drop IGMP membership, and P2 measured that a dropped membership makes the group cold again |
| ب‑۴ | `-fifo_size 1000000` is packets, not bytes | **real, applied** | `ffmpeg -h full` says `(in 188-byte packets) (default 28672)`; `/proc/<pid>/status` deltas track `fifo_size × 188` within 0.2 MB |
| ب‑۵ | a caller-supplied `proto=` label chooses ffmpeg protocol options | **real, applied** | four real argv variants against a real TS over http: the udp label adds `-buffer_size` and ffmpeg answers `Option buffer_size not found.` with **exit 8** — the input never opens |
| ب‑۶ | two zaps inside one window let the older invocation finish last | **real, applied** | `playItem` had three awaits and no generation token; both invocations ran to completion and the older one destroyed the newer channel's `S.hls` |
| ب‑۷ | re-arming the player tells the PMS the room stopped watching | **real, applied** | `stopVideo(hideScreen)` called `reportPlaying("")` unconditionally, including on the `hideScreen === false` re-arm path |
| آ‑۱ | `detect_local_ip()` asks which NIC owns the *default route*, while the mac comes from the highest-ranked *wired* adapter | **real, applied** (+ a bonus defect) | in a private netns the shipped module returned **`127.0.1.1`** for all four strategies, so `GetRoomInfo`/`UpdateClient` reported `ip=127.0.1.1` and `local_subnet()` swept `127.0.1.1-254` |
| الف‑۲ | `device_mac` is never refreshed, so a stored value wins forever | **rejected** | `Settings.__init__` refreshes it from `detect_mac()` on every start unless it is `02:00:00:00:00:00`; the stored value is only the fallback |
| الف‑۳ | the multicast interface should be pinned to the reported local IP | **already mitigated** | `udp_bind_url()` pins to the probe-proven `MULTICAST["iface"]`; pinning to `NETWORK["ip"]` broke a two-NIC field box on 2026-11-30 |
| الف‑۴ | the multicast probe fans out one thread per call | **already listed** | this is §M5's N4, same item, same reason for holding it back |
| د‑۱ | `do_OPTIONS` grants wildcard CORS and `do_POST` parses any body | **real, applied** | a guest page could POST a `text/plain` body — no preflight needed — to `/api/settings` and move the box to a rogue head-end |
| د‑۲ | `/proxy?url=file://…` discloses local files | **already fixed** | this is round 49's N1 (`PROXY_SCHEMES`/`PLAYBACK_SCHEMES`/`playable_scheme()`) |

### N2. ج‑۱ — three fetches bypassed `_NO_PROXY` (applied)

The policy is written in the module itself, next to the opener:

> OkHttp in the APK never consults the Windows system proxy; urllib does, and a
> machine behind a PAC/proxy would otherwise send every head-end call (even to
> 10.x LAN addresses) into the proxy and time out. Pin the opener to direct.

Nine call sites honoured it. Three did not: `_proxy_http()` — the route that
carries HLS segments and VOD — and the two fetches inside
`probe_timeshift_background()`. A raw `urlopen()` builds a **fresh opener per
call**, and that opener *does* read `getproxies()`. So the defect was not
stylistic: the two halves of the same picture took different network paths.

Measured before the fix, with a recording proxy that logs the request-target
verbatim and a live origin behind it:

| caller | what the proxy saw | what the origin saw | result |
| --- | --- | --- | --- |
| raw `urlopen()` | `('PROXIED', 'http://127.0.0.1:<port>/real')` | nothing | **502** |
| `_NO_PROXY.open()` | nothing | `('DIRECT', '/real')` | `b'ok'` |

The absolute URI in the proxy's log is the signature: a proxy request carries the
full URL, an origin request carries a path. That distinction is what makes the
measurement unforgeable.

The worst case this closes is nastier than "the proxy is slow". Every head-end
API call already ran on `_NO_PROXY`, so a box behind a proxy would **list its
channels, show its EPG and answer every menu** while every segment fetch went
into the proxy and died. The user sees a working app with no picture — the exact
shape of complaint that costs a field visit.

Field corroboration, found in the launcher rather than in this file:
`install/launch.ps1:258-263` already had to defeat a proxy for PowerShell, with
`$req.Proxy = $null`, and its comment names the clients — *"Invoke-WebRequest
honours the Windows proxy (**Psiphon/Nova live on the field machines**) …
(external review of b53d3bb)"*. The boxes really do run a proxy or a VPN. This
was the same lesson, learned once for the launcher and never carried into the
backend's media path.

After the fix: 0 raw `urlopen()` sites, 9 `_NO_PROXY.open()` sites
(`iptv_backend.py:525, 588, 2804, 2898, 3161, 3172, 3435, 5404`, plus the one
inside `http_get`). Verified by `tools/smoke/test_e1_proxy_bypass.py` — **9/0**.

### N3. ج‑۱b — ffmpeg inherited the proxy environment (**applied; not in the review**)

Proving ج‑۱ raised an obvious follow-up: urllib is not the only thing in this
process that opens a network socket. `StreamSession.start()` spawns ffmpeg, and
**ffmpeg reads `http_proxy`/`all_proxy` from its environment** — it documents the
option itself:

    -http_proxy  <string>  set HTTP proxy to tunnel through

The child inherited `os.environ` unchanged. So a machine that *exports* those
variables loses every remuxed channel by a mechanism that no amount of
`_NO_PROXY` hygiene can reach, because it is not Python's opener doing the
fetching.

Measured with `http_proxy=http://127.0.0.1:1` exported before starting a backend
on :8811 (a dead proxy standing in for a VPN client that exports the variable):

    GET /stream/play?src=http://127.0.0.1:8030/iptv2/vod/test.ts  ->  500
    {"error": "ffmpeg exit 145 [tcp @ 0x…] Connection to tcp://127.0.0.1:1
     failed: Connection refused | Error opening input file
     http://127.0.0.1:8030/iptv2/vod/test.ts."}

and `_userdata/backend.log` recorded `stream 589006974807fd2e: dead (exit 145)`
**twice for one session key** (20:35:05 and 20:35:35) — the retry ladder paid for
the same environmental fact a second time, which is how a configuration problem
becomes a minute of black screen rather than a fast error. The identical request
against a backend started *without* those variables returned 200 and a valid
playlist.

Blast radius: the remuxed set is essentially the whole live line-up — **184 of
the field's 186 channels are pure multicast**, and multicast playback is always a
remux. This is total loss of picture, not a degraded channel.

Fix, next to `_NO_PROXY` so the two halves of the policy sit together:
`PROXY_ENV_KEYS` (`iptv_backend.py:510`, eight names — both cases of
`http_proxy`/`https_proxy`/`all_proxy` plus `no_proxy`) and `direct_env()`
(`:514`), which returns a **copy** of `os.environ` with every proxy variable
popped, and is passed as `env=direct_env()` on the ffmpeg Popen (`:3779`). Two
properties matter and are both asserted: it never mutates `os.environ` (so the
backend's own fetches, and any child that legitimately needs a proxy, are
unaffected), and it keeps `PATH`, `TEMP` and `SystemRoot`, which ffmpeg needs to
run at all on Windows.

After the fix, **in the same hostile environment** (`getproxies()` still returns
`{'http': 'http://127.0.0.1:1'}`): `/stream/play` → 200 playlist → first segment
`/stream/seg/589006974807fd2e/seg00000.ts` → **200 / 535,424 bytes beginning
with the MPEG-TS sync byte `0x47`**; `/proxy` → 200 / 794,488 B; `/api/img` →
200 / 2,287 B. A negative control in the same run — a raw `urlopen()` of the
origin — still fails with `URLError [Errno 111] Connection refused`, proving the
environment really is hostile and the picture did not come back for some other
reason.

**Scope honesty, recorded in the code as well as here.** Windows keeps the system
proxy in the registry and `getenv()` does not see it, so this is *not proven* to
bite the field today. What is proven is narrower and still serious: any machine
that exports those variables — a VPN client, a corporate launcher, a service
wrapper, a user following a proxy setup guide — loses every remuxed channel with
an error message that names a port nothing is listening on. The fix costs one
dictionary copy per spawn.

Verified by `tools/smoke/test_e2_ffmpeg_proxy_env.py` — **15/0**, in three
sections: `direct_env()` unit behaviour; a `Captured`-stub assertion that the real
`StreamSession.start()` Popen carries a proxy-free env while its parent has one;
and an **end-to-end real-ffmpeg remux** of `tools/mock_media/safe.ts` under the
hostile environment, which first requires a plain ffmpeg run to fail with
`127.0.0.1:1` in its stderr (exit 145) and only then allows the shipped session to
succeed — the measured segment there is **2,589,512 bytes starting `0x47`**.

### N4. ب‑۴ — `-fifo_size` is packets, not bytes (applied)

The udp branch has carried `-fifo_size 1000000` since commit `649a7cf`, whose own
message announced *"-buffer_size 2M, -fifo_size 1M"*. `git log -S fifo_size`
returns that commit and nothing else: the value was never re-derived. ffmpeg's
help for the udp demuxer says:

    -fifo_size  <int>  .D...  set the UDP circular buffer size
                              (in 188-byte packets) (default 28672)

So `1000000` asked for **188 MB** — 179.3 MiB, **34.9× the default** — not 1 MB.
This is a unit misunderstanding, not a tuned value, and the two options it was
added with differ in unit: `-buffer_size` *is* bytes.

Measured on 9.0.2 by sampling `/proc/<pid>/status` 1.5 s after spawning ffmpeg on
a silent group (`udp://239.9.9.9:19999`, so nothing can confound the numbers with
actual media):

| `-fifo_size` | VmSize | RSS | Δ VmSize vs default | predicted Δ (packets × 188) |
| --- | --- | --- | --- | --- |
| 28 672 (default) | 200 860 kB | 25 056 kB | — | — |
| 65 536 (shipped now) | 207 628 kB | 25 044 kB | **+6.6 MB** | +6.9 MB |
| 1 000 000 (shipped before) | 379 188 kB | 25 096 kB | **+174.1 MB** | +174.0 MB |

The deltas track `fifo_size × 188` within 0.2 MB, and RSS moved by ≤52 kB across a
174 MB swing — so this is **reserved address space**, not committed pages. That is
why nobody noticed it in a memory graph, and why it still matters: **167.5 MB of
VmSize saved per udp session**, on a box whose whole line-up is udp and which may
hold several sessions at once (see ب‑۳). On 32-bit Python the reservation would
not have been survivable at all; on 64-bit it is a silent tax.

The shipped value is now `65536` (`iptv_backend.py:3732`) with the measurement in
the comment above it (`:3702-3729`), so the next reader sees the unit rather than
inheriting the ambiguity.

**Open caveat, not resolved:** whether the field's ffmpeg **4.2.2** documents the
same unit cannot be checked here — `vendor/ffmpeg.exe` is a Windows binary and
will not run in this sandbox. The choice is safe either way: 65 536 packets is
12.3 MB, comfortably above the 28 672-packet default that ffmpeg itself ships,
and if 4.2.2 read it as bytes the request would merely be ignored or harmless.
Verified by `tools/smoke/test_b4_fifo_unit.py` — **17/0**, which reads the unit
string out of `ffmpeg -h full` rather than hard-coding it.

### N5. آ‑۱ — `detect_local_ip()` asked the wrong question (applied, + a bonus defect)

Round 49 (§M8) had already cleared the *mechanism*: `connect()` on a DGRAM socket
transmits nothing, it only asks the routing table which source address it would
use. What §M8 did not settle is the **choice of destination**, and that is the
reviewer's actual point. The code asked about `10.255.255.255` — i.e. *"which NIC
owns the default route"* — while `detect_network()` takes the mac and interface
from the **highest-ranked wired adapter**. On a two-NIC machine the reported `ip`
and the reported `mac`/`iface` can describe different adapters. The 2026-11-30
field box was exactly that shape.

Reproduced in a private network namespace, because this sandbox has no permission
to add interfaces (`ip link add … dummy` → `Operation not permitted`; inside
`unshare -rn` → `Unknown device type`, `tuntap … tap` → `Permission denied`). The
recipe that works — and its limitation, both addresses on one NIC:

    unshare -rn bash -c 'ip link set lo up; ip addr add 10.99.1.5/24 dev lo;
                         ip route add 10.21.0.0/24 dev lo src 10.99.1.5'

Measured inside it, with the head-end at `10.21.0.10`:

| strategy | result |
| --- | --- |
| `connect(("10.255.255.255", 1))` — the old question | **`OSError`** (no default route) |
| `connect(("10.21.0.10", 8030))` — the head-end | **`10.99.1.5`** |
| hostname lookup / `127.0.0.1` fallback | `127.0.1.1` |
| **the shipped module, before the fix** | **`127.0.1.1` for all four** |

So a box with no default route — a hotel VLAN, a head-end-only network, a
mis-cabled machine — reported `ip=127.0.1.1` to `GetRoomInfo` and `UpdateClient`,
i.e. told the head-end it lives on the loopback. Two further consequences fell
out of the same value, and both were measured:

* `local_subnet()` swept `127.0.1.1`–`127.0.1.254` — 253 useless probes against
  the machine itself, which is also the address range a firewall rule would
  happily ignore.
* `mcast_ifaces()` lost its first candidate, so the multicast interface list
  started from the wrong place on the one box shape where it matters most.

The shipped `detect_local_ip()` (`iptv_backend.py:258`) now asks the **head-end
first**, then the old default-route question, then the hostname, then
`127.0.0.1`. The change is strictly additive: every strategy that worked before
still runs, in the same order, after a new one that can only answer when a route
to the head-end exists. Both loopback guards are kept, because a hostname that
resolves to `127.0.1.1` (Debian's default) would otherwise poison the same idiom
that the head-end answer just fixed.

**Bonus defect, found by the test rather than the review.** `local_subnet()`
(`:1121`) accepted any base address, so a loopback or link-local value produced a
253-address sweep of nothing. It now rejects a `127.` or `169.254.` base.
Measured: `10.21.3.94` → 253, `10.99.1.5` → 253, `169.254.0.21` → **0**,
`127.0.1.1` → **0**. Verified by `tools/smoke/test_a1_local_ip.py` — **21/0**.

### N6. ب‑۲ — a 10-second verdict about a group that needs 60 (applied)

`StreamSession.check()` used to kill a multicast session about ten seconds in when
the probe showed 0 bytes for that channel while a *neighbour* group flowed, on the
reasoning that the head-end simply was not transmitting it. Three facts in this
repo already contradict that reasoning:

* `_multicast_probe(url, secs=3.0)` counts bytes for **3 s** per group, so at
  `t = 10 s` the verdict is built from a sample that ended 7 s ago.
* `MC_FIRST_GRACE = 75` exists precisely because field captures show a group
  starting to flow **45–60 s after its first IGMP join**, and
  `test_p3_start_latency.py` measured **80.24 s** of repeated 20 s deaths before
  that. A 10 s kill fires inside the window the grace was written to protect.
* `schedule_multicast_probe()` probes the **first three** multicast urls, so
  `MULTICAST["groups"]` at `t = 10 s` often described a *different channel* than
  the one being judged. The comparison was not even about the right group.

The kill is gone. In its place: `MC_URL_RE` (`:2973`) and `mc_url_key()`
(`:2976`) → `(group.lower(), int(port))` or `None`, so a url is compared
*normalised* — the field head-end's single-slash `udp:/@224.3.0.3:10003` keys the
same as its `://` form, and a url that will not parse keys to `None`, which is
the safe answer rather than a guess. `probe_verdict()` (`:4013`) turns the probe
state into a sentence that now rides along in the grace overlay and in
`CONNECTION.note`, so the user waiting 60 s is told *why* they are waiting instead
of watching a spinner.

The suite also asserts a **cross-file timer invariant against the shipped
backend**, because these numbers live in two languages and drift silently:

    MC_FIRST_GRACE 75 s  <  hls.js manifestLoadingTimeOut 85 000 ms (udp)
                         <  the page's _playW watchdog 88 000 ms (udp) / 25 000
    _stallW 15 s

The overlay, hls.js's own timeout and the page's watchdog now fire in that order:
the explanation appears first, then the player gives up, then the watchdog
reports. A comment that used to describe `manifestLoadingTimeOut` as unrelated to
the grace was replaced with this measured ordering.

Regression note worth keeping: `test_p3_start_latency.py`'s assertion that *"a
dead multicast channel names its failure inside 45 s"* still passes, because in
that scenario `MULTICAST["ever"]` is `False`, so `socket_timeout_us()`'s `patient`
term is false and the **short 20 s socket timeout** names the failure — not the
grace. The two mechanisms were not conflated by removing the kill.
Verified by `tools/smoke/test_b2_cold_group.py` — **35/0**.

### N7. ب‑۵ — a protocol label must never choose ffmpeg options (applied)

`/stream/play` builds the label from the query string:

    proto = (q.get("proto", [""])[0] or classify(src)).lower()

so the label is **caller-controlled** while the source is the fact.
`StreamSession.__init__` already corrected one direction — a `udp://`, `rtp://` or
`rtsp://` source overrides whatever label arrived — but not the other: an
`http(s)` source labelled `udp` kept the label, and `start()` gates **three argv
sites** on `self.protocol`.

Measured rather than argued, with a real demuxable TS served over http and
`vendor/ffmpeg9`, `-t 0.4 -c copy -f mpegts /dev/null`:

| argv | result |
| --- | --- |
| the plain remux | **exit 0** |
| `+ -buffer_size 8388608 -fifo_size 65536 -overrun_nonfatal 1 -timeout 20000000` | **exit 8 — `Option buffer_size not found.`** |
| `+ -rtsp_transport tcp` | **exit 8 — `Option rtsp_transport not found.`** |
| `+ the http reconnect options` | **exit 0** |

A protocol label that disagrees with the URL is therefore not a *degraded*
stream — it is a **total failure to open the input**, and ffmpeg rejects the
whole command line rather than ignoring the foreign option. (Note the harness
traps this measurement needs: `SimpleHTTPRequestHandler` serves the process cwd
unless `directory=` is passed, which yields 404 → exit 8 for the wrong reason; and
a synthetic `b"\x47" + os.urandom(187)*N` fixture is *not* demuxable → exit 183.
Both were hit and both are recorded so the numbers are not re-derived.)

The page cannot trigger this — it derives `proto` from the same src — but a
hand-crafted `GET /stream/play?src=http…&proto=udp` on the loopback listener can,
which is round 49's confused-deputy class wearing different clothes. Fix:
`elif re.match(r"https?://", source or "", re.I): protocol = classify(source)` in
`StreamSession.__init__` (`:3534`), symmetric with the multicast branch.

The suite pins the **reverse direction too**, because a fix that makes labels
ignored everywhere would silently break the multicast line-up: a real `udp://`, a
single-slash `udp:/@`, `rtp://` and `rtsp://` all keep their own options under any
label and never acquire `-reconnect*` — which the field's 4.2.2 build does not
even have (`-reconnect_max_retries` is absent from it, and `-reconnect_at_eof`
must never be adopted because it breaks H7/H8 EOF handling).
Verified by `tools/smoke/test_b5_protocol_label.py` — **56/0**.

### N8. ب‑۶ and ب‑۷ — the zap race, and the PMS report it triggered (applied)

`playItem` is `async` and awaits three things: the `/api/mcast` race (≤700 ms),
`mscoreActivate(item)`, and a forced `vlcHandoff(src, name, true)`. It had no
generation token, so two zaps inside one window ran **both invocations to
completion**, and the older one — whose awaits resolved later — finished last and
destroyed the *newer* channel's `S.hls`. On a slow head-end the user zaps twice,
the second channel starts, and then the first channel's leftovers tear it down:
picture on channel B, player state belonging to channel A.

Fix in `windows_app/app/web/app.js`: `playStale(gen)` (`:2208`) reads a token
taken as `playItem`'s first statement, `const gen = (S._playGen = (S._playGen ||
0) + 1);` (`:2213`), and each of the three awaits is followed by
`if (playStale(gen)) return;` (`:2248`, `:2268`, `:2315`). **Every player
mutation sits after the last guard** — `stopVideo(false)`, `new Hls({…})`
(`:2409`), `attachMedia`, `video.src` — so a superseded invocation can no longer
reach the player at all.

ب‑۷ is the same function's other exit. `stopVideo(hideScreen)` called
`reportPlaying("")` unconditionally, and `reportPlaying` POSTs the now-playing
name to the hotel PMS via `UpdateClient`. A **re-arm** — `stopVideo(false)`, used
when switching source on the *same* channel — therefore told the PMS the room had
stopped watching, then immediately started playing again. Fix:
`if (hideScreen !== false) reportPlaying("");` (`:2901`). The re-arm still
destroys hls.js and resets the `<video>`, and still does *not* close the external
player (that is P1's invariant); the real exit still posts `""` and closes it.

Verified by `tools/smoke/test_b6_playgen.js` — **26/0**, which lifts `app.js` and
asserts the structure. Two traps in that suite are recorded because they will be
re-walked: a structural test must not match its own prose — `body.indexOf(
"stopVideo(false)")` matched this round's *comment*, so every needle is now
line-anchored (`new RegExp("^\\s*" + escaped, "m")`) with a sanity assertion that
each needle was actually found; and the needle must be the real statement text —
`new Hls(` never starts a line, because the statement is `S.hls = new Hls({…`.
The suite's key assertion is the one that keeps the fix honest: **the newest
invocation is never stale to itself.**

### N9. د‑۱ — the origin gate: a preflight *grant* on a loopback listener (applied)

`do_OPTIONS` answered **every** preflight with `Access-Control-Allow-Origin: *`
and `Access-Control-Allow-Headers: *`. Read that as the browser does and it is not
a response, it is a **permission**: any page, from any origin, may send a
cross-origin `application/json` POST to this listener. And `do_POST` ran
`json.loads(body)` whatever the `Content-Type`, so a "simple" `text/plain` POST —
which needs **no preflight at all** — already reached every state-changing route,
including `/api/settings`. A guest web page open in the box's own browser could
move it to a rogue head-end, and there is no other authentication on this API.

One thing was *not* broken, and overstating it would mislead the next auditor:
`_send()` sets no `Access-Control-Allow-Origin`, so cross-origin **reads** were
already blocked by the browser. Only the write half was open — the half that takes
the picture away.

What makes a narrow rule provable here is the deployment, and it is documented in
the launcher: `launch.ps1:18` `$url = "http://127.0.0.1:$port/"`, `:330`
`$env:IPTV_HOST = "127.0.0.1"`, `:443` Edge `--app=$url`, `:446` `Start-Process
$url`. The page is served by this same listener and opened at the loopback origin.
The server binds `IPTV_HOST`, default `127.0.0.1`.

The rule, in `_origin_refusal()` (`:4824`, with `_host_name()` `:4817` and
`_refuse_origin()` `:4880`):

1. no `Origin` header → accept (curl, the launcher, ffmpeg, health checks, and
   every non-browser client keep working);
2. `Origin: null` → **refuse** — any site can mint that from a sandboxed iframe;
3. host in `{127.0.0.1, localhost, ::1}` → accept;
4. `Origin` host equals the `Host` header host → accept, so a proxied or previewed
   deployment keeps working;
5. anything else → **403 + `append_log("blocked …")`**, which is the audit trail.

Gates sit atop `do_GET` (`:4886`), `do_POST` (`:5107`) and `do_OPTIONS` (`:5460`);
`do_OPTIONS` now answers **204 with only `Allow: GET,POST,OPTIONS`** and no
`Access-Control-Allow-*` of any kind.

Verified by `tools/smoke/test_d1_origin_gate.py` — **21/0** — driving the real
`Handler` over a real socket, with a real media origin standing up for the
byte-equality checks. It proves both directions, because a gate that quietly
breaks playback is worse than no gate: hostile Origins are refused *and change
nothing* (`server_ip` is still `127.0.0.1` afterwards) and the refusal body names
the Origin that was refused; while same-origin and Origin-less traffic still gets
the page (200 / 200,142 B), a byte-identical `/proxy` (1497/1497), a correctly
rewritten playlist and a 204 preflight. It also re-proves round 49's N1 gate
(`file://` → 403) still holds behind the new one, and asserts that **no**
`Access-Control-Allow-*` header appears on any sampled response.

**Explicitly not closed: DNS rebinding.** An Origin rule cannot stop it — the
attacker's page rebinds their own hostname to `127.0.0.1`, after which the Origin
and Host agree and every rule above is satisfied. Closing it needs a **Host
allowlist**, and that is a judgement call this round declined to make blind: a
wrong Host verdict 403s the channel list, i.e. the whole app is down, and the set
of Hosts the field really uses (loopback, LAN IP, a preview proxy, a hostname in
`launch.ps1`?) is not measurable from here. Recorded as an open item with its safe
shape rather than guessed.

### N10. Rejected, already handled, and report-only — with the measurement attached

* **الف‑۲ — "`device_mac` is never refreshed."** Rejected. `Settings.__init__`
  (`:191-209`) refreshes `device_mac` from `detect_mac()` on **every start**
  unless the detected value is the all-zeros placeholder `02:00:00:00:00:00`; the
  stored value is only the fallback for that case. Confirmed by `grep -rn
  device_mac` across the backend and against the APK evidence already recorded at
  `analysis/REVERSE_ENGINEERING_REPORT.md:399` and `:239`. No change.
* **ب‑۱ — "the retry ladder wastes ~80 s."** Rejected, and the 80 s is a
  *measurement*, not a bug. `socket_timeout_us()` returns
  `(MC_FIRST_GRACE if patient else 20) * 1e6` with
  `patient = is_mc and first_media is None and MULTICAST["ever"]`. P3/R46 measured
  three 20 s waits totalling **80.24 s** on a group that then flowed, and
  `test_p2_hd_dropout.py` asserts that behaviour. Shortening it re-opens P3 — the
  defect where a channel that was about to work was declared dead. This is the
  same trade-off as ب‑۲ seen from the other end.
* **د‑۲ — "`/proxy?url=file://` discloses local files."** Already fixed; it is
  round 49's N1 (`PROXY_SCHEMES`, `PLAYBACK_SCHEMES`, `playable_scheme()`), and
  `test_n1_proxy_scheme.py` (39/0) still asserts it — including, deliberately,
  that fixing it did not *activate* the adjacent N2 crash, which was the trap
  round 49 recorded.
* **الف‑۳ — "pin multicast to the reported local IP."** Already mitigated, and
  the stronger form was tried and lost: `udp_bind_url()` pins to the probe-proven
  `MULTICAST["iface"]`, because pinning to `NETWORK["ip"]` broke a two-NIC field
  box on 2026-11-30.
* **الف‑۴ — "the multicast probe fans out one thread per call."** Same item as
  §M5's N4, same verdict: listed, not applied, because there is no field capture
  to size an in-flight guard, and guessing one would suppress a probe the
  grace-message work in N6 now depends on.
* **ج‑۲ — "the live-firewall rules are incomplete."** Report-only.
  `fw_live_rules()` is a standing red line: it writes firewall rules on a
  customer machine, and this sandbox cannot test any of it. Recorded here so the
  claim is not lost, with the risk stated rather than acted on.

### N11. ب‑۳ — no cap on concurrent sessions (confirmed, **deliberately not applied**)

The reviewer is right about the mechanism. `StreamEngine._reaper()` (`:4087`)
sleeps 20 s and drops only sessions where `now - s.last_use > 120`; `ensure()` has
no count check; and `grep MAX_SESSION|max_sessions|len(self.sessions)` across the
backend returns nothing. So rapid zapping across N distinct sources leaves **N
live ffmpeg children** for up to two minutes each.

It was left alone for a measured reason, not an absent one. Stopping the previous
session drops its **IGMP membership**, and P2 established that a dropped
membership makes the group cold again — **45–60 s to re-warm**. The "waste" is
what makes zap-back instant, which is the single behaviour a hotel guest judges
the product by. A cap would trade a few hundred MB of address space (now 167.5 MB
cheaper per session, thanks to N4) for a minute of black screen on every return to
a recently-watched channel.

`test_b6_playgen.js` §4 **pins the uncapped state**, reading `MC_FIRST_GRACE` from
the shipped backend and asserting that no cap exists. Adding one is therefore a
deliberate act that requires those assertions to be edited in the same commit —
which is the point of pinning it: the next person cannot cap it by accident.

### N12. Invariants this round created — do not undo them silently

* Every fetch to the head-end stays on `_NO_PROXY` (9 sites). A new raw
  `urlopen()` re-opens ج‑۱.
* Every ffmpeg spawn keeps `env=direct_env()`. Adding a second spawn site without
  it re-opens ج‑۱b.
* `direct_env()` must keep mutating nothing: it returns a copy.
* `-fifo_size` stays `65536`. It is packets; `1000000` is 188 MB.
* `detect_local_ip()` keeps asking the head-end first, and keeps **both** loopback
  guards; `local_subnet()` keeps rejecting `127.` and `169.254.` bases.
* `check()` must **not** regain an early multicast kill (N6).
* `StreamSession.__init__` keeps re-deriving `protocol` from the URL for the http
  branch too (N7).
* `playItem` keeps its generation token with a guard after **every** await, and
  `stopVideo` keeps `reportPlaying("")` gated on `hideScreen !== false` (N8).
* The udp ordering `MC_FIRST_GRACE 75 < manifestLoadingTimeOut 85 000 < _playW
  88 000` must hold; it is asserted cross-file.
* `do_GET`/`do_POST`/`do_OPTIONS` keep the `_origin_refusal()` gate, and
  `do_OPTIONS` must not regain any `Access-Control-Allow-*` header (N9).

### N13. Verification

`env=` was added to the ffmpeg spawn **after** the first full regression of this
round, so the entire set was re-run against the final code — and the two live
backends were restarted with it first, because a smoke run against a stale process
proves nothing about the shipped file.

New this round (**200 assertions**):

| suite | result | item |
| --- | --- | --- |
| `test_e1_proxy_bypass.py` | **9 / 0** | ج‑۱ |
| `test_e2_ffmpeg_proxy_env.py` | **15 / 0** | ج‑۱b (incl. the real-ffmpeg negative control) |
| `test_b4_fifo_unit.py` | **17 / 0** | ب‑۴ |
| `test_a1_local_ip.py` | **21 / 0** | آ‑۱ + `local_subnet()` |
| `test_b2_cold_group.py` | **35 / 0** | ب‑۲ + the timer ordering |
| `test_b5_protocol_label.py` | **56 / 0** | ب‑۵ |
| `test_d1_origin_gate.py` | **21 / 0** | د‑۱ |
| `test_b6_playgen.js` | **26 / 0** | ب‑۶ + ب‑۷ + ب‑۳'s pinned state |

Everything that already existed, re-run green after the final edit:
`test_n1_proxy_scheme` 39/0, `test_m2_reconnect` 21/0, `test_m4_epg_id` 19/0,
`test_ws` ALL PASS, `test_p1_vlc_dedupe` 29/0, `test_p4_stale_error` 11/0,
`test_p3_start_latency` 7/0, `test_p2_hd_dropout` 21/0, `test_h7_eof` PASS;
JS `test_picker` 48 PASS, `test_h8_ended` PASS, `test_ad` 0 errors,
`test_p1_vlc_spawn` ERRORS(0), `test_slim_boot` ALL PASS. **Zero suites failing.**

End-to-end against live backends, residential `BASE=http://127.0.0.1:8799` →
**ERRORS (0)** with the same ten named hotel-mode skips as round 49; hotel
`BASE=…:8800` → **ERRORS (0)**, `boot screen = scr-bootvideo`, eight tiles. Real
media: `/proxy` for «شبکه یک» → **200 / 794,488 B**; `/stream/play` → 200
playlist; `udp://224.3.0.3:10003` → **500 with a named failure, not a hang**
(this sandbox has no multicast, so a named 500 *is* the expected assertion).

`_userdata/backend.log` after all of it: **0 tracebacks**, **50 `ready=True`
sessions**, and every `blocked` line a legitimate gate hit — 33 non-http(s)
source, 20 non-playable source, 12 `GET /api/build`, 8 non-http(s) playlist url,
7+5+2+1 path-injection attempts, 6 refused `POST /api/settings`, 3 refused
`OPTIONS`. Not one of them names a legitimate scheme, host or head-end path.

`node --check`, `bash -n` and `pyflakes` are clean over the touched files; the
pyflakes pass enumerates with `find`, not `git ls-files`, because a gate reading
the index cannot see untracked new work.

### N14. Not done

* **ب‑۳'s session cap** — confirmed, deliberately not applied (N11).
* **DNS rebinding** — not closed by an Origin rule; needs a Host allowlist, whose
  failure mode is total (N9).
* Whether the field's Windows **registry** proxy ever reaches ffmpeg's
  environment, i.e. whether ج‑۱b bites today rather than on the day someone
  exports the variable. Answering it needs a field capture of `ffmpeg`'s
  environment from a real box.
* Whether ffmpeg **4.2.2** documents `-fifo_size` in the same unit (N4).
* **N4 / الف‑۴** — the unbounded `mc-probe` fan-out, still open from §M5.
* No size cap on `http_get()`'s `r.read()`; `playlist_for()` blocks up to 80 s for
  a multicast channel. Both open from round 49.
* The round-46 field question is still unanswered: is the HD drop a
  freeze-that-self-recovers (P2-A) or an error screen until restart (P4)? The two
  have different fixes and only a field capture can separate them.
* Tier B's VLC plugin prune (~30 MB) and the slim bundle's on-demand VLC fetch
  remain unapplied and unexercised in-sandbox respectively.

### N15. The delivery audit — five dead links nobody could have found by testing the app

Everything above is about the program. This item is about **handing it over**, and it was
found only by auditing the delivery instead of the code: no smoke test can see a 404 on a
release page.

Five links across the three release pages answered **404**. Each was measured with
`gh api repos/…/contents/<path>?ref=arena/8d696e12-tv` before anything was changed:

| page | the dead path |
| --- | --- |
| residential | `dist/PARDIK-IPTV-RonikaPalace-Kohak-Win10-x64-2.7.2.06-79da26c.zip` |
| residential | `dist/PARDIK-SMART-IPTV-Win10-x64-2.7.2.06-79da26c.zip` |
| residential | `dist/PARDIK-SOURCE-93b17e5.zip` |
| hotel `v2.7.2.06` | `dist/PARDIK-SMART-IPTV-Win10-x64-2.7.2.06.zip` |
| `v2.7.1.71` | `dist/PARDIK-SMART-IPTV-Win10-x64-2.7.1.71.zip` |

The cause is coherent rather than careless. H9 (round 44) stopped committing build outputs
to `dist/`, because `!dist/*.zip` un-ignored every zip there and one `git add -A` would have
committed ~112 MB. But the three `.gitignore` rules that un-ignored those files by **exact
name** stayed behind, and the release pages kept pointing at the paths. The worst case was
the **Persian** download section of the main release page — the part the field actually
reads — offering two dead links as the way to install the product.

All five now resolve, and each fix is recorded with what was measured rather than assumed:

* The residential page's Persian section carries the four current Drive bundles with sizes
  and full sha256, and now separates the two install paths that used to be described as
  one: the portable bundle needs no installer and no internet (`PORTABLE.bat`, python +
  ffmpeg + VLC inside), while the hotel and slim bundles do install and do download python
  and ffmpeg on first run.
* Its source section points at `PARDIK-SOURCE-889d37b.zip` with the current contents
  (557 files, section N of this register, the eight new suites).
* The hotel release gained a bundle built for it: `PARDIK-SMART-IPTV-Win10-x64-2.7.2.06-
  73700d1.zip`, 521 entries / 12,501,807 B. Its app code is **byte-identical** to the three
  `889d37b` bundles — `git diff 889d37b..73700d1` touches only this register's archive and
  `MANIFEST.json`, neither of which ships in a runtime bundle — so only `build_info.json`
  carries the later stamp. Verified by extracting and **running** the artifact: boots as
  `mode=hotel`, page 200 / 27,087 B, `/api/config` reports `mode=hotel`, and the round-50
  origin gate answers 403 to a hostile `Origin` (naming it in the body), 403 to
  `Origin: null`, 204 with only `Allow` to a same-origin preflight, and **404 rather than
  403** to an unrouted Origin-less POST, with `server_ip` still `127.0.0.1` afterwards.
* The `v2.7.1.71` artifact was **not rebuilt**. Rebuilding would have produced something
  that merely *looks* like the file whose checksum that page has published since the version
  shipped. It was recovered byte-exactly with `git show a9ac72a:dist/…` and matches all
  three numbers the page always claimed — 11,546,659 B, 454 entries, sha256 `659683c7…` —
  so the page keeps its original claim and gains a working link. It is labelled
  **HISTORICAL** on the page and in `MANIFEST.json`, because it predates rounds 39–50 and
  carries none of their fixes.

`.gitignore` is what stops this recurring silently: the three stale exact-name un-ignore
rules are gone, replaced by wildcards for the hotel and residential build names, so **every
name `build_package.sh` can emit is now ignored** while the three APK evidence bundles stay
tracked because this register cites them. Verified with `git check-ignore` in both
directions — a freshly built hotel bundle went from untracked-and-one-`git add -A`-away from
a 12.5 MB commit, to ignored; the three APK bundles still report `ignored=no`.

The final audit re-read all three **live** pages and classified every Drive id against the
account's non-trashed set: **zero** `raw`/`blob` links remain, ten referenced ids resolve,
and all five trashed ids sit inside a section whose heading or prose says the links are
dead. That last check needed a second pass: the first one tracked only `##` headings and so
reported a round-43 build table as fine, when it was in fact a `###` subsection titled
*Build 4363c81 downloads* presenting two trashed links with no warning at all. A link audit
that classifies by heading must read every heading level it can be nested under.

Also measured and deliberately **left alone**: the account holds **48 further PARDIK
bundles, 2.60 GB** (25 of them portables, 2.32 GB) that no release page references — every
build from `0644956` through `694e3b1`. They are not broken links, they are unlinked
history, and deleting them was not asked for, so they are reported with their size rather
than removed.
