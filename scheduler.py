# scheduler.py — Фонове оновлення графіків, черга розсилки, таймери, ХОЕ та MySQL-бекап
import asyncio
import json
import os
import tempfile
from datetime import datetime, timedelta
from typing import Callable, Optional

from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import FSInputFile

import api_utils as api
import database as db
import hoe_channel
from config import ADMIN_IDS, HOE_POLL_INTERVAL, UPDATE_INTERVAL

# Кеш графіків у пам'яті (координується _cache_lock між check_updates та watch_hoe_channel)
schedules_cache = {}
_cache_lock = asyncio.Lock()

# Історія сповіщень за поточну добу (персиститься в system_config)
DAILY_STATE_KEY = "scheduler_daily_state"
alert_history: set[str] = set()
sent_notifications: dict[tuple[str, str], str] = {}
_last_alert_date: Optional[str] = None
_daily_state_loaded = False

# Трекінг стану API для сповіщень адмінам
_last_known_api_source = None
_last_known_emergency: set[str] = set()

# Черга доставки розсилок (відв'язує check_alerts від мережевої затримки)
_broadcast_queue: Optional[asyncio.Queue] = None


def _get_broadcast_queue() -> asyncio.Queue:
    global _broadcast_queue
    if _broadcast_queue is None:
        _broadcast_queue = asyncio.Queue(maxsize=500)
    return _broadcast_queue


async def _load_daily_state():
    global _daily_state_loaded, _last_alert_date
    if _daily_state_loaded:
        return
    _daily_state_loaded = True
    today_str = datetime.now().strftime("%Y-%m-%d")
    _last_alert_date = today_str
    raw = await db.get_system_config(DAILY_STATE_KEY)
    if not raw:
        return
    try:
        st = json.loads(raw)
        if isinstance(st, dict) and st.get("date") == today_str:
            alert_history.update(st.get("alerts") or [])
            for item in st.get("morning") or []:
                if isinstance(item, list) and len(item) == 2:
                    sent_notifications[(item[0], item[1])] = today_str
    except Exception as e:
        print(f"⚠️ [Scheduler] Помилка читання daily_state: {e}")


async def _save_daily_state(today_str: str):
    try:
        morning_keys = [
            [reg, q] for (reg, q), d in sent_notifications.items() if d == today_str
        ]
        payload = {
            "date": today_str,
            "alerts": list(alert_history)[-2000:],
            "morning": morning_keys,
        }
        await db.set_system_config(
            DAILY_STATE_KEY, json.dumps(payload, ensure_ascii=False)
        )
    except Exception as e:
        print(f"⚠️ [Scheduler] Помилка збереження daily_state: {e}")


async def _safe_send_message(bot, chat_id: int, text: str, reply_markup=None, is_user=True) -> bool:
    """Безпечна відправка з обробкою TelegramRetryAfter (429) та Markdown fallback."""
    for attempt in range(2):
        try:
            await bot.send_message(
                chat_id, text, parse_mode="Markdown", reply_markup=reply_markup
            )
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 0.5)
        except TelegramForbiddenError:
            if is_user:
                await db.mark_user_inactive(chat_id)
            return False
        except TelegramBadRequest as e:
            err_low = str(e).lower()
            if "can't parse entities" in err_low:
                try:
                    clean = text.replace("**", "").replace("__", "").replace("`", "")
                    await bot.send_message(chat_id, clean, reply_markup=reply_markup)
                    return True
                except TelegramForbiddenError:
                    if is_user:
                        await db.mark_user_inactive(chat_id)
                    return False
                except Exception:
                    return False
            if is_user and ("chat not found" in err_low or "user is deactivated" in err_low):
                await db.mark_user_inactive(chat_id)
            return False
        except Exception:
            return False
    return False


async def smart_broadcast(bot, region, queue, text_blackout, text_light, filter_func):
    """Розумна розсилка в ОСОБИСТІ одним SQL-запитом (без N+1) і тільки активним юзерам."""
    from handlers import get_main_keyboard

    users = await db.get_users_with_settings_by_queue(region, queue)
    for uid, settings in users:
        if not filter_func(settings):
            continue
        mode = settings.get("display_mode", "blackout")
        text_to_send = text_light if mode == "light" else text_blackout
        await _safe_send_message(
            bot, uid, text_to_send, reply_markup=get_main_keyboard(uid), is_user=True
        )
        await asyncio.sleep(0.04)


async def group_broadcast(bot, region, queue, text_blackout, text_light, filter_func):
    """Розсилка в ГРУПИ ТА КАНАЛИ."""
    groups = await db.get_groups_by_queue(region, queue)
    for group in groups:
        chat_id = group[0]
        settings = {
            "display_mode": group[1] or "blackout",
            "notify_outage": group[2] if group[2] is not None else 1,
            "notify_return": group[3] if group[3] is not None else 1,
            "notify_changes": group[4] if group[4] is not None else 1,
            "notify_morning": group[5] if group[5] is not None else 1,
            "notify_before": group[6] if len(group) > 6 and group[6] is not None else 5,
            "notify_return_before": (
                group[7] if len(group) > 7 and group[7] is not None else 0
            ),
        }
        if not filter_func(settings):
            continue
        mode = settings.get("display_mode", "blackout")
        text_to_send = text_light if mode == "light" else text_blackout
        await _safe_send_message(bot, chat_id, text_to_send, reply_markup=None, is_user=False)
        await asyncio.sleep(0.04)


async def broadcast_to_queue(
    bot,
    region: str,
    queue: str,
    text_blackout: str,
    text_light: str,
    user_filter: Callable[[dict], bool],
    group_filter: Optional[Callable[[dict], bool]] = None,
):
    """Єдина точка розсилки і користувачам, і групам/каналам."""
    gf = group_filter if group_filter is not None else user_filter
    await smart_broadcast(bot, region, queue, text_blackout, text_light, user_filter)
    await group_broadcast(bot, region, queue, text_blackout, text_light, gf)


def enqueue_broadcast(
    bot,
    region: str,
    queue: str,
    text_blackout: str,
    text_light: str,
    user_filter: Callable[[dict], bool],
    group_filter: Optional[Callable[[dict], bool]] = None,
):
    """Ставить розсилку у фонову чергу, щоб check_alerts не блокувався."""
    q = _get_broadcast_queue()
    try:
        q.put_nowait((bot, region, queue, text_blackout, text_light, user_filter, group_filter))
    except asyncio.QueueFull:
        print(f"⚠️ [Broadcast Queue] Черга переповнена — пропущено {region}/{queue}")


async def broadcast_worker():
    """Фоновий воркер доставки повідомлень із черги."""
    q = _get_broadcast_queue()
    while True:
        job = await q.get()
        try:
            bot, region, queue, txt_b, txt_l, u_flt, g_flt = job
            await broadcast_to_queue(bot, region, queue, txt_b, txt_l, u_flt, g_flt)
        except Exception as e:
            print(f"⚠️ [Broadcast Worker] Помилка: {e}")
        finally:
            q.task_done()


def filter_future_intervals(intervals, now_str: str):
    """Залишає лише ще не завершені інтервали (end > поточний час HH:MM)."""
    if intervals is None:
        return None
    return [(s, e) for s, e in intervals if e > now_str]


def find_next_outage(current_time_str, today_intervals, tomorrow_intervals):
    """Шукає час наступного відключення."""
    for start, _ in today_intervals:
        if start > current_time_str:
            return f"сьогодні о {start}"
    if tomorrow_intervals:
        return f"завтра о {tomorrow_intervals[0][0]}"
    return None


def _strip_first_line(text: str) -> str:
    return text.split("\n", 1)[1] if "\n" in text else text


async def _notify_admins(bot, text: str):
    for aid in ADMIN_IDS:
        await _safe_send_message(bot, aid, text, is_user=False)


async def check_updates(bot):
    """Періодично перевіряє оновлення графіків з API."""
    global _last_known_api_source, _last_known_emergency
    first_run = True
    await _load_daily_state()

    while True:
        try:
            await db.cleanup_old_stats()
            data = await api.fetch_api_data()

            # Трекінг перемикання API та сповіщення адмінам
            current_source = api.api_state.get("active_source", "primary")
            if _last_known_api_source is not None and _last_known_api_source != current_source:
                source_name = (
                    "🟢 DTEK Proxy (Основне)"
                    if current_source == "primary"
                    else "🟡 Резервне API"
                )
                old_name = (
                    "🟢 DTEK Proxy"
                    if _last_known_api_source == "primary"
                    else "🟡 Резервне"
                )
                await _notify_admins(
                    bot,
                    f"🔄 **API Failover!**\n\n"
                    f"Було: {old_name}\n"
                    f"Стало: {source_name}\n"
                    f"⏰ {datetime.now().strftime('%d.%m.%Y %H:%M')}",
                )
            _last_known_api_source = current_source

            # Сповіщення про екстрені відключення
            current_emergency = api.api_state.get("last_emergency_regions", set())
            new_emergency = current_emergency - _last_known_emergency
            if new_emergency and not first_run:
                subs_em = await db.get_all_subs()
                for region_name in new_emergency:
                    emergency_msg = (
                        f"🚨 **ЕКСТРЕНІ ВІДКЛЮЧЕННЯ!**\n"
                        f"📍 {region_name}\n\n"
                        "В регіоні діють позапланові відключення."
                    )
                    for reg, queue in subs_em:
                        if reg == region_name:
                            enqueue_broadcast(
                                bot, reg, queue, emergency_msg, emergency_msg,
                                lambda s: s["notify_changes"] == 1,
                            )
            _last_known_emergency = current_emergency.copy() if current_emergency else set()

            if data and isinstance(data.get("regions"), list):
                now = datetime.now()
                today = now.strftime("%Y-%m-%d")
                tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
                today_nice = now.strftime("%d.%m")
                tomorrow_nice = (now + timedelta(days=1)).strftime("%d.%m")
                now_hm = now.strftime("%H:%M")

                subs = await db.get_all_subs()
                regions_by_name = {
                    r.get("name_ua"): r
                    for r in data["regions"]
                    if isinstance(r, dict) and r.get("name_ua")
                }

                for region, queue in subs:
                    try:
                        r_data = regions_by_name.get(region)
                        if not r_data:
                            continue
                        r_sch = r_data.get("schedule") or {}
                        q_dates = r_sch.get(queue)
                        if not isinstance(q_dates, dict):
                            continue

                        today_sch = q_dates.get(today)
                        tom_sch = q_dates.get(tomorrow)

                        async with _cache_lock:
                            cached = schedules_cache.get((region, queue), {})
                            same_day = cached.get("date") == today
                            cached_today = cached.get("today") if same_day else None
                            cached_tom = cached.get("tomorrow") if same_day else None

                            # 1. Перевірка СЬОГОДНІ
                            if today_sch is not None:
                                await db.save_stats(
                                    region, queue, today, api.calculate_off_hours(today_sch)
                                )
                                current_norm = filter_future_intervals(
                                    api.parse_intervals(today_sch, target_status=2), now_hm
                                )
                                cached_norm = (
                                    filter_future_intervals(
                                        api.parse_intervals(cached_today, target_status=2),
                                        now_hm,
                                    )
                                    if cached_today is not None
                                    else None
                                )
                                if cached_norm is not None and current_norm != cached_norm:
                                    if not first_run:
                                        txt_b = api.format_message(today_sch, queue, today, False, "blackout")
                                        txt_l = api.format_message(today_sch, queue, today, False, "light")
                                        header = f"🔄 📅 **Оновлено графік на СЬОГОДНІ! ({today_nice})**\n"
                                        enqueue_broadcast(
                                            bot, region, queue,
                                            header + _strip_first_line(txt_b),
                                            header + _strip_first_line(txt_l),
                                            lambda s: s["notify_changes"] == 1,
                                        )
                                        sent_notifications[(region, queue)] = today
                                        await _save_daily_state(today)

                            # 2. Перевірка ЗАВТРА
                            if tom_sch is not None and cached_tom is None:
                                off_h = api.calculate_off_hours(tom_sch)
                                if off_h > 0:
                                    await db.save_stats(region, queue, tomorrow, off_h)
                                    if not first_run:
                                        txt_b = api.format_message(tom_sch, queue, tomorrow, True, "blackout")
                                        txt_l = api.format_message(tom_sch, queue, tomorrow, True, "light")
                                        enqueue_broadcast(
                                            bot, region, queue, txt_b, txt_l,
                                            lambda s: s["notify_changes"] == 1,
                                        )
                            elif tom_sch is not None and cached_tom is not None:
                                off_h = api.calculate_off_hours(tom_sch)
                                tom_norm = api.parse_intervals(tom_sch, target_status=2)
                                cached_tom_norm = api.parse_intervals(cached_tom, target_status=2)
                                if off_h > 0 and tom_norm != cached_tom_norm:
                                    await db.save_stats(region, queue, tomorrow, off_h)
                                    if not first_run:
                                        txt_b = api.format_message(tom_sch, queue, tomorrow, True, "blackout")
                                        txt_l = api.format_message(tom_sch, queue, tomorrow, True, "light")
                                        header = f"🔄 🔮 **Оновлено графік на ЗАВТРА! ({tomorrow_nice})**\n"
                                        enqueue_broadcast(
                                            bot, region, queue,
                                            header + _strip_first_line(txt_b),
                                            header + _strip_first_line(txt_l),
                                            lambda s: s["notify_changes"] == 1,
                                        )

                            schedules_cache[(region, queue)] = {
                                "date": today,
                                "today": cached_today if same_day and today_sch is None else today_sch,
                                "tomorrow": (
                                    cached_tom
                                    if same_day and tom_sch is None and today_sch is None
                                    else tom_sch
                                ),
                            }

                        # 7-денний бекфіл статистики для кожної черги (виправлено відступ!)
                        for i in range(1, 7):
                            d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
                            past_sch = q_dates.get(d)
                            if past_sch:
                                await db.save_stats(
                                    region, queue, d, api.calculate_off_hours(past_sch)
                                )
                    except Exception as e:
                        print(f"Update Error ({region}/{queue}): {e}")

                if first_run:
                    first_run = False

                await notify_orphaned_queues(bot, data, subs)

        except Exception as e:
            print(f"Update Error: {e}")

        await asyncio.sleep(UPDATE_INTERVAL)


async def notify_orphaned_queues(bot, data, subs):
    """Автоматично виявляє користувачів із застарілими чергами та надсилає меню вибору нової."""
    if not data or len(data.get("regions", [])) < 5:
        return

    from handlers import send_queue_reselect_messages

    regions_map = {}
    for r in data.get("regions", []):
        sch = r.get("schedule")
        if isinstance(sch, dict) and len(sch) >= 2:
            regions_map[r["name_ua"]] = list(sch.keys())

    raw_notified = await db.get_system_config("notified_missing_queues", "{}")
    try:
        notified = json.loads(raw_notified) if raw_notified else {}
        if not isinstance(notified, dict):
            notified = {}
    except Exception:
        notified = {}

    dirty = False
    for region, queue in subs:
        avail_queues = regions_map.get(region)
        if not avail_queues or queue in avail_queues:
            continue

        marker = f"{region}|{queue}"
        users = await db.get_users_by_queue(region, queue)
        for (uid,) in users:
            uid_str = str(uid)
            if notified.get(uid_str) == marker:
                continue
            try:
                await send_queue_reselect_messages(bot, uid, region, queue, avail_queues)
                print(
                    f"📢 [Queue Sync] Надіслано запит вибору нової черги user={uid} (було {region}/{queue})"
                )
            except (TelegramForbiddenError, TelegramBadRequest):
                await db.mark_user_inactive(uid)
            except Exception as e:
                print(f"⚠️ [Queue Sync] Помилка відправки user={uid}: {e}")
                continue
            notified[uid_str] = marker
            dirty = True
            await asyncio.sleep(0.05)

    if dirty:
        await db.set_system_config(
            "notified_missing_queues", json.dumps(notified, ensure_ascii=False)
        )


async def check_alerts(bot):
    """Щохвилинна перевірка для таймерів та ранкового зведення (не блокується розсилкою)."""
    global _last_alert_date
    await _load_daily_state()

    while True:
        try:
            now = datetime.now()
            curr_time = now.strftime("%H:%M")
            today_str = now.strftime("%Y-%m-%d")
            state_changed = False

            # --- СКИДАННЯ ПРИ ЗМІНІ ДАТИ (надійно навіть якщо 00:00 пропущено) ---
            if _last_alert_date != today_str:
                alert_history.clear()
                sent_notifications.clear()
                _last_alert_date = today_str
                state_changed = True
                # Переносимо tomorrow -> today у кеші, щоб не було «сліпої зони» 00:00–00:15
                async with _cache_lock:
                    for key, entry in list(schedules_cache.items()):
                        if entry.get("date") != today_str:
                            schedules_cache[key] = {
                                "date": today_str,
                                "today": entry.get("tomorrow"),
                                "tomorrow": None,
                            }

            # --- РАНКОВЕ ОПОВІЩЕННЯ (06:00) ---
            if curr_time == "06:00":
                print("☀️ Перевірка ранкового зведення...")
                yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
                for (region, queue), data in list(schedules_cache.items()):
                    try:
                        if data.get("date") != today_str:
                            continue
                        if sent_notifications.get((region, queue)) == today_str:
                            continue
                        today_sch = data.get("today")
                        if not today_sch:
                            continue

                        today_off = api.calculate_off_hours(today_sch)
                        yesterday_off = await db.get_off_hours_for_date(region, queue, yesterday)
                        if today_off == 0 and yesterday_off == 0:
                            sent_notifications[(region, queue)] = today_str
                            state_changed = True
                            continue

                        txt_b = api.format_message(today_sch, queue, today_str, False, "blackout")
                        txt_l = api.format_message(today_sch, queue, today_str, False, "light")
                        header = "☀️ **Добрий ранок! Графік на сьогодні:**\n"
                        enqueue_broadcast(
                            bot, region, queue,
                            header + _strip_first_line(txt_b),
                            header + _strip_first_line(txt_l),
                            user_filter=lambda s: s["notify_changes"] == 1,
                            group_filter=lambda s: s["notify_morning"] == 1,
                        )
                        sent_notifications[(region, queue)] = today_str
                        state_changed = True
                    except Exception as e:
                        print(f"Morning Summary Error ({region}/{queue}): {e}")

            check_moments = {
                5: (now + timedelta(minutes=5)).strftime("%H:%M"),
                10: (now + timedelta(minutes=10)).strftime("%H:%M"),
                15: (now + timedelta(minutes=15)).strftime("%H:%M"),
                30: (now + timedelta(minutes=30)).strftime("%H:%M"),
                60: (now + timedelta(minutes=60)).strftime("%H:%M"),
            }

            for key, data in list(schedules_cache.items()):
                if data.get("date") != today_str:
                    continue
                today_sch = data.get("today")
                tom_sch = data.get("tomorrow")
                if not today_sch:
                    continue

                today_intervals = api.parse_intervals(today_sch, target_status=2)
                tom_intervals = api.parse_intervals(tom_sch, target_status=2) if tom_sch else []

                # 1. Гарантовані відключення (status=2)
                for start, end in today_intervals:
                    if start != "00:00":
                        for mins, check_time in check_moments.items():
                            if check_time == start:
                                alert_id = f"{today_str}_{key}_{start}_out_pre_{mins}"
                                if alert_id not in alert_history:
                                    actual_end = end
                                    if end == "24:00" and tom_intervals and tom_intervals[0][0] == "00:00":
                                        ae = tom_intervals[0][1]
                                        actual_end = (
                                            "кінця завтрашньої доби (24:00)"
                                            if ae == "24:00"
                                            else f"завтра до {ae}"
                                        )
                                    msg = f"⏳ **Скоро відключення (через {mins} хв).**\nСвітла не буде до **{actual_end}**."
                                    enqueue_broadcast(
                                        bot, key[0], key[1], msg, msg,
                                        lambda s, m=mins: s["notify_outage"] == 1 and s["notify_before"] == m,
                                    )
                                    alert_history.add(alert_id)
                                    state_changed = True

                    if end != "24:00":
                        for mins, check_time in check_moments.items():
                            if check_time == end:
                                alert_id = f"{today_str}_{key}_{end}_ret_pre_{mins}"
                                if alert_id not in alert_history:
                                    msg = f"💡 **Світло з'явиться орієнтовно через {mins} хв (о {end}).**"
                                    enqueue_broadcast(
                                        bot, key[0], key[1], msg, msg,
                                        lambda s, m=mins: s["notify_return"] == 1 and s["notify_return_before"] == m,
                                    )
                                    alert_history.add(alert_id)
                                    state_changed = True

                # 2. Можливі (status=3)
                for start, end in api.parse_intervals(today_sch, target_status=3):
                    if start != "00:00":
                        for mins, check_time in check_moments.items():
                            if check_time == start:
                                alert_id = f"{today_str}_{key}_{start}_poss_pre_{mins}"
                                if alert_id not in alert_history:
                                    msg = f"⚠️ **Увага! Через {mins} хв можливе відключення.**\nСіра зона графіку (до {end})."
                                    enqueue_broadcast(
                                        bot, key[0], key[1], msg, msg,
                                        lambda s, m=mins: s["notify_outage"] == 1 and s["notify_before"] == m,
                                    )
                                    alert_history.add(alert_id)
                                    state_changed = True

                # 3. Стик днів (23:XX -> 00:00) — тільки якщо світло ЗАРАЗ Є (не вимкнено до 24:00)
                already_off_at_midnight = bool(today_intervals and today_intervals[-1][1] == "24:00")
                if tom_intervals and tom_intervals[0][0] == "00:00" and not already_off_at_midnight:
                    end_tom = tom_intervals[0][1]
                    for mins, check_time in check_moments.items():
                        if check_time == "00:00":
                            alert_id = f"{today_str}_{key}_00:00_tom_pre_{mins}"
                            if alert_id not in alert_history:
                                msg = f"⏳ **Скоро відключення (через {mins} хв, о 00:00).**\nСвітла не буде до **{end_tom}**."
                                enqueue_broadcast(
                                    bot, key[0], key[1], msg, msg,
                                    lambda s, m=mins: s["notify_outage"] == 1 and s["notify_before"] == m,
                                )
                                alert_history.add(alert_id)
                                state_changed = True

                # 4. Включення за графіком
                for _, end in today_intervals:
                    if curr_time == end and end != "24:00":
                        alert_id = f"{today_str}_{key}_{end}_on"
                        if alert_id not in alert_history:
                            next_outage = find_next_outage(end, today_intervals, tom_intervals)
                            next_info = (
                                f"Наступне відключення: **{next_outage}**."
                                if next_outage
                                else "✅ Далі без відключень."
                            )
                            msg = (
                                f"⚡️ **Світло повертається!**\n"
                                f"Включення за графіком ({end}).\n"
                                f"{next_info}"
                            )
                            enqueue_broadcast(
                                bot, key[0], key[1], msg, msg,
                                lambda s: s["notify_return"] == 1,
                            )
                            alert_history.add(alert_id)
                            state_changed = True

            if state_changed:
                await _save_daily_state(today_str)

        except Exception as e:
            print(f"Alert Error: {e}")

        await asyncio.sleep(max(1, 60 - datetime.now().second))


async def auto_backup(bot):
    """Щодня о 03:00 відправляє .sql.gz бекап MySQL адмінам."""
    print("💾 Система бекапів запущена. Чекаю 03:00...")
    while True:
        try:
            now = datetime.now()
            target_time = now.replace(hour=3, minute=0, second=0, microsecond=0)
            if now >= target_time:
                target_time += timedelta(days=1)
            await asyncio.sleep((target_time - now).total_seconds())

            date_tag = datetime.now().strftime("%Y-%m-%d_%H-%M")
            tmp_path = os.path.join(
                tempfile.gettempdir(), f"svitlo_backup_{date_tag}.sql.gz"
            )
            try:
                _, tables_cnt, rows_cnt = await db.create_mysql_backup_gz(tmp_path)
                size_kb = os.path.getsize(tmp_path) / 1024
                caption = (
                    f"📦 **Автоматичний бекап бази даних (MySQL)**\n"
                    f"📅 {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                    f"🗂 Таблиць: {tables_cnt} | Записів: {rows_cnt} | {size_kb:.1f} КБ"
                )
                for aid in ADMIN_IDS:
                    try:
                        await bot.send_document(
                            aid, FSInputFile(tmp_path), caption=caption, parse_mode="Markdown"
                        )
                    except Exception as e:
                        print(f"Помилка відправки бекапу адміну {aid}: {e}")
                print(f"✅ Бекап MySQL успішно відправлено ({tables_cnt} табл., {rows_cnt} рядків)!")
            except Exception as e:
                print(f"Помилка створення/відправки бекапу: {e}")
            finally:
                try:
                    if os.path.exists(tmp_path):
                        os.remove(tmp_path)
                except Exception:
                    pass

            await asyncio.sleep(60)
        except Exception as e:
            print(f"Backup Error: {e}")
            await asyncio.sleep(300)


async def watch_hoe_channel(bot):
    """Окрема швидка задача (кожні ~60 сек) для моніторингу Telegram-каналу ХОЕ."""
    print(f"📢 Моніторинг каналу ХОЕ запущено (інтервал {HOE_POLL_INTERVAL}с)...")
    while True:
        try:
            is_enabled = await db.get_system_config("hoe_site_enabled", "1")
            if is_enabled == "1":
                res = await hoe_channel.poll_and_update()
                raw_sch_map = res.get("schedule") or {}
                sch_map = hoe_channel.schedule_map_to_api_dict(raw_sch_map) or {}
                if sch_map and (res.get("changed") or res.get("bootstrap")):
                    await api.sync_hoe_to_api_cache(sch_map)

                now = datetime.now()
                today = now.strftime("%Y-%m-%d")
                tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")
                today_nice = now.strftime("%d.%m")
                tomorrow_nice = (now + timedelta(days=1)).strftime("%d.%m")
                now_hm = now.strftime("%H:%M")

                if res.get("emergency") and not res.get("bootstrap"):
                    emergency_msg = (
                        "🚨 **АВАРІЙНІ ВІДКЛЮЧЕННЯ (ГАВ)!**\n"
                        "📍 Хмельницька\n\n"
                        "За повідомленням АТ «Хмельницькобленерго», діють аварійні відключення."
                    )
                    for reg, q in await db.get_all_subs():
                        if reg == "Хмельницька":
                            enqueue_broadcast(
                                bot, reg, q, emergency_msg, emergency_msg,
                                lambda s: s["notify_changes"] == 1,
                            )

                if res.get("bootstrap"):
                    async with _cache_lock:
                        for q, q_dates in sch_map.items():
                            if not isinstance(q_dates, dict):
                                continue
                            t_sch = q_dates.get(today)
                            tom_sch = q_dates.get(tomorrow)
                            if t_sch is not None or tom_sch is not None:
                                old_c = schedules_cache.get(("Хмельницька", q), {})
                                same_d = old_c.get("date") == today
                                schedules_cache[("Хмельницька", q)] = {
                                    "date": today,
                                    "today": t_sch if t_sch is not None else (old_c.get("today") if same_d else None),
                                    "tomorrow": tom_sch if tom_sch is not None else (old_c.get("tomorrow") if same_d else None),
                                }
                else:
                    for date_str, queue in res.get("changed") or []:
                        if date_str not in (today, tomorrow):
                            continue
                        try:
                            new_sch = sch_map.get(queue, {}).get(date_str)
                            async with _cache_lock:
                                old_c = schedules_cache.get(("Хмельницька", queue), {})
                                same_d = old_c.get("date") == today
                                old_today = old_c.get("today") if same_d else None
                                old_tom = old_c.get("tomorrow") if same_d else None

                                if date_str == today:
                                    if new_sch is not None:
                                        await db.save_stats(
                                            "Хмельницька", queue, today, api.calculate_off_hours(new_sch)
                                        )
                                    cur_norm = filter_future_intervals(
                                        api.parse_intervals(new_sch, target_status=2), now_hm
                                    )
                                    old_norm = (
                                        filter_future_intervals(
                                            api.parse_intervals(old_today, target_status=2), now_hm
                                        )
                                        if old_today is not None
                                        else None
                                    )
                                    schedules_cache[("Хмельницька", queue)] = {
                                        "date": today,
                                        "today": new_sch,
                                        "tomorrow": old_tom,
                                    }
                                    if old_norm != cur_norm:
                                        txt_b = api.format_message(new_sch, queue, today, False, "blackout")
                                        txt_l = api.format_message(new_sch, queue, today, False, "light")
                                        header = f"🔄 📅 **Оновлено графік на СЬОГОДНІ! ({today_nice})**\n"
                                        enqueue_broadcast(
                                            bot, "Хмельницька", queue,
                                            header + _strip_first_line(txt_b),
                                            header + _strip_first_line(txt_l),
                                            lambda s: s["notify_changes"] == 1,
                                        )
                                        sent_notifications[("Хмельницька", queue)] = today
                                        await _save_daily_state(today)

                                elif date_str == tomorrow:
                                    off_h = api.calculate_off_hours(new_sch) if new_sch else 0
                                    if off_h > 0:
                                        await db.save_stats("Хмельницька", queue, tomorrow, off_h)
                                    cur_norm = api.parse_intervals(new_sch, target_status=2)
                                    old_norm = (
                                        api.parse_intervals(old_tom, target_status=2)
                                        if old_tom is not None
                                        else None
                                    )
                                    schedules_cache[("Хмельницька", queue)] = {
                                        "date": today,
                                        "today": old_today,
                                        "tomorrow": new_sch if off_h > 0 else None,
                                    }
                                    if off_h > 0 and old_norm != cur_norm:
                                        txt_b = api.format_message(new_sch, queue, tomorrow, True, "blackout")
                                        txt_l = api.format_message(new_sch, queue, tomorrow, True, "light")
                                        if old_tom is None:
                                            msg_b, msg_l = txt_b, txt_l
                                        else:
                                            header = f"🔄 🔮 **Оновлено графік на ЗАВТРА! ({tomorrow_nice})**\n"
                                            msg_b = header + _strip_first_line(txt_b)
                                            msg_l = header + _strip_first_line(txt_l)
                                        enqueue_broadcast(
                                            bot, "Хмельницька", queue, msg_b, msg_l,
                                            lambda s: s["notify_changes"] == 1,
                                        )
                        except Exception as e:
                            print(f"⚠️ [HOE Watcher] Помилка обробки {date_str}/{queue}: {e}")
        except Exception as e:
            print(f"❌ [HOE Watcher] Error: {e}")

        await asyncio.sleep(HOE_POLL_INTERVAL)
