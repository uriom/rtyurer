from aiogram import Bot
from config import load_config

async def notify_admins(message: str):
    cfg = load_config()
    bot = Bot(token=cfg.BOT_TOKEN)
    for aid in cfg.ADMIN_IDS:
        try:
            await bot.send_message(aid, f"⚠️ {message}")
        except Exception:
            pass
    await bot.session.close()
