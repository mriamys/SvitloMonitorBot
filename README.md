<p align="center">
  <b>🇬🇧 English</b> • <a href="README.ru.md">🇷🇺 Русский</a> • <a href="README.uk.md">🇺🇦 Українська</a>
</p>

<h1 align="center">Svitlo Monitor Bot ⚡💡</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white" alt="aiogram 3.x" />
  <img src="https://img.shields.io/badge/MySQL-aiomysql-4479A1?style=for-the-badge&logo=mysql&logoColor=white" alt="MySQL aiomysql" />
  <img src="https://img.shields.io/badge/aiohttp-Async%20HTTP-2C5BB4?style=for-the-badge" alt="aiohttp" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker Compose" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-blue?style=for-the-badge" alt="Apache-2.0 License" /></a>
</p>

## Overview

**Svitlo Monitor Bot** is an asynchronous Telegram bot for monitoring Ukrainian power outage schedules across regions and queues, delivering personalized alerts to private chats, groups, and channels with multi-source API failover, hybrid schedule merging, 7-day outage analytics, and an integrated support/admin panel.

## Features

### For Users
- **Flexible Pre-Alerts & Live Notifications**:
  - **Before Outage (`notify_before`)**: Configurable reminders `5`, `10`, `15`, `30`, or `60` minutes before a confirmed or possible ("grey zone") outage, or disabled (`0`).
  - **Before Power Return (`notify_return_before`)**: Separate configurable reminder `5`, `10`, `15`, `30`, or `60` minutes before scheduled restoration.
  - **Moment-of-Return Alert (`notify_return`)**: Notification when power is scheduled to return, including the next upcoming outage time.
  - **Schedule Change & Emergency Alerts (`notify_changes`)**: Instant updates when today's or tomorrow's schedule changes, plus emergency outage alerts per region.
- **Morning Summary (06:00)**: Daily schedule digest sent at `06:00` (with anti-spam skip when both yesterday and today have 0 outage hours).
- **Display Modes**: Choose between **Blackout mode** (highlights outage intervals) and **Light mode** (highlights hours with electricity).
- **7-Day Analytics**: Tracks daily outage hours in `daily_stats` and displays a 7-day summary.

### For Groups & Channels
- **Quick Setup**: `/addtogroup` generates deep links to add the bot to groups or channels; `/setup` configures region and queue (with paginated queue picker).
- **Group & Channel Management**: Configure per-chat timers, alert toggles, and display modes via `/group_settings` in groups or via private deep links (`?start=c<id>` and `Мої канали/групи`) for channels.

### Data Resilience & Administration
- **Hybrid API Merging & Dual-API Failover**: Combines `PRIMARY_API_URL` (DTEK Proxy) with `BACKUP_API_URL`, automatically fails over after `FAILOVER_TIMEOUT`, checks primary recovery every `RECOVERY_CHECK_INTERVAL`, and caches data locally in `api_cache.json` (60s memory TTL).
- **Anti-Duplicate & Stub Protection**: Filters out empty tomorrow placeholders and 100% duplicated today-to-tomorrow schedules (`sanitize_tomorrow_schedules`).
- **Optional HOE HTML Parser**: Scrapes `HOE_SITE_URL` using `BeautifulSoup` (`lxml`) for Khmelnytskyi region (`Хмельницька`), toggleable at runtime from the admin panel.
- **Admin Panel & Support Tickets**: Built-in user/group counters, global broadcast, two-way support ticket system, data source control (`/api_status`), and daily `03:00` database file backup (when `DB_NAME` points to a local file).

## Commands & Menus

| Command / Button | Scope | Description |
| :--- | :--- | :--- |
| `/start` | Private | Onboarding, region/queue selection, or deep-link settings (`settings`, `c<id>`) |
| `/grafik` | Private / Group | Shows today's schedule for the user or configured group |
| `/addtogroup` | Private | Generates invite buttons for adding the bot to groups or channels |
| `/setup` | Group Admin | Configures region and queue for the current group |
| `/group_settings` | Group Admin | Opens notification timers, toggles, and display mode for the group |
| `/admin` | Bot Admin | Opens the admin panel (broadcast, tickets, stats, groups, API controls) |
| `/api_status` | Bot Admin | Shows active API source, switch count, failure counters, and emergency regions |

## Tech Stack

- **Language**: Python 3.11+ / 3.12 (`Dockerfile` uses `python:3.12-slim`)
- **Telegram Framework**: `aiogram` 3.x
- **HTTP & Scraping**: `aiohttp`, `beautifulsoup4`, `lxml`
- **Database**: MySQL via `aiomysql` (with a SQLite-syntax compatibility layer in `database.py`)
- **Scheduling**: Native `asyncio` background tasks (`check_updates`, `check_alerts`, `auto_backup`)
- **Config & Security**: `python-dotenv`, `cryptography`
- **Containerization & CI/CD**: Docker, Docker Compose, GitHub Actions SSH deploy

## Setup, Environment & Deployment

### 1. Configure Environment Variables

Copy [`.env.example`](.env.example) to `.env` and configure all required variables (see [`config.py`](config.py) and [`database.py`](database.py)):

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `BOT_TOKEN` | Yes | — | Telegram bot token from `@BotFather` |
| `ADMIN_IDS` | Yes | — | Comma-separated Telegram admin user IDs |
| `PRIMARY_API_URL` | Yes | — | Primary schedule JSON endpoint (DTEK Proxy format) |
| `BACKUP_API_URL` | Yes | — | Backup schedule JSON endpoint |
| `HOE_SITE_URL` | No | `None` | Khmelnytskyoblenergo webpage URL for HTML parsing |
| `UPDATE_INTERVAL` | Yes | — | Schedule polling interval in seconds (e.g. `900`) |
| `FAILOVER_TIMEOUT` | Yes | — | Seconds before failing over to backup API (e.g. `7200`) |
| `RECOVERY_CHECK_INTERVAL` | Yes | — | Seconds between primary recovery checks while on backup (e.g. `86400`) |
| `DB_HOST` | No | `127.0.0.1` | MySQL host |
| `DB_PORT` | No | `3306` | MySQL port |
| `DB_USER` | No | `svitlo` | MySQL username |
| `DB_PASS` | Yes (prod) | *(set in `.env`)* | MySQL password (always override in `.env`) |
| `DB_NAME` | Yes | `svitlo_bot` | MySQL database name |

> **Database note**: Ensure your MySQL server is running and its schema (`users`, `daily_stats`, `system_config`, `support_tickets`, `support_messages`, `group_subscriptions`) is initialized before starting the bot. Also note that `requirements.txt` is minimal; `Dockerfile` installs the full dependency set (`aiogram`, `aiohttp`, `beautifulsoup4`, `lxml`, `python-dotenv`, `aiomysql`, `cryptography`).

### 2. Run with Docker Compose (Recommended)

```bash
docker network create bots-net
docker compose up -d --build
```

### 3. Run Locally

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install aiogram aiohttp beautifulsoup4 lxml python-dotenv aiomysql cryptography
python main.py
```

## Project Structure

```text
SvitloMonitorBot/
├── .github/workflows/
│   └── deploy.yml        # Automated SSH deploy on push to main
├── api_utils.py          # Hybrid API client, failover state, HOE scraper & message formatter
├── config.py             # Environment variable configuration
├── database.py           # Async MySQL pool & compatibility wrapper
├── handlers.py           # Bot commands, group/channel setup, user settings & admin panel
├── main.py               # Entry point launching polling and background tasks
├── scheduler.py          # Update polling, pre/post/morning alerts & backup loop
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── LICENSE
└── NOTICE
```

## License & Attribution

This project is licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

Originally created by **mriamys**: [https://github.com/mriamys/SvitloMonitorBot](https://github.com/mriamys/SvitloMonitorBot).

If you use or extend this bot, please **fork** it on GitHub, keep the [NOTICE](NOTICE) file intact, and link back to the original repository.
