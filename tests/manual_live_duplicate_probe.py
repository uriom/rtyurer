from __future__ import annotations

import asyncio
import json
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from db.database import init_db
from services.shared_parser_service import SharedParserService


class RecordingBot:
    def __init__(self) -> None:
        self.sent_messages: list[dict] = []
        self.sent_photos: list[dict] = []

    async def send_message(self, *args, **kwargs):
        self.sent_messages.append({"args": args, "kwargs": kwargs})
        return {"ok": True}

    async def send_photo(self, *args, **kwargs):
        self.sent_photos.append({"args": args, "kwargs": kwargs})
        return {"ok": True}


async def create_filters(db):
    await db.execute("INSERT OR REPLACE INTO users (id, allowed, subscription_limit) VALUES (1, 1, 50)")
    filters = [
        ("🏠 Гаражи", "20800", "гараж", 0, 50000),
        ("🏠 Гаражи", "20800", "гараж", 0, 50000),
        ("📱 Телефоны и планшеты", "17010", "iphone", 0, 5000),
        ("📱 Телефоны и планшеты", "17010", "iphone", 0, 5000),
        ("📺 Электроника", "15000", "playstation", 0, 3000),
        ("📺 Электроника", "15000", "playstation", 0, 3000),
        ("🚗 Авто", "10100", "audi", 0, 100000),
        ("🚗 Авто", "10100", "audi", 0, 100000),
    ]
    for category, category_id, keywords, price_min, price_max in filters:
        await db.execute(
            """
            INSERT INTO user_filters (
                user_id, category, category_id, keywords, region, city,
                price_min, price_max, send_photos, is_active
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, category, category_id, keywords, "all", "", price_min, price_max, 0, 1),
        )
    await db.commit()


async def snapshot(db):
    ads_count = (await db.execute_fetchall("SELECT COUNT(*) FROM ads"))[0][0]
    notifications_count = (await db.execute_fetchall("SELECT COUNT(*) FROM sent_notifications"))[0][0]
    latest_ads = await db.execute_fetchall(
        "SELECT id, title, category_id, price_value, parsed_at FROM ads ORDER BY parsed_at DESC, id DESC LIMIT 10"
    )
    return {
        "ads_count": ads_count,
        "notifications_count": notifications_count,
        "latest_ads": latest_ads,
    }


async def main():
    temp_dir = Path(tempfile.mkdtemp(prefix="gov-live-probe-"))
    db_path = temp_dir / "live_probe.db"
    db = await init_db(str(db_path))
    bot = RecordingBot()
    parser = SharedParserService(db, config=None, bot=bot, create_session=True)

    await create_filters(db)

    cycles = []
    try:
        for cycle in range(1, 11):
            before = await snapshot(db)
            before_sent = len(bot.sent_messages) + len(bot.sent_photos)

            await parser.parse_all_categories()
            await parser.match_and_notify()

            after = await snapshot(db)
            after_sent = len(bot.sent_messages) + len(bot.sent_photos)
            cycles.append(
                {
                    "cycle": cycle,
                    "ads_before": before["ads_count"],
                    "ads_after": after["ads_count"],
                    "notifications_before": before["notifications_count"],
                    "notifications_after": after["notifications_count"],
                    "messages_sent_this_cycle": after_sent - before_sent,
                    "latest_ads": after["latest_ads"][:5],
                }
            )
            if cycle < 10:
                await asyncio.sleep(60)

        urls = []
        for call in bot.sent_messages:
            text = call["kwargs"].get("text", "")
            urls.append(text.split("\n\n")[-1].replace("🔗 ", "").strip())
        for call in bot.sent_photos:
            reply_markup = call["kwargs"].get("reply_markup")
            if reply_markup and reply_markup.inline_keyboard:
                urls.append(reply_markup.inline_keyboard[0][0].url)

        url_counter = Counter(urls)
        duplicate_urls = {url: count for url, count in url_counter.items() if url and count > 1}
        grouped = defaultdict(list)
        for call in bot.sent_messages:
            text = call["kwargs"].get("text", "")
            grouped[text.split("\n")[0]].append(text.split("\n\n")[-1].replace("🔗 ", "").strip())

        result = {
            "temp_db": str(db_path),
            "cycles": cycles,
            "sent_message_count": len(bot.sent_messages),
            "sent_photo_count": len(bot.sent_photos),
            "unique_url_count": len({url for url in urls if url}),
            "duplicate_urls": duplicate_urls,
            "notifications_rows": await db.execute_fetchall(
                "SELECT user_id, ad_id, filter_id FROM sent_notifications ORDER BY ad_id, filter_id LIMIT 200"
            ),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        await parser.close()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
