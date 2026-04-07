import asyncio
import logging
import warnings
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.types import Message

from config import load_config
from db.database import init_db
from handlers import admin_handlers, user_handlers
from services.shared_parser_service import SharedParserService
from services.subscription_service import SubscriptionService

warnings.filterwarnings(
    "ignore",
    message='Field "model_custom_emoji_id" has conflict with protected namespace "model_".',
    category=UserWarning,
)


async def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler("bot.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"),
        ],
    )
    logging.getLogger("aiogram").setLevel(logging.WARNING)


async def on_startup(bot: Bot):
    config = load_config()
    for admin_id in config.ADMIN_IDS:
        try:
            await bot.send_message(int(admin_id), "🟢 Бот запущен и готов к работе.")
        except Exception as exc:
            logging.error("Failed to notify admin %s: %s", admin_id, exc)


async def on_shutdown(bot: Bot):
    config = load_config()
    for admin_id in config.ADMIN_IDS:
        try:
            await bot.send_message(int(admin_id), "🔴 Бот остановлен.")
        except Exception as exc:
            logging.error("Failed to notify admin %s: %s", admin_id, exc)


async def main():
    await setup_logging()
    logger = logging.getLogger(__name__)

    try:
        config = load_config()
        bot = Bot(token=config.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
        dp = Dispatcher()
        dp.startup.register(on_startup)
        dp.shutdown.register(on_shutdown)

        db = await init_db()
        subscription_service = SubscriptionService(db)
        parser = SharedParserService(db, config, bot)

        dp.include_router(user_handlers.router)
        dp.include_router(admin_handlers.router)

        @dp.message(Command("ping"))
        async def ping(message: Message):
            await message.answer(
                "🏓 <b>Pong</b>\n\nБот отвечает на команды и находится в рабочем состоянии.",
                parse_mode="HTML",
            )

        @dp.message(Command("stats"))
        async def stats(message: Message):
            user_count = await subscription_service.get_user_count()
            filter_count = await subscription_service.get_filter_count()
            ad_count = await subscription_service.get_ad_count()
            await message.answer(
                "<b>Краткая статистика</b>\n\n"
                f"Пользователей: {user_count}\n"
                f"Подписок: {filter_count}\n"
                f"Объявлений: {ad_count}",
                parse_mode="HTML",
            )

        logger.info("Starting parser task")
        asyncio.create_task(parser.start())
        logger.info("Starting polling")
        await dp.start_polling(
            bot,
            subscription_service=subscription_service,
            allowed_updates=dp.resolve_used_update_types(),
        )
    except Exception as exc:
        logger.critical("Critical error: %s", exc, exc_info=True)
    finally:
        if "parser" in locals():
            await parser.close()
        if "db" in locals():
            await db.close()
        if "bot" in locals():
            await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Forced stop")
