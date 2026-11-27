<p align="center">
  <a href="README.md">🇬🇧 English</a> • <a href="README.ru.md">🇷🇺 Русский</a> • <b>🇺🇦 Українська</b>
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

## Огляд

**Svitlo Monitor Bot** — асинхронний Telegram-бот для моніторингу графіків відключень електроенергії в Україні за регіонами та чергами. Бот надсилає персоналізовані сповіщення в особисті чати, групи й канали, підтримує гібридне злиття джерел і failover між API, веде 7-денну аналітику відключень та має вбудовану систему тікетів і адмін-панель.

## Основні можливості

### Для користувачів
- **Гнучкі таймери та живі сповіщення**:
  - **До відключення (`notify_before`)**: нагадування за `5`, `10`, `15`, `30` або `60` хвилин до гарантованого або можливого («сіра зона») відключення, або вимкнено (`0`).
  - **До включення (`notify_return_before`)**: окремий таймер за `5`, `10`, `15`, `30` або `60` хвилин до відновлення електропостачання.
  - **У момент включення (`notify_return`)**: сповіщення за графіком із підказкою часу наступного відключення.
  - **Зміни графіка та екстрені відключення (`notify_changes`)**: миттєва розсилка при оновленні графіка на сьогодні/завтра та при запровадженні екстрених відключень у регіоні.
- **Ранкове зведення (06:00)**: щоденний графік о `06:00` (із захистом від спаму, якщо вчора й сьогодні 0 годин відключень).
- **Режими відображення**: «Коли світла НЕМАЄ» (`blackout`) або «Коли світло Є» (`light`).
- **Аналітика за 7 днів**: зберігає статистику у `daily_stats` і показує зведення за останній тиждень.

### Для груп і каналів
- **Швидке підключення**: `/addtogroup` створює посилання для додавання бота в групу чи канал; `/setup` налаштовує область і чергу (з посторінковим вибором).
- **Керування налаштуваннями**: таймери, типи сповіщень і вигляд графіка налаштовуються через `/group_settings` у групі або через deep link (`?start=c<id>` і меню `Мої канали/групи`) для каналів.

### Надійність даних та адміністрування
- **Гібридне злиття та Dual-API Failover**: об'єднує `PRIMARY_API_URL` (DTEK Proxy) і `BACKUP_API_URL`, перемикається на резерв після `FAILOVER_TIMEOUT`, перевіряє відновлення кожні `RECOVERY_CHECK_INTERVAL` і кешує дані в `api_cache.json` (TTL у пам'яті 60 сек).
- **Захист від дублів і заглушок**: відкидає порожні заглушки на завтра та 100% копії сьогоднішнього графіка на завтра (`sanitize_tomorrow_schedules`).
- **Опційний парсер сайту HOE**: парсить `HOE_SITE_URL` через `BeautifulSoup` (`lxml`) для Хмельницької області (`Хмельницька`) з перемикачем в адмін-панелі.
- **Адмін-панель і тікети підтримки**: статистика користувачів/груп, масова розсилка, двосторонні тікети підтримки, керування джерелами (`/api_status`) та задача автобекапу о `03:00` (якщо `DB_NAME` вказує на локальний файл).

## Команди та меню

| Команда / кнопка | Де працює | Призначення |
| :--- | :--- | :--- |
| `/start` | ПП | Вибір області/черги або deep-link перехід (`settings`, `c<id>`) |
| `/grafik` | ПП / Група | Показує графік на сьогодні для користувача чи групи |
| `/addtogroup` | ПП | Генерує кнопки для додавання бота в групу або канал |
| `/setup` | Адмін групи | Налаштовує область і чергу для поточної групи |
| `/group_settings` | Адмін групи | Меню таймерів, сповіщень і вигляду графіка для групи |
| `/admin` | Адмін бота | Адмін-панель (розсилка, тікети, користувачі, групи, джерела) |
| `/api_status` | Адмін бота | Стан API failover, лічильники збоїв і екстрені регіони |

## Стек технологій

- **Мова**: Python 3.11+ / 3.12 (`Dockerfile` використовує `python:3.12-slim`)
- **Telegram-фреймворк**: `aiogram` 3.x
- **HTTP і парсинг**: `aiohttp`, `beautifulsoup4`, `lxml`
- **База даних**: MySQL через `aiomysql` (із SQLite-сумісним адаптером запитів у `database.py`)
- **Планувальник**: нативні фонові задачі `asyncio` (`check_updates`, `check_alerts`, `auto_backup`)
- **Конфігурація та безпека**: `python-dotenv`, `cryptography`
- **Контейнеризація та CI/CD**: Docker, Docker Compose, деплой через SSH у GitHub Actions

## Встановлення, налаштування та запуск

### 1. Налаштування змінних середовища

Скопіюйте [`.env.example`](.env.example) у `.env` і заповніть змінні (див. [`config.py`](config.py) та [`database.py`](database.py)):

| Змінна | Обов'язкова | За замовчуванням | Опис |
| :--- | :---: | :--- | :--- |
| `BOT_TOKEN` | Так | — | Токен Telegram-бота від `@BotFather` |
| `ADMIN_IDS` | Так | — | ID адміністраторів через кому |
| `PRIMARY_API_URL` | Так | — | URL основного JSON-API (формат DTEK Proxy) |
| `BACKUP_API_URL` | Так | — | URL резервного JSON-API |
| `HOE_SITE_URL` | Ні | `None` | URL сторінки Хмельницькобленерго для HTML-парсингу |
| `UPDATE_INTERVAL` | Так | — | Інтервал перевірки оновлень у секундах (наприклад, `900`) |
| `FAILOVER_TIMEOUT` | Так | — | Секунд простою основного API до перемикання на резерв (наприклад, `7200`) |
| `RECOVERY_CHECK_INTERVAL` | Так | — | Інтервал перевірки відновлення основного API в секундах (наприклад, `86400`) |
| `DB_HOST` | Ні | `127.0.0.1` | Хост MySQL |
| `DB_PORT` | Ні | `3306` | Порт MySQL |
| `DB_USER` | Ні | `svitlo` | Користувач MySQL |
| `DB_PASS` | Так (prod) | *(задайте в `.env`)* | Пароль MySQL (обов'язково перевизначте в `.env`) |
| `DB_NAME` | Так | `svitlo_bot` | Назва бази даних MySQL |

> **Примітка щодо БД**: перед запуском розгорніть MySQL і створіть таблиці (`users`, `daily_stats`, `system_config`, `support_tickets`, `support_messages`, `group_subscriptions`). Також зверніть увагу, що `requirements.txt` містить скорочений список пакетів, а повний набір залежностей (`aiogram`, `aiohttp`, `beautifulsoup4`, `lxml`, `python-dotenv`, `aiomysql`, `cryptography`) встановлено в [`Dockerfile`](Dockerfile).

### 2. Запуск через Docker Compose (рекомендовано)

```bash
docker network create bots-net
docker compose up -d --build
```

### 3. Локальний запуск

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install aiogram aiohttp beautifulsoup4 lxml python-dotenv aiomysql cryptography
python main.py
```

## Структура проєкту

```text
SvitloMonitorBot/
├── .github/workflows/
│   └── deploy.yml        # Автодеплой через SSH під час push у main
├── api_utils.py          # Гібридний API-клієнт, failover, парсер HOE та форматування
├── config.py             # Завантаження конфігурації з .env
├── database.py           # Асинхронний пул MySQL та адаптер SQL-запитів
├── handlers.py           # Команди бота, налаштування груп/каналів, меню та адмін-панель
├── main.py               # Точка входу: полінг і фонові задачі
├── scheduler.py          # Перевірка оновлень, таймери, ранкове зведення та автобекап
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── LICENSE
└── NOTICE
```

## Ліцензія та атрибуція

Проєкт розповсюджується за ліцензією **Apache License, Version 2.0** — деталі у файлах [LICENSE](LICENSE) та [NOTICE](NOTICE).

Оригінальний автор — **mriamys**: [https://github.com/mriamys/SvitloMonitorBot](https://github.com/mriamys/SvitloMonitorBot).

Якщо ви використовуєте чи доопрацьовуєте проєкт, зробіть **Fork** на GitHub, збережіть файл [NOTICE](NOTICE) та посилання на оригінальний репозиторій.
