# Release-notes archive — the Persian field-night narratives

These 28 sections were part of the GitHub release body for
`v2.7.2.06-residential`. They were moved here verbatim in round 48 because GitHub
caps a release body at 125,000 characters and the page had grown past it. Nothing
was rewritten, summarised or dropped: each section is exactly as published, and each
is tagged with the build it described.

They narrate the field work on builds `93b17e5`, `4ce7f54`, `214a319`, `da055e1`,
`b53d3bb`, `d579858`, `694e3b1`, `ac6c76e` and `2f13813` — the black-screen
diagnosis, the `GetClient enable=False` verdict, port 8060, the missing UAC prompt,
the Pardik menu tree, the `mscore` handshake, the 4XX fail-fast page and the
decoding of the 40-60 s start delay. Everything those nights produced is still in
the current build; the rounds that carried it forward are documented in
`analysis/DEFECTS_R39.md` and in the release body's round 44-48 sections.

---

## ✨ نسخهٔ پورتابل کامل (بدون نصب، بدون اینترنت، بدون هیچ وابستگی) — build da055e1
طبق درخواست، این نسخه **همه‌چیز را داخل خودش دارد**: پایتون، FFmpeg و VLC
کامل همگی داخل زیپ هستند. ماشین مقصد به **هیچ چیز دیگری** نیاز ندارد — نه
نصب، نه اینترنت، نه VLC/Python/FFmpeg از قبل نصب‌شده.

روش استفاده: زیپ را استخراج کنید (هر جا — دسکتاپ، `C:\PARDIK`، فلش USB) و
دوبار کلیک روی **`PORTABLE.bat`**. تمام.

- پایتون قابل‌حمل: `runtime\python\` (CPython 3.12.8 embeddable)
- FFmpeg استاتیک: `tools\ffmpeg.exe` (برای RTSP/MPEG-TS/UDP → HLS داخلی)
- VLC کامل پورتابل: `tools\vlc\vlc.exe` (دقیقاً مثل `playWithVlc()` در APK؛
  فقط ماژول‌های غیرپخشی مانند خروجی استریم/اسکین‌ها حذف شده‌اند تا زیپ زیر
  ۱۰۰ مگابایت بماند — همهٔ کدک‌ها، RTSP، UDP، HLS و رابط Qt دست‌نخورده‌اند)
- تنظیمات و لاگ داخل همان پوشه می‌مانند (`portable.flag`)؛ هیچ رجیستری،
  هیچ میان‌بری، هیچ کپی در پروفایل کاربر ساخته نمی‌شود
- هیچ پنجرهٔ DOS سیاهی باز نمی‌ماند؛ عنوان پنجره `PARDIK IPTV da055e1` است
- بروزرسانی درون‌برنامه‌ای (تنظیمات ← «بروزرسانی نسخه») همین زیپ کامل را
  می‌گیرد و پوشه را در جا جایگزین می‌کند

| فایل | sha256 | حجم |
|---|---|---|
| [PARDIK-IPTV-PORTABLE-2.7.2.06-da055e1.zip](https://github.com/1362ali-alt/Tv/raw/arena/8d696e12-tv/dist/PARDIK-IPTV-PORTABLE-2.7.2.06-da055e1.zip) | `03fb10d054a002bf8be8d6b37eba96c3a942528532eeb1b47fc1b51d0dd27be6` | ۹۶۸۵۲۹ بایت — **کامل، پیش‌فرض** |
| [PARDIK-IPTV-PORTABLE-LITE-2.7.2.06-214a319.zip](https://github.com/1362ali-alt/Tv/raw/arena/8d696e12-tv/dist/PARDIK-IPTV-PORTABLE-LITE-2.7.2.06-214a319.zip) | `4919e1709d48a33e862b999e476da9497d8907612328765ea719025d1fc3042e` | ۱۲٬۴٬۷۶ بایت — سبک |
| [PARDIK-SOURCE-da055e1.zip](https://github.com/1362ali-alt/Tv/raw/arena/8d696e12-tv/dist/PARDIK-SOURCE-da055e1.zip) | `5f1fe813c78861464a603bf8f4cfca95fbaaab56474d8a000d240b71fbb37edb` | ۱۲٬۴۷٬۱۲ بایت |

## نسخه‌های موجود (build 93b17e5)
| حالت | فایل | sha256 |
|---|---|---|
| **پورتابل** | `dist/PARDIK-IPTV-PORTABLE-2.7.2.06-0644956.zip` | `749a5bf8…` |
| مسکونی (نصبی) | `dist/PARDIK-IPTV-RonikaPalace-Kohak-Win10-x64-2.7.2.06-93b17e5.zip` | `f5ed90c5…` |
| هتلداری | `dist/PARDIK-SMART-IPTV-Win10-x64-2.7.2.06-93b17e5.zip` | `44832d84…` |

## 🔧 اصلاحات پخش زنده (از بازبینی کد در میدان) — build da055e1
یک بازبین کد، سورس را خط‌به‌خط خواند و ایرادهای زیر تأیید و اصلاح شد:

1. **صدا همیشه به AAC تبدیل می‌شود** (`-c:a aac -b:a 192k`): کانال‌های
   صداوسیما/ماهواره صدای MP2 یا AC3 دارند که MSE اج پخش نمی‌کند — قوی‌ترین
   دلیل «Decoding video failed» یا بی‌صدایی. تصویر H.264 بدون تبدیل کپی می‌شود.
2. **بافر ورودی UDP**: `buffer_size=2M`، `fifo_size=1M`، `overrun_nonfatal=1`
   — مولتی‌کست پربیت دیگر بسته‌ها را نمی‌ریزد و ffmpeg وسط استریم نمی‌میرد.
   > **تصحیح راند ۵۰ (ب‑۴):** این بند در زمانِ خودش منتشر شد و همان‌طور که
   > نوشته شده باقی می‌ماند، ولی ادعای «1M» نادرست بود: واحدِ `-fifo_size` برای
   > demuxerِ udp **بستهٔ ۱۸۸ بایتی** است نه بایت، پس مقدارِ واقعیِ ارسالی
   > `1000000` = **۱۸۸ مگابایت** بود (۳۴٫۹ برابرِ پیش‌فرضِ `28672`) و
   > ۱۷۴٫۱ مگابایت VmSize به ازای هر نشستِ udp رزرو می‌کرد (اندازه‌گیری
   > `/proc/<pid>/status`؛ RSS تقریباً تکان نخورد ⇒ فضای آدرسِ رزروشده، نه
   > صفحاتِ commit‌شده). از راند ۵۰ مقدارِ ارسالی `65536` است = ۱۲٫۳ مگابایت،
   > همچنان بالاتر از پیش‌فرضِ خودِ ffmpeg، و ۱۶۷٫۵ مگابایت VmSize در هر نشست
   > صرفه‌جویی می‌شود. `-buffer_size` برعکس واقعاً بایت است و `8388608` درست
   > بود. شرح کامل با جدولِ اندازه‌گیری: `analysis/DEFECTS_R39.md` §N4.
3. **باگ پروب مولتی‌کست رفع شد**: عبارت منظم، `@` در `udp://@239...` را
   نگه می‌داشت و `inet_aton` خطا می‌داد — مولتی‌کست سالم هم همیشه «۰ بایت»
   نشان داده می‌شد. `rtp://` هم حالا تشخیص داده می‌شود.
4. **جلسهٔ دوم ffmpeg حذف شد**: پروب کدک حالا از بنر خودِ پروسهٔ ریموکس
   خوانده می‌شود (`-loglevel info`) — دیگر روی RTSP تک‌جلسه‌ای رقابت نمی‌کند
   و روی مولتی‌کست دوبار به گروه نمی‌پیوندد. RTSP اصلی همان
   `-rtsp_transport tcp` را دارد.
5. **`udp_bind_url` کامل شد**: آدرس‌های دارای `?pkt_size=...` هم `localaddr`
   می‌گیرند و اگر آی‌پی کارت شبکه بعد از بوت گرفته شود، تازه خوانده می‌شود.
6. **`api_get`**: پاسخ 200 غیر JSON روی `/iptv2/` دیگر مانع امتحان
   `/iptv2/manager/` نمی‌شود.
7. **`DIAGNOSE.bat` جدید** در ریشهٔ بسته: صفحهٔ `/api/diagnose` و
   `backend.log` را کنار هم باز می‌کند — یک عکس، کل تشخیص. فایروال را هم
   یادآوری می‌کند (`install\allow_multicast.bat` با Run as administrator).

سورس اصلاح‌شده برای بازبینی: `dist/PARDIK-SOURCE-649a7cf.zip`

## 🛡️ لانچر دیگر ساکت شکست نمی‌خورد — build da055e1
گزارش میدان: «اجرا نشد، تصویر نیست، پیام‌های قبلی می‌آید» یعنی یک بک‌اند
**قدیمی** روی پورت 8787 نشسته و پنجرهٔ باز شده از آن تغذیه می‌شود. از این
build، زنجیرهٔ اجرا سه قفل جدید دارد:

1. **کنسول مرئی**: `PORTABLE.bat` کد build را چاپ می‌کند، مراحل اجرا را
   نشان می‌دهد، بعد از موفقیت خودش بسته می‌شود و در صورت شکست **باز
   می‌ماند** و ۱۵ سطر آخر `launch.log` را نمایش می‌دهد — یک عکس از همان
   پنجره، کل علت را می‌گوید.
2. **تأیید سخت build**: لانچر بعد از شروع بک‌اند، `/api/config.build` را
   با مُهر همان زیپ مقایسه می‌کند؛ اگر نسخهٔ کهنه جواب دهد، دارندهٔ پورت
   را با `taskkill` می‌کشد و دوباره تلاش می‌کند و اگر هنوز build اشتباه
   باشد، **پنجرهٔ برنامه را اصلاً باز نمی‌کند** و خطای روشن نشان می‌دهد.
3. **خوددرمانی پورت در بک‌اند**: اگر بار دوم پورت 8787 اشغال بود، بک‌اند
   خودش با `netstat -ano` + `taskkill /F` صاحب پورت را برمی‌دارد.

به‌علاوه: پایتونِ **باندل‌شده** در پوشه همیشه بر هر پایتون سیستمی مقدم است
و همهٔ مراحل در `launch.log` ثبت می‌شوند.

## ⏱️ «تصویر نیست و خطایی هم نشان نمی‌دهد» — دیگر ممکن نیست (build 4ce7f54)
سه حفرهٔ جداگانه دقیقاً همین حالت را می‌ساختند و هر سه بسته شدند:

1. **واچ‌داگ جریان‌ها**: تابع بررسی جلسه‌های ffmpeg هیچ فراخوانی نداشت!
   حالا از حلقهٔ ۵ ثانیه‌ای خودِ APK اجرا می‌شود: جلسهٔ مرده یا **متوقف روی
   سرچشمهٔ صفر‌بایت** پس از ۱۲ ثانیه کشته، دو بار بازراه‌اندازی و سپس
   با نام گزارش می‌شود (`no-data`).
2. **تایم‌اوت ورودی**: ورودی UDP با ۵ ثانیه و RTSP با ۱۰ ثانیه بی‌داده‌گی
   ffmpeg را خاموش می‌کند (گزینه بر اساس نسخهٔ ffmpeg انتخاب می‌شود)؛
   قبلاً مولتی‌کست ساکت ffmpeg را **برای همیشه** پارک می‌کرد.
3. **پاسخ فوری و نام‌دار**: `playlist_for` به جلسهٔ شکست‌خورده در همان
   لحظه HTTP 500 با متن خطا برمی‌گرداند (قبلاً ۱۵ ثانیه انتظار و بعد 404
   بی‌پایان — اسپینر یک دقیقه‌ای بدون یک کلمه پیام). مسیر `/api/streams`
   هم که پنجرهٔ خطا برای کدک/لاگ/ری‌استارت می‌خواند **اصلاً وجود نداشت**
   (404) و همهٔ سطرهای تشخیصی خالی می‌ماند — اضافه شد.
4. **واچ‌داگ مرورگر**: ۲۰ ثانیه بدون اولین فریم → پیام «پخش شروع نشد:
   داده‌ای از سرچشمه نرسید»؛ توقف وسط پخش ۱۵ ثانیه → «تصویر متوقف شد».
   همراه جزئیات کامل (کدک، خطای ffmpeg، بایت مولتی‌کست) و دکمه‌های
   تلاش دوباره / VLC.

نتیجهٔ تست: پاسخ به سرچشمهٔ مرده از «۱۵ ثانیه + اسپینر بی‌پایان» به
HTTP 500 با نام خطا در ۴ میلی‌ثانیه رسید.

## 🧾 بازبینی دوم کد اعمال شد — build da055e1
یک بازبین بیرونی build قبلی را خط‌به‌خط خواند؛ موارد عملیاتی اصلاح شد:

1. **کشتن پورت هدفمند**: لانچر و بک‌اند قبل از `taskkill` هویت پردازش را با
   CIM می‌پرسند و فقط پایتونی را می‌کشند که `iptv_backend.py` را اجرا کند؛
   هر برنامهٔ دیگری روی 8787 فقط در `launch.log` ثبت می‌شود و دست‌نخورده
   می‌ماند.
2. **`-nostats` به ریموکس**: بلوک پیشرفت ffmpeg با `\r` تمام می‌شود و
   `readline` هرگز پایانش را نمی‌دید — حافظهٔ لاگ بی‌نهایت رشد می‌کرد.
3. **آزمایش تشخیصی RTSP/TCP خودکار** (`rtsp_tcp` در `/api/diagnose`):
   TCP به پورت 554 + `OPTIONS`. چون RTSP روی TCP است، فایروال UDP نمی‌تواند
   علت مرگش باشد — قرمز شدن این خط یعنی **شبکه/VLAN/ثبت دستگاه**، سبز بودنش
   با مولتی‌کست قرمز یعنی فایروال یا سوئیچ IGMP. تشخیص قطعی با یک عکس.
4. **قاعدهٔ فایروال برای python.exe** در `allow_multicast.bat`: پروب
   مولتی‌کست داخل پایتون اجرا می‌شود و بدون قاعده می‌توانست ۰ بایت بخواند
   در حالی که پخش سالم است.
5. **واگذاری خودکار به VLC برای MPEG-2 هم** (نه فقط HEVC): مرورگر هیچکدام
   را کدگشایی نمی‌کند؛ VLC باندل‌شده مسیر پخش این کانال‌هاست.
6. **زنجیرهٔ تأمین شفاف**: اسکریپت تهیهٔ وابستگی‌ها اول منبع رسمی
   (python.org / get.videolan.org) را امتحان می‌کند، کامیت‌های آینهٔ GitHub
   پین شده‌اند، sha256 ویل PyPI در لحظهٔ دانلود راستی‌آزمایی می‌شود و فایل
   `PROVENANCE.txt` (منبع + sha256 هر سه باینری) داخل ریشهٔ زیپ پورتابل
   قرار دارد.

## 📞 هم‌راستا با راهنمایی رسمی پشتیبانی پاردیک — build da055e1
پشتیبانی پاردیک به مجتمع اعلام کرد: APK نسخهٔ **2.7.2.06** است (دقیقاً همان
نسخه‌ای که این پورت کلمه‌به‌کلمه از آن برداشته شده) و «اگر مشکل صدای کانال‌های
ایران یا play error داشتید باید VLC player روی دستگاه نصب کنید». دو نتیجهٔ
عملی در این build:

1. **کلید VLC از سمت سرور**: اگر `GetSettings` هداند پرچم
   `use_vlc_paly_live_prg` (یا `vlc_decode_value=enable_vlc`) بدهد، پخش زنده
   دقیقاً مثل اندرویدباکسِ پروویژن‌شده به **VLC باندل‌شده** سپرده می‌شود.
2. **واگذاری خودکار به VLC در هر بن‌بست پخش** (کدک سنگین، خطای کدگشایی، یا
   واچ‌داگ «داده نمی‌رسد»): یک بار، مثل توصیهٔ خودِ پشتیبانی. اگر VLC
   باندل‌شده هم پخش نکند، مشکل از شبکه است و خطوط تشخیصی همان پنجره
   (`rtsp_tcp`، پروب مولتی‌کست) مقصر را نام می‌برند.

نصفِ صدای راهنما هم که بومی حل شده است: ریموکسر صدای MP2/AC3 کانال‌های ایران
را به AAC تبدیل می‌کند، پس پخش‌کنندهٔ داخلی **بدون VLC** هم صدا دارد.

## 🧯 بازبینی سوم اعمال شد — build da055e1
1. **قاعده‌های فایروال با مسیر نرمال‌شده**: فایروال ویندوز قاعدهٔ برنامه را با
   **رشتهٔ دقیق مسیر** تطبیق می‌دهد؛ مسیرهای قبلی به شکل
   `...\install\..\tools\ffmpeg.exe` ثبت می‌شدند و هرگز با فایل واقعی
   منطبق نمی‌شدند — دلیل محتمل اینکه مولتی‌کست حتی بعد از اجرای bat مسدود
   می‌ماند. حالا ریشه با `for %%~fI` نرمال می‌شود، قاعده‌های کهنهٔ هم‌نام
   اول پاک می‌شوند و مسیرهای ثبت‌شده در پایان چاپ می‌شوند.
2. **کشتن دقیق**: لانچر فقط پردازشی را می‌کشد که `iptv_backend` در
   CommandLine داشته باشد؛ شرط «هر پایتونی روی 8787» حذف شد.
3. **پین‌های سخت‌گیرانهٔ زنجیرهٔ تأمین**: checkout آینه‌ها بدون `|| true`
   (شکست = توقف build) و sha256 باینری‌های کلیدی هم هنگام fetch و هم در یک
   ممیزی همیشگی با مقادیر پین‌شده تطبیق می‌شود.
4. `ffmpeg_major()` نسخه‌های git-style (`N-116833-g…`) را هم می‌خواند تا
   `-stimeout` اشتباهی به ffmpeg جدید داده نشود.
5. **پاکسازی نگهبان‌ها هنگام خروج از پخش**: تایمرهای ۲۰/۱۵ ثانیه با
   `stopVideo` پاک می‌شوند — قبلاً امکان داشت پیام خطا (یا حتی پنجرهٔ VLC)
   وسط منوها ظاهر شود.

## 🔐 بازبینی چهارم اعمال شد — build da055e1
1. **گیت ادمین در `allow_multicast.bat`**: اجرای بدون Run-as-administrator
   حالا با پیام بزرگ متوقف می‌شود و هیچ «rules added» دروغینی چاپ نمی‌شود؛
   خطاهای netsh هم دیگر پنهان نمی‌شوند. READMEها هم ثبت کردند که قاعده‌ها به
   مسیر پوشه گره‌اند و بعد از جابه‌جایی/استخراج build جدید باید دوباره
   اجرا شوند.
2. **یکپارچگی کل درخت**: `SHA256SUMS` روی **همهٔ ۳۸۴ فایل** باندل‌شده
   (python312.dll، libvlccore.dll، همهٔ پلاگین‌ها) در هر build با
   `sha256sum -c` راستی‌آزمایی می‌شود؛ زیپ پورتابل هم `SHA256SUMS.txt`
   خودش را دارد (۳۸۵ فایل runtime و tools) تا کاربر بتواند تأیید کند.
3. **VLC رسمی با sidecar**: دانلود از videolan.org با فایل `.sha256`
   منتشرشدهٔ خودش تطبیق می‌شود؛ عدم تطبیق = دور ریختن و fallback به آینهٔ
   پین‌شده.
4. **تشخیص قابلی به‌جای حدس نسخهٔ ffmpeg**: نام گزینهٔ تایم‌اوت RTSP
   مستقیماً از `ffmpeg -h demuxer=rtsp` پرسیده می‌شود — بیلدهای
   `git-2020-…` دیگر `-timeout` اشتباه (معنی listen در 4.x!) نمی‌گیرند.

امضای بروزرسانی خودکار (بند ۵ بازبین) همچنان کار زیرساختی باقی است:
برنامهٔ عملیاتی = کلید minisign، امضای MANIFEST.json در زمان انتشار و
کلید عمومی داخل بک‌اند؛ با یک فرمان شما پیاده می‌شود.

## 📸 عکس میدان ۱۴۰۵/۰۸/۳۰ و اصلاح بنیادی — build da055e1
اولین عکس واقعی از لانچر مرئی رسید و دقیقاً کارش را درست انجام داده بود:
مُهر چاپ شد، مراحل لاگ شدند و به‌جای سکوت، خطای بلند نمایش داده شد. همان
لاگ اما آخرین باگ ساختاری را لو داد: بک‌اند دو بار اجرا شده بود و
`/api/config` هرگز جواب نداده بود، چون `main()` کل زنجیرهٔ دست‌دادن
`on_create` را **همگام و قبل از bind** اجرا می‌کرد. روی شبکهٔ این ساختمان
هداند بسته‌ها را بی‌صدا دور می‌ریزد (الگوی VLAN)، پس هر فراخوانی
GetRoomInfo/GetClient/GetSettings/GetTime تمام ۸ ثانیهٔ timeout خودش را
می‌سوزاند: ~۴۰ ثانیه تا سوکت بالا بیاید، در برابر پنجرهٔ ۱۶ ثانیه‌ای
لانچر. ساکن «launch failed» می‌دید در حالی که بک‌اند فقط کند بود.

* حالا سوکت HTTP **اول** bind می‌شود و دست‌دادن در پس‌زمینه اجرا می‌شود —
  این خودِ رفتار APK است: صفحهٔ بوت پولِ وضعیت اتصال است («تلاش N از ۲۰»)
  و ping_loop در پس‌زمینه کار می‌کند. تست روی هداند سیاه‌چاله: HTTP 200 در
  ۱ میلی‌ثانیه.
* پیام شکست لانچر دو شاخه شد: اگر هیچ‌چیز جواب ندهد → «بک‌اند کرش کرده یا
  گیر کرده؛ backend.log را بفرست»؛ متن «پورت اشغال است» فقط برای وقتی است
  که واقعاً build دیگری جواب بدهد.

## 🎯 عکس میدان ۲۱:۰۹ و ریشهٔ کل ماجرا — build da055e1
رمزگشایی خط‌به‌خط لاگ عکس: بک‌اند **زنده** بود (`/api/connection` جواب ۲۰۰
می‌داد) ولی هر probe مُهر build را **خالی** می‌خواند؛ لانچر رقص جایگزینی
را اجرا کرد، بک‌اند **سالم خودش** را کشت، دومی را آورد، دوباره خالی خواند
و با FATALی تمام کرد که مقصرِ اشتباهی را نام می‌برد.

ریشه: `BUILD_STAMP = build_stamp()` هنگام import اجرا می‌شد — حدود ۵۰ خط
**بالای** خطی که `HERE` را تعریف می‌کند. NameError داخل except خود تابع می‌رفت
و در **همهٔ buildهای منتشرشده، روی همهٔ دستگاه‌ها** مُهر خالی برمی‌گشت. مُهر
کنسول فقط چون PORTABLE.bat خودِ فایل را type می‌کند درست چاپ می‌شد.

* ترتیب تعریف اصلاح شد؛ تست دود: `/api/build` و `/api/config` هر دو مُهر را
  از build_info.json می‌خوانند.
* `/api/build`: probe هویت سه‌کلیده بدون هیچ وضعیت ماشینی — لانچر اول این را
  می‌خواند (config برای buildهای قدیمی fallback ماند).
* `/api/config`: هر بخش فرّار (رجیستری autostart، آداپتورها، m3u، WS، وضعیت
  VLC/ffmpeg و…) ایزوله شد؛ یک بخش خطادار به جای ۵۰۰ کردن کل پاسخ، به مقدار
  پیش‌فرض + `_config_errors` تنزل می‌کند (روی PowerShell آن ۵۰۰ دقیقاً یعنی
  «اصلاً بک‌اند نیست»).
* launch.ps1: پرس‌وجوی فیلترشدهٔ WMI (جاروی کل جدول ~۱۵ ثانیه روی دستگاه
  میدان طول می‌کشید)، پنجرهٔ شروع ۳۰ ثانیه با پیام «هنوز منتظرم» برای اسکن
  نخستین آنتی‌ویروس، و در هر شکست کنسول حالا netstat + نام/مسیر/cmdline مالک
  پورت + دمِ backend.log را چاپ می‌کند تا **یک عکس** همهٔ حقیقت را ببرد.

## 🧰 بازبینی بیرونی b53d3bb + شکار میدان ۲۱:۱۵ — build da055e1
* `detect_network()` هنگام **import** اجرا می‌شد (Get-NetAdapter در
  PowerShell): روی ویندوزِ سرد ۱۰–۲۰ ثانیه **قبل از bind** می‌سوخت و اصلاح
  bind-first را دقیقاً همان‌جا بی‌اثر می‌کرد. حالا NETWORK فوری seed می‌شود و
  در thread پس‌زمینه تازه می‌شود؛ اندازه‌گیری: اولین پاسخ `/api/build`
  ۰٫۰۵ ثانیه بعد از exec.
* probeهای لانچر با HttpWebRequest و `Proxy=$null`: سلامت localhost که از
  پروکسی سیستم/PAC (Psiphon/Nova) بگذرد دقیقاً مثل «بک‌اند نیست» خوانده
  می‌شود.
* تلاش دوباره اول فرزندِ هنوزدرحال‌import خودمان را متوقف می‌کند و تا خالی
  شدن واقعی پورت صبر می‌کند — دیگر دو پایتون بر سر bind رقابت نمی‌کنند.
* `Unblock-File` روی python.exe/ffmpeg.exe/vlc.exe: Mark-of-the-Web باعث
  اسکن عمیق Defender در اولین اجرا و کندی همان launch اول می‌شد.
* چک جدید `headend_protocol` در diagnose: شکار میدان نشان داد server_settings
  هداند `protocol=mscore` و `streamMediaIp=127.0.0.1:8261` می‌فرستد — روی
  جعبهٔ اندرویدی پخش از یک سرویس محلی MStar روی خود جعبه می‌گذرد که روی
  ویندوز وجود ندارد؛ این پورت آدرس مستقیم کانال‌ها را می‌زند و چک، این وضعیت
  را با اشارهٔ فایروال مولتی‌کست توضیح می‌دهد.
* ساعت هداند روی فوریهٔ ۲۰۱۸ مانده (server_time=1519331312834) — باگ خود
  هداند است، نه برنامه؛ به مدیریت مجتمع/پاردیک گزارش شود.

## 🧾 حکم میدان: صفحهٔ سیاه حالا یک تشخیص است — build da055e1
شکار ۲۲:۴x با کابل وصل (build b53d3bb) آخرین پرسش سمت برنامه را بست:
`tcp_head_end` سبز در ۲ms، `get_settings` سبز (protocol=mscore)،
`get_live_tv` سبز با **۱۸۶ کانال در ۱۳ بسته** — ولی `rtsp_tcp` قرمز
(timeout) و `multicast_recv` قرمز (۰ بایت). پورت کنترل باز و هر دو مسیر
رسانه حذف = فیلترینگ سطح شبکه (VLAN رسانه / ACL سوئیچ / ثبت MAC روی سرور
رسانه). اورلی پلیر دقیقاً همان قرارداد دیدپذیری را اجرا کرد: خطای نام‌دار +
دکمه‌های تلاش دوباره/VC، بدون صفحهٔ سیاهِ بی‌صدا.

* چک جدید `media_ports`: پورت‌های 554/8060/8080 هداند را open|drop|refused
  چاپ می‌کند تا ticket مدیر شبکه مدرک خودش را همراه داشته باشد.
* `README-PORTABLE-FA.md` حالا متن آمادهٔ فارسی ticket برای مدیر مجتمع/
  پاردیک دارد (عضویت پورت در VLAN رسانه، یا ثبت MAC، یا باز کردن TCP 554 +
  IGMP).

## 🔌 آزمون جابه‌جایی پورت + پرسش پاردیک — build da055e1
اجرای میدان b4ce3a5 با کابل وصل: لانچر بدون خطا (پایان ماجرای راه‌اندازی)،
کنترل سبز (۱۴ms، ۱۸۶ کانال)، رسانه قرمز (rtsp_tcp timeout، مولتی‌کست ۰
بایت). هر سه مسیر udpAlready عضویت را روی رابط LAN پین می‌کنند (ffmpeg
با ?localaddr، VLC با --miface-addr، probe با IP_ADD_MEMBERSHIP) پس «آداپتر
اشتباه/VPN» هم حذف است؛ حذف در مسیر شبکه اتفاق می‌افتد.

* خط multicast_recv حالا رابطِ join را چاپ می‌کند تا حذفِ بالا داخل خودِ
  عکس میدان باشد.
* README پورتابل: آزمون دو دقیقه‌ای جابه‌جایی پورت (کامپیوتر به پورتِ یک
  باکسِ در حال پخش، یا برعکس) که بدون مدیر شبکه تشخیص می‌دهد فیلترینگ
  سطح پورت/VLAN است یا ثبت MAC روی سرور رسانه؛ به‌علاوه پرسش آماده از
  پشتیبانی پاردیک دربارهٔ مسیر رسانه برای کلاینت غیر‌اندرویدی با
  protocol=mscore.

## 🛠 چهار ایراد بازبینی میدانی اصلاح شد — build da055e1
* `norm_media_url()`: کانال ۲ را هداند `udp:/@224.3.0.3:10003` (یک اسلش)
  فرستاده بود و classify آن را http می‌خواند → کانال هرگز پخش نمی‌شد؛
 scheme هنگام ingest و داخل classify نرمال می‌شود.
* اورلی پلیر برای جریانی که **صفر بایت** رسانده دیگر نمی‌گوید «Decoding
  video failed!» (گناه شبکه به پای دیکدر): عنوان می‌شود «داده‌ای از سرچشمه
  نرسید (شبکه/مولتی‌کست)!».
* `rtsp_tcp` وقتی هیچ کانالی rtsp نیست (۱۸۴/۱۸۶ میدان مولتی‌کست خالص)
  «اطلاعاتی» می‌شود و از issues بیرون می‌ماند؛ ارزشش برای VOD/timeshift حفظ شد.
* خط مولتی‌کست اورلی دیگر «not run yet» نمی‌ماند: شروع پخش udp همان گروه را
  هم‌زمان با ffmpeg پروب می‌کند و اورلی اعداد تازه را از /api/config می‌خواند.
* README: `tracert -d 10.21.0.10` به‌عنوان شاهد مسیر لایه۳ + ipconfig روی
  پریز باکس (10.21.0.x = عضو VLAN رسانه).

## 🚪 پورت 8060: تنها درِ رسانه‌ای که از این کامپیوتر باز است — build da055e1
شکار میدان 4889440 خط تازهٔ حیاتی داشت: `media_ports = 554:drop
8060:open 8080:drop`. پورت 8060 همان پورت timeshift/HLS خودِ پلتفرم است
(لیترال دیباگ داخل APK هم یک HLS تستی روی :8060 دارد) و **تنها** پورت
نزدیک‌به‌رسانه‌ای است که به این کامپیوتر می‌رسد: فیلترینگ پورت‌به‌پورت است،
نه مرگ کل مسیر.

* `probe_timeshift_background()`: ریشهٔ http://timeshiftServer:8060/ را
  اثرانگشت می‌گیرد و قالب HLS زنده-به‌عنوان-timeshift را تجربی کشف می‌کند
  (msrec/hls/live/{n}.m3u8 و…) — فقط با محتوا (#EXTM3U، بایت sync TS،
  content-type)، نه با کد وضعیت خالی.
* قالب که پیدا شد، به‌عنوان hlsUrl به همهٔ کانال‌ها تزریق می‌شود: انتخابگر
  اول hls را برمی‌دارد و hls.js بومی پخش می‌کند → پخش بدون هیچ تغییر شبکه‌ای.
* چک تازهٔ `timeshift_http` در diagnose: قالب+hits وقتی پیدا شد؛ در غیر آن
  اثرانگشت ریشه + راهنمای بررسی مرورگری. متن ticket/پاردیک هم شاهد
  پورت‌به‌پورت و پرسش قالب URL روی 8060 را گرفت.

## 🪪 حکم ثبت: GetClient می‌گوید enable=False — build da055e1
لاگ میدان ۲۰۲۶-۱۱-۲۳ خط گم‌شدهٔ پرونده را داشت:
`GetClient ok: name='74:D0:2B:12:7F:40' enable=False`. هداند برای این MAC
پروندهٔ کلاینت دارد ولی آن را **غیرفعال** نگه داشته: لایهٔ کنترل سرویس
می‌دهد (تنظیمات، ۱۸۶ کانال) ولی لایهٔ رسانه به کلاینت ثبت‌نشده جریان
نمی‌دهد — دقیقاً امضای مولتی‌کست صفر + RTSP حذف‌شده + پورت 8060 باز.

* چک تازهٔ `client_registration` در diagnose و خط «server client record:
  enable=False» روی اورلی پلیر: حکم ثبت دیگر قابل چشم‌پوشی نیست.
* متن پاردیک در README جملهٔ ثبت را گرفت: «پاسخ GetClient برای این MAC
  enable=False است؛ پروندهٔ دستگاه را فعال/ثبت کنید.»
* پروب 8060 حالا با باز شدن منوی پخش زنده هم شروع می‌شود، نه فقط diagnose.
* خط‌های `illegal IP address ... inet_aton` در لاگ کهنه مال buildهای قبل از
  guard است؛ کد فعلی به 0.0.0.0 fallback می‌کند.

## 🏆 تصویر آمد! و قفل واقعی پیدا شد — build da055e1
۲۰۲۶-۱۱-۲۳ ساعت ۲۲:۲۷: ساکن روی اورلی «پخش با VLC» را زد و **VLC کانال زنده
را پخش کرد**. پس مولتی‌کست در مسیر شبکه حذف نمی‌شود؛ فایروال ورودی ویندوز
مولتی‌کست را **برنامه‌به‌برنامه** مجوز می‌دهد: vlc.exe مجوز داشت (پrompt
اولین اجرا) و python.exe/ffmpeg.exe هرگز نپرسیده بودند و ۰ بایت می‌دیدند.
پروندهٔ «ثبت MAC در پاردیک» به مظنون درجهٔ دو تنزل کرد.

* launch.ps1 در اولین اجرای هر پوشه خودش با یک UAC قاعده‌های فایروال را
  ثبت می‌کند (allow_multicast.bat با آرگومان جدید auto بدون pause + نشانگر
  install\fw_rules.ok). رد کنید؟ fallback اثبات‌شدهٔ VLC همچنان پخش می‌کند.
* پروب مولتی‌کست یک شانس دوم با bind روی آدرس گروه (کاری که VLC می‌کند)
  گرفت و حالت برنده (any-bind/group-bind) در diagnose و اورلی چاپ می‌شود.

## 🪟 چرا UAC نیامد؟ چون پورت دستِ کسِ دیگری بود — build da055e1
کپچر ۲۳:۰۸ ثابت کرد طراحی «UAC یک‌بار توسط لانچر» آن شب کدِ مرده بود:
پورت 8787 از قبل دستِ **نسخهٔ نصبی خودبروزرسان** (AppData) بود که همین
build را از پوشهٔ خودش سرویس می‌داد؛ launch.ps1 پوشهٔ جدید هرگز اجرا نشد
پس نه UAC آمد نه نشانگر. سیاه‌شدن VLC روی 224.3.0.129 (در حالی که PRESS TV
یک ساعت قبل بازی کرده بود) هم یک پرسش تازه ساخت: «کانال مرده یا ما کور؟».

* `/api/fw_state` و `/api/register_firewall`: خودِ بک‌اند پنجرهٔ consentement
  را بالا می‌آورد — دکمهٔ «ثبت فایروال (UAC)» روی پیام پخش + یک درخواست
  خودکار بلافاصله بعد از اولین پروب کور. هر نسخه‌ای که پورت را دارد ثبت می‌کند.
* چک‌های تازهٔ diagnose: `firewall_rules` (نشانگر + پوشه) و `serving_root`
  (قرمز وقتی پوشهٔ سرویس‌دهنده زیر AppData باشد = نسخهٔ نصبی پورت را ربوده؛
  با دستور STOP.bat + حذف نصب + PORTABLE.bat).
* پروب مولتی‌کست حالا تا سه گروه متفاوت را می‌زند و «groups flowed: n/3»
  را روی اورلی می‌نویسد: تفکیک کانال مرده از ماشین کور، داخل خود برنامه.

## 👻 روحِ AppData نصب ویندوزی نیست — و لانچر دیگر تسلیمش نمی‌شود — build da055e1
ساکن درست گفت: چیزی در Control Panel نیست. پوشهٔ AppData\Local\PARDIK-SMART-IPTV
swap-area آپدیت‌کنندهٔ داخل خود برنامه است (همان خط‌های «self-update: swap
scheduled»)؛ و بک‌اندِ یک پوشهٔ پورتابل قدیمی هم بعد از بسته‌شدن کنسول زنده
می‌ماند. هر دو می‌توانند 8787 را با همان مُهر نگه دارند و لانچرِ پوشهٔ جدید
را به کد مرده تبدیل کنند.

* launch.ps1 بعد از «backend verified» مسیر سرویس‌دهنده را از /api/fw_state
  می‌خواند؛ اگر پوشهٔ دیگری بود، مالک iptv_backend پورت را بازنشسته می‌کند و
  بک‌اند خودش را بالا می‌آورد؛ فقط اگر مربع حاضر به تسلیم نشد بلند Fail می‌کند
  (با دستور STOP.bat/reboot).
* راهنمای serving_root و README تصحیح شد: بدون داستان Control Panel — STOP.bat،
  غیرفعال‌کردن میان‌بر PARDIK در shell:startup و Task Manager>Startup، rename
  کردن پوشهٔ AppData، اجرای دوباره.

## 🌳 درخت منوی پاردیک، سرانجام — build da055e1
گزارش میدان ۲۰۲۶-۱۱-۲۴: رابط پاردیک یک درخت دسته‌بندی است (بسته‌ها › زیرمنوها ›
کانال‌ها) ولی پورت هر bean را قابل‌پخش می‌پنداشت — pickSource حتی برای beanهای
بدون هیچ منبع، rtsp://…/live/N.sdp از `number` می‌ساخت و آن beanهای بی‌منبع
دقیقاً گره‌های منو/زیرمنو هستند. نتیجه: کلیک روی منو = «فیلمی که هرگز پخش
نمی‌شود» و فهرست پلیر/VLC آلوده به گره‌هایی که هرگز بایت نمی‌دهند (همان شبِ
«فقط بی‌بی‌سی باز شد»).

* beanSources()/isChan()/isMenu(): کانال فقط وقتی کانال است که هداند منبع
  داده باشد؛ سنتز rtsp هم désormais منبع واقعی می‌خواهد.
* scr-livepkg یک مرورگر منو با breadcrumb شد (منوها › بسته › زیرمنو): سطرهای
  بسته/منو با GetLiveTV?id زیرشان را باز می‌کنند (وگرنه تطبیق نام بسته)،
  سطرهای کانال پخش می‌کنند؛ Back/Esc یک سطح بالا می‌رود؛ منوی خالی به‌جای
  پلیر سیاه، toast فارسیِ نام‌دار می‌گیرد.
* صف پلیر، fallback فهرست ضبط و لیست تحویل به VLC دیگر گره منو نمی‌بینند؛
  سطر کانال برچسب پروتکل (مولتی‌کست/rtsp/hls) و ستارهٔ علاقه‌مندی دارد.
* diagnose نمونهٔ کانال‌ها را با node=channel|menu گزارش می‌کند؛ هداند تقلبی
  یک زیرمنوی واقعی گرفت (بستهٔ ۳ › منوی ۵۰ › زیرمنوی تو در تو + کانال‌ها).

## 📏 به‌جای حدس، اندازه‌گیری — build da055e1
شب میدان ۲۰۲-۱۱-۲۷: درخت منو در میدان قبول شد (زیرمنوی IRIB › شبکه ورزش با
VLC پخش شد)؛ بی‌بی‌سی این بار در VLC سیاه ماند ولی ۱۱-۲۳ پخش کرده بود (شبههٔ
وضعیت کانال‌به‌کانال هداند)؛ و python همچنان روی ۳ گروه ۰ بایت دید با اینکه
قاعدهٔ پورتِ بات فایروال را exe-مستقل می‌کند و نشانگر هم موجود بود. دو متغیر
ماند: کدام آداپتر عضویت مولتی‌کست را می‌گیرد (نشان VPN در همهٔ کپچرها روشن
است) و اینکه ویندوز هنوز قاعده را دارد یا نه (نشانگر ≠ وضعیت زنده).

* پروب مولتی‌کست تک‌تک IPv4های ماشین را می‌پیماید (Get-NetIPAddress +
  fallback) به‌همراه join پیش‌فرض؛ برنده در MULTICAST iface/tried ثبت می‌شود و
  ffmpeg (?localaddr) و VLC (--miface-addr) به همان اینترفیسِ جاری پین می‌شوند.
* چک diagnose به نام fw_rules_live از خود netsh می‌پرسد قاعدهٔ UDP مولتی‌کست
  هست/فعال است یا نه — فایل نشانگر می‌تواند دروغ بگوید، ویندوز نه.
* قاعدهٔ پورت به 10000-10999 گشاد شد؛ VLC با --no-autoupdate بالا می‌آید تا
  پنجرهٔ آپدیت وسط تشخیص میدان نیاید.

## 🪶 بستهٔ LITE برای تست سریع — build 214a319
درخواست میدان ۲۰۲-۱۱-۲۷: zip کامل برای دانلود تست سنگین است. سنگینی‌اش سه
فایلی بود که ماشین میدان همین حالا از پوشه‌های قبلی اجرا می‌کند: VLC (۱۲۱MB)،
ffmpeg (۶۵MB)، runtime پایتون (۲۲MB) — بدون فشرده‌سازی. بستهٔ LITE همان
برنامه است بدون این سه (~۱۲MB) و برنامه همان فایل‌ها را در جا reuse می‌کند:

* PORTABLE.bat / Find-Python / Ensure-FFmpeg اول در
  `%LOCALAPPDATA%\PARDIK-SMART-IPTV` و پوشه‌های پورتابل همسایه دنبال
  runtime و ffmpeg می‌گردند (در کنسول log می‌شود: «reusing …»)؛
* بک‌اند هم VLC/ffmpeg را از همان ریشه‌های reuse جلوتر از دانلود می‌یابد؛
* lite.flag پوشه را علامت می‌زند؛ manifest آپدیت درون‌برنامه‌ای همچنان به
  zip کامل اشاره می‌کند تا خودبروزرسانی بستهٔ کامل بنشاند.
برای ماشین تازهٔ بدون این فایل‌ها، همان zip کامل را ببرید.

## 🩺 شب میدان ۱۱-۲۸، چهار حکم و چهار اصلاح — build da055e1
* **«VLC could not start» روی همهٔ تحویل‌ها**: پرچم `--no-autoupdate` که در
  e951403 اضافه شد گزینهٔ معتبر VLC 3.0 نیست و VLC را می‌کشت. حذف شد.
* **پروب: 3000480 بایت/۳ث روی iface=10.21.3.94، گروه‌ها ۳/** — اینترفیسِ
  جاری پیدا شد (VLAN هداند روی آداپتر دوم است). حالا که بایت داریم، udp
  **منبع اول** است (کلاینت و بک‌اند) و پخش ثانیه‌ها را روی rtsp 554ِ فیلتر
  نمی‌سوزاند — همان «لودینگ طولانی، منبع دوم سریع».
* **video element error 3 / mediaSourceRequiresReset** با h264+mp2/latm حتی
  با ترانس‌کد AAC: ترک ویدیو می‌تواند در MSE بمیرد (بی‌بی‌سی: صدا هست،
  تصویر سیاه). آشکارساز «فقط صدا» اضافه شد (currentTime جلو می‌رود ولی
  videoWidth صفر) و تحویل به VLC حالا **به‌ازای هر کانال** است، نه هر نشست.

## 📡 دست‌دادن mscore + سخت‌سازی پخش‌کننده (بازبینی بیرونی) — build 694e3b1
بازبینی بیرونی (Claude) روی کد پورت دو بخش داشت؛ PART 1 کامل و PART 2
گزینشی اعمال شد.

**PART 1 — بازتولید دست‌دادن ارسالِ APK (مهم‌ترین فرضیهٔ باقی‌مانده):**
DEX نشان می‌دهد هداند مولتی‌کست را **فقط بعد از GetLiveStart** روشن می‌کند:
`playTV → POST GetLiveStart{name,mac} → ready؟ پخش : لودر + هر ۲ ثانیه
GetLiveStatus تا ۱۰ بار`. پورت هیچ‌وقت این را صدا نمی‌زد — کانال‌هایی که
هداند از قبل نمی‌فرستاد ۰ بایت می‌دادند (بدون‌داده، لود اول کند، «بار دوم
کار می‌کند»، کانال‌های -T مرده). حالا:

* `api_post_form()` با فالبک `/iptv2/ → /iptv2/manager/`؛
  `API.get_live_start/get_live_status` وقتی نام کانال دارند **POST فرم
  {name, mac}** می‌زنند (وِرِب درست؛ رپورت RE خط ۱۹۷ هم همین را می‌گفت؛
  رَپرهای GET قدیمی هرگز در مسیر پخش نبودند)؛
* endpoints جدید `/api/live/start` و `/api/live/status` (هر کدام یک درخواست
  بالادست) + وضعیت دست‌دادن در `/api/diagnose` و `/api/config` و یک خط
  overlay: «mscore handshake: ready=… polls=… (نام)»؛
* `mscoreActivate()` در پخش‌کننده: start → تا ۱۰ polls با فاصلهٔ ۲ ثانیه →
  ready + ۲ ثانیه ته‌نشینی. **انحراف عمدی از APK:** بعد از ۱۰ poll ناموفق
  به‌جای امتناع، پخش می‌کنیم (هداند شاید این پروتکل را نشناسد)؛ در
  retry خودکار دست‌دادن تکرار نمی‌شود؛ watchdogها فقط بعد از دست‌دادن
  مسلح می‌شوند.

**PART 2 — موارد پذیرفته‌شده:**
* **A/B ارتقای ترانس‌کد x264:** `ffmpeg_has_x264()`؛ `BAD_VIDEO_RE`
  (hevc/mpeg4/vp9/av1 + High 10/Hi422/4:2:2) روی بنر ffmpeg؛
  `_maybe_escalate → _restart_transcode` نشست copy را با libx264 veryfast
  zerolatency yuv420p crf23 (+yadif، سقف ۱۲۸۰، g50، کی‌فریم اجباری ۲ث)
  جایگزین می‌کند؛ `StreamEngine.ensure(mode)`، `/stream/play?mode=transcode`،
  M1 در خطاها: مرگ MSE روی منبع remuxable → پخش مجدد transcode خودکار.
* **C تایم‌اوت‌ها:** udp `-timeout` از ۵ به ۲۰ ثانیه؛ `STALL_SECS_MC=25`.
* **D پرچم‌های ورودی:** `-analyzeduration 3s -probesize 4MB
  +genpts+discardcorrupt`، `-map 0:v:0?/0:a:0? -sn -dn`.
* **E تنظیم hls.js برای زندهٔ لوکال:** liveSync 2/liveMaxLatency 6،
  بافرها ۱۲/۶، یک `recoverMediaError()` روی خطای مهلک MEDIA_ERROR.
* **F/M آرگومان‌های VLC حداقلی:** فقط `--play-and-exit
  --no-video-title-show` (`--meta-title` آرایشی و `--miface-addr` سمتِ
  خروجی بود؛ هر گزینهٔ مردود VLC را با دیالوگ زنده نگه می‌دارد = خرابی
  نامرئی) + `cwd=dirname(vlc)`.
* **G/M2:** تک‌retry خودکار برای udp بدون‌داده وقتی صف منبع تک‌منبعی است؛
  watchdog شروع ۴۲ث udp / ۲۵ث سایر.

**رد شده:** جایگزین‌های pix_fmt در BAD_VIDEO_RE (بنر TS زنده pix_fmt ندارد
— کد مرده)؛ ffprobe روی اولین سگمنت (بررسی نام کدک در بنر کافی است)؛
دست‌زدن به لانچر/فایروال/خودبروزرسانی/RTSP (ممنوعیت دور).

| build | فایل | sha256 | حجم |
|---|---|---|---|
| 694e3b1 full | PARDIK-IPTV-PORTABLE-2.7.2.06-694e3b1.zip | 7e93f64d91233607f7058a96196fa847a7636ee22205db9eb1fdcfb13bee3c91 | 99,692,741 |
| 694e3b1 source | PARDIK-SOURCE-694e3b1.zip | d6b10dd042870803954b84fb120d6446964fda32718a6490461b35ac1f783d51 | 12,491,384 |

Drive (کامل): https://drive.google.com/file/d/1RYtLxT0LvcGg80wgJjQ6ZVFK7O_kBjNg/view

## 🧭 شب میدان ۱۱-۲۸ (ادامه): صفحهٔ 4XX و fail-fast — build d579858
دو اسکرین‌شات رسید: یکی GET مرورگر به `/iptv2/manager/GetLiveStart` که صفحهٔ
رنگی 4XX هداند را نشان می‌دهد، و دیگری دستور PowerShell که **در نوار آدرس
مرورگر** paste شده بود (مرورگر فقط GET می‌فرستد و کل `-Body @{...}` جزئی از
URL شده بود) — پس POST واقعی هنوز teste نشده. GET بدون فرم نمی‌تواند بین
«روت فقط POST» (405) و «روت وجود ندارد» (404) فرق بگذارد؛ هر دو 4XX دیده
می‌شوند.

خطر اصلی همین‌جا بود: اگر هداند POST را هم 404 کند، build قبلی (694e3b1) روی
**هر تعویض کانال** ۱۰ poll دو ثانیه‌ای یعنی ~۲۲ ثانیه انتظار مرده اضافه
می‌کرد. اصلاح d579858:

* `mscoreActivate()` حالا با خطای HTTP/حمل‌ونقل (404/405/timeout) **فوراً**
  دست‌دادن را رها می‌کند و بدون هیچ تأخیری پخش می‌کند؛ فقط پاسخ تمیز
  `ready:0` وارد حلقهٔ poll می‌شود و فقط ۱۰ poll تمیزِ `ready:0` به toast
 lenient می‌رسد؛
* بک‌اند `error` را جدا از `ready/raw` در MSCORE نگه می‌دارد؛ خط overlay حالا
  `err=…` را هم نشان می‌دهد تا در میدان یک نگاه بگوییم هداند.route را
  نمی‌شناسد یا منتظر transmit است؛
* mock: fixture جدید MOCK-ERR (هر دو پایهٔ URL → 404) برای رگرسیون.

تست sandbox: MOCK-ERR → `{"ready": false, "raw": null, "error": "HTTP Error
404: Not Found"}` و overlay/config همان err را نشان می‌دهند؛ MOCK-LATE همچنان
۴ poll و بعد ready.

| build | فایل | sha256 | حجم |
|---|---|---|---|
| d579858 full | PARDIK-IPTV-PORTABLE-2.7.2.06-d579858.zip | 4092dad65b9a69f026cc290cd2247f814a5b216d1f8438bf437f68ff1594edaa | 99,693,114 |
| d579858 source | PARDIK-SOURCE-d579858.zip | 2da79599f8ff5474351a90dca3946b0f206916923b7d7ac8f0473693cbd7eee0 | 12,491,754 |

Drive (کامل): https://drive.google.com/file/d/1rmDdyv3JU5ZUym0CNYiea3Y3mqvLUjPq/view
Drive (سورس d579858): https://drive.google.com/file/d/1ZGCHFkWeVRTO5PeseozBEHVp8eDuMFDV/view

## 🌙 شب میدان ۱۱-۳۰: رمزگشایی تأخیر ۴۰-۶۰ ثانیه‌ای — build ac6c76e
ده اسکرین‌شات رسید و چهار علت مجزا از هم بیرون آمد:

1. **mscore مرده است:** خط `mscore handshake: err=HTTP Error 404` روی همهٔ
   کانال‌ها (OFOGH-T، GEM SPORT 2 HD، GEM SPORT HD). این هداند اصلاً روت
   GetLiveStart ندارد؛ fail-fast ساخت d579858 نگذاشت ۲۲ ثانیه poll هدر رود
   (polls=0 در overlay) و حالا بعد از اولین 404، درخواست‌های بعدی کلاً
   فرستاده نمی‌شوند (cache).
2. **گرم‌شدن گروه مولتی‌کست:** گروه سرد ~۴۵-۶۰ ثانیه بعد از اولین IGMP join
   جاری می‌شود. watchdog بیست‌وپنج‌ثانیه‌ای ffmpeg را دو بار می‌کشت و دقیقاً
   لحظه‌ای که گروه گرم می‌شد صفحهٔ خطا می‌آمد — برای همین «تلاش مجدد» و VLC
   فوراً پخش می‌کردند (VLC روی گروه گرم سوار می‌شد). حالا اولین join با
   `MC_FIRST_GRACE=75s` زنده می‌ماند، loader بعد از ۱۲ ثانیه می‌گوید
   «پیوند مولتی‌کست؛ نخستین پخش تا ~۱ دقیقه…»، تایم‌اوت manifest در hls.js
   برای udp از ۳۸ به ۸۵ ثانیه رسید (خطای networkError/manifestLoadError
   تصویر ۱ یعنی hls.js وسط گرم‌شدن جا زده بود) و start-watchdog udp شد ۸۵+۳.
3. **پین کور روی کانال اول:** تا قبل از اولین probe، `udp_bind_url` ffmpeg را
   به IP رابط کور (192.168.100.8) پین می‌کرد — تصویر ۱ می‌گفت
   «multicast probe: not run yet». VLC بدون پین همان گروه را پخش می‌کرد.
   حالا تا probe برنده نداشته باشیم، ffmpeg مثل VLC بدون پین join می‌زند و
   فقط به رابطی پین می‌شود که probe ثابت کرده جاری است.
4. **گروه مرده روی هداند:** GEM SPORT 2 HD نه در برنامه نه در VLC (مخروط)
   چیزی نگرفت، در حالی که probe می‌گفت ۲/۳ گروه‌های همسایه جاری‌اند →
   هداند آن گروه را اصلاً نمی‌فرستد؛ سمت کلاینت کاری ندارد. حالا probe هر
   نشست دو گروه همسایه را هم join می‌زند و اگر گروه خود کانال ۰ بایت بود
   ولی همسایه‌ها جاری، در ~۱۰ ثانیه خطای «group dead» می‌دهد و صف منبع جلو
   می‌رود (به‌جای ۶۰ ثانیه انتظار).

به‌علاوه: بافر سوکت udp از ۲ به ۸ مگابایت (تیکه‌تیکه‌شدن HD)، و در خطای MSE
روی udp وقتی VLC نصب است به‌جای ترانس‌کد نرم‌افزاری 1080i (که روی PC هتل
تیکه‌تیکه بود) اول تحویل به VLC می‌رود (دیکد بومی روان)؛ ترانس‌کد فقط برای
rtsp/mpegts و ماشین بدون VLC ماند.

| build | فایل | sha256 | حجم |
|---|---|---|---|
| ac6c76e full | PARDIK-IPTV-PORTABLE-2.7.2.06-ac6c76e.zip | 203f8ddc37659f551d00b44e4defb05802954d5386a9b7f77efcd4ef9ddfbbc6 | 99,695,110 |
| ac6c76e source | PARDIK-SOURCE-ac6c76e.zip | 64d43f7d79e8c21486b7b7b09266d515c5c8869c1c22f5f7b8ecf7d07f525939 | 12,493,764 |

Drive (کامل): https://drive.google.com/file/d/1OX_Q8XOJ0FFyDwor3F1HuWW3q0tJyfxc/view
Drive (سورس): https://drive.google.com/file/d/1UfGy2RNz2yG2bT2DDrkjEAoyaytRMYSv/view

## 📋 سند هنداف برای بازبینی بیرونی — build 2f13813 / source 7c99610
به درخواست میدان، `analysis/HANDOFF_REPORT.md` نوشته شد: گزارش کامل کار از
ابتدا (راند ۱ تا ۳۶)، ground truth میدان با تاریخ و شاهد، pipeline پخش
تابع‌به‌تابع، **هر فرضیهٔ ردشده با دلیلش** (تا بازبین وقتش را روی ایدهٔ مرده
نگذارد)، خط قرمزهای کاربر، دستورهای build/تست، و ۱۳ پرسش بازی که خودمان از
بازبین می‌خواهیم (ریشهٔ گرم‌شدن گروه سرد، رکورد کلاینت enable=False، TTL
cache گروه مرده، semantics دقیق localaddr در ffmpeg روی ویندوز، هم‌پوشانی
مسیرهای بازیابی، امضای خودبروزرسانی، کیفیت ترانس‌کد روی CPU ضعیف، تنظیم
hls.js برای loss، مسیرهای کم‌تست EPG/timeshift/تبلیغ، raceهای StreamSession،
i18n، وفاداری mock). سند داخل zip سورس کپی می‌شود.

همراه آن یک باگ gate هم رفع شد: بازیابی «VLC بر ترانس‌کد» در ac6c76e به
`S.vlc` (یعنی setting سرور `use_vlc_paly_live_prg` که در میدان خاموش است)
نگاه می‌کرد و هرگز fire نمی‌شد؛ حالا مثل hand-off به‌ازای‌کانال به
`vlc_installed` نگاه می‌کند.

| build | فایل | sha256 | حجم |
|---|---|---|---|
| 2f13813 full | PARDIK-IPTV-PORTABLE-2.7.2.06-2f13813.zip | d5bc1e9af5af3322ff5d0c3dad57925d6552672e8ddd674ae2772a957676aee6 | 99,695,202 |
| 7c99610 source | PARDIK-SOURCE-7c99610.zip | 0ffcdadfdd7a5f8b1fd662cb99c51517c3fb0c7e65d50bbcef76eee4fd99fd76 | 12,504,573 |

Drive (کامل): https://drive.google.com/file/d/13NWp2lAvvn5-C26dAkJyqJd6nWl_qVrx/view
Drive (سورس + سند): https://drive.google.com/file/d/1UOXnLTfOz9ZJVElvAhJrHsZFbfICgR1V/view




---

# Moved out of the release page in round 50

The release body is capped at 125,000 characters by GitHub and round 50 needed room for
its own section. The two rounds below were moved here **verbatim** when round 50 was
published; nothing in them was edited, and both are still described in
`dist/MANIFEST.json` (`round46_fixes`, `round46_method_correction`, `round47_fixes`,
`round47_slim_build`) and in `analysis/DEFECTS_R39.md` (§I–§K).

Their `Downloads (round NN — SUPERSEDED, links dead)` tables came with them. Every link
in those two tables was already dead before the move.

## Round 46 — the execution/playback path, re-reconciled against the field

Field report driving this round: the news channels are good; **sometimes several
VLC windows open for no reason**; the IRIB bouquet is good but **HD channels drop
out** (the resident's own diagnosis is a weak cable); **some channels still do not
run at all**; start-up of the working channels improved but **must improve
further**.

`analysis/HANDOFF_REPORT.md` open question #6 had already predicted the first of
these in round 30 — "is there a state where the hand-off happens twice, or a
hand-off to a dead group happens for no reason?" — and asked for exactly the
audit that found it. Every item below was **reproduced or measured before it was
changed**; nothing here is inferred from reading code.

### P1 — several VLC windows for one channel (measured: 4, now 1)

`play_with_vlc()` was an unconditional `subprocess.Popen` with **no record of the
process it had just started**, so every call opened one more window. The page had
**four** independent `POST /api/external_player` sites and **eight** triggers that
reach `showPlayerError()` (hls.js fatal detail, setup exception, stall watchdog,
audio-only detector, element error, the H8 stream-ended path, udp no-data, window
js error). The udp recovery path sat **earlier in the function than the
`S._vlcHanded` guard** and had no guard of its own, and nothing tore the internal
player down after a successful hand-off — so it kept failing and kept asking.

`tools/smoke/test_p1_vlc_spawn.js` drove a real udp channel through that cascade
and counted **four identical spawns** — four windows, one channel, exactly the
reported symptom. It also found that `S._vlcHanded` was set and **never cleared**,
so a channel handed to VLC once could never be recovered again for the rest of the
process even after the resident closed that window.

Fixed in two layers. The backend now owns **exactly one** external player under a
lock: the same url within 8 s returns `ok/reused` without spawning, a *different*
channel **terminates** the previous player instead of adding one, `force` is
reserved for a deliberate press, and a new `/api/external_player_stop` closes only
the process we spawned. The page routes all four sites through one `vlcHandoff()`
funnel that carries the shared once-per-channel guard and, on success, **destroys
hls.js, clears both watchdogs and detaches `onended`/`onerror`** so no further
trigger can fire from a stream VLC already owns; the guard is cleared on a fresh
user-initiated play (the same lifetime H8's `endRetried` has); and VLC is closed
when the internal player is committed or the resident leaves the player screen,
which also ends the case where a handed-off channel kept playing behind the next
one.

Verified: **27/27** backend assertions counting *real* `Popen` calls — including
that `udp://224.3.0.2:10002` and `udp://@224.3.0.2:10002` dedupe to the same
player (the sourceless-group rewrite runs before the comparison, which is
load-bearing) — and the page test now reports **1 window total**, the 5-trigger
cascade adding exactly one, with two stop calls proving the page closes what it no
longer needs.

### P2 — HD dropouts: what our code was doing to them

The weak-cable diagnosis is plausible and is not overruled. Two things in our own
code made a dropout worse than the cable did.

**Killing the join.** A multicast session that had already delivered media was
killed after `STALL_SECS_MC = 25` s of silence — and killing ffmpeg **drops the
IGMP membership**, which on this head-end makes the group cold again, so recovery
costs another ~45-60 s. A transient glitch became a permanent outage, caused by
the watchdog meant to report it. `_restart()` also left `first_media` set, so the
rejoin took the 20 s socket timeout and short leash of an *already-warm* source:
three fast failures and a dead channel. Now `MC_RESUME_GRACE = 60` holds the join,
a rejoin is treated as the fresh join it is, and the page still reacts at 15 s with
its own stall watchdog so the resident gets an immediate message and options.

**The invisible socket cap.** ffmpeg asks for an 8 MB UDP receive buffer and the OS
silently grants what it likes — on Windows the ceiling is system-wide (AFD /
`MaxUserUdpBuff`). An HD feed overruns a small socket and drops packets while a
lower-bitrate news channel on the *same* cable plays fine. That is precisely "news
is good, HD drops out", and it is **not** the cable. The warning was sitting unread
in the log tail; `RCVBUF_RE` now parses it, `/api/streams` exposes it, and the
failure text names it on both the pre-media and the stopped-mid-watch branches.

Verified **21/21**, including end to end against a real ffmpeg run: the cap was
captured as `asked 8388608, granted 425984` and the resident-visible error says so.

### P3 — a dead channel took 80.24 s to admit it (now ~24 s)

Measured, not estimated. `-timeout 20000000` kills ffmpeg after 20 s on a silent
group, the restart ladder ran twice more, and each attempt paid the same 20 s:
**80.24 s** for `udp://224.3.0.3:10003`. Two consequences beyond the delay —
`MC_FIRST_GRACE = 75` on the *alive* branch was **unreachable dead code** for a
silent group, because ffmpeg always died at 20 s first; and every `start()` re-ran
the 3-group probe, so one channel produced **three probe passes** of socket reads
competing with the very feed being received (which is also P2).

The restart ladder is now gated on having **delivered media** — it exists for a
source that stopped mid-watch, not one that never started. The first join on a
machine that *does* receive multicast is held for the warm-up instead of being
killed and re-joined, so there is no gap to miss when the group goes warm; a
machine where nothing has ever flowed keeps the short fuse rather than being told
a 75 s lie (`MULTICAST["ever"]`, set by the probe **and** by media actually
arriving, since the list-load probe only visits three groups). The probe runs once,
and the death note is written **once** instead of on every 5 s maintenance tick —
minutes of identical lines were captured during the measurement.

Verified: **21.5-24.6 s** (was 80.24 s), `restarts = 0` (was 2), one probe pass
(was three), one death note. A working source still starts in **0.25-1.0 s** with
its first segment at 0.25 s, so the remux pipeline was never the bottleneck and was
left alone.

### P4 — a recorded failure was cached forever

`ensure()` replaced a session only when `s.error is None`, so once a source had
recorded **any** error the engine returned that same dead session for the rest of
the process: every later request answered the identical HTTP 500 and the only way
back was restarting the app. On this head-end that is the common case — a channel
selected during the cold-group warm-up records `no-data`, an HD feed that glitches
once records a stall, and both stayed dead afterwards even once the group was
flowing. It also feeds P1: a channel that can only ever answer 500 drives the
page's error ladder on every attempt.

`error` is now a property that stamps `error_at` on the first recorded failure (a
property because `error` is assigned from five places, and a rule that misses one
silently keeps that failure cached), a dead errored session is replaced after
`ERROR_RETRY_SECS = 20` — published in `/api/config` so tests follow the shipped
value — and the retry purges the session dir so `append_list` cannot splice it onto
the failed attempt. Verified **11/11**: after the window the same source answers
**200 in 0.3 s** with a real playlist and a real 2,487,804-byte segment, while an
immediate repeat still returns the same cached failure in 0.0 s so a page polling a
dead group cannot respawn ffmpeg in a tight loop.

### P5 — a stale playlist from a previous run was served as fresh

`playlist_for()` stops waiting the moment `index.m3u8` **exists**, and a session dir
outlives the process that wrote it. After any restart, the first request for a
previously watched channel was served the *previous run's* playlist without waiting
for ffmpeg at all. Measured: dir `155d10c94a1de5fb` held a playlist with mtime
**17:17:24** while the serving process started at **17:24:32** — 478 s stale — and
answered in **0.02 s**. hls.js then requests segments `delete_segments` removed long
ago, 404s, and the page walks its error ladder: one more way a VLC window appeared
"for no reason", and one more way a working channel looked broken. `PROCESS_START`
now purges an inherited dir, leaving the in-process live-restart continuity and the
reaper's deliberately-kept VOD sessions untouched.

### Two defects in this round's own work, caught only by running it

The `shutil.rmtree` added for P4 raised `NameError: name 'shutil' is not defined`
at runtime, because `shutil` was imported *locally* inside the self-heal helper
only — `py_compile` cannot see that and neither can reading the diff. P5 surfaced
only because a latency measurement came back **too fast to be true** (0.02 s). Both
would have shipped. `pyflakes` now reports **0 undefined names** across
`iptv_backend.py`. Same lesson as the retracted H7 sub-claim: an unmeasured number
is a guess. Also recorded for the next round — starting the mock server without
ffmpeg on PATH silently generates no media, so every playback test then 404s
against an empty `tools/mock_media/` while still passing its assertions.

### Verification for round 46

| check | result |
| --- | --- |
| `test_p1_vlc_dedupe.py` | **27 PASS / 0 FAIL** |
| `test_p1_vlc_spawn.js` | **1 VLC window** (was 4), ERRORS (0) |
| `test_p2_hd_dropout.py` | **21 PASS / 0 FAIL** |
| `test_p3_start_latency.py` | **7 PASS / 0 FAIL** — 24.6 s, was 80.24 s |
| `test_p4_stale_error.py` | **11 PASS / 0 FAIL** |
| `test_ws.py` | **58 PASS / 0 FAIL** |
| `test_h7_eof.py` | **PASS**, `restarts = 2` — the mid-watch ladder survives |
| `test_picker.js` / `test_h8_ended.js` / `test_ad.js` | all pass |
| `smoke.js` (180 s, real ffmpeg) | **ERRORS (0)** |
| `py_compile` / `node --check` / `bash -n` / `pyflakes` | clean, 0 undefined names |

`test_h7_eof.py` still reporting `restarts = 2` is the load-bearing regression
guard for P3: the ladder was narrowed to sources that **delivered media**, and a
finite source that plays then ends is exactly that — so the mid-watch restart a
weak cable depends on was not traded away for the faster failure.

**Deliberately not done:** background pre-warming of multicast groups. Once the
head-end starts transmitting, every warmed group is real bandwidth on the cable the
resident already suspects, and with no multicast route in this sandbox it could not
be measured. An unmeasured change to the thing most likely to cause HD dropouts is
the one change this round should not make. The 45-60 s cold-group warm-up itself is
a property of the head-end and switch, not of this code; what changed is that we no
longer pay it three times over and no longer step out of the group while it warms.
The MStar middleware the original APK relied on (`streamMediaIp/Port =
127.0.0.1:8261`) is still absent on Windows, so channels whose only source was that
box-side local streamer remain unplayable here — the round-36 finding, unchanged.

## Downloads (round 46 — SUPERSEDED, links dead)

`PARDIK-IPTV-PORTABLE-2.7.2.06-91ca427.zip` and `PARDIK-SOURCE-91ca427.zip` were
trashed on Drive when round 47 rebuilt both. The round-46 write-up above still
describes P1-P5, all of which remain in the build and were re-verified inside the
new portable bundle's own `app/iptv_backend.py`, not assumed from the build script.

---


## Round 47 — making the app lighter, given the base is a hotel platform

The question was what could be done to lighten the program, given that the code
base is hotel-oriented and has nothing to do with the residential deployment in
use. "Lighter" turned out to mean two different things with two completely
different answers, so both were measured separately instead of being conflated.

### The honest size census first, because it kills the obvious plan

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
worth about one megabyte of two hundred and twenty-one. That had to be stated
before anything else, because it is the difference between a real answer and a
satisfying one.

A trap worth recording: `APP_MODE` (`iptv_backend.py:88`) looks like a feature
switch but is **purely textual**. It is read in nine places, all of them branding,
log lines and the `/api/config` payload, and `app.js` never reads it at all.
`residential` was therefore a re-brand, not a slimming — switching mode removed
nothing. The reduction had to be built, not configured.

### L1 — a residential gate on the head-end traffic

What a boot actually cost, measured before changing anything
(`tools/smoke/test_slim_boot.js`, real page against the mock head-end, one
channel played):

| | before | after |
| --- | --- | --- |
| head-end calls | 14 | **6** |
| of which hotel-only | **11 (79%)** | **0 (0%)** |
| head-end time | 226 ms | **53 ms** |
| hotel share of that time | **184 ms (81%)** | 0 ms |
| home-menu tiles | 8 | **5** |

The eleven were `adv_image` **five separate times** (the lobby carousel is fetched
once per surface that wants it), `bg_musics` twice, `weather_days`,
`homepage_icon`, `welcome_word` and `adv_video_em`. None of it is visible to a
resident: it paints lobby decoration, background music and a weather strip.

Implemented as one choke point rather than fourteen edits — `HOTEL_ONLY` plus a
guard at the top of `apiGet()`. In residential mode those endpoints are answered
locally with the same empty shape each caller already tolerates, so the request
never leaves the machine and the caller's own fallback (the built-in mipmap, the
branding welcome text) is what shows. **No caller needed changing**, because every
one of them already handled an empty answer: a head-end may legitimately have no
adverts configured. In `hotel` mode nothing is gated.

The tiles went through a second choke point, `residentialMenu()` inside
`renderMainMenu()`, because there are two menu builders (`addDefaultMenu()` and
the server-driven `addMenuItemData()` switch) and filtering where the array is
consumed covers both while keeping the index `onMainMenuItem(i)` reads consistent
with what is on screen. This needed `MainMenu()` to keep its tile kind, which it
previously used only to derive the mipmap filenames.

**Method note, because the measurement caught an error code review did not:** the
first run of the filter left **6** tiles, not 4. `HOTEL_TILES` contained
`"hotelService"`, which is the tile's `appName`; the `mip` value — the field
actually stored — is `"service"`. Reading the code had looked unambiguous. Only
counting the tiles on the screen showed it.

### L2 — the gate exposed a real freeze: `initMainWeather()` recursed forever

With the gate in place the app stopped reaching the home screen at all. A watchdog
harness settled it: the event loop was not blocked synchronously (there is not one
`while`, `do` or `for(;;)` in the whole of `app.js`) — the timers had simply
**stopped firing**, which is the signature of an unbounded *async* recursion
monopolising the microtask queue.

```js
if (!d) {                                   // S.weatherToday never filled
  box.hidden = true;
  if (st.showWeather !== false) getWeatherWelcome().then(() => initMainWeather());
  return;
}
```

`getWeatherWelcome()` returns early whenever the answer carries no data, so
`S.weatherToday` stays empty, so `initMainWeather()` calls it again, forever, with
nothing to stop it and no delay between turns.

This is **not** an artefact of the gate — it is a defect that was already there and
had been pacing itself into invisibility. Against a real head-end every turn cost
one HTTP round-trip, so the loop spun at roughly **40 requests a second,
indefinitely**, while still yielding to the macrotask queue often enough that the
page worked. That is why it survived four rounds of review: it never looked broken,
it just never stopped asking. Answered instantly, the same loop became a pure
microtask spin that starved every timer in the page — the EPG poll, the connection
poll, the UI stall watchdog — and the app looked dead.

Fixed by fetching **once** per entry to main (`S.weatherTried`, cleared in
`enterMain()` so a weather push that does arrive later still paints), and by only
re-entering when data actually appeared. Same class as P4: a retry with no
termination condition.

The other seven self-recursive functions were audited for the same shape. All are
safe: `mainBgMusic`, `loadBgMusic`, `mainBgVideo` and `mainPpt` return on an empty
list, `mainLiveBackground` retries only from `onerror` and is bounded to three, and
the rest are event-driven. `initMainWeather()` was the only unbounded one.

### The parity suite became mode-aware, not quieter

`smoke.js` went red with ten errors, and every one was a hotel surface the gate
deliberately removes: the boot advert video, the welcome slideshow, the manager
signature, welcome background music, four weather assertions, the `indexArea 1`
banner and the pre-roll advert on channel entry.

The wrong fix would have been deleting the assertions. They became `hotelErr()`,
which pushes to `errors` in hotel mode and to a reported `skips` list otherwise,
and the run now prints a `SKIPPED in residential mode (10)` block naming each one
and saying how to assert it. Coverage is unchanged in hotel mode, and the
residential skips are visible rather than silent.

### Verification — both modes, because "hotel is untouched" needs its own evidence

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

Boot wall-clock was **not** compared between runs and is not claimed: the two runs
advanced the welcome screen differently (a key in the first, the language click the
screen actually waits for in the second), so the numbers measure different things.
The welcome screen waiting for the guest is by design — the exit is a click on
`tv_chinese`/`tv_english`, and only `skipWelcomePage` walks straight through.

### What the size options actually are, measured

**Tier A — done, zero bytes.** L1 and L2 above. This is the runtime weight: fewer
requests on the cable at boot, four fewer tiles to render and navigate, no
unbounded retry loop, and no pre-roll advert between pressing a channel and
watching it. It does not make the download smaller and it was never going to.

**Tier B — about 30 MB of 221 (13.5%), low risk, deliberately not applied.** Of
VLC's 113.65 MB of plugins, the ones a broadcast IPTV client cannot reach: the
**encoders** (`x264`, `x26410b`, `x265`, `vpx`, `aom` — 11.3 MB; this app only ever
decodes), screensavers and visualisations (`goom`, `projectm`, `glspectrum`,
`spatialaudio`), video filters (`sharpen`, `sepia`, `posterize`, `motionblur`,
`hqdn3d`, `antiflicker`, `scene`, `erase`, `logo`, `marq`, `subsdelay`,
`remoteosd`), disc and archive access (`dvdnav`, `dvdread`, `libbluray` + its two
jars, `dcp`, `folder`, `zip`, `rar`, `7zip`), and services (`upnp`, `podcast`,
`sap`, `vnc`, `srt`, `gnutls`, `taglib`). Two cautions so nobody repeats them:
**`libwasapi` and `libaccess_wasapi` are the Windows audio output and must stay** —
a name-based filter matching `wav` catches them; and `libass`, `freetype`,
`adaptive` and `mkv` should stay for VOD subtitles, HLS played inside VLC and
Matroska. This prune **cannot be functionally verified in this sandbox** (the
binaries are Windows PE and cannot execute here), so it is not applied to the
shipped bundle; it needs one MPEG-2/AC3 channel played on the field box first.

**Tier C — 121 MB of 221 (55%), the real lever, and already supported by the
code.** `find_vlc()` does not require the bundled copy: it searches
`%ProgramFiles%\VideoLAN\VLC\vlc.exe`, `%ProgramFiles(x86)%`, `%LOCALAPPDATA%` and
the portable tree, and there is a pinned self-heal download
(`VLC_PINNED = get.videolan.org/vlc/3.0.21/win64/vlc-3.0.21-win64.zip`,
`IPTV_VLC_FETCH` defaulting to **on**, `_vlc_fetch_loop()`) that unpacks into
`FF_DIR/vlc` when no VLC is found. A bundle without `tools/vlc` therefore still
plays on any box with VLC installed, and fetches the pinned 3.0.21 on any box
without one — which also matches the field's VLC 3.0. Only the packaging would
change, not the app. **Say the word and the slim variant gets built.**

**Rejected.** Stripping the Python runtime (22.12 MB, of which `python312.dll` 6.92
and `python312.zip` 3.50 are not removable, and `libcrypto-3` / `libssl-3` /
`sqlite3` are load-bearing for the settings store and any https head-end) for a few
megabytes against the risk of a runtime that fails on the field box; and dropping
`ffmpeg.exe` (64.65 MB), which is the transcode path itself.

### Not done here, and why

The four hotel tiles are hidden from the menu, but their screens, handlers and the
~22 hotel-only `get_*` endpoints behind them are **still in the code**. Deleting
them would save roughly 1 MB of a 221 MB bundle while making the hotel build
impossible and the diff unreviewable, so the gate was chosen over the excision: the
traffic and the menu are the parts the resident actually pays for, and both are now
zero. If a hotel-free fork is ever wanted, `HOTEL_ONLY` and `HOTEL_TILES` are the
complete inventory of what to cut.

## Round 47, second part — the slim bundle: Tier C, built

The size analysis above ended with three tiers and only Tier A applied. The big one
was asked for, so it is built: **`MODE=slim`** is the portable staging path with one
line removed, `cp -r vendor/vlc`.

| | portable | **slim** |
| --- | --- | --- |
| download | 99,720,775 B | **45,804,125 B (-54%)** |
| entries | 953 | **583** (-370, all of them VLC) |
| `runtime/python` | shipped | **shipped** |
| `tools/ffmpeg.exe` | shipped | **shipped** |
| `tools/vlc` (121.26 MB unpacked) | shipped | **not shipped** |

Keeping python and ffmpeg is the whole difference from `MODE=lite`, which shipped
**no runtime at all** on the assumption an earlier portable folder or the updater's
`%LOCALAPPDATA%` copy was already on the machine — and failed in the field for
exactly that reason. A slim bundle boots on a clean Windows install.

### Why dropping only VLC is defensible

The app never required a *bundled* VLC. `find_vlc()` searches `IPTV_VLC`, the
self-heal directory `tools\vlc` (and its subfolders, where an unpacked
`vlc-3.0.21/` lands), every reuse root, and then `%ProgramFiles%\VideoLAN\VLC\vlc.exe`,
`%ProgramFiles(x86)%` and `%LOCALAPPDATA%`. And `ensure_vlc()` was already a complete
self-heal: list `get.videolan.org/vlc/last/win64/`, fall back to the pinned
**3.0.21** (the field's own VLC line), stream to a temp zip, extract, walk for
`vlc.exe`, then **verify its own work** with `find_vlc()` before reporting done. No
installer, no administrator rights.

`launch.ps1` was read rather than assumed: its only reference to the bundled VLC is
an `Unblock-File` loop guarded by `if ($f -and (Test-Path $f))`, so a missing
`tools\vlc\vlc.exe` is skipped, not fatal.

### The one real gap this exposed, and its fix

The self-heal was reachable **only from a button**. `ensure_vlc()` had exactly one
caller — the `POST /api/vlc/ensure` route behind the decode-failure panel's install
button — while every automatic hand-off in the page is gated on
`config.vlc_installed` (`app.js:2438`, `:2645`). So on a slim build with no installed
VLC, a channel MSE cannot decode showed an error panel and waited for the resident to
diagnose it, and `play_with_vlc()` answered a bare `not_installed` without starting
anything.

Being asked to hand a stream to VLC **is** the consent to go and get one, so
`play_with_vlc()` now starts `ensure_vlc("external player asked")` on that path and
returns its state alongside `not_installed` — gated on `and url`, because an empty url
must not trigger a 121 MB download. The existing `ok`/`installed`/`reason` contract is
unchanged; `test_p1_vlc_dedupe.py` still asserts it, now with `ensure_vlc()` **spied**
so a unit test can never start a real download, plus two new checks. **29 / 0** (was 27).

### Read this before choosing the slim bundle

`README-SLIM-FA.md` ships inside it, and the `PORTABLE.bat` banner was rewritten
because the shared one promises "FFmpeg and VLC are ALL bundled inside — nothing
downloads, nothing installs, **no internet is needed at any point**", which for this
flavour is false twice over. A first attempt used a line-wise `sed`, replaced the
middle line, and left the sentence still claiming no internet is needed — precisely
the promise a slim build must not make. The whole three-line sentence is rewritten
now, and the script **warns** if the anchor text ever drifts instead of silently
shipping a stale banner.

**The honest caveat:** if the LAN has no internet *and* the box has no installed VLC,
there is no VLC fallback. That is not theoretical — `launch.ps1` records a field proof
from 2026-11-23 in which **the bundled VLC played the live channel while python/ffmpeg
received 0 bytes**, because Windows had granted VLC a firewall allowance it never
granted our executables. On a machine where the multicast firewall rules were never
registered (UAC declined), VLC may be the only path that works.

So: **slim** where VLC is already installed or the LAN has internet — 54% smaller, no
capability lost. **Portable** where neither is true.

### Verification of the slim bundle

Built, then extracted and run from its own tree rather than trusted from the build log:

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

`ffmpeg` reported **false** in that run, and that is a sandbox artefact rather than a
slim defect: `find_ffmpeg()` proves a candidate by running `-version`, and the bundled
`tools/ffmpeg.exe` is a Windows PE that cannot execute on Linux. It is the same file
the portable bundle ships.

Tier B (the ~30 MB VLC **plugin** prune) is still unapplied, for the reason given
above: those binaries cannot be functionally tested here, and a name-based filter that
looked safe caught `libwasapi` — the Windows audio output. In a slim bundle the
question is moot anyway; it only matters for the portable one.

### Housekeeping this round cost two catches

The sandbox was re-cloned mid-round (HEAD reset to the base commit with one tracked
file). Recovery was `git fetch` + `git reset --mixed` back to `4fab8be`, then the 18
tracked deletions restored with `git checkout -- $(git ls-files -d)` — **not**
`git checkout -- .`, which would have discarded the round's uncommitted edits. That
surfaced a quieter gap: `tools/fetch_portable_deps.sh` only ever provides
`vendor/ffmpeg.exe`, so the Linux `vendor/ffmpeg` the whole media-dependent suite runs
on had been placed by hand earlier and the reset removed it; it is now re-fetched from
the sha256-verified `imageio_ffmpeg` manylinux wheel (ffmpeg 4.2.2, the same version
the Windows build carries).

`.gitignore` also had `!dist/*.zip` with re-ignore rules for only the portable and
source outputs, so the new slim zip appeared untracked and a `git add -A` would have
committed 45.8 MB. `dist/PARDIK-IPTV-SLIM-*.zip` is added.

## Downloads (round 47 — SUPERSEDED, links dead)

| File | Bytes | sha256 |
| --- | --- | --- |
| `PARDIK-IPTV-PORTABLE-2.7.2.06-4861b88.zip` | 99,720,775 | `3f58e32b8cc23a72…` |
| `PARDIK-IPTV-SLIM-2.7.2.06-90ac7eb.zip` | 45,804,125 | `97ddde81e33fc398…` |
| `PARDIK-SOURCE-4861b88.zip` | 12,648,291 | `94bf7db89757ab2f…` |

All three were trashed on Drive when round 48 rebuilt them at a single commit. The
round-47 write-up above still describes L1 (the residential gate), L2 (the
`initMainWeather()` freeze) and the slim build, all of which remain in the build.
Full checksums for these and every earlier bundle are in the git history of
`dist/MANIFEST.json`.


