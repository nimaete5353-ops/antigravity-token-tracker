<div align="center">

<img src="assets/logo.svg" alt="Antigravity Token Tracker Logo" width="84" height="84" />

# Antigravity Token Tracker

**Real-time, 100% local & exact token usage analytics for Google Antigravity**  
**ردیاب دقیق، محلی و لحظه‌ای مصرف توکن برای گوگل آنتی‌گریویتی**

[![License: MIT](https://img.shields.io/badge/License-MIT-0A84FF.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-30D158.svg)](#requirements)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero-BF5AF2.svg)](#)

[English](#-english) • [فارسی](#-فارسی)

<br />

<img src="assets/screenshot.png" alt="Antigravity Token Tracker Dashboard" width="100%" />

</div>

---

## 🇬🇧 English

**Antigravity Token Tracker** is a zero-dependency native plugin for **Google Antigravity** that reads exact token metrics (`input_tokens`, `cache_read_tokens`, `output_tokens`, `model`, `tool_calls`, and `invoke_subagent` calls) directly from Antigravity's local `transcript.jsonl` logs—with **zero estimation** and **100% privacy** (all data stays on your machine).

### Key Features

- **Automatic Background Sync (`Stop` Hook)**: Incrementally indexes every conversation turn into a local SQLite database (`usage.db`) without double-counting, plus generates `summary.json` and `report.md`.
- **Dual Interface (In-App MCP App + Standalone Web UI)**:
  - Open directly inside Antigravity from the **left sidebar** or **side pane (`+`)** without spending extra tokens.
  - Or run the lightweight local web server at `http://127.0.0.1:4747`.
- **Per-Project & Child Chats Breakdown**: Groups token usage by actual project directory (expandable accordion showing every chat inside each project), plus an **All Chats** view.
- **Rich Visual Analytics**:
  - **KPI Bento Cards**: Total tokens (Input / Cache / Output + Cache Hit %), Last 7 Days vs. Previous Week delta %, Today's usage, Active Days & Streak, Projects/Chats/Models, and Subagents/Tool Calls.
  - **Smooth Daily Trend Curve** with daily average line and peak callout.
  - **Model Distribution Donut & Graphical Table** (click any model to filter the entire dashboard).
  - **6-Month Activity Heatmap Calendar** with month & weekday labels.
  - **24-Hour Peak Usage Chart**.
- **One-Click Exports**: Export high-DPI **PNG** image report, vector **PDF** print report, **CSV** (global or per-project), **Markdown**, and **JSON**.
- **Clean Frosted Glass UI**: Dark & Light themes, Bilingual **English / Persian (RTL)** toggle, Duotone SVG icons, zero external CDN dependencies.

### Installation

#### Option 1: Install via Antigravity CLI (`agy`)
```bash
git clone https://github.com/nimaete5353-ops/antigravity-token-tracker.git
agy plugin install ./antigravity-token-tracker
```

#### Option 2: Manual Local Install
```bash
git clone https://github.com/nimaete5353-ops/antigravity-token-tracker.git ~/.gemini/config/plugins/token-tracker
```

Antigravity discovers the plugin automatically—no external `pip` or `npm` packages required!

### Usage

- **Inside Antigravity**: Click **Token Tracker** in the left sidebar or the `+` side-pane menu, or ask the agent: *"Show my token usage by model and project"*.
- **Standalone Web Dashboard**:
  ```bash
  python3 ~/.gemini/config/plugins/token-tracker/scripts/web_server.py --port 4747
  ```
  Then open `http://127.0.0.1:4747` in your browser.

### Requirements
- Python 3.9+ (uses only the Python standard library: `sqlite3`, `http.server`, `json`, `csv`).

---

<div dir="rtl">

## 🇮🇷 فارسی

**Antigravity Token Tracker** یک پلاگین اختصاصی و بدون هیچ وابستگی خارجی برای **گوگل آنتی‌گریویتی** است که مصرف **دقیق و واقعی** توکن‌ها (`input_tokens`، `cache_read_tokens`، `output_tokens`، نام مدل، تعداد اجرای ابزارها و تعداد ساب‌ایجنت‌ها) را مستقیماً از فایل لاگ محلی `transcript.jsonl` می‌خواند — بدون تخمین و کاملاً خصوصی روی سیستم خودتان.

### امکانات کلیدی

- **ثبت خودکار در پس‌زمینه (هوک `Stop`)**: در پایان هر نوبت به‌صورت خودکار و بدون شمارش تکراری، داده‌ها را در دیتابیس محلی SQLite (`usage.db`) و فایل‌های `summary.json` و `report.md` ذخیره می‌کند.
- **دو حالت نمایش (داشبورد داخلی MCP App + نسخه وب محلی)**:
  - قابل باز کردن مستقیم در **سایدبار** یا **پنل کناری (`+`)** آنتی‌گریویتی بدون مصرف توکن اضافه.
  - قابل اجرا به صورت مستقل در مرورگر روی آدرس `http://127.0.0.1:4747`.
- **تفکیک دقیق بر اساس پروژه و چت‌های زیرمجموعه**: نمایش مصرف هر پروژه به صورت مجزا با لیست بازشونده تمام چت‌های همان پروژه + نمای یکجای **«همه چت‌ها»**.
- **نمودارها و شاخص‌های تحلیلی**:
  - **کارت‌های KPI**: مصرف کل (ورودی / کش / خروجی + نرخ کش)، مقایسه **۷ روز اخیر در برابر هفته قبل**، مصرف امروز، روزهای فعال و استریک، تعداد پروژه‌ها/چت‌ها/مدل‌ها و تعداد ساب‌ایجنت‌ها.
  - **نمودار منحنی مصرف روزانه** همراه با خط میانگین روزانه و نقطه اوج.
  - **نمودار حلقه‌ای و جدول گرافیکی تفکیک مدل‌ها** (با قابلیت فیلتر کلیکی روی هر مدل).
  - **تقویم حرارتی ۶ ماه اخیر** با برچسب ماه‌ها و روزهای هفته.
  - **نمودار ساعات اوج مصرف ۲۴ ساعته**.
- **خروجی چندفرمتی**: خروجی **عکس PNG باکیفیت (Retina)**، **PDF**، **CSV** (کلی یا اختصاصی برای هر پروژه)، **Markdown** و **JSON**.
- **طراحی شیشه‌ای تمیز (بدون گرادینت)**: پشتیبانی از **تم تاریک و روشن**، دوزبانه **فارسی (RTL) و انگلیسی**، و آیکون‌های دو رنگ (Duotone SVG).

### نصب

#### روش ۱: نصب با CLI آنتی‌گریویتی (`agy`)
```bash
git clone https://github.com/nimaete5353-ops/antigravity-token-tracker.git
agy plugin install ./antigravity-token-tracker
```

#### روش ۲: نصب دستی مستقیم
```bash
git clone https://github.com/nimaete5353-ops/antigravity-token-tracker.git ~/.gemini/config/plugins/token-tracker
```

### نحوه استفاده
- **داخل آنتی‌گریویتی**: از منوی سایدبار یا پنل کناری (`+`) روی **Token Tracker** کلیک کنید، یا در چت بپرسید: *«مصرف توکنم رو به تفکیک مدل و پروژه نشون بده»*.
- **نسخه وب**:
  ```bash
  python3 ~/.gemini/config/plugins/token-tracker/scripts/web_server.py --port 4747
  ```
  سپس آدرس `http://127.0.0.1:4747` را در مرورگر باز کنید.

</div>

---

## License

MIT © 2026 Nima
