<p align="center">
  <a href="README.md">🇬🇧 English</a> • <b>🇺🇦 Українська</b>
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

## Огляд

**Svitlo Monitor Bot** — асинхронний Telegram-бот для моніторингу графіків відключень електроенергії в Україні по областях і чергах. Підтримує персональні сповіщення в особистих чатах, групах і каналах, відмовостійкий Dual-API failover, швидкий моніторинг Telegram-каналу Хмельницькобленерго (кожні 60 сек) через Gemini AI, ІІ-помічника служби підтримки українською мовою, щоденні MySQL-бекапи у `.sql.gz` та мульти-адмін панель.

## Основні можливості

### Для користувачів
- **Гнучкі таймери та живі сповіщення**:
  - **До відключення (`notify_before`)**: нагадування за `5`, `10`, `15`, `30` або `60` хв до планового чи можливого («сіра зона») відключення.
  - **До включення (`notify_return_before`)**: окремий таймер за `5`, `10`, `15`, `30` або `60` хв до повернення світла.
  - **У момент включення (`notify_return`)**: сповіщення про повернення світла із зазначенням наступного відключення.
  - **Зміни графіку та екстрені відключення (`notify_changes`)**: миттєва розсилка при зміні майбутніх інтервалів на сьогодні або на завтра та при ГАВ/екстрених відключеннях.
- **Ранкове зведення (`06:00`)**: щоденний графік о `06:00` (із захистом від спаму, якщо вчора й сьогодні 0 годин відключень).
- **Режими відображення**: «Коли світла НЕМАЄ» (`blackout`) або «Коли світло Є» (`light`).
- **Автосинхронізація черг**: якщо обленерго змінює нумерацію черг в API, бот автоматично попереджає користувача та надсилає меню вибору нової черги.
- **Закріплена клавіатура**: `is_persistent=True` утримує нижнє меню на Android, iOS та Desktop.

### Для груп і каналів
- **Швидке підключення**: `/addtogroup` створює кнопки додавання бота; `/setup` налаштовує область і чергу (з пагінацією).
- **Гнучкі налаштування**: таймери, типи сповіщень (включно з `notify_morning`) і вигляд графіку через `/group_settings` у групах або «Мої канали/групи» в особистих для каналів.

### Надійність даних, ІІ та адміністрування
- **Гібридний Dual-API Failover**: паралельний запит `PRIMARY_API_URL` + `BACKUP_API_URL` під єдиним `asyncio.Lock` (Backup добирає лише області, відсутні в Primary), атомарний запис кешів (`api_cache.json` + легкий `khm_3_2.json`), спільна `aiohttp.ClientSession`.
- **Захист від дублів і минулих годин**: відкидає порожні заглушки та 100% дублікати «сьогодні → завтра» (`sanitize_tomorrow_schedules`), зберігає вже завершені ранкові інтервали при денних оновленнях.
- **Моніторинг ТГ-каналу ХОЕ кожні 60с (`hoe_channel.py`)**: розбирає повні графіки (`replace`), додаткові години (`add`), скасування (`remove`) та ГАВ (`emergency`) через `GeminiRotator` (автоперемикання ключів і моделей через `x-goog-api-key` + `systemInstruction`) із резервним regex-парсером та конвертацією у 48-слотовий формат API.
- **ІІ-підтримка (`support_ai.py`)**: класифікує звернення українською мовою — автоматично відповідає на питання про світло/графіки/черги з перевіреними посиланнями обленерго (`OBLENERGO_INFO`), URL-валідацією та rate-limit, а технічні питання передає адмінам.
- **Мульти-адмін панель і нічні бекапи MySQL**: підтримка кількох `ADMIN_IDS`, фонова розсилка з обробкою `TelegramRetryAfter`, тікети підтримки з локацією користувача, керування джерелами та ІІ (`/api_status`), щоденний бекап MySQL у `.sql.gz` о `03:00`.

## Команди та меню

| Команда | Де працює | Опис |
| :--- | :--- | :--- |
| `/start` | Особисті | Старт, вибір області/черги або deep-link налаштування (`settings`, `c<id>`) |
| `/grafik` | Особисті / Група | Графік на сьогодні для користувача або групи |
| `/addtogroup` | Особисті | Кнопки для додавання бота в групу чи канал |
| `/setup` | Адмін групи | Налаштування області й черги для групи |
| `/group_settings` | Адмін групи | Таймери, сповіщення та вигляд графіку для групи |
| `/admin` | Адмін бота | Панель адміністратора (розсилка, тікети, статистика, групи, джерела) |
| `/api_status` | Адмін бота | Стан API failover та статус Gemini AI ротатора |

## Запуск і деплой

Скопіюйте [`.env.example`](.env.example) у `.env` та заповніть змінні (`BOT_TOKEN`, `ADMIN_IDS`, `DB_HOST/PORT/USER/PASS/NAME`, `PRIMARY_API_URL`, `BACKUP_API_URL`, `HOE_CHANNEL_URL`, `GEMINI_KEYS`).

```bash
docker network create bots-net
docker compose up -d --build
```

## Структура проєкту

```text
SvitloMonitorBot/
├── .github/workflows/
│   └── deploy.yml        # Автоматичний SSH-деплой при push у main
├── api_utils.py          # Спільна HTTP-сесія, гібридний API-клієнт, антидубль і форматування
├── config.py             # Конфігурація змінних середовища та fail-fast перевірка
├── database.py           # Нативний асинхронний пул MySQL, DDL і .sql.gz бекап
├── handlers.py           # Команди, налаштування груп/каналів, підтримка та адмін-панель
├── hoe_channel.py        # 60с моніторинг ТГ-каналу ХОЕ та автоперемикач Gemini
├── main.py               # Точка входу з коректним graceful shutdown
├── scheduler.py          # Планувальник, черга розсилок, таймери, ХОЕ-вотчер та бекапи
├── support_ai.py         # Українськомовний ІІ-помічник підтримки та довідник обленерго
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── LICENSE
└── NOTICE
```

## Ліцензія

Проєкт розповсюджується за ліцензією **Apache License, Version 2.0** — див. [LICENSE](LICENSE) та [NOTICE](NOTICE).

Оригінальний автор — **mriamys**: [https://github.com/mriamys/SvitloMonitorBot](https://github.com/mriamys/SvitloMonitorBot).
