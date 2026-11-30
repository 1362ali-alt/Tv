# PARDIK — سورس استخراج‌شده از APK (بدون دخل و تصرف)

این بسته **فقط خروجی‌های تولیدشده (as-generated)** از فایل اصلی
`iptv3_2.7.2.06PARDIK_SMART_IPTV.apk` را دارد. هیچ فایلی دستی
ویرایش یا «تمیز‌کاری» نشده است؛ هر چه هست، همان خروجی ابزار است.

## چرا در این بسته «تمام کلاس‌های جاوا» نیست

بایت‌های APK در این محیط کاری وجود ندارند:

- فایل APK هرگز در گیت کامیت نشده (طبق `.gitignore` مسیر `google_drive/`
  و درخت‌های `analysis/java_src*/` عمداً خارج از گیت نگه داشته می‌شدند).
- نسخه‌ی موجود فقط روی Google Drive شماست
  (id: `1Y9Kdb-bnVCcLZR0JLxCAzhB_Fxm4AcI7`، ۵۵٬۲۷۲٬۲۱۱ بایت برای نسخه ۲٫۷٫۲٫۰۶
  و id: `1EhCEOiWE6EgjTNqWlnfAQkHpVfhGdAeU`، ۵۰٬۶۹٬۲۸۰۷ بایت برای نسخه ۲٫۷٫۱٫۷۱).
- دانلود مستقیم از Drive در این سندباکس ممکن نیست (شبکه فقط به
  github.com / pypi.org / npmjs.org دسترسی دارد) و مسیر کانکتور هم
  توان انتقال ۵۵ مگابایت باینری را ندارد.

پس دو کار انجام شد: (۱) هرچه از APK پیش‌تر **بدون تغییر** بیرون کشیده
بودیم و هنوز موجود است در این بسته جمع شد، و (۲) یک **کیت بازتولید کامل**
نوشته و تست شد که با یک دستور، تمام سورس را از خودِ APK می‌سازد.

## محتویات

| مسیر | توضیح | وضعیت |
|---|---|---|
| `apk_assets/` | استخراج بایت‌به‌بایت پوشه‌ی `assets/` از APK v2 (۱۳ مگابایت: تصاویر، `img_index.json`) | as-generated، کامل |
| `res_decoded/` | نقشه‌های منبع نسخه ۱: `id_to_name.json`, `file_to_name.json`, `res_files.json`, `strings_by_locale.json`, `idmap.json` | as-generated |
| `res_decoded_v2/` | نقشه‌های منبع نسخه ۲: `idmap.json`, `named.json` | as-generated |
| `analysis_out/` | خروجی‌های تحلیلی: `api_contract.txt`, `app_classes.txt`, `classes.txt`, `v2_new_literals.txt`, `v2_changed_classes.txt`, `v2_strings_diff.txt`, diff کامل v1↔v2 و `v2_decompile.log` | as-generated |
| `scripts/` | همان اسکریپت‌های اصلی مهندسی معکوس (`decompile.py`, `dad_all_v2.py`, `strings_diff.py`, `assets_check.py`, `res_strings.py`) + کیت جدید (`full_decompile.py`, `full_res_decode.py`, `rebuild_apk_source.sh`) | ابزار |
| `REVERSE_ENGINEERING_REPORT.md` | گزارش کامل مهندسی معکوس API و پروتکل (برای مرور توسط AI دیگر) | گزارش |
| `HANDOFF_REPORT.md` | گزارش تحویل کار: معماری پورت ویندوزی، تصمیم‌ها، باگ‌های رفع‌شده | گزارش |

`analysis_out/v2_decompile.log` در انتهای خود دارد:
`TOTAL ok=1298 fail=0` — یعنی در اجرای میدانی، هر ۱۲۹۸ کلاس
`com.dexin.wanchuan.*` از همه‌ی `classes*.dex` با موفقیت decompile شد.
خودِ آن ۱۲۹۸ فایل `.java` در درخت `analysis/java_src_v2/` بود که طبق
قرارداد `.gitignore` خارج از گیت نگه داشته می‌شد و در بازنشانی محیط از
بین رفت؛ ولی **دقیقاً با همان روش، قابل بازتولید است** (پایین‌تر).

## بازتولید سورس کامل از APK (یک دستور)

فقط به خودِ فایل APK نیاز است:

```bash
pip install androguard==4.1.4
bash analysis/rebuild_apk_source.sh /path/to/iptv3_2.7.2.06PARDIK_SMART_IPTV.apk
```

خروجی: یک zip با
- `raw/` — محتویات خام APK، بایت‌به‌بایت، به‌همراه `_PROVENANCE.txt`
  (sha256 و اندازه‌ی فایل مبدأ، برای اثبات عدم دخل و تصرف)،
- `java_all/` — **هر کلاسِ هر dex**، decompile کامل با DAD،
  بدون هیچ فیلتر یا ویرایش (`_FAILS.tsv` هم لیست خطاها)،
- `res_xml/` — همه‌ی `AndroidManifest.xml` و `res/**/*.xml` باینری،
  به متن خوانا تبدیل‌شده،
- به‌علاوه همین بسته‌ی فعلی برای ارجاع متقابل.

اگر فقط کلاس‌های خود برنامه را بخواهید (نه کتابخانه‌های شخص ثالث):

```bash
python3 analysis/full_decompile.py /path/to/apk analysis/java_src_full com.dexin.wanchuan
```

`full_decompile.py` با androguard 4.x سازگار است (مسیر import مربوط به
`Analysis` با fallback نوشته شده) و برای هر کلاس یک فایل
`<package.Class>.java` می‌سازد.

## نکته‌ی مهم درباره‌ی «بدون دخل و تصرف»

کد حاصل از decompiler (DAD) همیشه **بازنویسی ماشینی** از بایت‌کد است، نه
سورس اصلی نویسنده: نام متغیرهای محلی از بین رفته (`v0`, `p1`, …)،
کامنت و قالب‌بندی اصلی وجود ندارد. این ماهیت خودِ ابزار است و ما
هیچ تغییری در خروجی نمی‌دهیم. آنچه **دقیق و بدون ابهام** است:
`raw/` (بایت‌های APK)، `AndroidManifest.xml` و XMLهای منبع، `assets/`،
رشته‌ها، نام کلاس‌ها و امضای متدها.
