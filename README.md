<p align="center">
  <b>🇬🇧 English</b> • <a href="README.uk.md">🇺🇦 Українська</a>
</p>

<h1 align="center">Svitlo Monitor Bot ⚡💡</h1>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12" />
  <img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?style=for-the-badge&logo=telegram&logoColor=white" alt="aiogram 3.x" />
  <img src="https://img.shields.io/badge/MySQL-aiomysql-4479A1?style=for-the-badge&logo=mysql&logoColor=white" alt="MySQL aiomysql" />
  <img src="https://img.shields.io/badge/Gemini-AI%20Rotator-8E75B2?style=for-the-badge&logo=google&logoColor=white" alt="Gemini AI" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker Compose" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache--2.0-blue?style=for-the-badge" alt="Apache-2.0 License" /></a>
</p>

## Overview

**Svitlo Monitor Bot** is an asynchronous Telegram bot for monitoring Ukrainian power outage schedules across regions and queues. It delivers personalized alerts to private chats, groups, and channels with dual-API failover, 60-second Khmelnytskyoblenergo (HOE) Telegram channel monitoring powered by Gemini AI, an AI-assisted Ukrainian support desk, nightly MySQL `.sql.gz` backups, and an integrated multi-admin panel.

## Features

### For Users
- **Flexible Pre-Alerts & Live Notifications**:
  - **Before Outage (`notify_before`)**: Configurable reminders `5`, `10`, `15`, `30`, or `60` minutes before a confirmed or possible ("grey zone") outage, or disabled (`0`).
  - **Before Power Return (`notify_return_before`)**: Separate configurable reminder `5`, `10`, `15`, `30`, or `60` minutes before scheduled restoration.
  - **Moment-of-Return Alert (`notify_return`)**: Notification when power returns, showing the next upcoming outage.
  - **Schedule Change & Emergency Alerts (`notify_changes`)**: Instant updates when today's (future intervals) or tomorrow's schedule changes, plus emergency outage alerts per region.
- **Morning Summary (`06:00`)**: Daily schedule digest at `06:00` (with anti-spam skip when both yesterday and today have 0 outage hours).
- **Display Modes**: Choose between **Blackout mode** (outage intervals) and **Light mode** (hours with electricity).
- **Automatic Queue Sync**: Detects when an oblenergo renumbers queues in the API and automatically prompts affected users with an inline queue picker.
- **Persistent Reply Keyboard**: `is_persistent=True` keeps the bottom menu pinned across Android, iOS, and Desktop.

### For Groups & Channels
- **Quick Setup**: `/addtogroup` generates invite links; `/setup` configures region and queue (with paginated queue picker).
- **Per-Chat Settings**: Configure timers, alert toggles (including `notify_morning`), and display modes via `/group_settings` in groups or via private deep links (`Мої канали/групи`) for channels.

### Data Resilience, AI & Administration
- **Hybrid Dual-API Failover**: Parallel `PRIMARY_API_URL` + `BACKUP_API_URL` fetching under a single-flight `asyncio.Lock` (Backup only supplies regions absent from Primary), atomic JSON caching (`api_cache.json` + slim `khm_3_2.json`), and shared `aiohttp.ClientSession`.
- **Anti-Duplicate & Past-Interval Protection**: Strips empty tomorrow placeholders and 100% duplicated today-to-tomorrow schedules (`sanitize_tomorrow_schedules`), and preserves already-passed morning outage intervals during afternoon updates.
- **60s HOE Telegram Channel Monitor (`hoe_channel.py`)**: Polls `HOE_CHANNEL_URL`, parses full updates (`replace`), additive updates (`add`), cancellations (`remove`), and emergency alerts (`emergency`) using `GeminiRotator` (automatic key & model failover via `x-goog-api-key` + `systemInstruction`) with deterministic regex fallback, converting schedules to standard 48-slot API dicts.
- **AI Support Assistant (`support_ai.py`)**: Classifies incoming support tickets in Ukrainian; answers power/schedule/queue-lookup questions automatically using verified official oblenergo links (`OBLENERGO_INFO`) with URL allowlist validation and per-user rate limiting, while escalating technical/bot issues to admins.
- **Multi-Admin Panel & Nightly MySQL Backups**: Supports multiple `ADMIN_IDS`, background broadcasts with `TelegramRetryAfter` handling, two-way support tickets with user location context, source/AI toggles (`/api_status`), and automated `03:00` `.sql.gz` MySQL dumps via `aiomysql`.

## Commands & Menus

| Command / Button | Scope | Description |
| :--- | :--- | :--- |
| `/start` | Private | Onboarding, region/queue selection, or deep-link settings (`settings`, `c<id>`) |
| `/grafik` | Private / Group | Shows today's schedule for the user or configured group |
| `/addtogroup` | Private | Generates invite buttons for adding the bot to groups or channels |
| `/setup` | Group Admin | Configures region and queue for the current group |
| `/group_settings` | Group Admin | Opens notification timers, toggles, and display mode for the group |
| `/admin` | Bot Admin | Opens the admin panel (broadcast, tickets, stats, groups, API/AI controls) |
| `/api_status` | Bot Admin | Shows active API source, failover metrics, and Gemini AI rotator status |

## Tech Stack

- **Language**: Python 3.12 (`Dockerfile` uses `python:3.12-slim`)
- **Telegram Framework**: `aiogram` 3.x
- **HTTP & HTML Parsing**: `aiohttp`, `beautifulsoup4`
- **AI**: Google Gemini API (`GeminiRotator` with automatic key/model failover)
- **Database**: Native async MySQL via `aiomysql`
- **Scheduling**: `asyncio` background tasks (`broadcast_worker`, `check_updates`, `check_alerts`, `watch_hoe_channel`, `auto_backup`)
- **Containerization & CI/CD**: Docker, Docker Compose, GitHub Actions SSH deploy

## Setup & Deployment

Copy [`.env.example`](.env.example) to `.env` and fill in the required variables (`BOT_TOKEN`, `ADMIN_IDS`, `DB_HOST/PORT/USER/PASS/NAME`, `PRIMARY_API_URL`, `BACKUP_API_URL`, `HOE_CHANNEL_URL`, `GEMINI_KEYS`).

```bash
docker network create bots-net
docker compose up -d --build
```

## Project Structure

```text
SvitloMonitorBot/
├── .github/workflows/
│   └── deploy.yml        # Automated SSH deploy on push to main
├── api_utils.py          # Shared HTTP session, hybrid API client, anti-dup & formatter
├── config.py             # Environment configuration & fail-fast validation
├── database.py           # Native async MySQL pool, schema init & .sql.gz backup
├── handlers.py           # Bot commands, group/channel setup, settings & admin panel
├── hoe_channel.py        # 60s HOE Telegram channel parser & Gemini key/model rotator
├── main.py               # Entry point with graceful shutdown
├── scheduler.py          # Update polling, queue worker, alerts, HOE watcher & backups
├── support_ai.py         # Ukrainian AI support assistant & verified oblenergo directory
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
