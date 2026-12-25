# config.py
import os
from dotenv import load_dotenv

# Завантажуємо змінні з .env
load_dotenv()

# Токен від BotFather
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Адміністратори бота (через кому)
admin_ids_raw = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = [int(i.strip()) for i in admin_ids_raw.split(",") if i.strip().isdigit()]

# === API ДЖЕРЕЛА ===
PRIMARY_API_URL = os.getenv("PRIMARY_API_URL", "").strip()
BACKUP_API_URL = os.getenv("BACKUP_API_URL", "").strip()
HOE_CHANNEL_URL = os.getenv("HOE_CHANNEL_URL", "https://t.me/s/khmelnytskoblenergo").strip()
HOE_POLL_INTERVAL = int(os.getenv("HOE_POLL_INTERVAL", "60"))

# === GEMINI AI (автоперемикання ключів і моделей) ===
gemini_keys_raw = os.getenv("GEMINI_KEYS", "")
GEMINI_KEYS = [k.strip() for k in gemini_keys_raw.split(",") if k.strip()]

DEFAULT_GEMINI_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-latest",
    "gemini-2.5-flash",
]
gemini_models_raw = os.getenv("GEMINI_MODELS", "")
GEMINI_MODELS = (
    [m.strip() for m in gemini_models_raw.split(",") if m.strip()]
    if gemini_models_raw.strip()
    else DEFAULT_GEMINI_MODELS
)

# === FAILOVER ===
FAILOVER_TIMEOUT = int(os.getenv("FAILOVER_TIMEOUT", "7200"))
RECOVERY_CHECK_INTERVAL = int(os.getenv("RECOVERY_CHECK_INTERVAL", "86400"))

# База даних
DB_NAME = os.getenv("DB_NAME", "svitlo_bot")

# Інтервал оновлення (секунди)
UPDATE_INTERVAL = int(os.getenv("UPDATE_INTERVAL", "900"))


def validate_config():
    """Fail-fast перевірка критичних змінних оточення при старті."""
    missing = []
    if not BOT_TOKEN:
        missing.append("BOT_TOKEN")
    if not ADMIN_IDS:
        missing.append("ADMIN_IDS")
    if not os.getenv("DB_PASS"):
        missing.append("DB_PASS")
    if missing:
        raise RuntimeError(
            f"Відсутні обов'язкові змінні середовища у .env: {', '.join(missing)}"
        )
