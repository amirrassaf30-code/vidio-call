
LOCAL WIFI CHAT
===============================

پیام‌رسان خصوصی با Python و Flask

قابلیت‌ها:
- ثبت‌نام با کد ۱۰ رقمی یکتا
- ورود و خروج حساب
- گفتگوهای خصوصی دونفره
- ارسال پیام متنی
- ارسال و دریافت فایل
- رابط کاربری فارسی
- اجرای محلی روی ویندوز
- امکان استقرار روی Render

ساختار فایل‌ها:

Local_WiFi_Chat/
    static/
        index.html
    app.py
    README_FA.txt
    render.yaml
    requirements.txt
    start_local.bat

اجرای ویندوز:
1. Python را نصب کنید.
2. روی start_local.bat دوبار کلیک کنید.
3. مرورگر را باز کنید.
4. آدرس زیر را وارد کنید:

http://127.0.0.1:8765

اجرای Render:
1. پروژه را به GitHub ارسال کنید.
2. در Render یک Web Service ایجاد کنید.
3. مخزن GitHub را انتخاب کنید.
4. Build Command:

pip install -r requirements.txt

5. Start Command:

gunicorn --workers 1 --threads 8 --timeout 120 app:app

6. متغیرهای محیطی را تنظیم کنید:

CONNECT_SECRET
COOKIE_SECURE=1

نکات:
- کد ده رقمی حساب را محرمانه نگه دارید.
- اطلاعات دیتابیس و فایل‌ها باید روی فضای ذخیره‌سازی پایدار باشند.
- فایل‌های کاربران در پوشه uploads ذخیره می‌شوند.
- این پروژه تماس تصویری ندارد.
