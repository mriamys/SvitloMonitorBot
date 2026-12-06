# support_ai.py — ІІ-помічник служби підтримки (українською мовою)
import html as html_lib
import re
from datetime import datetime
from typing import List, Optional, Tuple

import hoe_channel

# Перевірені офіційні посилання обленерго (ІІ використовує ТІЛЬКИ їх, нічого не вигадує)
OBLENERGO_INFO = {
    "Хмельницька": {
        "name": "АТ «Хмельницькобленерго»",
        "schedule_url": "https://hoe.com.ua/page/pogodinni-vidkljuchennja",
        "queue_url": "https://hoe.com.ua/shutdown/queue",
        "telegram": "https://t.me/khmelnytskoblenergo",
    },
    "Київ": {
        "name": "ДТЕК Київські електромережі / YASNO",
        "schedule_url": "https://www.dtek-kem.com.ua/ua/shutdowns",
        "queue_url": "https://www.dtek-kem.com.ua/ua/shutdowns",
    },
    "Київська": {
        "name": "ДТЕК Київські регіональні електромережі",
        "schedule_url": "https://www.dtek-krem.com.ua/ua/shutdowns",
        "queue_url": "https://www.dtek-krem.com.ua/ua/shutdowns",
    },
    "Дніпропетровська": {
        "name": "ДТЕК Дніпровські електромережі",
        "schedule_url": "https://www.dtek-dnem.com.ua/ua/shutdowns",
        "queue_url": "https://www.dtek-dnem.com.ua/ua/shutdowns",
    },
    "м. Дніпро (ДнЕМ)": {
        "name": "ДТЕК Дніпровські електромережі",
        "schedule_url": "https://www.dtek-dnem.com.ua/ua/shutdowns",
        "queue_url": "https://www.dtek-dnem.com.ua/ua/shutdowns",
    },
    "м. Дніпро (ЦЕК)": {
        "name": "ПрАТ «ПЕЕМ «ЦЕК»",
        "schedule_url": "https://cek.dp.ua/",
        "queue_url": "https://cek.dp.ua/",
    },
    "Одеська": {
        "name": "ДТЕК Одеські електромережі",
        "schedule_url": "https://www.dtek-oem.com.ua/ua/shutdowns",
        "queue_url": "https://www.dtek-oem.com.ua/ua/shutdowns",
    },
    "Львівська": {
        "name": "ПрАТ «Львівобленерго»",
        "schedule_url": "https://poweron.loe.lviv.ua/",
        "queue_url": "https://poweron.loe.lviv.ua/",
    },
    "Полтавська": {
        "name": "АТ «Полтаваобленерго»",
        "schedule_url": "https://www.poe.pl.ua/disconnection/power-outages/",
        "queue_url": "https://www.poe.pl.ua/disconnection/power-outages/",
    },
    "Харківська": {
        "name": "АТ «Харківобленерго»",
        "schedule_url": "https://oblenergo.kharkov.ua/",
        "queue_url": "https://oblenergo.kharkov.ua/",
    },
    "Черкаська": {
        "name": "ПАТ «Черкасиобленерго»",
        "schedule_url": "https://cherkasyoblenergo.com/",
        "queue_url": "https://cherkasyoblenergo.com/",
    },
    "Чернігівська": {
        "name": "АТ «Чернігівобленерго»",
        "schedule_url": "https://chernihivoblenergo.com.ua/blackouts",
        "queue_url": "https://chernihivoblenergo.com.ua/blackouts",
    },
    "Івано-Франківська": {
        "name": "АТ «Прикарпаттяобленерго»",
        "schedule_url": "https://svitlo.oe.if.ua/",
        "queue_url": "https://svitlo.oe.if.ua/",
    },
    "Рівненська": {
        "name": "ПрАТ «Рівнеобленерго»",
        "schedule_url": "https://www.roe.vsei.ua/disconnections",
        "queue_url": "https://www.roe.vsei.ua/disconnections",
    },
    "Тернопільська": {
        "name": "АТ «Тернопільобленерго»",
        "schedule_url": "https://www.toe.com.ua/news/71",
        "queue_url": "https://www.toe.com.ua/news/71",
    },
    "Закарпатська": {
        "name": "ПрАТ «Закарпаттяобленерго»",
        "schedule_url": "https://zakarpat.energy/customers/break-in-electricity-supply/schedule/",
        "queue_url": "https://zakarpat.energy/customers/break-in-electricity-supply/schedule/",
    },
    "Запорізька": {
        "name": "АТ «Запоріжжяобленерго»",
        "schedule_url": "https://www.zoe.com.ua/",
        "queue_url": "https://www.zoe.com.ua/",
    },
    "Житомирська": {
        "name": "АТ «Житомиробленерго»",
        "schedule_url": "https://www.ztoe.com.ua/unhooking-search.php",
        "queue_url": "https://www.ztoe.com.ua/unhooking-search.php",
    },
    "Вінницька": {
        "name": "АТ «Вінницяобленерго»",
        "schedule_url": "https://voe.com.ua/disconnection/detailed",
        "queue_url": "https://voe.com.ua/disconnection/detailed",
    },
    "Волинська": {
        "name": "ПрАТ «Волиньобленерго»",
        "schedule_url": "https://energy.volyn.ua/spozhyvacham/perervy-u-elektropostachanni/hrafik-vidkliuchen/",
        "queue_url": "https://energy.volyn.ua/spozhyvacham/perervy-u-elektropostachanni/hrafik-vidkliuchen/",
    },
    "Кіровоградська": {
        "name": "ПрАТ «Кіровоградобленерго»",
        "schedule_url": "https://kiroe.com.ua/electricity-blackout",
        "queue_url": "https://kiroe.com.ua/electricity-blackout",
    },
    "Миколаївська": {
        "name": "АТ «Миколаївобленерго»",
        "schedule_url": "https://off.energy.mk.ua/",
        "queue_url": "https://off.energy.mk.ua/",
    },
    "Сумська": {
        "name": "АТ «Сумиобленерго»",
        "schedule_url": "https://www.soe.com.ua/spozhivacham/vidklyuchennya",
        "queue_url": "https://www.soe.com.ua/spozhivacham/vidklyuchennya",
    },
    "Чернівецька": {
        "name": "АТ «Чернівціобленерго»",
        "schedule_url": "https://oblenergo.cv.ua/shutdowns/",
        "queue_url": "https://oblenergo.cv.ua/shutdowns/",
    },
    "Донецька": {
        "name": "ДТЕК Донецькі електромережі",
        "schedule_url": "https://www.dtek-dem.com.ua/ua/shutdowns",
        "queue_url": "https://www.dtek-dem.com.ua/ua/shutdowns",
    },
}


def get_oblenergo_context(region: Optional[str]) -> str:
    """Формує блок перевірених посилань для конкретної області."""
    if not region or region not in OBLENERGO_INFO:
        return "Офіційні посилання для цієї області не задані — НЕ вигадуй жодних URL чи телефонів."
    info = OBLENERGO_INFO[region]
    lines = [
        f"Обленерго: {info['name']}",
        f"Офіційний графік: {info['schedule_url']}",
        f"Перевірити свою чергу: {info['queue_url']}",
    ]
    if info.get("telegram"):
        lines.append(f"Офіційний Telegram-канал: {info['telegram']}")
    return "\n".join(lines)


def compute_current_status_uk(
    intervals: Optional[List[Tuple[str, str]]], now: Optional[datetime] = None
) -> Tuple[str, str]:
    """Точно визначає в Python поточний статус світла за графіком (без помилок ІІ у часі).

    Повертає (today_intervals_str, current_status_str).
    """
    if intervals is None:
        return "невідомо", "дані графіку зараз відсутні"
    if not intervals:
        return "відключень за графіком не передбачено", "ЗАРАЗ ЗА ГРАФІКОМ СВІТЛО Є (відключень на сьогодні не заплановано)"

    now = now or datetime.now()
    now_mins = now.hour * 60 + now.minute
    intervals_str = ", ".join(f"{s}–{e}" for s, e in intervals)

    def _to_mins(t: str) -> int:
        if t == "24:00":
            return 1440
        h, m = map(int, t.split(":"))
        return h * 60 + m

    for s, e in intervals:
        sm, em = _to_mins(s), _to_mins(e)
        if sm <= now_mins < em:
            rem = em - now_mins
            rh, rm = divmod(rem, 60)
            rem_str = f"{rh} год {rm} хв" if rh and rm else (f"{rh} год" if rh else f"{rm} хв")
            return (
                intervals_str,
                f"ЗАРАЗ ЗА ГРАФІКОМ ТРИВАЄ ВІДКЛЮЧЕННЯ ({s}–{e}, до кінця інтервалу ~{rem_str})",
            )

    next_int = next(((s, e) for s, e in intervals if _to_mins(s) > now_mins), None)
    if next_int:
        return (
            intervals_str,
            f"ЗАРАЗ ЗА ГРАФІКОМ СВІТЛО МАЄ БУТИ (наступне відключення: {next_int[0]}–{next_int[1]})",
        )
    return (
        intervals_str,
        "ЗАРАЗ ЗА ГРАФІКОМ СВІТЛО МАЄ БУТИ (усі заплановані на сьогодні відключення вже завершились)",
    )


def strip_html_tags(text: str) -> str:
    """Прибирає HTML-теги для чистого текстового fallback / логів."""
    clean = re.sub(r"<[^>]+>", "", text or "")
    return html_lib.unescape(clean).strip()


def _build_support_prompt(
    user_text: str,
    region: Optional[str],
    queue: Optional[str],
    today_intervals_str: str,
    current_status_str: str,
    is_emergency: bool,
) -> str:
    now_str = datetime.now().strftime("%d.%m.%Y %H:%M")
    loc_str = f"{region}, Черга {queue}" if (region and queue) else "не налаштована"
    obl_ctx = get_oblenergo_context(region)
    emerg_str = "ТАК (діють екстрені/аварійні відключення)" if is_emergency else "ні"

    return (
        "Ти — ввічливий українськомовний помічник служби підтримки Telegram-бота «Моніторинг Світла».\n"
        f"Поточний час (Київ): {now_str}\n"
        f"Локація користувача: {loc_str}\n"
        f"Графік відключень на сьогодні: {today_intervals_str}\n"
        f"ТОЧНИЙ ПОТОЧНИЙ СТАТУС (розраховано системою — 100% факт): {current_status_str}\n"
        f"Екстрені відключення в області: {emerg_str}\n"
        f"Перевірені дані обленерго:\n{obl_ctx}\n\n"
        "Твоє завдання — класифікувати звернення користувача і повернути ТІЛЬКИ валідний JSON:\n"
        "{\n"
        '  "category": "power_question" | "tech_or_admin",\n'
        '  "reply_uk": "Текст відповіді у форматі Telegram HTML (або порожній рядок для tech_or_admin)"\n'
        "}\n\n"
        "Правила класифікації:\n"
        '- "power_question": питання про світло, чому немає світла або чому світло є попри графік, коли включать, '
        "чому графік не співпадає, як дізнатися свою чергу/підчергу, де подивитися офіційний графік, "
        "чи є аварійні відключення, чому вимкнули раніше/пізніше.\n"
        '- "tech_or_admin": технічні баги бота (не працюють кнопки, таймери, сповіщення, меню), '
        "питання про додавання груп/каналів, реклама/співпраця, скарги на бота, прохання до адміна, "
        "або якщо повідомлення незрозуміле / сумнівне — у разі сумнівів завжди обирай tech_or_admin.\n\n"
        "Правила для reply_uk (коли category == 'power_question'):\n"
        "- Пиши ТІЛЬКИ українською мовою, чітко, ввічливо та структуровано (3–5 речень).\n"
        "- Орієнтуйся ВИКЛЮЧНО на поле «ТОЧНИЙ ПОТОЧНИЙ СТАТУС». НІКОЛИ не перераховуй час самостійно і НІКОЛИ не пиши роздумів вголос (на кшталт «зачекайте...»).\n"
        "- Якщо у користувача світло Є, хоча зараз за статусом триває відключення — поясни, що це добра новина: "
        "Укренерго чи обленерго тимчасово не застосовують обмеження або скоригували графік через ситуацію в енергосистемі.\n"
        "- Якщо світла НЕМАЄ поза графіком — поясни про можливі оперативні зміни графіку чи локальні аварійні роботи.\n"
        "- Якщо питають, як дізнатися чергу — дай коротку покрокову інструкцію (перевірити адресу на сайті обленерго, "
        "потім обрати чергу в боті: «⚙️ Налаштування» → «📍 Змінити область/чергу»).\n"
        "- Використовуй сучасне форматування Telegram HTML (ТІЛЬКИ теги <b>, <i>, <code>, <blockquote>, <a href=\"...\">):\n"
        "  • Починай з <b>Вітаю!</b>\n"
        "  • Час і номер черги виділяй через <code>...</code> (наприклад <code>4.1</code>, <code>13:00–15:30</code>).\n"
        "  • Пораду або примітку оформи в один блок <blockquote>...</blockquote> — обов'язково зазнач, що бот є неофіційним інформаційним сервісом і графік інколи може не співпадати з фактичним, тому для точної перевірки варто дивитися на офіційному сайті обленерго (з клікабельним посиланням).\n"
        '  • Посилання роби клікабельними через <a href="URL">коротку назву</a> (наприклад <a href="...">сайті ДТЕК</a>).\n'
        "- Використовуй ТІЛЬКИ URL з блоку «Перевірені дані обленерго». СУВОРО ЗАБОРОНЕНО вигадувати інші URL чи телефони!\n"
        "- Не використовуй Markdown (** або _), не використовуй <br> чи <p> — для переносів рядків використовуй звичайний \\n.\n\n"
        f"Повідомлення користувача:\n{user_text}"
    )


async def classify_and_reply(
    user_text: str,
    region: Optional[str],
    queue: Optional[str],
    today_intervals: Optional[List[Tuple[str, str]]] = None,
    is_emergency: bool = False,
) -> Optional[dict]:
    """Повертає {'category': 'power_question'|'tech_or_admin', 'reply_uk': str} або None при збої."""
    if not hoe_channel.gemini_rotator.keys:
        return None

    today_intervals_str, current_status_str = compute_current_status_uk(today_intervals)
    prompt = _build_support_prompt(
        user_text=user_text,
        region=region,
        queue=queue,
        today_intervals_str=today_intervals_str,
        current_status_str=current_status_str,
        is_emergency=is_emergency,
    )
    res = await hoe_channel.gemini_rotator.generate_json(prompt, timeout=20)
    if not isinstance(res, dict):
        return None

    category = res.get("category")
    reply_uk = (res.get("reply_uk") or "").strip()

    if category not in ("power_question", "tech_or_admin"):
        return None
    if category == "power_question" and len(strip_html_tags(reply_uk)) < 10:
        return None

    return {"category": category, "reply_uk": reply_uk}
