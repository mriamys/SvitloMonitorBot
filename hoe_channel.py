# hoe_channel.py — Моніторинг Telegram-каналу Хмельницькобленерго + Gemini автоперемикач
import asyncio
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import aiohttp
from bs4 import BeautifulSoup

import database as db
from config import GEMINI_KEYS, GEMINI_MODELS, HOE_CHANNEL_URL

UA_MONTHS = {
    "січня": 1,
    "лютого": 2,
    "березня": 3,
    "квітня": 4,
    "травня": 5,
    "червня": 6,
    "липня": 7,
    "серпня": 8,
    "вересня": 9,
    "жовтня": 10,
    "листопада": 11,
    "грудня": 12,
}

VALID_QUEUES = {
    f"{i}.{j}" for i in range(1, 7) for j in (1, 2)
}

RELEVANT_KEYWORDS = (
    "гпв",
    "підчерга",
    "черга",
    "відключень",
    "відключення",
    "гав",
    "аварійн",
    "скасовано",
    "зменшено",
    "додаткові години",
)

STATE_CONFIG_KEY = "hoe_channel_state"

# Кеш стану в пам'яті
_hoe_state: Optional[dict] = None


def _mask_key(key: str) -> str:
    if len(key) <= 10:
        return "***"
    return f"{key[:6]}...{key[-4:]}"


class GeminiRotator:
    """Автоматичне перемикання моделей і ключів Gemini при помилках/лімітах."""

    def __init__(self, keys: List[str], models: List[str]):
        self.keys = list(keys)
        self.models = list(models)
        self.dead_keys: set[int] = set()  # 401/403 (leaked/invalid)
        self.unsupported_pairs: set[Tuple[int, str]] = set()  # 404 model not available for key
        self.cooldown_until: Dict[Tuple[int, str], datetime] = {}
        self.key_cursor = 0
        self.active_model: Optional[str] = self.models[0] if self.models else None
        self.active_key_mask: Optional[str] = (
            _mask_key(self.keys[0]) if self.keys else None
        )
        self.total_calls = 0
        self.total_switches = 0
        self.last_error: Optional[str] = None

    def _is_available(self, key_idx: int, model: str, now: datetime) -> bool:
        if key_idx in self.dead_keys:
            return False
        if (key_idx, model) in self.unsupported_pairs:
            return False
        cd = self.cooldown_until.get((key_idx, model))
        if cd and now < cd:
            return False
        return True

    async def generate_json(self, prompt: str, timeout: int = 20) -> Optional[dict]:
        """Виконує запит до Gemini з автоперемиканням ключів і моделей."""
        if not self.keys or not self.models:
            return None

        now = datetime.now()
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0,
                "maxOutputTokens": 2048,
            },
        }

        num_keys = len(self.keys)
        first_attempt = True

        async with aiohttp.ClientSession() as session:
            for model in self.models:
                # Перебираємо ключі по колу, починаючи з key_cursor
                for offset in range(num_keys):
                    key_idx = (self.key_cursor + offset) % num_keys
                    if not self._is_available(key_idx, model, now):
                        continue

                    api_key = self.keys[key_idx]
                    mask = _mask_key(api_key)
                    url = (
                        f"https://generativelanguage.googleapis.com/v1beta/models/"
                        f"{model}:generateContent?key={api_key}"
                    )

                    if not first_attempt:
                        self.total_switches += 1
                    first_attempt = False

                    try:
                        async with session.post(
                            url,
                            json=payload,
                            timeout=aiohttp.ClientTimeout(total=timeout),
                        ) as resp:
                            status = resp.status
                            if status == 200:
                                data = await resp.json()
                                candidates = data.get("candidates") or []
                                if not candidates:
                                    self.last_error = f"{model}/{mask}: empty candidates"
                                    continue
                                parts = (
                                    candidates[0].get("content", {}).get("parts") or []
                                )
                                raw_text = "".join(
                                    p.get("text", "") for p in parts if isinstance(p, dict)
                                ).strip()
                                parsed = _extract_json_object(raw_text)
                                if parsed is not None:
                                    self.key_cursor = (key_idx + 1) % num_keys
                                    self.active_model = model
                                    self.active_key_mask = mask
                                    self.total_calls += 1
                                    self.last_error = None
                                    return parsed
                                self.last_error = f"{model}/{mask}: invalid JSON"
                                continue

                            err_text = (await resp.text())[:200]
                            self.last_error = f"{model}/{mask}: HTTP {status}"

                            if status in (401, 403):
                                print(
                                    f"🚫 [Gemini] Ключ {mask} вимкнено (HTTP {status}): {err_text}"
                                )
                                self.dead_keys.add(key_idx)
                            elif status == 404:
                                print(
                                    f"⚠️ [Gemini] Модель {model} недоступна для ключа {mask} (404)"
                                )
                                self.unsupported_pairs.add((key_idx, model))
                            elif status == 429:
                                print(
                                    f"⏳ [Gemini] Ліміт (429) на {model} / {mask} — пауза 5 хв"
                                )
                                self.cooldown_until[(key_idx, model)] = now + timedelta(
                                    minutes=5
                                )
                            elif status >= 500:
                                print(
                                    f"⚠️ [Gemini] Помилка сервера ({status}) на {model} / {mask} — пауза 1 хв"
                                )
                                self.cooldown_until[(key_idx, model)] = now + timedelta(
                                    minutes=1
                                )
                            else:
                                self.cooldown_until[(key_idx, model)] = now + timedelta(
                                    minutes=2
                                )

                    except asyncio.TimeoutError:
                        self.last_error = f"{model}/{mask}: timeout"
                        self.cooldown_until[(key_idx, model)] = now + timedelta(
                            minutes=1
                        )
                    except Exception as e:
                        self.last_error = f"{model}/{mask}: {e}"
                        self.cooldown_until[(key_idx, model)] = now + timedelta(
                            minutes=1
                        )

        return None

    def get_status(self) -> dict:
        alive = len(self.keys) - len(self.dead_keys)
        return {
            "total_keys": len(self.keys),
            "alive_keys": max(0, alive),
            "dead_keys": len(self.dead_keys),
            "active_model": self.active_model or "—",
            "active_key": self.active_key_mask or "—",
            "total_calls": self.total_calls,
            "total_switches": self.total_switches,
            "last_error": self.last_error,
        }


gemini_rotator = GeminiRotator(GEMINI_KEYS, GEMINI_MODELS)


def _extract_json_object(raw_text: str) -> Optional[dict]:
    if not raw_text:
        return None
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", txt, flags=re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else None
        except Exception:
            pass
    return None


# === МАТЕМАТИКА ІНТЕРВАЛІВ ===


def _interval_to_mins(interval_str: str) -> Optional[Tuple[int, int]]:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*[-–—]\s*(\d{1,2}):(\d{2})\s*$", interval_str)
    if not m:
        return None
    sh, sm, eh, em = map(int, m.groups())
    if sh > 23 or sm > 59 or eh > 24 or em > 59:
        return None
    if eh == 24 and em > 0:
        return None
    s_min = sh * 60 + sm
    e_min = 1440 if (eh == 24 or (eh == 0 and em == 0 and s_min > 0)) else (eh * 60 + em)
    if s_min >= e_min:
        return None
    return (s_min, e_min)


def _mins_to_interval(s_min: int, e_min: int) -> str:
    sh, sm = divmod(s_min, 60)
    if e_min >= 1440:
        return f"{sh:02d}:{sm:02d}-24:00"
    eh, em = divmod(e_min, 60)
    return f"{sh:02d}:{sm:02d}-{eh:02d}:{em:02d}"


def merge_intervals(existing: List[str], added: List[str]) -> List[str]:
    """Об'єднує та склеює суміжні/пересічні інтервали відключень."""
    ranges = []
    for item in list(existing or []) + list(added or []):
        r = _interval_to_mins(item)
        if r:
            ranges.append(r)
    if not ranges:
        return []
    ranges.sort()
    merged = [ranges[0]]
    for s, e in ranges[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return [_mins_to_interval(s, e) for s, e in merged]


def subtract_intervals(existing: List[str], removed: List[str]) -> List[str]:
    """Віднімає інтервали (для часткового скасування відключень)."""
    cur = [r for r in (_interval_to_mins(i) for i in (existing or [])) if r]
    rems = [r for r in (_interval_to_mins(i) for i in (removed or [])) if r]
    if not cur:
        return []
    if not rems:
        return merge_intervals(existing, [])

    for rs, re_ in rems:
        nxt = []
        for s, e in cur:
            if re_ <= s or rs >= e:
                nxt.append((s, e))
            else:
                if s < rs:
                    nxt.append((s, rs))
                if re_ < e:
                    nxt.append((re_, e))
        cur = nxt
    cur.sort()
    return [_mins_to_interval(s, e) for s, e in cur]


# === ПАРСИНГ TELEGRAM-КАНАЛУ (t.me/s/...) ===


def is_relevant_post(text: str) -> bool:
    low = text.lower()
    return any(kw in low for kw in RELEVANT_KEYWORDS)


async def fetch_hoe_channel_posts() -> Optional[List[dict]]:
    """Завантажує останні пости з https://t.me/s/khmelnytskoblenergo."""
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        async with aiohttp.ClientSession() as session:
            async with session.get(
                HOE_CHANNEL_URL,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    print(f"⚠️ [HOE Channel] HTTP {resp.status}")
                    return None
                html = await resp.text()

        soup = BeautifulSoup(html, "html.parser")
        posts = []
        for msg in soup.select(".tgme_widget_message_wrap .tgme_widget_message"):
            data_post = msg.get("data-post", "")
            if "/" not in data_post:
                continue
            try:
                post_id = int(data_post.split("/")[-1])
            except ValueError:
                continue

            # Беремо саме текст самого поста, а НЕ цитату з .tgme_widget_message_reply
            text_el = msg.select_one(
                ".tgme_widget_message_bubble > .tgme_widget_message_text"
            )
            if text_el is None:
                all_texts = [
                    t
                    for t in msg.select(".tgme_widget_message_text")
                    if t.find_parent(class_="tgme_widget_message_reply") is None
                ]
                text_el = all_texts[-1] if all_texts else None
            if text_el is None:
                continue

            # Зберігаємо переноси рядків для точного парсингу
            for br in text_el.find_all("br"):
                br.replace_with("\n")
            text = text_el.get_text("", strip=False).strip()
            if not text:
                continue

            dt_el = msg.select_one("time[datetime]")
            dt_iso = dt_el.get("datetime", "") if dt_el else ""
            post_date_local = _parse_post_local_date(dt_iso)

            text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
            posts.append(
                {
                    "post_id": post_id,
                    "dt_iso": dt_iso,
                    "post_date": post_date_local,
                    "text": text,
                    "hash": text_hash,
                }
            )

        posts.sort(key=lambda p: p["post_id"])
        return posts
    except asyncio.TimeoutError:
        print("⚠️ [HOE Channel] Timeout")
    except Exception as e:
        print(f"❌ [HOE Channel] Error: {e}")
    return None


def _parse_post_local_date(dt_iso: str) -> str:
    """Конвертує UTC datetime з Telegram у локальну дату (YYYY-MM-DD)."""
    if dt_iso:
        try:
            dt = datetime.fromisoformat(dt_iso.replace("Z", "+00:00"))
            # Конвертуємо у локальний часовий пояс контейнера (Europe/Kyiv)
            local_dt = dt.astimezone()
            return local_dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    return datetime.now().strftime("%Y-%m-%d")


# === ПАРСИНГ ПОСТА: GEMINI + REGEX FALLBACK ===


def _build_gemini_prompt(text: str, post_date: str) -> str:
    return (
        "Ти парсер офіційних повідомлень АТ «Хмельницькобленерго» про графіки погодинних відключень (ГПВ).\n"
        f"Дата публікації поста: {post_date}.\n\n"
        "Поверни ТІЛЬКИ валідний JSON без пояснень у такому форматі:\n"
        "{\n"
        '  "action": "replace" | "add" | "remove" | "emergency" | "ignore",\n'
        '  "date": "YYYY-MM-DD" або null,\n'
        '  "queues": {\n'
        '    "1.1": ["06:00-09:00", "14:00-17:00"]\n'
        "  }\n"
        "}\n\n"
        "Правила:\n"
        '- "replace": повний графік на день (зазвичай 12 підчерг 1.1..6.2) або повне оновлення графіку.\n'
        '- "add": вказані ТІЛЬКИ додаткові години відсутності електроенергії (наприклад, «Додаткові години відсутності електроенергії» для частини підчерг).\n'
        '- "remove": скасовано ГПВ або зменшено/знято відключення для вказаних підчерг і годин (якщо скасовано повністю для всіх — queues: {}).\n'
        '- "emergency": запроваджено аварійні відключення (ГАВ / СГАВ).\n'
        '- "ignore": новина не про ГПВ/ГАВ (перепади напруги, ремонти, реклама, ГОП тільки для промисловості тощо).\n'
        '- Формат часу строго "HH:MM-HH:MM" (24-годинний, кінець доби = "24:00").\n'
        '- Ключі у queues строго вигляду "1.1", "1.2", ..., "6.2".\n'
        '- Якщо в тексті дата словами (наприклад «5 грудня») — визнач рік відносно дати публікації.\n\n'
        f"Текст поста:\n{text}"
    )


def _validate_parsed(obj: Optional[dict], ref_date: str) -> Optional[dict]:
    if not isinstance(obj, dict):
        return None
    action = obj.get("action")
    if action not in ("replace", "add", "remove", "emergency", "ignore"):
        return None
    if action in ("ignore", "emergency"):
        return {"action": action, "date": obj.get("date"), "queues": {}}

    date_str = obj.get("date")
    if not isinstance(date_str, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        return None
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        ref_dt = datetime.strptime(ref_date, "%Y-%m-%d")
        # Захист від галюцинацій з далекими датами
        if abs((dt - ref_dt).days) > 3:
            return None
    except ValueError:
        return None

    raw_queues = obj.get("queues")
    if not isinstance(raw_queues, dict):
        raw_queues = {}

    clean_queues: Dict[str, List[str]] = {}
    for q, ints in raw_queues.items():
        q_str = str(q).strip()
        if q_str not in VALID_QUEUES:
            continue
        if not isinstance(ints, list):
            continue
        valid_ints = merge_intervals([], [str(x) for x in ints])
        if valid_ints or action == "replace":
            clean_queues[q_str] = valid_ints

    if action in ("replace", "add") and not clean_queues:
        return None

    return {"action": action, "date": date_str, "queues": clean_queues}


def _regex_extract_date(text: str, post_date: str) -> Optional[str]:
    """Витягує дату у форматі DD.MM.YYYY або '5 грудня'."""
    # 1. Формат DD.MM.YYYY
    m_num = re.search(r"\b(\d{1,2})\.(\d{2})\.(\d{4})\b", text)
    if m_num:
        d, mo, y = m_num.groups()
        try:
            dt = datetime(int(y), int(mo), int(d))
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass

    # 2. Формат '5 грудня'
    m_ua = re.search(r"\b(\d{1,2})\s+([а-яієїґ]+)\b", text.lower())
    if m_ua:
        day_s, month_name = m_ua.groups()
        if month_name in UA_MONTHS:
            ref_dt = datetime.strptime(post_date, "%Y-%m-%d")
            month = UA_MONTHS[month_name]
            year = ref_dt.year
            if ref_dt.month == 12 and month == 1:
                year += 1
            elif ref_dt.month == 1 and month == 12:
                year -= 1
            try:
                return datetime(year, month, int(day_s)).strftime("%Y-%m-%d")
            except ValueError:
                pass
    return None


def _regex_parse_post(text: str, post_date: str) -> Optional[dict]:
    """Резервний regex-парсер на випадок повної недоступності Gemini."""
    low = text.lower()
    if "гав" in low and "підчерга" not in low:
        return {"action": "emergency", "date": post_date, "queues": {}}

    date_str = _regex_extract_date(text, post_date)
    if not date_str:
        return None

    queues: Dict[str, List[str]] = {}
    for line in text.splitlines():
        q_match = re.search(r"(?:підчерга|черга)\s*(\d\.\d)", line, flags=re.IGNORECASE)
        if not q_match:
            continue
        qid = q_match.group(1)
        if qid not in VALID_QUEUES:
            continue
        times = re.findall(
            r"(\d{1,2}:\d{2})\s*(?:до|-|–|—)\s*(\d{1,2}:\d{2})", line
        )
        ints = [f"{s.zfill(5)}-{e.zfill(5)}" for s, e in times]
        if ints:
            queues[qid] = merge_intervals(queues.get(qid, []), ints)

    if not queues:
        return {"action": "ignore", "date": date_str, "queues": {}}

    if "додаткові години" in low or "додатково" in low:
        action = "add"
    elif "скасовано" in low or "знято" in low:
        action = "remove"
    else:
        # Якщо згадано менше 6 черг без слова "додаткові", це найімовірніше точкова правка
        action = "replace" if len(queues) >= 6 else "add"

    return _validate_parsed({"action": action, "date": date_str, "queues": queues}, post_date)


async def parse_hoe_post(text: str, post_date: str) -> Optional[dict]:
    """Парсить пост: спочатку через GeminiRotator, при збої — через regex fallback."""
    if not is_relevant_post(text):
        return {"action": "ignore", "date": None, "queues": {}}

    if gemini_rotator.keys:
        prompt = _build_gemini_prompt(text, post_date)
        raw = await gemini_rotator.generate_json(prompt)
        validated = _validate_parsed(raw, post_date)
        if validated is not None:
            return validated
        print("⚠️ [HOE Channel] Gemini не повернув валідний результат — використовую regex fallback")

    return _regex_parse_post(text, post_date)


# === ЗАСТОСУВАННЯ ОНОВЛЕНЬ ТА ЗБЕРЕЖЕННЯ СТАНУ ===


def apply_parsed_post(schedule_map: dict, parsed: dict) -> List[Tuple[str, str]]:
    """Застосовує розпарсений пост до schedule_map. Повертає список змінених (date, queue)."""
    action = parsed.get("action")
    date_str = parsed.get("date")
    queues = parsed.get("queues") or {}
    changed: List[Tuple[str, str]] = []

    if action not in ("replace", "add", "remove") or not date_str:
        return changed

    if action == "remove" and not queues:
        # Повне скасування ГПВ на дату
        for q in list(schedule_map.keys()):
            if schedule_map[q].get(date_str):
                schedule_map[q][date_str] = []
                changed.append((date_str, q))
        return changed

    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    now_mins = now.hour * 60 + now.minute

    for q, new_ints in queues.items():
        q_dict = schedule_map.setdefault(q, {})
        old_ints = q_dict.get(date_str)

        if action == "replace":
            updated = merge_intervals([], new_ints)
            # Якщо це оновлення на СЬОГОДНІ, зберігаємо вже завершені ранкові інтервали (end <= зараз),
            # бо обленерго часто перестає їх дублювати у денних/вечірніх постах.
            if date_str == today_str and old_ints:
                past_ints = []
                for item in old_ints:
                    r = _interval_to_mins(item)
                    if r and r[1] <= now_mins:
                        past_ints.append(item)
                if past_ints:
                    updated = merge_intervals(past_ints, updated)
        elif action == "add":
            updated = merge_intervals(old_ints or [], new_ints)
        elif action == "remove":
            updated = subtract_intervals(old_ints or [], new_ints)
        else:
            continue

        if old_ints != updated:
            q_dict[date_str] = updated
            changed.append((date_str, q))

    return changed


def _prune_state(state: dict) -> dict:
    """Видаляє старі дати (>7 днів) і залишає останні 40 seen_hashes."""
    cutoff = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    sch = state.get("schedule") or {}
    for q in list(sch.keys()):
        if not isinstance(sch[q], dict):
            del sch[q]
            continue
        for d in list(sch[q].keys()):
            if d < cutoff:
                del sch[q][d]
    seen = state.get("seen_hashes") or {}
    if len(seen) > 40:
        keep_ids = sorted(seen.keys(), key=lambda x: int(x))[-40:]
        state["seen_hashes"] = {k: seen[k] for k in keep_ids}
    return state


async def load_hoe_state() -> dict:
    global _hoe_state
    if _hoe_state is not None:
        return _hoe_state
    raw = await db.get_system_config(STATE_CONFIG_KEY)
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict) and isinstance(loaded.get("schedule"), dict):
                _hoe_state = loaded
                return _hoe_state
        except Exception as e:
            print(f"⚠️ [HOE Channel] Помилка читання стану з БД: {e}")
    _hoe_state = {"seen_hashes": {}, "schedule": {}, "updated_at": None}
    return _hoe_state


async def save_hoe_state(state: dict):
    global _hoe_state
    _prune_state(state)
    state["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _hoe_state = state
    await db.set_system_config(
        STATE_CONFIG_KEY, json.dumps(state, ensure_ascii=False)
    )


def intervals_to_slots_dict(intervals: List[str]) -> Dict[str, int]:
    """Конвертує список інтервалів ['08:00-11:00', ...] у стандартний 48-слотовий dict API (1=світло, 2=відключення)."""
    slots: Dict[str, int] = {}
    for m in range(0, 1440, 30):
        h, mm = divmod(m, 60)
        slots[f"{h:02d}:{mm:02d}"] = 1

    for item in intervals or []:
        r = _interval_to_mins(item)
        if not r:
            continue
        s_min, e_min = r
        for m in range(0, 1440, 30):
            if m >= s_min and (m + 30) <= e_min:
                h, mm = divmod(m, 60)
                slots[f"{h:02d}:{mm:02d}"] = 2
            elif s_min < m + 30 and e_min > m:
                # Якщо раптом інтервал не кратний 30 хв — помічаємо слот як відключення
                h, mm = divmod(m, 60)
                slots[f"{h:02d}:{mm:02d}"] = 2
    return slots


def schedule_map_to_api_dict(schedule_map: Optional[dict]) -> Optional[dict]:
    """Конвертує весь schedule_map ХОЕ у формат основного API (dict слотів по 30 хв)."""
    if not schedule_map or not isinstance(schedule_map, dict):
        return None
    out: dict = {}
    for q, q_dates in schedule_map.items():
        if not isinstance(q_dates, dict):
            continue
        out[q] = {}
        for d_str, ints in q_dates.items():
            if isinstance(ints, dict):
                out[q][d_str] = ints
            elif isinstance(ints, list):
                out[q][d_str] = intervals_to_slots_dict(ints)
    return out


def get_cached_hoe_schedule() -> Optional[dict]:
    """Повертає актуальний schedule_map для Хмельницької у форматі основного API (48 слотів)."""
    if _hoe_state and _hoe_state.get("schedule"):
        return schedule_map_to_api_dict(_hoe_state["schedule"])
    return None


async def poll_and_update() -> dict:
    """Перевіряє канал ХОЕ, обробляє нові/відредаговані пости.

    Повертає:
    {
        "bootstrap": bool,           # True на першому холодному запуску (без спам-розсилки)
        "changed": [(date, queue)],  # змінені пари (дата, черга)
        "emergency": bool,           # чи з'явився пост про ГАВ
        "schedule": dict,            # актуальний schedule_map
    }
    """
    state = await load_hoe_state()
    posts = await fetch_hoe_channel_posts()
    if not posts:
        return {
            "bootstrap": False,
            "changed": [],
            "emergency": False,
            "schedule": state.get("schedule") or {},
        }

    seen: dict = state.setdefault("seen_hashes", {})
    schedule_map: dict = state.setdefault("schedule", {})
    is_bootstrap = len(seen) == 0

    # При холодному старті обробляємо пости за останні 2 дні, щоб коректно зібрати сьогодні + завтра
    min_date = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")

    all_changed: List[Tuple[str, str]] = []
    emergency_triggered = False
    state_dirty = False

    for post in posts:
        pid = str(post["post_id"])
        phash = post["hash"]

        if seen.get(pid) == phash:
            continue

        # Старі пости при холодному старті просто помічаємо як бачені
        if is_bootstrap and post["post_date"] < min_date:
            seen[pid] = phash
            state_dirty = True
            continue

        parsed = await parse_hoe_post(post["text"], post["post_date"])
        seen[pid] = phash
        state_dirty = True

        if not parsed:
            continue

        action = parsed.get("action")
        if action == "emergency":
            if not is_bootstrap:
                emergency_triggered = True
            continue
        if action == "ignore":
            continue

        changed = apply_parsed_post(schedule_map, parsed)
        if changed:
            print(
                f"📢 [HOE Channel] Пост #{pid}: action={action}, date={parsed.get('date')}, "
                f"оновлено черг: {len(changed)}"
            )
            all_changed.extend(changed)

    if state_dirty:
        await save_hoe_state(state)

    # Унікалізуємо список змін, зберігаючи порядок
    unique_changed = list(dict.fromkeys(all_changed))
    return {
        "bootstrap": is_bootstrap,
        "changed": unique_changed,
        "emergency": emergency_triggered,
        "schedule": schedule_map,
    }
