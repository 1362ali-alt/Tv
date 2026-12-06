FIELD_DIAG — ابزارِ جمع‌آوریِ شواهدِ میدان (راند ۵۷، build 5ed0e6f)

نصب (۳۰ ثانیه):
۱) این دو فایل (FIELD_DIAG.bat و FIELD_DIAG.ps1) را داخلِ پوشهٔ
   PARDIK-SMART-IPTV کپی کنید (کنارِ PARDIK-SMART-IPTV.bat و STOP.bat).
۲) برنامه را با PARDIK-SMART-IPTV.bat اجرا کنید و شبکه ۳ HD را روی پخش بگذارید.
۳) روی FIELD_DIAG.bat دابل‌کلیک کنید.

چه اتفاقی می‌افتد:
حدودِ ۲٫۵ دقیقه صبر می‌کند (در همین مدت کانال در حالِ پخش و گیر کردن
باشد)، بعد یک فایلِ زیپ روی Desktop می‌سازد:
   FIELDDIAG-<timestamp>.zip
فقط همان یک فایل را برای ما بفرستید. پنجرهٔ سیاه را تا پایان نبندید.

میان‌بُرها (اختیاری — معمولاً لازم نیست):
   FIELD_DIAG.bat -Group 224.3.0.78:10078
   FIELD_DIAG.bat -WatchSecs 120
   FIELD_DIAG.bat -AB     (آزمونِ خاموش/روشنِ کلیدِ discard_corrupt با پرسش)
