# PARDIK — استخراج کامل سورس از APK (هر دو نسخه، بدون دخل و تصرف)

هر دو فایل APK مستقیماً از Google Drive شما به محیط کاری منتقل شدند و
**کل محتوایشان** استخراج شد. هیچ فایلی دستی ویرایش، تمیز، تغییرنام یا
حذف نشده است؛ هرچه در این بسته هست، دقیقاً همان خروجی ابزار است
(androguard 4.1.4 + کتابخانه‌ی استاندارد Python).

## ۱) فایل‌های مبدأ (اثبات عدم دخل و تصرف)

| نسخه | نام فایل | بایت | sha256 |
|---|---|---|---|
| ۲٫۷٫۲٫۰۶ | `iptv3_2.7.2.06PARDIK_SMART_IPTV.apk` | ۵۵٬۲۷۲٬۲۱۱ | `0d3913303f4e5b333e618e02b5fe89df1f1c45131eee7ffebc8d1a6d1609bc84` |
| ۲٫۷٫۱٫۷۱ | `iptv3_2.7.1.71_20251223_10.21.0.10_name_PARDIK_SMART_IPTV.apk` | ۵۰٬۶۹۲٬۸۰۷ | `349e1dcea7c3eafdc5f9ac31e88ab45c9958c2d0a33b97c6877e1f5d849e408d` |

این دو sha256 را می‌توانید با فایل‌های روی Drive خودتان مقایسه کنید؛
هر دو APK با **یک گواهی یکسان** امضا شده‌اند:

- `der_sha256 = 91c2529d2ddf46f7501e1bb90f7d8edc9fe9ded0ea9491f10083aaebad98a982`
- `der_sha1   = 7959da145657340ae4a3387c9e70953f9ffa4320` (serial 1591353895، اعتبار ۲۰۱۵-۰۳-۱۸ تا ۲۰۴۰-۰۳-۱۱)

فایل `_PROVENANCE.txt` در هر بسته علاوه بر sha256 و اندازه‌ی APK،
**جدول تمام ورودی‌های zip** (نام، اندازه، CRC32، تاریخ) را دارد؛ یعنی
می‌توانید تک‌تک فایل‌های `raw/` را با APK اصلی چک کنید.

## ۲) نتیجه‌ی استخراج

| | نسخه ۲٫۷٫۱٫۷۱ | نسخه ۲٫۷٫۲٫۰۶ |
|---|---|---|
| package | `com.dexin.wanchuan.iptv3` | `com.dexin.wanchuan.iptv3` |
| versionCode | 20701071 | 20702006 |
| minSdk / targetSdk | 19 / 28 | 21 / 34 |
| mainActivity | `…activity.PingServerActivity` | `…activity.PingServerActivity` |
| تعداد ورودی‌های APK | ۱٬۵۷۱ | ۱٬۹۰۶ |
| فایل dex | ۳ | ۵ |
| **کلاس decompile‌شده** | **۱۸٬۵۷۹** | **۲۳٬۳۲۵** |
| خطای decompile | **۰** | **۰** |
| XML باینری رمزگشایی‌شده | ۷۲۰ | ۷۷۸ |
| شناسه‌ی منبع (resources.arsc) | ۵٬۰۴۸ | ۵٬۵۲۵ |
| رشته‌ی چندزبانه | ۳۴۱ | ۴۱۷ (۹۰ زبان، شامل `fa`) |
| permission / activity / service / receiver / provider | ۲۶ / ۴۴ / ۴ / ۰ / ۳ | ۳۰ / ۵۰ / ۴ / ۲ / ۳ |
| کلاس‌های خود برنامه (`com.dexin.wanchuan.*`) | ۱٬۲۰۵ | ۱٬۲۹۸ |

`_FAILS.tsv` در هر دو نسخه **خالی** است (فقط سرفصل): یعنی هیچ کلاسی،
هیچ XML و هیچ منبعی بدون خروجی نماند.

## ۳) ساختار بسته‌ها

به‌خاطر محدودیت ۱۰۰ مگابایتی آپلود تک‌فایل (Drive و GitHub)، خروجی هر
نسخه در **دو zip** تحویل می‌شود — چون هیچ‌چیز حذف نشده، فقط تقسیم شده:

### `-code.zip` (کد و منابع)
```
README.md              همین فایل
_PROVENANCE.txt        sha256/اندازه‌ی APK + جدول CRC تمام ورودی‌ها
manifest.txt           package، نسخه‌ها، SDK، permissionها، همه‌ی
                       activity/service/receiver/provider، اطلاعات گواهی امضا،
                       و فهرست تمام فایل‌های داخل APK
java_all/              <package.Class>.java  — هر کلاسِ هر dex، بدون فیلتر
                       (خط اول هر فایل فقط می‌گوید از کدام dex آمده)
res_xml/               AndroidManifest.xml و تمام res/**/*.xml باینری → متن
arsc/                  public.xml، id_to_name.json، idmap.json،
                       resolved_all.json (مقدار هر منبع در هر پیکربندی)،
                       strings_by_locale.json، strings_resources_<lang>.xml،
                       summary.json، res_files.json
_FAILS.tsv             فهرست موارد ناموفق (در این استخراج: خالی)
reports/               گزارش مهندسی معکوس API + گزارش تحویل پورت ویندوزی
```

### `-raw.zip` (بایت‌های اصلی)
```
raw/                   تمام محتوای APK، بایت‌به‌بایت و بدون تغییر:
                         classes*.dex        بایت‌کد اصلی (قابل بازکردن با
                                             هر ابزار دیگری مثل jadx/ghidra)
                         resources.arsc      جدول منابع باینری
                         AndroidManifest.xml باینری اصلی
                         res/  assets/  lib/ (کتابخانه‌های بومی .so)
                         META-INF/           امضا (CERT.RSA / .SF / .MF)
_PROVENANCE.txt        همان فایل اثبات
```

### `-diff.zip` (مقایسه‌ی دو نسخه)
```
classes_v1.txt / classes_v2.txt        فهرست کامل کلاس‌ها
classes_added.txt        ۵٬۱۵۵ کلاس اضافه‌شده
classes_removed.txt      ۴۰۹ کلاس حذف‌شده
classes_changed.txt      ۵٬۱۱۵ کلاس تغییریافته
app_classes_changed.txt  ۵۹۱ کلاس تغییریافته‌ی خود برنامه
app_diff.patch           unified diff کامل کلاس‌های برنامه (۴۶٬۱۵۹ خط)
res_xml_added/removed/changed.txt      ۵۹۶ / ۵۳۸ / ۱۷۳
strings_added/removed/changed.json     ۷۶ / ۰ / ۲۰۱
summary.json             خلاصه‌ی عددی + sha256 هر دو APK
```

## ۴) چطور تولید شده (کاملاً قابل تکرار)

```bash
pip install androguard==4.1.4

# استخراج کامل یک نسخه (raw + manifest + res_xml + arsc + همه‌ی کلاس‌ها)
python3 analysis/extract_apk_full.py \
    google_drive/iptv3_2.7.2.06PARDIK_SMART_IPTV.apk \
    analysis/apk_full/v2_2.7.2.06 --timeout 20

python3 analysis/extract_apk_full.py \
    google_drive/iptv3_2.7.1.71_20251223_10.21.0.10_name_PARDIK_SMART_IPTV.apk \
    analysis/apk_full/v1_2.7.1.71 --timeout 20

# دامپ کامل resources.arsc (مقادیر هر منبع در هر زبان)
python3 analysis/arsc_full_dump.py <apk> analysis/apk_full/<ver>/arsc

# مقایسه‌ی دو نسخه
python3 analysis/diff_versions.py analysis/apk_full/v1_2.7.1.71 \
    analysis/apk_full/v2_2.7.2.06 analysis/apk_full/diff_v1_v2 \
    --prefix com.dexin.wanchuan

# بسته‌بندی
python3 analysis/pack_apk_source.py <tree> <out.zip> [--only ...] [--exclude ...]
```

زمان اجرا: حدود ۴ دقیقه برای هر نسخه (سرعت اندازه‌گیری‌شده‌ی DAD روی این
ماشین ~۲۰۰ کلاس در ثانیه). اسکریپت **قابل ادامه** است: اگر اجرا قطع شود،
با همان دستور از سر گرفته می‌شود و فایل‌های موجود را رد می‌کند
(در لاگ با `skip=` دیده می‌شود). `--timeout` برای کلاس‌هایی است که DAD
روی آن‌ها تمام نمی‌شود (پارسرهای تولیدشده‌ی ماشینی)؛ در این اجرا
**هیچ کلاسی** به تایم‌اوت نخورد.

## ۵) یک نکته‌ی صادقانه درباره‌ی «سورس»

خروجی decompiler (DAD) **بازنویسی ماشینی بایت‌کد** است، نه سورس اصلی
نویسنده: نام متغیرهای محلی از بین رفته (`v0`, `p1`, …)، کامنت و
قالب‌بندی اصلی وجود ندارد، و گاهی ساختار حلقه/شرط ساده‌سازی می‌شود.
این ماهیت خودِ ابزار است و ما هیچ تغییری در آن نمی‌دهیم.

چیزهایی که **کاملاً دقیق و بایت‌به‌بایت** هستند:
`raw/` (از جمله `classes*.dex` اصلی)، `AndroidManifest.xml` و همه‌ی
XMLهای منبع، `resources.arsc` و مقادیر رشته‌ها در ۹۰ زبان، `assets/`،
`lib/*.so`، و `META-INF/` (امضا). نام کلاس‌ها، نام و امضای متدها و
فیلدها نیز دقیق‌اند. اگر مرورگری بخواهد کد را با ابزار دیگری
(مثلاً jadx یا Ghidra) دوباره بخواند، `raw/classes*.dex` دقیقاً همان
ورودی است.
