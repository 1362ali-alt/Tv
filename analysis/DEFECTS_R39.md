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
