<p align="center">
  <a href="README.md">🇬🇧 English</a> • <b>🇷🇺 Русский</b> • <a href="README.uk.md">🇺🇦 Українська</a>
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

## Обзор

**Svitlo Monitor Bot** — асинхронный Telegram-бот для мониторинга графиков отключений электроэнергии в Украине по регионам и очередям. Бот отправляет персонализированные уведомления в личные чаты, группы и каналы, поддерживает гибридное объединение источников и failover между API, собирает 7-дневную аналитику и включает систему тикетов и админ-панель.

## Основные возможности

### Для пользователей
- **Гибкие таймеры и живые уведомления**:
  - **До отключения (`notify_before`)**: настраиваемые напоминания за `5`, `10`, `15`, `30` или `60` минут до гарантированного или возможного («серая зона») отключения, либо отключение (`0`).
  - **До включения (`notify_return_before`)**: отдельный таймер за `5`, `10`, `15`, `30` или `60` минут до возврата света.
  - **Момент включения (`notify_return`)**: уведомление по графику с подсказкой времени следующего отключения.
  - **Изменения графика и экстренные отключения (`notify_changes`)**: мгновенная рассылка при изменении графика на сегодня/завтра и при введении экстренных отключений в регионе.
- **Утренняя сводка (06:00)**: ежедневный график в `06:00` (с защитой от спама, если вчера и сегодня 0 часов отключений).
- **Режимы отображения**: «Когда света НЕТ» (`blackout`) или «Когда свет ЕСТЬ» (`light`).
- **Аналитика за 7 дней**: сохраняет статистику в `daily_stats` и выводит сводку за последнюю неделю.

### Для групп и каналов
- **Быстрое подключение**: `/addtogroup` формирует ссылки для добавления бота в группу или канал; `/setup` задаёт область и очередь (с постраничным выбором).
- **Управление настройками**: таймеры, типы уведомлений и режим отображения настраиваются через `/group_settings` в группе или через deep link (`?start=c<id>` и меню `Мої канали/групи`) для каналов.

### Надёжность данных и администрирование
- **Гибридное слияние и Dual-API Failover**: объединяет `PRIMARY_API_URL` (DTEK Proxy) и `BACKUP_API_URL`, переключается на резерв после `FAILOVER_TIMEOUT`, проверяет восстановление каждые `RECOVERY_CHECK_INTERVAL` и кэширует данные в `api_cache.json` (TTL в памяти 60 сек).
- **Защита от дублей и заглушек**: отбрасывает пустые заглушки на завтра и 100% копии сегодняшнего графика на завтра (`sanitize_tomorrow_schedules`).
- **Опциональный парсер сайта HOE**: парсит `HOE_SITE_URL` через `BeautifulSoup` (`lxml`) для Хмельницкой области (`Хмельницька`) с переключателем в админ-панели.
- **Админ-панель и тикеты поддержки**: статистика пользователей/групп, общая рассылка, двусторонние тикеты поддержки, управление источниками (`/api_status`) и задача автобэкапа в `03:00` (если `DB_NAME` указывает на локальный файл).

## Команды и меню

| Команда / кнопка | Где работает | Назначение |
| :--- | :--- | :--- |
| `/start` | ЛС | Выбор области/очереди или deep-link переход (`settings`, `c<id>`) |
| `/grafik` | ЛС / Группа | Показывает график на сегодня для пользователя или группы |
| `/addtogroup` | ЛС | Генерирует кнопки для добавления бота в группу или канал |
| `/setup` | Админ группы | Настраивает область и очередь для текущей группы |
| `/group_settings` | Админ группы | Меню таймеров, уведомлений и вида графика для группы |
| `/admin` | Админ бота | Админ-панель (рассылка, тикеты, пользователи, группы, источники) |
| `/api_status` | Админ бота | Состояние API failover, счётчики сбоев и экстренные регионы |

## Стек технологий

- **Язык**: Python 3.11+ / 3.12 (`Dockerfile` использует `python:3.12-slim`)
- **Telegram-фреймворк**: `aiogram` 3.x
- **HTTP и парсинг**: `aiohttp`, `beautifulsoup4`, `lxml`
- **База данных**: MySQL через `aiomysql` (с SQLite-совместимым адаптером запросов в `database.py`)
- **Планировщик**: нативные фоновые задачи `asyncio` (`check_updates`, `check_alerts`, `auto_backup`)
- **Конфигурация и безопасность**: `python-dotenv`, `cryptography`
- **Контейнеризация и CI/CD**: Docker, Docker Compose, деплой по SSH через GitHub Actions

## Установка, настройка и запуск

### 1. Настройка переменных окружения

Скопируйте [`.env.example`](.env.example) в `.env` и заполните переменные (см. [`config.py`](config.py) и [`database.py`](database.py)):

| Переменная | Обязательна | По умолчанию | Описание |
| :--- | :---: | :--- | :--- |
| `BOT_TOKEN` | Да | — | Токен Telegram-бота от `@BotFather` |
| `ADMIN_IDS` | Да | — | ID администраторов через запятую |
| `PRIMARY_API_URL` | Да | — | URL основного JSON-API (формат DTEK Proxy) |
| `BACKUP_API_URL` | Да | — | URL резервного JSON-API |
| `HOE_SITE_URL` | Нет | `None` | URL страницы Хмельницкоблэнерго для HTML-парсинга |
| `UPDATE_INTERVAL` | Да | — | Интервал опроса обновлений в секундах (например, `900`) |
| `FAILOVER_TIMEOUT` | Да | — | Секунд простоя основного API до переключения на резерв (например, `7200`) |
| `RECOVERY_CHECK_INTERVAL` | Да | — | Интервал проверки восстановления основного API в секундах (например, `86400`) |
| `DB_HOST` | Нет | `127.0.0.1` | Хост MySQL |
| `DB_PORT` | Нет | `3306` | Порт MySQL |
| `DB_USER` | Нет | `svitlo` | Пользователь MySQL |
| `DB_PASS` | Да (prod) | *(задайте в `.env`)* | Пароль MySQL (обязательно переопределите в `.env`) |
| `DB_NAME` | Да | `svitlo_bot` | Имя базы данных MySQL |

> **Примечание по БД**: перед запуском разверните MySQL и создайте таблицы (`users`, `daily_stats`, `system_config`, `support_tickets`, `support_messages`, `group_subscriptions`). Также обратите внимание, что `requirements.txt` содержит неполный список пакетов, а полный набор зависимостей (`aiogram`, `aiohttp`, `beautifulsoup4`, `lxml`, `python-dotenv`, `aiomysql`, `cryptography`) указан в [`Dockerfile`](Dockerfile).

### 2. Запуск через Docker Compose (рекомендуется)

```bash
docker network create bots-net
docker compose up -d --build
```

### 3. Локальный запуск

```bash
python -m venv venv
# Windows: venv\Scripts\activate
# Linux/macOS: source venv/bin/activate
pip install aiogram aiohttp beautifulsoup4 lxml python-dotenv aiomysql cryptography
python main.py
```

## Структура проекта

```text
SvitloMonitorBot/
├── .github/workflows/
│   └── deploy.yml        # Автодеплой по SSH при пуше в main
├── api_utils.py          # Гибридный API-клиент, failover, парсер HOE и форматирование
├── config.py             # Загрузка конфигурации из .env
├── database.py           # Асинхронный пул MySQL и адаптер SQL-запросов
├── handlers.py           # Команды бота, настройка групп/каналов, меню и админ-панель
├── main.py               # Точка входа: поллинг и фоновые задачи
├── scheduler.py          # Проверка обновлений, таймеры, утренняя сводка и автобэкап
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── LICENSE
└── NOTICE
```

## Лицензия и атрибуция

Проект распространяется по лицензии **Apache License, Version 2.0** — подробности в файлах [LICENSE](LICENSE) и [NOTICE](NOTICE).

Оригинальный автор — **mriamys**: [https://github.com/mriamys/SvitloMonitorBot](https://github.com/mriamys/SvitloMonitorBot).

Если вы используете или дорабатываете проект, сделайте **Fork** на GitHub, сохраните файл [NOTICE](NOTICE) и укажите ссылку на оригинальный репозиторий.
