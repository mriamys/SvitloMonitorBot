# main.py
import asyncio
import logging

from aiogram import Bot, Dispatcher

import api_utils
import config
import database
import handlers
import scheduler

logging.basicConfig(level=logging.INFO)


async def main():
    # 1. Перевірка критичних змінних .env
    config.validate_config()

    # 2. Ініціалізація бази даних (пул + таблиці)
    await database.init_db()
    print("✅ База даних підключена")

    # 3. Створення бота і диспетчера
    bot = Bot(token=config.BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(handlers.router)

    # 4. Запуск фонових задач зі збереженням посилань для коректної зупинки
    tasks = [
        asyncio.create_task(scheduler.broadcast_worker(), name="broadcast_worker"),
        asyncio.create_task(scheduler.check_updates(bot), name="check_updates"),
        asyncio.create_task(scheduler.check_alerts(bot), name="check_alerts"),
        asyncio.create_task(scheduler.watch_hoe_channel(bot), name="watch_hoe_channel"),
        asyncio.create_task(scheduler.auto_backup(bot), name="auto_backup"),
    ]
    print("✅ Фонові процеси запущені")
    print("🤖 Бот запущено! Натисніть Ctrl+C для зупинки.")

    try:
        await dp.start_polling(bot)
    finally:
        print("🛑 Зупинка фонових задач та закриття з'єднань...")
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await bot.session.close()
        await api_utils.close_http_session()
        await database.close_pool()
        print("✅ Всі ресурси коректно звільнено.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот зупинений.")
