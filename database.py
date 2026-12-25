# database.py — Нативний асинхронний MySQL бекенд (aiomysql) без витоків курсорів
import asyncio
import gzip
import os
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import aiomysql
from dotenv import load_dotenv

load_dotenv()

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_USER = os.getenv("DB_USER", "svitlo")
DB_PASS = os.getenv("DB_PASS")
DB_NAME = os.getenv("DB_NAME", "svitlo_bot")
DB_PORT = int(os.getenv("DB_PORT", "3306"))

_pool: Optional[aiomysql.Pool] = None
_pool_lock = asyncio.Lock()

# Резервне сховище режимів (для адмінів або юзерів, яких ще немає в таблиці users)
_transient_modes: Dict[int, str] = {}


async def get_pool() -> aiomysql.Pool:
    """Потокобезпечна ініціалізація пулу MySQL з asyncio.Lock."""
    global _pool
    if _pool is not None:
        return _pool
    async with _pool_lock:
        if _pool is None:
            if not DB_PASS:
                raise RuntimeError("DB_PASS не задано у змінних середовища (.env)")
            _pool = await aiomysql.create_pool(
                host=DB_HOST,
                port=DB_PORT,
                user=DB_USER,
                password=DB_PASS,
                db=DB_NAME,
                charset="utf8mb4",
                autocommit=True,
                minsize=2,
                maxsize=20,
            )
    return _pool


async def close_pool():
    """Коректно закриває пул MySQL при зупинці бота."""
    global _pool
    async with _pool_lock:
        if _pool is not None:
            _pool.close()
            await _pool.wait_closed()
            _pool = None


async def _execute(query: str, params: Optional[tuple] = None) -> Tuple[int, int]:
    """Виконує запис у MySQL із гарантованим закриттям курсора. Повертає (rowcount, lastrowid)."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            return cur.rowcount, cur.lastrowid


async def _fetch_one(query: str, params: Optional[tuple] = None) -> Optional[tuple]:
    """Виконує SELECT і повертає один рядок із гарантованим закриттям курсора."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            return await cur.fetchone()


async def _fetch_all(query: str, params: Optional[tuple] = None) -> list:
    """Виконує SELECT і повертає всі рядки із гарантованим закриттям курсора."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute(query, params)
            return list(await cur.fetchall())


async def init_db():
    """Ініціалізує пул та гарантує наявність базових таблиць (ідемпотентно)."""
    await get_pool()
    ddl_statements = [
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id BIGINT PRIMARY KEY,
            region VARCHAR(128),
            queue VARCHAR(32),
            notify_before INT DEFAULT 5,
            notify_return_before INT DEFAULT 0,
            notify_outage TINYINT DEFAULT 1,
            notify_return TINYINT DEFAULT 1,
            notify_changes TINYINT DEFAULT 1,
            display_mode VARCHAR(32) DEFAULT 'blackout',
            mode VARCHAR(64) DEFAULT 'normal',
            is_active TINYINT DEFAULT 1
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS daily_stats (
            `date` VARCHAR(16) NOT NULL,
            region VARCHAR(128) NOT NULL,
            queue VARCHAR(32) NOT NULL,
            off_hours DOUBLE DEFAULT 0,
            PRIMARY KEY (`date`, region, queue)
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS system_config (
            `key` VARCHAR(128) PRIMARY KEY,
            value LONGTEXT
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS support_tickets (
            ticket_id INT AUTO_INCREMENT PRIMARY KEY,
            user_id BIGINT NOT NULL,
            username VARCHAR(128),
            status VARCHAR(32) DEFAULT 'unread',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_message_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS support_messages (
            message_id INT AUTO_INCREMENT PRIMARY KEY,
            ticket_id INT NOT NULL,
            from_user VARCHAR(32) NOT NULL,
            message_text TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_ticket_id (ticket_id)
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """,
        """
        CREATE TABLE IF NOT EXISTS group_subscriptions (
            chat_id BIGINT PRIMARY KEY,
            chat_title VARCHAR(255),
            chat_type VARCHAR(32),
            region VARCHAR(128),
            queue VARCHAR(32),
            added_by BIGINT,
            display_mode VARCHAR(32) DEFAULT 'blackout',
            notify_outage TINYINT DEFAULT 1,
            notify_return TINYINT DEFAULT 1,
            notify_changes TINYINT DEFAULT 1,
            notify_morning TINYINT DEFAULT 1,
            notify_before INT DEFAULT 5,
            notify_return_before INT DEFAULT 0
        ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci
        """,
    ]
    for ddl in ddl_statements:
        await _execute(ddl)


# ========== КОРИСТУВАЧІ ==========


async def save_user(user_id: int, region: str, queue: str):
    """Зберігає або оновлює вибір користувача."""
    await _execute(
        """
        INSERT INTO users (user_id, region, queue, is_active)
        VALUES (%s, %s, %s, 1)
        ON DUPLICATE KEY UPDATE region=VALUES(region), queue=VALUES(queue), is_active=1
        """,
        (user_id, region, queue),
    )


async def get_user(user_id: int) -> Optional[tuple]:
    """Повертає регіон і чергу користувача."""
    return await _fetch_one(
        "SELECT region, queue FROM users WHERE user_id = %s", (user_id,)
    )


async def get_user_settings(user_id: int) -> dict:
    """Отримує всі налаштування користувача."""
    defaults = {
        "notify_before": 5,
        "notify_return_before": 0,
        "notify_outage": 1,
        "notify_return": 1,
        "notify_changes": 1,
        "display_mode": "blackout",
    }
    try:
        row = await _fetch_one(
            """
            SELECT notify_before, notify_outage, notify_return, notify_changes, display_mode, notify_return_before
            FROM users WHERE user_id = %s
            """,
            (user_id,),
        )
        if row:
            return {
                "notify_before": row[0] if row[0] is not None else 5,
                "notify_outage": row[1] if row[1] is not None else 1,
                "notify_return": row[2] if row[2] is not None else 1,
                "notify_changes": row[3] if row[3] is not None else 1,
                "display_mode": row[4] if row[4] is not None else "blackout",
                "notify_return_before": (
                    row[5] if (len(row) > 5 and row[5] is not None) else 0
                ),
            }
    except Exception as e:
        print(f"⚠️ [DB] get_user_settings({user_id}) error: {e}")
    return defaults


async def update_user_setting(user_id: int, key: str, value: Any):
    """Оновлює конкретне налаштування користувача."""
    allowed_keys = {
        "notify_before",
        "notify_return_before",
        "notify_outage",
        "notify_return",
        "notify_changes",
        "display_mode",
    }
    if key not in allowed_keys:
        return
    await _execute(f"UPDATE users SET `{key}` = %s WHERE user_id = %s", (value, user_id))


async def delete_user(user_id: int):
    """Видаляє користувача з бази даних (відписка)."""
    _transient_modes.pop(user_id, None)
    await _execute("DELETE FROM users WHERE user_id = %s", (user_id,))


async def set_user_mode(user_id: int, mode: str):
    """Встановлює режим користувача (підтримує і тих, кого ще немає в таблиці users)."""
    _transient_modes[user_id] = mode
    rowcount, _ = await _execute(
        "UPDATE users SET mode = %s WHERE user_id = %s", (mode, user_id)
    )
    if rowcount > 0 and mode == "normal":
        _transient_modes.pop(user_id, None)


async def get_user_mode(user_id: int) -> str:
    """Отримує режим користувача."""
    if user_id in _transient_modes:
        return _transient_modes[user_id]
    row = await _fetch_one("SELECT mode FROM users WHERE user_id = %s", (user_id,))
    return (row[0] if row and row[0] else "normal")


async def get_users_count() -> int:
    row = await _fetch_one("SELECT COUNT(*) FROM users")
    return row[0] if row else 0


async def get_active_users_count() -> int:
    row = await _fetch_one(
        "SELECT COUNT(*) FROM users WHERE is_active = 1 OR is_active IS NULL"
    )
    return row[0] if row else 0


async def mark_user_active(user_id: int):
    await _execute("UPDATE users SET is_active = 1 WHERE user_id = %s", (user_id,))


async def mark_user_inactive(user_id: int):
    await _execute("UPDATE users SET is_active = 0 WHERE user_id = %s", (user_id,))


async def get_all_users_for_broadcast() -> list:
    """Отримує всіх активних користувачів для розсилки."""
    return await _fetch_all(
        "SELECT DISTINCT user_id FROM users WHERE is_active = 1 OR is_active IS NULL"
    )


# ========== ПІДПИСКИ ТА СТАТИСТИКА ==========


async def save_stats(region: str, queue: str, date_str: str, off_hours: float):
    """Записує статистику за день."""
    await _execute(
        """
        INSERT INTO daily_stats (`date`, region, queue, off_hours)
        VALUES (%s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE off_hours=VALUES(off_hours)
        """,
        (date_str, region, queue, off_hours),
    )


async def get_stats_data(region: str, queue: str) -> list:
    """Отримує статистику за останні 7 днів."""
    rows = await _fetch_all(
        """
        SELECT `date`, off_hours
        FROM daily_stats
        WHERE region = %s AND queue = %s
        ORDER BY `date` DESC
        LIMIT 7
        """,
        (region, queue),
    )
    return list(reversed(rows))


async def cleanup_old_stats():
    """Видаляє статистику старше 7 днів."""
    cutoff_date = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    await _execute("DELETE FROM daily_stats WHERE `date` < %s", (cutoff_date,))


async def get_off_hours_for_date(region: str, queue: str, date_str: str) -> Optional[float]:
    row = await _fetch_one(
        "SELECT off_hours FROM daily_stats WHERE region = %s AND queue = %s AND `date` = %s",
        (region, queue, date_str),
    )
    return row[0] if row else None


async def get_all_subs() -> list:
    """Отримує список всіх унікальних підписок (регіон + черга) серед користувачів та груп/каналів."""
    return await _fetch_all(
        "SELECT DISTINCT region, queue FROM users "
        "UNION "
        "SELECT DISTINCT region, queue FROM group_subscriptions"
    )


async def get_users_by_queue(region: str, queue: str) -> list:
    """Отримує ID активних користувачів конкретної черги."""
    return await _fetch_all(
        "SELECT user_id FROM users WHERE region = %s AND queue = %s AND (is_active = 1 OR is_active IS NULL)",
        (region, queue),
    )


async def get_users_with_settings_by_queue(region: str, queue: str) -> List[Tuple[int, dict]]:
    """Отримує активних користувачів черги разом із налаштуваннями одним запитом (без N+1)."""
    rows = await _fetch_all(
        """
        SELECT user_id, notify_before, notify_outage, notify_return, notify_changes, display_mode, notify_return_before
        FROM users
        WHERE region = %s AND queue = %s AND (is_active = 1 OR is_active IS NULL)
        """,
        (region, queue),
    )
    result = []
    for row in rows:
        result.append(
            (
                row[0],
                {
                    "notify_before": row[1] if row[1] is not None else 5,
                    "notify_outage": row[2] if row[2] is not None else 1,
                    "notify_return": row[3] if row[3] is not None else 1,
                    "notify_changes": row[4] if row[4] is not None else 1,
                    "display_mode": row[5] if row[5] is not None else "blackout",
                    "notify_return_before": (
                        row[6] if (len(row) > 6 and row[6] is not None) else 0
                    ),
                },
            )
        )
    return result


# ========== СИСТЕМНА КОНФІГУРАЦІЯ ==========


async def set_system_config(key: str, value: Any):
    await _execute(
        "INSERT INTO system_config (`key`, value) VALUES (%s, %s) ON DUPLICATE KEY UPDATE value=VALUES(value)",
        (key, str(value)),
    )


async def get_system_config(key: str, default=None):
    row = await _fetch_one(
        "SELECT value FROM system_config WHERE `key` = %s", (key,)
    )
    return row[0] if row else default


# ========== СИСТЕМА ПІДТРИМКИ ==========


async def create_or_get_ticket(user_id: int, username: str) -> int:
    """Створює новий тікет або повертає існуючий відкритий тікет."""
    row = await _fetch_one(
        "SELECT ticket_id FROM support_tickets WHERE user_id = %s AND status != 'closed' ORDER BY last_message_at DESC LIMIT 1",
        (user_id,),
    )
    if row:
        return row[0]
    _, last_id = await _execute(
        "INSERT INTO support_tickets (user_id, username, status) VALUES (%s, %s, 'unread')",
        (user_id, username),
    )
    return last_id


async def save_support_message(ticket_id: int, from_user: str, message_text: str):
    await _execute(
        "INSERT INTO support_messages (ticket_id, from_user, message_text) VALUES (%s, %s, %s)",
        (ticket_id, from_user, message_text),
    )
    await _execute(
        "UPDATE support_tickets SET last_message_at = CURRENT_TIMESTAMP WHERE ticket_id = %s",
        (ticket_id,),
    )


async def get_unread_tickets() -> list:
    return await _fetch_all(
        """
        SELECT t.ticket_id, t.user_id, t.username, t.created_at, t.last_message_at,
               (SELECT COUNT(*) FROM support_messages WHERE ticket_id = t.ticket_id) AS msg_count
        FROM support_tickets t
        WHERE t.status = 'unread'
        ORDER BY t.last_message_at DESC
        """
    )


async def get_all_tickets() -> list:
    return await _fetch_all(
        """
        SELECT t.ticket_id, t.user_id, t.username, t.status, t.created_at, t.last_message_at,
               (SELECT COUNT(*) FROM support_messages WHERE ticket_id = t.ticket_id) AS msg_count
        FROM support_tickets t
        ORDER BY t.last_message_at DESC
        LIMIT 20
        """
    )


async def get_ticket_messages(ticket_id: int) -> list:
    return await _fetch_all(
        """
        SELECT from_user, message_text, created_at
        FROM support_messages
        WHERE ticket_id = %s
        ORDER BY created_at ASC
        """,
        (ticket_id,),
    )


async def mark_ticket_read(ticket_id: int):
    await _execute(
        "UPDATE support_tickets SET status = 'read' WHERE ticket_id = %s",
        (ticket_id,),
    )


async def close_ticket(ticket_id: int):
    await _execute(
        "UPDATE support_tickets SET status = 'closed' WHERE ticket_id = %s",
        (ticket_id,),
    )


async def reopen_ticket(ticket_id: int):
    await _execute(
        "UPDATE support_tickets SET status = 'unread', last_message_at = CURRENT_TIMESTAMP WHERE ticket_id = %s",
        (ticket_id,),
    )


async def get_ticket_info(ticket_id: int) -> Optional[tuple]:
    return await _fetch_one(
        "SELECT user_id, username, status FROM support_tickets WHERE ticket_id = %s",
        (ticket_id,),
    )


async def get_unread_count() -> int:
    row = await _fetch_one(
        "SELECT COUNT(*) FROM support_tickets WHERE status = 'unread'"
    )
    return row[0] if row else 0


async def delete_ticket(ticket_id: int):
    await _execute("DELETE FROM support_messages WHERE ticket_id = %s", (ticket_id,))
    await _execute("DELETE FROM support_tickets WHERE ticket_id = %s", (ticket_id,))


# ========== ГРУПИ ТА КАНАЛИ ==========


async def save_group_sub(
    chat_id: int, chat_title: str, chat_type: str, region: str, queue: str, added_by: int
):
    await _execute(
        """
        INSERT INTO group_subscriptions (chat_id, chat_title, chat_type, region, queue, added_by)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            chat_title=VALUES(chat_title),
            chat_type=VALUES(chat_type),
            region=VALUES(region),
            queue=VALUES(queue),
            added_by=VALUES(added_by)
        """,
        (chat_id, chat_title, chat_type, region, queue, added_by),
    )


async def get_group_sub(chat_id: int) -> Optional[tuple]:
    return await _fetch_one(
        "SELECT region, queue, display_mode, notify_outage, notify_return, notify_changes, notify_morning FROM group_subscriptions WHERE chat_id = %s",
        (chat_id,),
    )


async def delete_group_sub(chat_id: int):
    await _execute("DELETE FROM group_subscriptions WHERE chat_id = %s", (chat_id,))


async def get_all_group_subs() -> list:
    return await _fetch_all(
        "SELECT chat_id, chat_title, chat_type, region, queue FROM group_subscriptions"
    )


async def get_user_managed_groups(user_id: int) -> list:
    return await _fetch_all(
        "SELECT chat_id, chat_title, chat_type, region, queue FROM group_subscriptions WHERE added_by = %s",
        (user_id,),
    )


async def get_groups_by_queue(region: str, queue: str) -> list:
    return await _fetch_all(
        """
        SELECT chat_id, display_mode, notify_outage, notify_return, notify_changes, notify_morning, notify_before, notify_return_before
        FROM group_subscriptions
        WHERE region = %s AND queue = %s
        """,
        (region, queue),
    )


async def update_group_setting(chat_id: int, key: str, value: Any):
    allowed_keys = {
        "display_mode",
        "notify_outage",
        "notify_return",
        "notify_changes",
        "notify_morning",
        "notify_before",
        "notify_return_before",
    }
    if key not in allowed_keys:
        return
    await _execute(
        f"UPDATE group_subscriptions SET `{key}` = %s WHERE chat_id = %s",
        (value, chat_id),
    )


async def get_group_settings(chat_id: int) -> dict:
    defaults = {
        "display_mode": "blackout",
        "notify_outage": 1,
        "notify_return": 1,
        "notify_changes": 1,
        "notify_morning": 1,
        "notify_before": 5,
        "notify_return_before": 0,
    }
    try:
        row = await _fetch_one(
            """
            SELECT display_mode, notify_outage, notify_return, notify_changes, notify_morning, notify_before, notify_return_before
            FROM group_subscriptions WHERE chat_id = %s
            """,
            (chat_id,),
        )
        if row:
            return {
                "display_mode": row[0] or "blackout",
                "notify_outage": row[1] if row[1] is not None else 1,
                "notify_return": row[2] if row[2] is not None else 1,
                "notify_changes": row[3] if row[3] is not None else 1,
                "notify_morning": row[4] if row[4] is not None else 1,
                "notify_before": row[5] if len(row) > 5 and row[5] is not None else 5,
                "notify_return_before": (
                    row[6] if len(row) > 6 and row[6] is not None else 0
                ),
            }
    except Exception as e:
        print(f"⚠️ [DB] get_group_settings({chat_id}) error: {e}")
    return defaults


async def get_groups_count() -> int:
    row = await _fetch_one("SELECT COUNT(*) FROM group_subscriptions")
    return row[0] if row else 0


# ========== БЕКАП MYSQL (.sql.gz) ==========


def _write_gzip_sql(filepath: str, chunks: List[str]):
    with gzip.open(filepath, "wt", encoding="utf-8") as gz:
        for ch in chunks:
            gz.write(ch)


async def create_mysql_backup_gz(filepath: str) -> Tuple[str, int, int]:
    """Створює повний SQL-дамп усіх таблиць MySQL у .sql.gz без блокування event loop."""
    pool = await get_pool()
    chunks: List[str] = [
        f"-- SvitloMonitorBot MySQL backup ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})\n",
        "SET NAMES utf8mb4;\nSET FOREIGN_KEY_CHECKS=0;\n\n",
    ]
    table_count = 0
    total_rows = 0

    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SHOW TABLES")
            tables = [row[0] for row in await cur.fetchall()]
            table_count = len(tables)

            for table in tables:
                safe_t = table.replace("`", "``")
                await cur.execute(f"SHOW CREATE TABLE `{safe_t}`")
                create_row = await cur.fetchone()
                if create_row and len(create_row) >= 2:
                    chunks.append(f"DROP TABLE IF EXISTS `{safe_t}`;\n")
                    chunks.append(f"{create_row[1]};\n\n")

                await cur.execute(f"SELECT * FROM `{safe_t}`")
                while True:
                    batch = await cur.fetchmany(100)
                    if not batch:
                        break
                    total_rows += len(batch)
                    vals_sql = [
                        "(" + ", ".join(conn.escape(v) for v in row) + ")"
                        for row in batch
                    ]
                    chunks.append(
                        f"INSERT INTO `{safe_t}` VALUES\n" + ",\n".join(vals_sql) + ";\n"
                    )
                chunks.append("\n")

    chunks.append("SET FOREIGN_KEY_CHECKS=1;\n")
    await asyncio.to_thread(_write_gzip_sql, filepath, chunks)
    return filepath, table_count, total_rows
