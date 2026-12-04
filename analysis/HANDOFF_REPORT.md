# گزارش کار و سند هنداف — پورت ویندوزی PARDIK SMART IPTV
**نسخهٔ میدان:** residential (رونیکا پالاس کوهک) · **شاخه:** `arena/8d696e12-tv` · **تاریخ سند:** 2026-11-30
**آخرین build پورتابل:** `2f13813` (sha256 `d5bc1e9af5af3322ff5d0c3dad57925d6552672e8ddd674ae2772a957676aee6`)
**مخاطب:** هوش/توسعه‌دهندهٔ بازبینی‌کننده که کل سورس را در دست دارد و باید اصلاحاتی پیشنهاد دهد که به فکر ما نرسیده است.
**قول سند:** هر چیزی که تصمیم گرفتیم، چرا تصمیم گرفتیم، و چه چیزهایی را **رد** کردیم این‌جا ثبت شده تا بازبین زمانش را روی ایده‌های مرده نگذارد.

---

## ۰) پروژه در پنج دقیقه

- محصول اصلی یک **APK اندروید** است: «PARDIK SMART IPTV 2.7.2.06» (هتل‌ها/مجتمع‌ها). کار ما **پورت ویندوز** همان برنامه است برای ماشینی که ساکن ساختمان دارد (بدونกล่อง اندرویدی).
- پورت = بازسازی رفتار APK روی ویندوز:
  - `windows_app/app/iptv_backend.py` (~۴۱۰۰ خط، **فقط کتابخانهٔ استاندارد پایتون**): سرور HTTP محلی + کل منطق (کلاس‌هایی همتای APK: `BaseApplication.onCreate`, `PingServerActivity`, `LivePlayerActivity`, `API.*`). پیش‌فرض روی `127.0.0.1:8787` bind می‌شود (متغیر `IPTV_HOST`/`IPTV_PORT`؛ مکانیزم takeover پورت در `launch.ps1` و `main()`).
  - `windows_app/app/web/app.js` + `index.html` (~۳۵۰۰ خط): UI و پخش‌کنندهٔ مرورگر (hls.js روی MSE + المنت video)، overlay تشخیص، من درآوردیِ رفتارهای APK (منوها، EPG، تبلیغ پیش‌پخش، websocket صدا/برنامه).
  -.pipeline پخش: منبع هداند (multicast udp / rtsp / http / hls) → **ffmpeg باندل‌شده** (remux یا ترانس‌کد) → پوشهٔ HLS محلی (`data_dir/hls/<key>`) → hls.js در مرورگر؛ در شکست کدک/مولتی‌کست → تحویل به **VLC باندل‌شده**.
- بسته‌بندی: `tools/build_package.sh` با `MODE=portable|lite|source|residential|hotel`. میدان **فقط zip پورتابل** را اجرا می‌کند (runtime پایتون + ffmpeg + VLC داخل zip؛ نصب Control Panel هرگز اتفاق نیفتاده).
- تست: `tools/mock_iptv_server.py` هداند کامل mock است (فیکسچرهای `MOCK-LATE` / `MOCK-NEVER` / `MOCK-ERR`). **ساندباکس لینوکسی ما ffmpeg و مولتی‌کست و ویندوز ندارد**؛ پس شاخه‌های مولتی‌کست/ویندوز فقط با کپچرهای میدان + استدلال کد验证 شده‌اند، نه اجرای خودکار.

---

## ۱) تعریف میدان (ground truth — با تاریخ و شاهد)

| факт | مقدار / رفتار | شاهد |
|---|---|---|
| هداند | `10.21.0.10:8030`، دو پایهٔ URL `/iptv2/` و `/iptv2/manager/`؛ endpoints سالم: `GetLiveTV`, `GetVod*`, `UpdateClient?name=` (reportPlaying), رکورد کلاینت | کپچرهای متعدد |
| mscore | `GetLiveStart`/`GetLiveStatus` (GET و POST، هر دو پایه) → **404 رنگی**. این هداند پروتکل ارسالِ APK را **ندارد** | کپچر ۱۱-۲۸ (مرورگر) + overlay همهٔ کانال‌ها ۱۱-۳۰ (`err=HTTP Error 404`) |
| رکورد کلاینت | MAC `74:D0:2B:12:7F:40` ثبت شده ولی `enable=False` | overlay ۱۱-۳۰ (تصویر ۱) — اثری بر مولتی‌کست دیده نشده |
| توپولوژی کلاینت | ویندوز ۱۰ x64، CPU ضعیف هتل، badge VPN روشن؛ **دو NIC**: `192.168.100.8` (کور/بی‌داده) و `10.21.3.94` (VLAN جاری روی آداپتر دوم) | probe ۱۱-۲۷/۱۱-۳۰ |
| مولتی‌کست | گروه‌های `udp://@224.3.x.x:100xx..101xx`؛ probe = `3000480` بایت/۳ثانیه روی رابط برنده | probe |
| **گرم‌شدن گروه سرد** | گروه مولتی‌کست ~**۴۵-۶۰ ثانیه بعد از اولین IGMP join** جاری می‌شود؛ joinهای بعدی (VLC/تلاش مجدد) روی گروه گرم سوار می‌شوند و فوری پخش می‌کنند | شب ۱۱-۳۰: تصویر ۱ (خطا درست لحظهٔ گرم‌شدن) + تصویر ۲ (VLC فوری روی گروه گرم) + تأخیرهای ۴۰/۵۰/۶۰ ثانیه‌ای همهٔ کانال‌ها |
| **گروه مرده** | بعضی گروه‌ها هرگز جاری نمی‌شوند (GEM SPORT 2 HD = `224.3.0.29:10029`)؛ VLC هم مخروط نشان می‌دهد؛ probe همسایه‌ها ۲/۳ جاری | تصویر ۷ (۱۱-۳۰) |
| **مرگ وسط پخش** | گروه زنده ممکن است وسط تماشا قطع شود (GEM SPORT HD: no-data 105s) | تصویر ۹ (۱۱-۳۰) |
| rtsp | `rtsp://10.21.0.10:554/...` فیلتر/مرده؛ هرگز انتخاب اول نیست وقتی بایت probe داریم | ۱۱-۲۷ |
| VLC 3.0 میدان | `--no-autoupdate` **نامعتبر** (دیالوگ could-not-start)؛ `--miface-addr` فقط سمت خروجی است؛ هر گزینهٔ مردود = VLC زنده با دیالوگ = خرابی نامرئی | ۱۱-۲۷/۱۱-۲۸ |
| MSE مرورگر (Edge/Chromium) | صدای MP2/AC3 و ویدیوی MPEG-2/HEVC از TS کپی‌شده پخش نمی‌شود (error 3 / mediaSourceRequiresReset / فقط‌صدا) | ۱۱-۲۸ |
| رفتار کاربر | فقط zip پورتابل؛ extract باید در **پوشهٔ جدید همسایهٔ** پوشهٔ قبلی؛ تست کانال‌به‌کانال متوقف شده — تشخیص باید از کپچر بیاید | دستورات کاربر (راند ۲۶/۳۰/۳۱) |

---

## ۲) نقشهٔ مخزن

```
windows_app/app/iptv_backend.py      بک‌اند تک‌فایلی (HTTP API + منطق APK + ffmpeg sessionها + probe + mscore + self-update + firewall UAC)
windows_app/app/web/app.js           UI/پخش‌کننده (playItem, showPlayerError, mscoreActivate, hls.js config, overlay)
windows_app/app/web/index.html       پوستهٔ UI
windows_app/install/launch.ps1       لانچر پورتابل (port takeover، mode.txt، IPTV_MODE)  [از راند ۳۳ به بعد دست‌نخورده]
windows_app/PORTABLE.bat / STOP.bat  ورود/خروج میدان
tools/build_package.sh               MODE=portable|lite|source|residential|hotel
tools/fetch_portable_deps.sh         دانلود vendor (VLC mirror گیت‌هاب، ffmpeg/پایتون از PyPI)
tools/mock_iptv_server.py            mock هداند + فیکسچرهای دست‌دادن
analysis/REVERSE_ENGINEERING_REPORT.md  مهندسی معکوس APK (خط ۱۹۷: GetLiveStatus = POST فرم name=&mac=)
analysis/HANDOFF_REPORT.md           همین سند
dist/                                zipها + MANIFEST.json (در git؛ فقط با dist-commit عوض می‌شوند)
```

---

## ۳) pipeline پخش همان‌که امروز است (build `2f13813`)

1. **boot:** `PORTABLE.bat` → `launch.ps1` (port takeover اگر نمونهٔ قدیمی 8787 را گرفته باشد) → بک‌اند **اول bind می‌کند** بعد `CONNECTION.on_create()` در background (دست‌دادن‌های Ping/getSettings/getClient/UpdateClient؛ UI وضعیت را poll می‌کند: «attempt N of 20»).
2. **لیست کانال:** `GetLiveTV` + بسته‌ها؛ **منوی درختی دائمی**: beanهای `LiveTV` بدون source = گره منو هستند و هرگز پخش نمی‌شوند (خواست کاربر، راند ۲۷).
3. **playItem(item):**
   - اگر `protocol==mscore` و live: `mscoreActivate()` → اول cache (`MSCORE["no_route"]` بعد از اولین 404 → رد شدن بدون درخواست)؛ وگرنه `POST /api/live/start` (فرم `{name, mac}` با fallback پایه `/iptv2/` → `/iptv2/manager/`)؛ `ready!=0` → پخش؛ **خطای HTTP → fail-fast و پخش فوری**؛ `ready:0` تمیز → تا ۱۰ poll دو‌ثانیه‌ای `/api/live/status`؛ ۱۰ poll تمیزِ ناموفق → toast lenient و پخش (APK امتناع می‌کند، پورت نه).
   - صف منبع `pickSourceAll()`: **udp اول** وقتی بایت probe داریم (rtsp میدان مرده است)؛ بعد rtsp/http/hls.
   - hand-off **پیش‌دستانه** به VLC فقط اگر setting سرور `use_vlc_paly_live_prg` روشن باشد (`S.vlc`)؛ در میدان خاموش است یعنی پخش داخلی پیش‌فرض است.
   - loader + متن راهنما: برای udp بعد از ۱۲ ثانیه «پیوند مولتی‌کست؛ نخستین پخش تا ~۱ دقیقه…».
4. **StreamSession (ffmpeg):**
   - آرگومان‌های udp: `-buffer_size 8388608 -fifo_size 65536 -overrun_nonfatal 1 -timeout 20000000`؛ ورودی: `-analyzeduration 3000000 -probesize 4000000 -fflags +genpts+discardcorrupt`؛ `-map 0:v:0? -map 0:a:0? -sn -dn`.
     **تذکر واحد (راند ۵۰، ب‑۴):** واحدِ `-fifo_size` برای demuxerِ udp **بستهٔ ۱۸۸ بایتی** است نه بایت (`ffmpeg -h full`: «(in 188-byte packets) (default 28672)»)؛ مقدارِ قبلی `1000000` یعنی ۱۸۸ مگابایت = ۳۴٫۹ برابرِ پیش‌فرض، و اندازه‌گیریِ `/proc/<pid>/status` نشان داد ۱۷۴٫۱ مگابایت VmSize رزرو می‌کرد (RSS فقط ۵۲ کیلوبایت جابه‌جا شد ⇒ فضای آدرسِ رزروشده). `-buffer_size` برعکس واقعاً بایت است. `65536` = ۱۲٫۳ مگابایت، بالاتر از پیش‌فرضِ خودِ ffmpeg. رجوع: `analysis/DEFECTS_R39.md` §N4.
   - **محیطِ بدون پراکسی (راند ۵۰، ج‑۱b):** ffmpeg متغیرهای محیطی `http_proxy`/`all_proxy` را می‌خواند (`-http_proxy <string> set HTTP proxy to tunnel through`) و ورودیِ رسانه را از تونلِ آن رد می‌کند؛ پس هر spawnِ ffmpeg با `env=direct_env()` انجام می‌شود — کپیِ `os.environ` با حذفِ هر ۸ نامِ پراکسی، بدونِ دست‌بردن در خودِ `os.environ` و با نگه‌داشتنِ `PATH`/`TEMP`/`SystemRoot`. بدونِ آن، ماشینی که این متغیرها را export کند هر کانالِ remux‌شده را با `ffmpeg exit 145 … Connection to tcp://127.0.0.1:1 refused` از دست می‌دهد. رجوع: §N3.
   - **قاعدهٔ پین:** `udp_bind_url()` تا probe «رابط برنده» (`MULTICAST["iface"]`) ثابت نکند، **بدون پین** join می‌زند (مثل VLC)؛ بعد `?localaddr=<iface>` فقط روی رابط ثابت‌شده. (پین کور به `NETWORK["ip"]` علت گرسنگی کانال اول شب بود — تصویر ۱: «probe: not run yet».)
   - خروجی HLS زنده: `hls_time 2`, `list_size 6`, `delete_segments+append_list+independent_segments`؛ صدا همیشه `aac 192k ac2 ar48000 -af aresample=async=1:first_pts=0` (MSE صدای MP2 را نمی‌خواند)؛ ویدیو copy مگر mode=transcode.
   - **watchdogها:** `MC_FIRST_GRACE=75s` برای join اول مولتی‌کست (گرم‌شدن گروه)؛ بعد از اولین رسانه (`first_media`) و برای غیر‌مولتی‌کست: `STALL_SECS_MC=25` / `STALL_SECS=12`. **`dead-group early-fail` ~۱۰ ثانیه حذف شد (راند ۵۰، ب‑۲):** آن kill در `t>10s` شلیک می‌شد در حالی که `_multicast_probe(secs=3.0)` هنوز داشت بایت می‌شمرد، و ضبط‌های میدان نشان می‌دهند یک گروه **۴۵ تا ۶۰ ثانیه بعد از نخستین IGMP join** جاری می‌شود (همان دلیلِ `MC_FIRST_GRACE=75`)؛ گذشته از این `schedule_multicast_probe()` سه urlِ نخستِ مولتی‌کست را probe می‌کند، پس `MULTICAST["groups"]` در `t+10s` اغلب کانالِ *دیگری* را توصیف می‌کرد. جای آن: مقایسه با `mc_url_key()` (نرمال‌شده؛ `udp:/@…` تک‌اسلش همان کلیدِ `://` را می‌دهد و urlِ ناشناس → `None` یعنی پاسخِ امن) و `probe_verdict()` که جملهٔ وضعیتِ probe را داخلِ متنِ overlay و `CONNECTION.note` می‌برد — کاربری که ۶۰ ثانیه منتظر است حالا *دلیلش* را می‌بیند. ترتیبِ تایمرها بین دو فایل ثابت شده: `MC_FIRST_GRACE 75s` < `manifestLoadingTimeOut 85s` (udp) < `_playW 88s` (udp). رجوع: §N6.
   - `playlist_for`: مولتی‌کست تا ۸۰ ثانیه صبر می‌کند (گروه سرد)؛ خطا زودتر اگر probe/ffmpeg حکم دهند.
   - escalation: بنر ffmpeg با `BAD_VIDEO_RE` (hevc|h265|mpeg2video|…|High 10|Hi422|4:2:2) → `_maybe_escalate` → `_restart_transcode` (libx264 veryfast zerolatency main yuv420p crf23 + yadif + سقف 1280 + g50 + کی‌فریم اجباری ۲ث) فقط اگر `ffmpeg_has_x264()`؛ وگرنه بی‌صدا copy.
5. **مرورگر:** hls.js با تنظیم محلی-زنده: `manifestLoadingTimeOut` = **85s برای udp** / 38s sonst، `levelLoadingTimeOut 15s`, `fragLoadingTimeOut 20s`, `liveSyncDurationCount 2`, `liveMaxLatency 6`, `maxBuffer 12/backBuffer 6`؛ یک `recoverMediaError()` روی خطای مهلک MEDIA_ERROR (جز mediaSourceRequiresReset).
   - **start-watchdog:** udp **88s** / sonst 25s → overlay تشخیص با خط‌های: build/proto، src، کدک، خطای ffmpeg، وضعیت probe، وضعیت mscore، رکورد کلاینت، خطای hls.
6. **showPlayerError (ترتیب بازیابی):**
   - **M1-جدید:** مرگ MSE روی udp و `vlc_installed` → **تحویل به VLC** (دیکد بومی روان) — نه ترانس‌کد تیکه‌تیکهٔ 1080i.
   - **M1-قدیم:** مرگ MSE روی remuxable و ffmpeg حاضر و mode≠transcode → replay ترانس‌کد (toast esc_transcode).
   - **M2:** udp بدون‌داده با صف تک‌منبعی → یک replay خودکار.
   - fallback صف منبع (toast «منبع بعدی همان کانال»).
   - hand-off خودکار به VLC به‌ازای هر کانال (`S._vlcHanded`) اگر hevc|decodeFail|stall و `vlc_installed`.
   - در نهایت صفحهٔ خطا با دکمه‌های «تلاش دوباره» و «پخش با VLC».

---

## ۴) تاریخچهٔ راند‌به‌راند (۱۸ → ۳۶)

| راند | commit | مسئله → اصلاح |
|---|---|---|
| ۱۸-۲۱ | `b4ce3a5`…`4889440` | ادامهٔ اصلاح‌های میدان (پخش/منو/EPG) — جزئیات در release notes rel24-rel27 |
| ۲۲-۲۴ | `56144d9`…`8421d6d` | rel28-rel30 |
| ۲۵ | `807287d` | UAC فایروال: لانچر one-shot هرگز fire نمی‌کرد چون copy دیگری پورت را serv می‌کرد → ثبت فایروال به **بک‌اند** منتقل شد (rel31) |
| ۲۶ | `0092f44` | `launch.ps1` port takeover؛ راهنمای STOP.bat / غیرفعالسازی startup / تغییر نام AppData (هرگز «uninstall از Control Panel» — کاربر نصب نکرده بود) (rel32) |
| ۲۷ | `7c136c9` | **منوی درختی دائمی**: beanهای بدون source = گره منو؛ mock SUBMENUS (rel33) |
| ۲۸ | — | پاسخ مفهومی (بدون کد) |
| ۲۹ | `e951403` | probe مولتی‌کست **به‌ازای رابط** (`mcast_ifaces`, any-bind سپس group-bind، گزارش برنده) (rel34) |
| ۳۰ | `214a319` | MODE=lite + reuse فایل‌های موجود (بعداً در میدان شکست خورد → فقط dist، هرگز لینک پیش‌فرض نه) (rel35) |
| ۳۱ | `da055e1` | حذف `--no-autoupdate` (نامعتبر روی VLC 3.0)؛ **udp منبع اول** وقتی بایت probe داریم؛ hand-off به VLC **به‌ازای هر کانال**؛ آشکارساز «فقط صدا» (rel36) |
| ۳۲ | — | تحویل سورس کامل |
| ۳۳ | `694e3b1` | بازبینی بیرونی PART1: دست‌دادن **mscore** (POST فرم name+mac، pollها، fail-late lenient) + PART2 گزینشی: escalation ترانس‌کد، BAD_VIDEO_RE، تنظیم hls.js، watchdogها، آرگومان‌های حداقلی VLC (rel37) |
| ۳۴ | `d579858` | **fail-fast**: خطای HTTP روی دست‌دادن = رد شدن بدون poll (وگرنه ۲۲ ثانیه تلف روی هر تعویض)؛ `error` در MSCORE و overlay؛ فیکسچر MOCK-ERR (rel38) |
| ۳۵ | — | بسته‌بندی + لینک سورس (بدون کد) |
| ۳۶ | `6208ef1`,`ac6c76e`,`2f13813` | رمزگشایی شب ۱۱-۳۰: (الف) **گرم‌شدن گروه سرد** → `MC_FIRST_GRACE=75` + loader راهنما + manifest 85s + watchdog 88s؛ (ب) **پین کور** → بدون پین تا برندهٔ probe؛ (ج) **گروه مرده** → early-fail ~۱۰ث با probe همسایه (`MC_SEEN`)؛ (د) بافر udp 8MB؛ (ه) cache کردن 404 mscore؛ (و) M1: VLC بر ترانس‌کد برای udp — با gate درست روی `vlc_installed` (rel39 + rel40) |

راند‌های ۱-۱۷ (پیش از این لاگ): مهندسی معکوس APK (`analysis/REVERSE_ENGINEERING_REPORT.md` + `analysis/out/`)، اسکلت بک‌اند/UI، برندینگ residential/hotel، installer و بسته‌بندی پورتابل، بات فایروال، خودبروزرسانی با MANIFEST، mock server، راند‌های اول میدان (صفحهٔ سیاه، منو، EPG، تبلیغ، timeshift) — جزئیات در تاریخچهٔ commit و release notes rel1-rel23.

---

## ۵) فرضیه‌های رد‌شده / بن‌بست‌ها — **لطفاً دوباره پیشنهاد ندهید**

1. **GET برای GetLiveStart/GetLiveStatus** — غلط است؛ DEX و RE report (خط 197) می‌گویند POST فرم `name=&mac=`. رپرهای GET قدیمی هرگز در مسیر پخش نبودند.
2. **pix_fmt در BAD_VIDEO_RE** — بنر TS زنده pix_fmt ندارد (کد مرده)؛ فقط نام کدک + نشانگرهای پروفیل.
3. **ffprobe روی اولین سگمنت** — بررسی بنر خود ffmpeg کافی است؛ پروب دوم روی گروه مولتی‌کست = دوبرابر شدن loss.
4. **`--no-autoupdate` / `--miface-addr` / `--meta-title` برای VLC** — اولی VLC 3.0 را می‌کشد؛ دومی فقط خروجی؛ سومی آرایشی. هر گزینهٔ مردود = دیالوگ و VLC زنده = خرابی نامرئی.
5. **LITE/reuse به‌عنوان لینک تست** — در میدان شکست خورد (extract غیرهمسایه، دانلود پیش از اجرا). zip کامل = پیش‌فرض همیشه.
6. **«uninstall از Control Panel»** — کاربر هرگز نصب نکرده؛ فقط STOP.bat + startup + تغییر نام AppData.
7. **rtsp به‌عنوان منبع اول** — 554 فیلتر است؛ وقتی بایت probe داریم udp اول.
8. **موفقیت VLC روی یک کانال = سالم بودن شبکه** — نیست؛ گروه ممکن است گرم/مرده باشد.
9. **mscore به‌عنوان علت سیاهی میدان** — هداند این هداند route را ندارد (404 همگانی). مکانیزم پیاده‌سازی‌شده درست است ولی روی این هداند no-op است؛ fail-fast و cache نگه داشته شدند چون هداند دیگری ممکن است داشته باشد.
10. **کشتن join اول مولتی‌کست در ۲۵ ثانیه** — با گرم‌شدن ۴۵-۶۰ ثانیه‌ای گروه می‌جنگید؛ حالا grace 75s.

---

## ۶) مسئله‌های باز و پرسش‌هایی که از بازبین می‌خواهیم (هدف اصلی این سند)

1. **ریشهٔ گرم‌شدن گروه سرد چیست؟** (switch IGMP querier interval؟ encoder on-demand هداند؟) ایده‌های ناتمام ما: pre-warm پس‌زمینهٔ گروه‌ها در load لیست (probe فعلی فقط ۳ گروه × ۳ ثانیه join می‌زند)؛ socket نگه‌دارندهٔ warm برای آخرین کانال‌ها؛ IGMPv3/SSM؛ تنظیم switch. کدام‌یک بی‌خطر است؟
2. **رکورد کلاینت `enable=False`:** کدام call در APK آن را True می‌کند (login؟ پارامتر UpdateClient؟ endpoint دیگر در DEX)؟ آیا باید فعالش کنیم و اثرش بر چیست (VOD/تبلیغ/آمار؟)?
3. **گروه‌های مرده (GEM SPORT 2 HD):** آیا خود APK روی همان جعبه آن را پخش می‌کند (شاید از `httpUrl`/`hlsUrl` لیست)؟ اگر بله → صف منبع باید برای گروه‌های proof-شده-مرده (cache با TTL) udp را رد کند؛ TTL چقدر؟
4. **cache گروه مرده:** *(راند ۵۰ به‌روز شد)* آن `early-fail ~۱۰ث` که این پرسش رویش بنا شده بود **حذف شد** (ب‑۲، §N6): در `t+10s` نمونهٔ probe هنوز ۳ ثانیه‌ای و اغلب دربارهٔ کانالِ *دیگری* بود و گروه‌های سرد ۴۵–۶۰ ثانیه بعد جاری می‌شوند. پس «cache کردن گروه مرده» امروز دیگر هیچ حکمی برای cache کردن تولید نمی‌کند؛ پرسشِ باقی‌مانده این است که آیا **خودِ هداند** بعضی گروه‌ها را هرگز نمی‌فرستد (پرسش ۳) و اگر بله، چه شاهدی جز probe برای تشخیصِ «هرگز نمی‌فرستد» از «هنوز گرم نشده» وجود دارد. تا آن شاهد پیدا نشود، هر TTL‌ای همان اشتباهِ ۱۰ ثانیه را در مقیاسِ بزرگ‌تر تکرار می‌کند.
5. **semantics دقیق `?localaddr=` udp در ffmpeg روی ویندوز** (انتخاب رابط membership در `udp.c`) را از سورس ffmpeg تأیید کنید؛ استنتاج ما از رفتار VLC/probe است نه از متن ffmpeg.
6. **هم‌پوشانی مسیرهای بازیابی:** M1-جدید (VLC) vs M1-قدیم (ترانس‌کد) vs hand-off به‌ازای‌کانال (خط ~۲۴۲۰ app.js) vs دکمهٔ VLC — آیا حالتی هست که دو بار hand-off یا hand-off به گروه مرده (مخروط) بی‌دلیل رخ دهد؟ مخروط VLC برای گروه مرده تجربهٔ بدی است؛ شاید قبل از hand-off، probe سریع ۲ ثانیه‌ای؟
7. **امنیت/حریم:** API روی 127.0.0.1 verify شد؛ ولی websocket/EGP/تبلیغ و مسیرهای `tools/` را برای نشت LAN بررسی کنید. خودبروزرسانی فقط sha256 MANIFEST دارد (امضا **معوق** است) — برنامهٔ امضا/پین پیشنهاد دهید.
    *(راند ۵۰)* سه مورد بسته شد: **د‑۱** — `do_OPTIONS` به هر preflight با `Access-Control-Allow-Origin: *` و `Allow-Headers: *` جواب می‌داد و `do_POST` هر body را فارغ از Content-Type با `json.loads` می‌خواند، پس یک صفحهٔ مهمان می‌توانست با یک POST «سادهٔ» `text/plain` (بدونِ preflight) به `/api/settings` جعبه را به هداندِ جعلی منتقل کند؛ حالا گیتِ `_origin_refusal()` روی هر سه handler است و `do_OPTIONS` فقط `204 + Allow` می‌دهد (§N9). **ج‑۱/ج‑۱b** — سه fetch از `_NO_PROXY` پیروی نمی‌کرد و ffmpeg محیطِ پراکسی را به ارث می‌برد (§N2/§N3). **N4 راند ۴۹** — allowlist اسکیم روی `/proxy` و `/stream/play`. **بازِ مهم:** گیتِ Origin جلوی **DNS rebinding** را نمی‌گیرد (Origin و Host هر دو با دامنهٔ مهاجم که به `127.0.0.1` rebind شده هم‌خوان می‌شوند)؛ بستنش **Host allowlist** می‌خواهد و حکمِ اشتباهِ Host یعنی 403 روی لیست کانال = کل برنامه خاموش، پس حدس زده نشد (§N9/N14). امضای خودبروزرسانی همچنان معوق است.
8. **کیفیت ترانس‌کد روی CPU ضعیف:** yadif روی 1080i + scale 1280 + crf23 veryfast؛ آیا preset/سطح/resize بهتری هست که MSE-safe بماند؟ (مسیر اصلی حالا VLC است، ولی ماشین بدون VLC همچنان ترانس‌کد می‌بیند.)
9. **hls.js:** آیا tuning فعلی (liveSync 2 / maxBuffer 12) برای packet-loss_vlan کافی است؟ backBuffer و retryDelayها؟ LL-HLS بی‌معنی است (منبع محلی)؟
10. **مسیرهای کم‌تست:** EPG، timeshift (پروب template در `TS_PATH_CANDIDATES`)، تبلیغ in-player (GetNextAdv/GetAdvVideoEM)، websocket prg/vol — روی هداند residential تقریباً هرگز اجرا نشده‌اند؛ dead-code یا latent bug؟
11. **رقابت‌های StreamSession:** پرچم `restarting`، `_restart` بدون قفل، reaper 120s vs reuse نشست گرم، `playlist_for` که تا ۸۰ ثانیه thread هندلر را نگه می‌دارد (ThreadingHTTPServer) — race یا نشت thread/thread-count در میدان طولانی؟
    *(راند ۵۰، بخشی پاسخ داده شد)* «reaper 120s vs نشست گرم» تأیید شد و **عمداً بدون سقف ماند** (ب‑۳، §N11): `_reaper` فقط `now - s.last_use > 120` را دور می‌اندازد و هیچ `MAX_SESSION`/شمارشِ `len(self.sessions)` وجود ندارد، پس zap سریع به ازای هر منبعِ متمایز یک ffmpeg زنده می‌گذارد. دلیلِ نزدنِ سقف اندازه‌گیری‌شده است: توقفِ نشستِ قبلی **عضویت IGMP** را می‌اندازد و P2 ثابت کرد عضویتِ افتاده گروه را دوباره سرد می‌کند (۴۵–۶۰ ثانیه) — همان «اتلاف» است که zap-back را فوری می‌کند. هزینه‌اش هم با ب‑۴ ارزان شد (۱۶۷٫۵ مگابایت VmSize کمتر به ازای هر نشستِ udp). `test_b6_playgen.js` §4 وضعیتِ بی‌سقف را **پین** می‌کند، پس گذاشتنِ سقف یک کارِ عمدی است که آن assertionها را هم باید عوض کند. باقی‌ماندهٔ باز: پرچم `restarting` و `_restart` بدون قفل، و `playlist_for` که thread هندلر را تا ۸۰ ثانیه نگه می‌دارد.
12. **i18n:** کلیدهای toast fa/en پراکنده (`t(key, fa-default)`)؛ بازبین سازوکار زبان و RTL را ببیند.
13. **mock vs هداند واقعی:** mock `GetLiveStatus` با name → `{ready}`؛ هداند واقعی 404. فیکسچرها کافی‌اند؟ چه پاسخ‌های واقعی دیگری باید شبیه‌سازی شوند (مثلاً ready رشته‌ای؟ status کد دیگر؟)?

---

## ۷) محدودیت‌های کاربر (خط قرمزها)

- پاسخ‌ها به کاربر **فارسی**؛ هر راند = زنجیر کامل ship (commit → build → dist-commit با حذف zip جایگزین‌شده → ancestor-check + push → Drive → release notes → پاسخ فارسی).
- کاربر فقط zip پورتابل را اجرا می‌کند؛ extract در پوشهٔ همسایهٔ جدید؛ هرگز راهنمای uninstall از Control Panel.
- منوی درختی زنده باید **برای همیشه** کار کند: کلیک روی دسته = زیرمنو/لیست، هرگز پخش.
- zip کامل = لینک پیش‌فرض تست؛ LITE فقط در dist بماند.
- از راند ۳۳: کد **لانچر، فایروال، خودبروزرسانی و RTSP** دست‌نخورده (همچنان رعایت شده).
- تشخیص از کپچر بیاید، نه درخواست تست کانال‌به‌کانال از کاربر.

---

## ۸) دستورهای build/اجرا/تست (برای بازبین)

```bash
# بک‌اند smoke (بدون VLC/سویپ):
cd windows_app/app && IPTV_PORT=8799 IPTV_SERVER_IP=127.0.0.1 IPTV_SERVER_PORT=8030 \
  IPTV_VLC_FETCH=0 IPTV_SWEEP=0 python3 iptv_backend.py
# mock هداند (بدون باینری ffmpeg هم API سرو می‌شود؛ media skip):
cd tools && python3 mock_iptv_server.py
# فیکسچرها: name=MOCK-LATE (ready بعد از ۳ poll) | MOCK-NEVER | MOCK-ERR (404 هر دو پایه)
curl -s -X POST -H 'Content-Type: application/json' -d '{"name":"MOCK-LATE"}' \
  http://127.0.0.1:8799/api/live/start
# بررسی‌ها:
node --check windows_app/app/web/app.js
python3 -m py_compile windows_app/app/iptv_backend.py tools/mock_iptv_server.py
# build:
MODE=portable bash tools/build_package.sh   # ~95MB، vendor را از گیت‌هاب/PyPI می‌گیرد
MODE=source   bash tools/build_package.sh   # شامل همین سند
# هشدار ساندباکس: ffmpeg/molتی‌کست/ویندوز ندارد؛ /tmp بین راندها پاک می‌شود؛
# گاهی مخزن re-clone می‌شود: بازیابی = git fetch origin arena/8d696e12-tv &&
#   git reset --mixed FETCH_HEAD && git checkout -- analysis/out dist/…
```

---

## ۹) فهرست artifactها

| build | zip | sha256 | وضعیت |
|---|---|---|---|
| da055e1 | PORTABLE/SOURCE | `03fb10d0…` / `5f1fe813…` | جایگزین‌شده |
| 694e3b1 | PORTABLE/SOURCE | `7e93f64d…` / `d6b10dd0…` | جایگزین‌شده |
| d579858 | PORTABLE/SOURCE | `4092dad6…` / `2da79599…` | جایگزین‌شده (Drive trash) |
| ac6c76e | PORTABLE/SOURCE | `203f8ddc…` / `64d43f7d…` | جایگزین‌شده (Drive trash) |
| **2f13813** | PORTABLE | `d5bc1e9af5af3322ff5d0c3dad57925d6552672e8ddd674ae2772a957676aee6` | **جاری** (Drive + GitHub dist) |

- release tag: `v2.7.2.06-residential` (یادداشت‌ها rel1…rel40؛ rel39 = رمزگشایی ۱۱-۳۰، rel40 = همین build).
- raw pattern: `https://github.com/1362ali-alt/Tv/raw/arena/8d696e12-tv/dist/<name>`
- Drive جاری (public): PORTABLE `1OX_Q8XOJ0FFyDwor3F1HuWW3q0tJyfxc` (ac6c76e — با rel40 عوض می‌شود)، SOURCE مربوط به همین build در پاسخ این راند آمده است.

---

## ۱۰) جمع‌بندی «به کجا رسیدیم»

شب ۱۱-۳۰ اولین شبی بود که **همهٔ کانال‌های زندهٔ میدان بالا آمدند** (افق، شبکه ۳، بی‌بی‌سی، ایران‌اینترنشنال، CNN، کلاسیک، پرشیانا، جم‌فود…) — با تأخیر ۴۰-۶۰ ثانیه‌ای که ریشه‌اش را حالا می‌شناسیم (گرم‌شدن گروه + پین کور + کشتن زودهنگام) و در build `2f13813` حذفش کرده‌ایم (یک loader صادقانه به‌جای صفحهٔ خطا). دو ناشناختهٔ باقی‌مانده سمت هداند است: گروه‌های هرگز-جاری‌نشده (GEM SPORT 2) و رکورد کلاینت `enable=False`. mscore روی این هداند مرده است ولی پیاده‌سازی‌اش برای هداندهای دیگر سالم و fail-fast/cache شده باقی مانده است.
