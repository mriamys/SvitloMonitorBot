# api_utils.py — Гібридний API-клієнт, спільна HTTP-сесія, захист кешу та форматування
import asyncio
import copy
import json
import os
import tempfile
from datetime import datetime, timedelta
from typing import Optional

import aiohttp

import database as db
from config import (
    BACKUP_API_URL,
    FAILOVER_TIMEOUT,
    PRIMARY_API_URL,
    RECOVERY_CHECK_INTERVAL,
)

# === СПІЛЬНА HTTP-СЕСІЯ (перевикористання TCP/TLS з'єднань) ===
_http_session: Optional[aiohttp.ClientSession] = None
_http_session_lock = asyncio.Lock()


async def get_http_session() -> aiohttp.ClientSession:
    global _http_session
    if _http_session is not None and not _http_session.closed:
        return _http_session
    async with _http_session_lock:
        if _http_session is None or _http_session.closed:
            _http_session = aiohttp.ClientSession(
                headers={"User-Agent": "SvitloMonitorBot/2.0"}
            )
    return _http_session


async def close_http_session():
    global _http_session
    async with _http_session_lock:
        if _http_session is not None and not _http_session.closed:
            await _http_session.close()
        _http_session = None


# === СТАН FAILOVER СИСТЕМИ ===
api_state = {
    "active_source": "primary",
    "primary_down_since": None,
    "backup_down_since": None,
    "last_primary_check": None,
    "last_switch": None,
    "consecutive_primary_fails": 0,
    "consecutive_backup_fails": 0,
    "total_switches": 0,
    "last_emergency_regions": set(),
}

# === КЕШ ДАНИХ (Single-flight захист від Thundering Herd) ===
api_cache = {"data": None, "timestamp": None}
CACHE_TTL = 60  # Секунд
_fetch_lock = asyncio.Lock()

if os.path.exists("api_cache.json"):
    try:
        with open("api_cache.json", "r", encoding="utf-8") as f:
            api_cache["data"] = json.load(f)
            print("💾 Локальний кеш api_cache.json успішно завантажено при запуску!")
    except Exception as e:
        print(f"⚠️ Помилка завантаження кешу з файлу: {e}")


def _atomic_write_json(path: str, payload: dict, indent: Optional[int] = None):
    """Атомарний запис JSON через унікальний тимчасовий файл (захист від гонок)."""
    dir_name = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=dir_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=indent)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
        raise


def normalize_region_names(data: dict) -> dict:
    """Приводить назви регіонів до стандарту бота (для сумісності з базою)."""
    if not data or "regions" not in data:
        return data
    for region in data["regions"]:
        orig = region.get("name_ua", "")
        if orig.endswith(" область"):
            orig = orig.replace(" область", "").strip()
        region["name_ua"] = orig
    return data


async def fetch_primary_api() -> Optional[dict]:
    """Запит до основного DTEK Proxy API."""
    if not PRIMARY_API_URL:
        return None
    try:
        session = await get_http_session()
        async with session.get(
            PRIMARY_API_URL, timeout=aiohttp.ClientTimeout(total=15)
        ) as response:
            if response.status == 200:
                raw = await response.json()
                body_str = raw.get("body", "{}")
                data = json.loads(body_str) if isinstance(body_str, str) else body_str
                return normalize_region_names(data)
            print(f"⚠️ Primary API HTTP {response.status}")
    except asyncio.TimeoutError:
        print("⚠️ Primary API: Timeout")
    except json.JSONDecodeError as e:
        print(f"⚠️ Primary API JSON Error: {e}")
    except Exception as e:
        print(f"❌ Primary API Error: {e}")
    return None


async def fetch_backup_api() -> Optional[dict]:
    """Запит до резервного API (для областей, яких немає в Primary)."""
    if not BACKUP_API_URL:
        return None
    try:
        session = await get_http_session()
        async with session.get(
            BACKUP_API_URL, timeout=aiohttp.ClientTimeout(total=15)
        ) as response:
            if response.status == 200:
                return normalize_region_names(await response.json())
            print(f"⚠️ Backup API HTTP {response.status}")
    except asyncio.TimeoutError:
        print("⚠️ Backup API: Timeout")
    except Exception as e:
        print(f"❌ Backup API Error: {e}")
    return None


def _norm_day_schedule(day_sch):
    """Нормалізує розклад на один день для порівняння (status 2 та status 3)."""
    return (
        tuple(parse_intervals(day_sch, target_status=2)),
        tuple(parse_intervals(day_sch, target_status=3)),
    )


def sanitize_tomorrow_schedules(data, prev_data=None, source_name="api"):
    """Очищує фейкові/задубльовані графіки на завтра в рамках одного джерела."""
    if not data or not isinstance(data, dict) or "regions" not in data:
        return data

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    tomorrow_str = (now + timedelta(days=1)).strftime("%Y-%m-%d")

    prev_by_name = {}
    if isinstance(prev_data, dict) and "regions" in prev_data:
        for pr in prev_data.get("regions", []):
            if isinstance(pr, dict) and pr.get("name_ua"):
                prev_by_name[pr["name_ua"]] = pr

    for region in data.get("regions", []):
        if not isinstance(region, dict):
            continue
        sch = region.get("schedule")
        if not isinstance(sch, dict) or not sch:
            continue

        region_name = region.get("name_ua", "?")
        prev_sch = (prev_by_name.get(region_name) or {}).get("schedule")
        if not isinstance(prev_sch, dict):
            prev_sch = {}

        queues_with_tom = [
            q
            for q, qd in sch.items()
            if isinstance(qd, dict)
            and tomorrow_str in qd
            and qd[tomorrow_str] is not None
        ]
        if not queues_with_tom:
            continue

        # Перевірка A: заглушка на завтра (0 годин відключень у всіх чергах регіону)
        tom_queues_with_off = sum(
            1
            for q in queues_with_tom
            if calculate_off_hours(sch[q][tomorrow_str]) > 0
        )
        if tom_queues_with_off == 0:
            for qd in sch.values():
                if isinstance(qd, dict):
                    qd.pop(tomorrow_str, None)
            continue

        # Перевірка B: 100% дублікат сьогоднішнього графіка по всьому регіону
        compared = 0
        identical = 0
        compared_with_off = 0

        for q in queues_with_tom:
            ref_today = sch[q].get(today_str)
            if ref_today is None and isinstance(prev_sch.get(q), dict):
                ref_today = prev_sch[q].get(today_str)
            if ref_today is None:
                continue

            compared += 1
            if calculate_off_hours(sch[q][tomorrow_str]) > 0:
                compared_with_off += 1
            if _norm_day_schedule(sch[q][tomorrow_str]) == _norm_day_schedule(ref_today):
                identical += 1

        if compared >= 2 and compared_with_off >= 1 and identical == compared:
            print(
                f"⚠️ [anti-dup:{source_name}] {region_name}: графік на завтра ({tomorrow_str}) "
                f"100% співпадає з сьогоднішнім ({today_str}) по всіх {compared} чергах — відкидаємо!"
            )
            for qd in sch.values():
                if isinstance(qd, dict):
                    qd.pop(tomorrow_str, None)

    return data


def merge_api_data(primary: Optional[dict], backup: Optional[dict]) -> Optional[dict]:
    """Гібридне злиття: Primary (основні регіони) + Backup (тільки відсутні в Primary області)."""
    if not primary or "regions" not in primary:
        return backup
    if not backup or "regions" not in backup:
        return primary

    primary_names = {r["name_ua"] for r in primary["regions"]}
    for backup_region in backup["regions"]:
        name = backup_region.get("name_ua", "")
        if name not in primary_names and backup_region.get("schedule") is not None:
            primary["regions"].append(backup_region)

    if "date_today" not in primary and "date_today" in backup:
        primary["date_today"] = backup["date_today"]
    if "date_tomorrow" not in primary and "date_tomorrow" in backup:
        primary["date_tomorrow"] = backup["date_tomorrow"]

    return primary


def _apply_hoe_schedule_to_data(data: dict, hoe_sch: dict):
    """Накладає графік Хмельницької з каналу HOE (у 48-слотовому dict-форматі) поверх data."""
    target_region = None
    for region in data.get("regions", []):
        if region.get("name_ua") == "Хмельницька":
            target_region = region
            break
    if target_region is None:
        target_region = {"name_ua": "Хмельницька", "schedule": {}}
        data.setdefault("regions", []).append(target_region)
    r_sch = target_region.setdefault("schedule", {})
    for q, q_dates in hoe_sch.items():
        if not isinstance(q_dates, dict):
            continue
        q_target = r_sch.setdefault(q, {})
        for d_str, slot_dict in q_dates.items():
            q_target[d_str] = slot_dict


def _write_khm_3_2_cache_sync(data: dict):
    """Синхронний запис легкого (~1 КБ) JSON тільки для Хмельницької черги 3.2 (для ZTE)."""
    if not isinstance(data, dict):
        return
    khm = next(
        (r for r in data.get("regions", []) if r.get("name_ua") == "Хмельницька"),
        None,
    )
    if not khm or not isinstance(khm.get("schedule"), dict):
        return
    q32 = khm["schedule"].get("3.2")
    if not isinstance(q32, dict):
        return

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    tomorrow_str = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    filtered_q32 = {d: v for d, v in q32.items() if d in (today_str, tomorrow_str)}

    slim = {
        "date_today": today_str,
        "date_tomorrow": tomorrow_str,
        "updated_at": now.isoformat(timespec="seconds"),
        "regions": [
            {
                "name_ua": "Хмельницька",
                "emergency": bool(khm.get("emergency", False)),
                "schedule": {"3.2": filtered_q32},
            }
        ],
    }
    _atomic_write_json("khm_3_2.json", slim, indent=None)


def _persist_caches_sync(data: dict):
    _atomic_write_json("api_cache.json", data, indent=2)
    _write_khm_3_2_cache_sync(data)


async def sync_hoe_to_api_cache(hoe_sch_dict: dict):
    """Миттєво оновлює Хмельницьку в api_cache та на диску (для light-off та ZTE)."""
    if not hoe_sch_dict or not api_cache.get("data"):
        return
    async with _fetch_lock:
        try:
            _apply_hoe_schedule_to_data(api_cache["data"], hoe_sch_dict)
            snapshot = copy.deepcopy(api_cache["data"])
            await asyncio.to_thread(_persist_caches_sync, snapshot)
        except Exception as e:
            print(f"⚠️ Помилка синхронізації ХОЕ в api_cache.json: {e}")


async def fetch_api_data() -> Optional[dict]:
    """ГОЛОВНА ФУНКЦІЯ ОТРИМАННЯ ДАНИХ — Single-flight + паралельний гібридний запит + Failover."""
    global api_state, api_cache

    # Швидкий шлях без лока, якщо кеш свіжий
    now = datetime.now()
    if api_cache["timestamp"] is not None:
        if (now - api_cache["timestamp"]).total_seconds() < CACHE_TTL:
            return api_cache["data"]

    async with _fetch_lock:
        now = datetime.now()
        if api_cache["timestamp"] is not None:
            if (now - api_cache["timestamp"]).total_seconds() < CACHE_TTL:
                return api_cache["data"]

        prev_data = api_cache.get("data")
        primary_data = None
        backup_data = None

        if api_state["active_source"] == "primary":
            # Паралельний запит Primary + Backup (зменшує затримку вдвічі)
            primary_data, backup_data = await asyncio.gather(
                fetch_primary_api(), fetch_backup_api()
            )
            if primary_data:
                primary_data = sanitize_tomorrow_schedules(
                    primary_data, prev_data=prev_data, source_name="primary"
                )
                api_state["consecutive_primary_fails"] = 0
                api_state["primary_down_since"] = None
                if backup_data:
                    backup_data = sanitize_tomorrow_schedules(
                        backup_data, prev_data=prev_data, source_name="backup"
                    )
                    primary_data = merge_api_data(primary_data, backup_data)
                    api_state["consecutive_backup_fails"] = 0
                    api_state["backup_down_since"] = None
            else:
                api_state["consecutive_primary_fails"] += 1
                if api_state["primary_down_since"] is None:
                    api_state["primary_down_since"] = now
                    print("⚠️ Основне API не відповідає. Початок відліку failover...")

                elapsed = (now - api_state["primary_down_since"]).total_seconds()
                if elapsed >= FAILOVER_TIMEOUT:
                    print(
                        f"🔄 FAILOVER: Перемикання на РЕЗЕРВНЕ API! (Основне не працює {elapsed/3600:.1f} год)"
                    )
                    api_state["active_source"] = "backup"
                    api_state["last_primary_check"] = now
                    api_state["last_switch"] = now
                    api_state["total_switches"] += 1

                if backup_data:
                    backup_data = sanitize_tomorrow_schedules(
                        backup_data, prev_data=prev_data, source_name="backup"
                    )
        else:
            should_check_primary = (
                api_state["last_primary_check"] is None
                or (now - api_state["last_primary_check"]).total_seconds()
                >= RECOVERY_CHECK_INTERVAL
            )

            if should_check_primary:
                print("🔍 Перевірка основного API (recovery check)...")
                primary_data, backup_data = await asyncio.gather(
                    fetch_primary_api(), fetch_backup_api()
                )
                api_state["last_primary_check"] = now
                if primary_data:
                    primary_data = sanitize_tomorrow_schedules(
                        primary_data, prev_data=prev_data, source_name="primary"
                    )
                    print("✅ Основне API відновлено! Повертаємось на PRIMARY.")
                    api_state["active_source"] = "primary"
                    api_state["primary_down_since"] = None
                    api_state["consecutive_primary_fails"] = 0
                    api_state["last_switch"] = now
                    api_state["total_switches"] += 1
            else:
                backup_data = await fetch_backup_api()

            if backup_data:
                backup_data = sanitize_tomorrow_schedules(
                    backup_data, prev_data=prev_data, source_name="backup"
                )
                api_state["consecutive_backup_fails"] = 0
                api_state["backup_down_since"] = None
            else:
                api_state["consecutive_backup_fails"] += 1
                if api_state["backup_down_since"] is None:
                    api_state["backup_down_since"] = now
                elapsed_backup = (now - api_state["backup_down_since"]).total_seconds()
                if elapsed_backup >= FAILOVER_TIMEOUT and primary_data is None:
                    print("🔄 FAILOVER: Резервне теж не працює 2+ год! Пробуємо основне...")
                    primary_data = await fetch_primary_api()
                    if primary_data:
                        primary_data = sanitize_tomorrow_schedules(
                            primary_data, prev_data=prev_data, source_name="primary"
                        )
                        api_state["active_source"] = "primary"
                        api_state["primary_down_since"] = None
                        api_state["backup_down_since"] = None
                        api_state["last_switch"] = now
                        api_state["total_switches"] += 1

            if primary_data and backup_data:
                backup_data = merge_api_data(primary_data, backup_data)

        data = primary_data or backup_data

        # Санітизація ДО накладання довіреного каналу ХОЕ
        if data:
            data = sanitize_tomorrow_schedules(
                data, prev_data=prev_data, source_name="merged"
            )

        # Обробка екстрених відключень (emergency)
        if data and "regions" in data:
            api_state["last_emergency_regions"] = {
                r["name_ua"] for r in data["regions"] if r.get("emergency", False)
            }

        # Інтеграція Telegram-каналу ХОЕ (пріоритет для Хмельницької)
        is_hoe_enabled = await db.get_system_config("hoe_site_enabled", "1")
        if is_hoe_enabled == "1":
            try:
                import hoe_channel

                hoe_sch = hoe_channel.get_cached_hoe_schedule()
                if not hoe_sch:
                    state = await hoe_channel.load_hoe_state()
                    raw_sch = state.get("schedule") if isinstance(state, dict) else None
                    hoe_sch = hoe_channel.schedule_map_to_api_dict(raw_sch)

                if hoe_sch:
                    if data:
                        _apply_hoe_schedule_to_data(data, hoe_sch)
                    elif prev_data:
                        # Якщо обидва API лежать — оновлюємо Хмельницьку поверх prev_data,
                        # не затираючи кеш інших областей!
                        data = copy.deepcopy(prev_data)
                        _apply_hoe_schedule_to_data(data, hoe_sch)
                    else:
                        data = {"regions": [{"name_ua": "Хмельницька", "schedule": hoe_sch}]}
            except Exception as e:
                print(f"⚠️ Помилка інтеграції каналу HOE: {e}")

        if data:
            api_cache["data"] = data
            api_cache["timestamp"] = now
            try:
                snapshot = copy.deepcopy(data)
                await asyncio.to_thread(_persist_caches_sync, snapshot)
            except Exception as e:
                print(f"⚠️ Помилка запису api_cache.json: {e}")
        else:
            api_cache["timestamp"] = now

        return api_cache["data"]


def get_api_status() -> dict:
    """Повертає поточний стан API для адмін-панелі."""
    state = api_state.copy()
    now = datetime.now()

    result = {
        "active_source": state["active_source"],
        "active_source_name": (
            "🟢 DTEK Proxy (Основне)"
            if state["active_source"] == "primary"
            else "🟡 Резервне API"
        ),
        "total_switches": state["total_switches"],
        "last_switch": (
            state["last_switch"].strftime("%d.%m %H:%M")
            if state["last_switch"]
            else "—"
        ),
        "primary_fails": state["consecutive_primary_fails"],
        "backup_fails": state["consecutive_backup_fails"],
        "emergency_regions": list(state.get("last_emergency_regions", [])),
    }

    if state["primary_down_since"]:
        elapsed = (now - state["primary_down_since"]).total_seconds()
        result["primary_downtime"] = f"{elapsed/60:.0f} хв"
    else:
        result["primary_downtime"] = "—"

    if state["active_source"] == "backup" and state["last_primary_check"]:
        elapsed = (now - state["last_primary_check"]).total_seconds()
        remaining = max(0, RECOVERY_CHECK_INTERVAL - elapsed)
        result["next_recovery_check"] = f"{remaining/3600:.1f} год"
    else:
        result["next_recovery_check"] = "—"

    return result


# === РОЗРАХУНОК ГОДИН ТА ФОРМАТУВАННЯ ===


def calculate_off_hours(schedule_data) -> float:
    """Рахує суму годин БЕЗ світла (статус 2)."""
    if not isinstance(schedule_data, dict):
        return 0.0
    count = sum(1 for k, v in schedule_data.items() if k != "24:00" and v == 2)
    return count * 0.5


def calculate_possible_hours(schedule_data) -> float:
    if not isinstance(schedule_data, dict):
        return 0.0
    count = sum(1 for k, v in schedule_data.items() if k != "24:00" and v == 3)
    return count * 0.5


def calculate_on_hours(schedule_data) -> float:
    """Рахує суму годин ЗІ світлом."""
    if not isinstance(schedule_data, dict):
        return 24.0
    off = calculate_off_hours(schedule_data)
    poss = calculate_possible_hours(schedule_data)
    return max(0.0, 24.0 - off - poss)


def parse_intervals(schedule_data, target_status=None, inverse=False):
    if not isinstance(schedule_data, dict):
        return []

    times = sorted(k for k in schedule_data.keys() if k != "24:00")
    intervals = []
    current_start = None
    in_interval = False

    for t in times:
        val = schedule_data.get(t)
        is_active = (val == 1) if inverse else (target_status is not None and val == target_status)

        if is_active and not in_interval:
            current_start = t
            in_interval = True
        elif not is_active and in_interval:
            if current_start:
                intervals.append((current_start, t))
            in_interval = False
            current_start = None

    if in_interval and current_start:
        intervals.append((current_start, "24:00"))
    return intervals


def format_message(
    schedule_json, queue_name, date_str, is_tomorrow=False, display_mode="blackout"
) -> str:
    dt = datetime.strptime(date_str, "%Y-%m-%d")
    days = {
        "Monday": "Понеділок",
        "Tuesday": "Вівторок",
        "Wednesday": "Середа",
        "Thursday": "Четвер",
        "Friday": "П'ятниця",
        "Saturday": "Субота",
        "Sunday": "Неділя",
    }
    day_name = days.get(dt.strftime("%A"), dt.strftime("%A"))
    date_nice = dt.strftime("%d.%m")

    if schedule_json is None:
        if is_tomorrow:
            return f"🕒 **Графік на завтра ({date_nice}) ще не оприлюднено.**"
        return (
            f"ℹ️ **Графік на сьогодні ({date_nice}) не оприлюднено.**\n"
            "Ймовірно, відключень не заплановано або дані ще оновлюються."
        )

    timeline = []
    if display_mode != "light":
        for s, e in parse_intervals(schedule_json, target_status=2):
            timeline.append((s, e, 2))

    for s, e in parse_intervals(schedule_json, target_status=3):
        timeline.append((s, e, 3))

    if display_mode == "light":
        for s, e in parse_intervals(schedule_json, target_status=1):
            timeline.append((s, e, 1))

    timeline.sort(key=lambda x: x[0])

    when = "на завтра" if is_tomorrow else "на сьогодні"
    if display_mode == "light":
        header_text = "Графік наявності світла"
        empty_text_bad = "😔 **Світла не передбачено.** (Повний блекаут)"
        empty_text_good = "✨ **Світло є весь день!** (Відключень не передбачено)"
    else:
        header_text = "Графік відключень"
        empty_text_good = "✅ **Відключень не передбачено.**"
        empty_text_bad = "✅ **Відключень не передбачено.**"

    header = f"💡 **{header_text} {when}, {date_nice} ({day_name})**"

    total_off = calculate_off_hours(schedule_json)
    total_possible = calculate_possible_hours(schedule_json)
    total_on = calculate_on_hours(schedule_json)

    if is_tomorrow and total_off == 0:
        return f"🕒 **Графік на завтра ({date_nice}) ще не оприлюднено.**"

    if not timeline:
        body = empty_text_good if total_off == 0 else empty_text_bad
    else:
        lines = []
        for start, end, type_code in timeline:
            if type_code == 1:
                emoji, suffix = "🟢", ""
            elif type_code == 2:
                emoji, suffix = "🕒", ""
            elif type_code == 3:
                emoji, suffix = "⚠️", " _(Можливе)_"
            else:
                emoji, suffix = "❓", ""

            try:
                t1 = datetime.strptime(start, "%H:%M")
                if end == "24:00":
                    diff = 24 - t1.hour - (t1.minute / 60)
                else:
                    t2 = datetime.strptime(end, "%H:%M")
                    diff = (t2 - t1).seconds / 3600
                diff_str = f"{int(diff)}" if diff.is_integer() else f"{diff:.1f}"
                lines.append(f"{emoji} **{start} — {end}**{suffix} _({diff_str} год)_")
            except Exception:
                lines.append(f"{emoji} **{start} — {end}**{suffix}")
        body = "\n".join(lines)

    if display_mode == "light":
        stats_text = f"✨ Всього зі світлом: **{total_on:g} год.**"
    else:
        stats_text = f"⚡️ Всього без світла: **{total_off:g} год.**"

    if total_possible > 0:
        if display_mode == "light":
            stats_text += f"\n⚠️ Можливі відключення: **{total_possible:g} год.**"
        else:
            stats_text += f"\n⚠️ Можливі відключення: **+{total_possible:g} год.**"

    return (
        f"{header}\n"
        f"👤 Черга: **{queue_name}**\n"
        f"──────────────────\n"
        f"{body}\n"
        f"──────────────────\n"
        f"{stats_text}"
    )
