# نقشه راه NetFallBack

## فاز ۰ — جداسازی موتور از انتقال (انجام شد)
- [x] اینترفیس `FetchEngine` + قرارداد `FetchResult` در `client/engine.py`
- [x] کارخانه `create_engine()` و رجیستری موتورها (قابل توسعه از UI)
- [x] اتصال `main.py` به کارخانه با آرگومان `--engine {github,local}`
- [x] انتشار با PR #1 (merge شده به main)
- [ ] انتقال تعریف `FetchResult` از `transport.py` به `engine.py` (بدون تغییر رفتار) — موکول به یک refactor جدا

## فاز ۱ — موتور محلی (انجام شد)
- [x] `LocalEngine` با Playwright محلی: ناوبری، رندر، ذخیره snapshot صفحه + capture منابع (css/js/img/font) و بازنویسی مسیرها برای رندر آفلاین
- [x] انتقال سشن (کوکی‌ها / localStorage / sessionStorage) با `SessionManager`
- [x] اکشن‌های SPA، تأخیر دلخواه، اسکرول خودکار، حالت form و ajax_fallback
- [x] دانلود فایل (رویداد download + تشخیص content-disposition) با همان قرارداد `FetchResult`
- [x] حالت CDP: اتصال به مرورگر بازِ کاربر (`config.local_cdp_url` یا متغیر محیطی `NTTM_CDP_URL`)
- [x] فیلدهای جدید config: `local_headless` و `local_cdp_url`

### نحوه استفاده
```bash
pip install playwright
python -m playwright install chromium
python main.py --engine local

# یا اتصال به مرورگر باز خودتان:
chrome --remote-debugging-port=9222
NTTM_CDP_URL=http://127.0.0.1:9222 python main.py --engine local
```

## فاز ۲ — یکپارچه‌سازی موتور با UI موجود (انجام شد)
> برنامه قبلی (پنل CustomTkinter) منسوخ شد: UI اصلی NetFallBack از قبل یک مرورگر گرافیکی کامل PyWebView است و به‌دلیل معماری فاز ۰ با موتور local هم کار می‌کند.
- [x] انتخابگر موتور (GitHub / Local) داخل مودال Settings بدون نیاز به فلگ CLI
- [x] فیلدهای تنظیمات موتور محلی (headless و CDP URL) در همان مودال
- [x] نشانگر موتور فعال (Engine Badge) در نوار وضعیت پایین + پیام‌های status موتور-آگاه
- [x] سوییچ موتور در لحظه (بدون ری‌استارت برنامه) از طریق `save_local_settings`
- [x] ذخیره موتور انتخابی در `config.json` (فیلد `engine`) — فلگ `--engine` همچنان override می‌کند
- [x] گارد امن متدهای Daemon برای موتورهایی که رانر دائمی ندارند

## فاز ۳ — پایداری مسیر گیت‌هاب (انجام شد)
### ۳-الف — لایه Stealth مشترک رانر (merge شده با PR)
- [x] ماژول `scripts/stealth_utils.mjs`: پروفایل مرورگر تصادفی و هم‌نسخه (UA مشتق از نسخه واقعی Chromium، ۶ رزولوشن دسکتاپ، ۴ اثر انگشت GPU، ۴ منطقه زمانی آمریکا، cores/deviceMemory تصادفی)
- [x] ماسک کامل init-script: حذف `navigator.webdriver`، شبیه‌سازی `window.chrome.*`، plugins/languages جعلی، پچ WebGL (37445/37446)، permissions.query، userAgentData، outerWidth/outerHeight — همه fail-safe
- [x] اتصال `remote_runner.mjs` و `daemon_runner.mjs` به لایه مشترک؛ حذف UA قدیمی `Chrome/124.0.0.0`
- [x] یکپارچگی UA در image sweeper (خروجی `profileUserAgent()`)

### ۳-ب — مدیریت هوشمند سهمیه و خطا (سمت کلاینت)
- [x] ماژول `client/gh_quota.py`: مترجم خطای گیت‌هاب به پیام فارسی اقدام‌پذیر (۴۰۱ توکن منقضی، ۴۰۳ تفکیک‌شده: ریست سهمیه API با ساعت دقیق / اتمام دقایق Billing / scope ناکافی، ۴۰۴ دسترسی مخزن، ۴۲۲ workflow غیرفعال، ۵xx)
- [x] `ActionsQuotaMonitor`: دقایق Billing (best-effort با scope user)، سهمیه API (`GET /rate_limit`)، وضعیت Daemon (اجرای امروز + زمان سپری‌شده/باقی‌مانده تا سقف ۵.۵ ساعت) با کش ۶۰ ثانیه‌ای و thread-safe
- [x] `transport.py`: جایگزینی پیام‌های خام `HTTP xxx` در آپلود/dispatch/daemon؛ خروج زودهنگام از حلقه poll هنگام اتمام سهمیه API (به‌جای تایم‌اوت بی‌فایده)
- [x] UI: چیپ وضعیت سهمیه در نوار وضعیت (رنگی: سبز/کهربایی/قرمز، کلیک = تازه‌سازی) + بخش «سهمیه GitHub Actions» در مودال تنظیمات + هشدار یک‌باره دقایق کم (<۱۰٪)
- [x] پیام‌های خطای toast فارسی‌سازی شد (`خطا: ...`)

## فاز ۴ — مدیریت چند-اکانت و توزیع بار (در حال شروع)
> هدف: عبور از سقف سهمیه یک اکانت با چرخش خودکار اکانت‌ها؛ هم‌افزا با مترجم خطا و مانیتور سهمیه فاز ۳-ب.
- [ ] لایه `AccountStore` در `client/config.py`: ذخیره چند اکانت (نام دلخواه، PAT، مخزن مقصد) و انتخاب اکانت فعال
- [ ] چرخش خودکار اکانت در `client/transport.py`: هنگام ۴۰۳/۴۲۹ (اتمام سهمیه API) یا اتمام دقایق Billing، جابه‌جایی به اکانت بعدی با اطلاع‌رسانی UI
- [ ] UI: بخش «مدیریت اکانت‌ها» در Settings (افزودن/ویرایش/حذف/انتخاب اکانت فعال)
- [ ] هماهنگی چیپ سهمیه و پیام‌های خطا با اکانت فعال (نمایش نام اکانت در چیپ)
- [ ] گارد امن Daemon هنگام سوییچ اکانت در حین اجرا

## ایده‌های بعدی (پس از فاز ۴)
پروکسی HTTP محلی، افزونه‌ی مرورگر، transportهای دیگر.
