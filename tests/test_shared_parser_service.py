import pytest

from services.shared_parser_service import SharedParserService


class DummyBot:
    def __init__(self):
        self.photo_calls = 0
        self.message_calls = 0
        self.sent_photos = []
        self.sent_messages = []

    async def send_photo(self, *args, **kwargs):
        self.photo_calls += 1
        self.sent_photos.append({"args": args, "kwargs": kwargs})
        return {"type": "photo"}

    async def send_message(self, *args, **kwargs):
        self.message_calls += 1
        self.sent_messages.append({"args": args, "kwargs": kwargs})
        return {"type": "message"}


@pytest.mark.asyncio
async def test_parse_listing_item_extracts_location_and_category(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    item = {
        "ad_id": "123",
        "subject": "iPhone 15",
        "price_byn": 250000,
        "currency": "BYN",
        "category": "phones",
        "ad_link": "https://www.kufar.by/item/123",
        "city": "minsk",
        "region_name": "minsk",
        "images": [{"media_storage": "rms", "path": "image.jpg"}],
    }

    parsed = parser.parse_listing_item(item, "17010")

    assert parsed["city"] == "minsk"
    assert parsed["region"] == "minsk"
    assert parsed["location_raw"] == "minsk"
    assert parsed["location_display"] == "minsk"
    assert parsed["category_id"] == "17010"
    assert parsed["price_value"] == 2500


@pytest.mark.asyncio
async def test_parse_listing_item_extracts_location_from_address_parameter(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    item = {
        "ad_id": "garage-1",
        "subject": "Гараж",
        "price_byn": 300000,
        "currency": "BYN",
        "category": "garages",
        "ad_link": "https://re.kufar.by/vi/garage-1",
        "account_parameters": [
            {"pl": "Адрес", "p": "address", "v": "Прушинских ул, Минск"},
        ],
    }

    parsed = parser.parse_listing_item(item, "20800")

    assert parsed["city"] == "minsk"
    assert parsed["region"] == "minsk"
    assert parsed["location_raw"] == item["account_parameters"][0]["v"]
    assert parsed["location_display"] == item["account_parameters"][0]["v"]


@pytest.mark.asyncio
async def test_parse_listing_item_keeps_auto_raw_location_for_districts(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    item = {
        "ad_id": "auto-1",
        "subject": "Audi A6",
        "price_byn": 4500000,
        "currency": "BYN",
        "category": "cars",
        "ad_link": "https://auto.kufar.by/vi/auto-1",
        "location_name": "\u041c\u0438\u043d\u0441\u043a, \u0421\u043e\u0432\u0435\u0442\u0441\u043a\u0438\u0439",
    }

    parsed = parser.parse_listing_item(item, "10100")

    assert parsed["city"] == "minsk"
    assert parsed["region"] == "minsk"
    assert parsed["location_raw"] == item["location_name"]
    assert parsed["location_display"] == item["location_name"]


@pytest.mark.asyncio
async def test_parse_listing_item_extracts_price_and_location_from_ad_parameters(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    item = {
        "ad_id": "phone-params-1",
        "subject": "iPhone 16 Pro",
        "price_byn": "260000",
        "currency": "BYR",
        "category": "phones",
        "ad_link": "https://www.kufar.by/item/phone-params-1",
        "ad_parameters": [
            {"pl": "Регион", "p": "region", "vl": "Минск"},
            {"pl": "Город / Район", "p": "area", "vl": "Минск"},
        ],
    }

    parsed = parser.parse_listing_item(item, "17010")

    assert parsed["price_value"] == 2600
    assert parsed["price"] == "2600 BYN"
    assert parsed["city"] == "minsk"
    assert parsed["region"] == "minsk"
    assert "Минск" in parsed["location_display"]


@pytest.mark.asyncio
async def test_parse_listing_item_extracts_item_condition_with_priority(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    item = {
        "ad_id": "general-condition-1",
        "subject": "iPhone 15",
        "price_byn": 250000,
        "currency": "BYN",
        "category": "general",
        "ad_link": "https://www.kufar.by/item/general-condition-1",
        "ad_parameters": [
            {"p": "condition", "v": "1", "vl": "Б/у"},
            {"pu": "cnd", "v": "2", "vl": "Новый"},
        ],
    }

    parsed = parser.parse_listing_item(item, "general")

    assert parsed["item_condition"] == "new"


@pytest.mark.asyncio
async def test_find_matching_ads_uses_region_and_city_filters(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ad({
        "id": "1",
        "title": "iPhone 15 Pro",
        "price": "2500 BYN",
        "price_value": 2500,
        "currency": "BYN",
        "city": "minsk",
        "region": "minsk",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/1",
        "created_at": "2026-03-27 10:00:00",
    })
    await parser.save_ad({
        "id": "2",
        "title": "iPhone 15 Pro",
        "price": "2500 BYN",
        "price_value": 2500,
        "currency": "BYN",
        "city": "brest",
        "region": "brest",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/2",
        "created_at": "2026-03-27 10:00:00",
    })

    matches = await parser.find_matching_ads(
        category_id="17010",
        keywords="iphone",
        region="minsk",
        city="minsk",
        limit=10,
    )

    assert [match["id"] for match in matches] == ["1"]


@pytest.mark.asyncio
async def test_find_matching_ads_filters_item_condition_only_for_general_category(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ads([
        {
            "id": "general-new",
            "title": "iPhone 15 Pro",
            "price": "2500 BYN",
            "price_value": 2500,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "general",
            "category_id": "general",
            "item_condition": "new",
            "image_url": None,
            "ad_url": "https://example.com/general-new",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "general-used",
            "title": "iPhone 15 Pro",
            "price": "2200 BYN",
            "price_value": 2200,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "general",
            "category_id": "general",
            "item_condition": "used",
            "image_url": None,
            "ad_url": "https://example.com/general-used",
            "created_at": "2026-03-27 10:00:01",
        },
        {
            "id": "phone-used-noop",
            "title": "iPhone 15 Pro",
            "price": "2100 BYN",
            "price_value": 2100,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "item_condition": "used",
            "image_url": None,
            "ad_url": "https://example.com/phone-used-noop",
            "created_at": "2026-03-27 10:00:02",
        },
    ])

    general_matches = await parser.find_matching_ads(
        category_id="general",
        keywords="iphone",
        region="minsk",
        city="minsk",
        item_condition="new",
        limit=10,
    )
    non_general_matches = await parser.find_matching_ads(
        category_id="17010",
        keywords="iphone",
        region="minsk",
        city="minsk",
        item_condition="new",
        limit=10,
    )

    assert [match["id"] for match in general_matches] == ["general-new"]
    assert [match["id"] for match in non_general_matches] == ["phone-used-noop"]


@pytest.mark.asyncio
async def test_find_matching_ads_prefers_newest_created_at_over_latest_parsed_at(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ads([
        {
            "id": "older-created-later-parsed",
            "title": "iPhone 15 Pro",
            "price": "2500 BYN",
            "price_value": 2500,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/older-created-later-parsed",
            "created_at": "2026-03-27T10:00:00Z",
        },
        {
            "id": "newer-created-earlier-parsed",
            "title": "iPhone 15 Pro",
            "price": "2600 BYN",
            "price_value": 2600,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/newer-created-earlier-parsed",
            "created_at": "2026-03-28T10:00:00Z",
        },
    ])

    await db.execute(
        "UPDATE ads SET parsed_at = '2026-03-29 10:00:00' WHERE id = ?",
        ("older-created-later-parsed",),
    )
    await db.execute(
        "UPDATE ads SET parsed_at = '2026-03-27 09:00:00' WHERE id = ?",
        ("newer-created-earlier-parsed",),
    )
    await db.commit()

    matches = await parser.find_matching_ads(
        category_id="17010",
        keywords="iphone",
        region="minsk",
        city="minsk",
        limit=10,
    )

    assert [match["id"] for match in matches[:2]] == [
        "newer-created-earlier-parsed",
        "older-created-later-parsed",
    ]


@pytest.mark.asyncio
async def test_find_matching_ads_requires_location_when_user_set_region_city(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ad({
        "id": "iphone-empty-location",
        "title": "iPhone 13",
        "price": "900 BYN",
        "price_value": 900,
        "currency": "BYN",
        "city": "",
        "region": "",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/iphone-empty-location",
        "created_at": "2026-03-27 10:00:00",
    })

    matches = await parser.find_matching_ads(
        category_id="17010",
        keywords="iphone",
        region="minsk",
        city="minsk",
        price_min=200,
        price_max=1000,
        limit=10,
    )

    assert matches == []


@pytest.mark.asyncio
async def test_find_matching_ads_uses_raw_location_for_auto_region(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ad({
        "id": "audi-grodno-region",
        "title": "Audi A4",
        "price": "22000 BYN",
        "price_value": 22000,
        "currency": "BYN",
        "city": "",
        "region": "",
        "location_raw": "\u0414\u0440\u0443\u0433\u0438\u0435 \u0433\u043e\u0440\u043e\u0434\u0430, \u0413\u0440\u043e\u0434\u043d\u0435\u043d\u0441\u043a\u0430\u044f \u043e\u0431\u043b.",
        "category": "cars",
        "category_id": "10100",
        "image_url": None,
        "ad_url": "https://example.com/audi-grodno-region",
        "created_at": "2026-03-27 10:00:00",
    })

    matches = await parser.find_matching_ads(
        category_id="10100",
        keywords="audi",
        region="grodno",
        city="",
        limit=10,
    )

    assert [match["id"] for match in matches] == ["audi-grodno-region"]


@pytest.mark.asyncio
async def test_find_matching_ads_uses_raw_location_for_realty_city(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ad({
        "id": "garage-minsk-district",
        "title": "garage minsk",
        "price": "18000 BYN",
        "price_value": 18000,
        "currency": "BYN",
        "city": "",
        "region": "",
        "location_raw": "\u041c\u0438\u043d\u0441\u043a\u0438\u0439 \u0440\u0430\u0439\u043e\u043d, \u041c\u0438\u043d\u0441\u043a\u0430\u044f \u043e\u0431\u043b.",
        "category": "garages",
        "category_id": "20800",
        "image_url": None,
        "ad_url": "https://example.com/garage-minsk-district",
        "created_at": "2026-03-27 10:00:00",
    })

    matches = await parser.find_matching_ads(
        category_id="20800",
        keywords="garage",
        region="minsk",
        city="minsk",
        limit=10,
    )

    assert [match["id"] for match in matches] == ["garage-minsk-district"]


@pytest.mark.asyncio
async def test_save_ads_and_bulk_mark_notifications(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (1, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (10, 1, 'phones', '17010', 'iphone 13 pro', 'minsk', 'minsk', 0, 0, 1, 1)
    """)
    await db.commit()

    await parser.save_ads([
        {
            "id": "1",
            "title": "iphone 13 pro",
            "price": "",
            "price_value": 0,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/1",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "2",
            "title": "iphone 13 pro max",
            "price": "2000 BYN",
            "price_value": 2000,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/2",
            "created_at": "2026-03-27 10:00:01",
        },
    ])

    await parser.mark_notifications_sent(1, ["1", "2"], 10)

    rows = await db.execute_fetchall("SELECT user_id, ad_id, filter_id FROM sent_notifications ORDER BY ad_id")
    assert rows == [(1, "1", 10), (1, "2", 10)]


@pytest.mark.asyncio
async def test_process_filter_skips_ad_without_price_when_price_filter_set(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)

    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (1, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (1, 'phones', '17010', 'iphone 13 pro', 'minsk', 'minsk', 1000, 3000, 0, 1)
    """)
    await db.commit()

    await parser.save_ad({
        "id": "noprice",
        "title": "iphone 13 pro",
        "price": "",
        "price_value": 0,
        "currency": "BYN",
        "city": "minsk",
        "region": "minsk",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/noprice",
        "created_at": "2026-03-27 10:00:00",
    })

    cursor = await db.execute("SELECT * FROM user_filters LIMIT 1")
    row = await cursor.fetchone()
    columns = [col[0] for col in cursor.description]
    filter_dict = dict(zip(columns, row))

    result = await parser.process_filter(filter_dict)

    assert result == []
    assert bot.message_calls == 0


@pytest.mark.asyncio
async def test_send_ad_to_user_prefers_raw_display_location_for_auto(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)

    await parser.send_ad_to_user(1, {
        "id": "auto-display-1",
        "title": "Audi A6 C7",
        "price": "45000 BYN",
        "city": "minsk",
        "region": "minsk",
        "location_raw": "Минск, Фрунзенский",
        "location_display": "Минск, Фрунзенский",
        "ad_url": "https://example.com/auto-display-1",
    }, send_photos=False)

    text = bot.sent_messages[0]["kwargs"]["text"]
    assert text == "🏷️ <b>Название:</b> Audi A6 C7\n💰 <b>Цена:</b> 45000 BYN\n📍 <b>Место:</b> Минск, Фрунзенский"


@pytest.mark.asyncio
async def test_send_ad_to_user_falls_back_to_human_location_from_keys(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)

    await parser.send_ad_to_user(1, {
        "id": "phone-display-1",
        "title": "iPhone 15",
        "price": "3000 BYN",
        "city": "minsk",
        "region": "minsk",
        "location_raw": "",
        "location_display": "",
        "ad_url": "https://example.com/phone-display-1",
    }, send_photos=False)

    text = bot.sent_messages[0]["kwargs"]["text"]
    assert text == "🏷️ <b>Название:</b> iPhone 15\n💰 <b>Цена:</b> 3000 BYN\n📍 <b>Место:</b> Минск"


@pytest.mark.asyncio
async def test_send_ad_to_user_uses_fallbacks_without_price_and_place(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)

    await parser.send_ad_to_user(1, {
        "id": "empty-display-1",
        "title": "iPhone 13 Pro",
        "price": "",
        "price_value": 0,
        "city": "",
        "region": "",
        "location_raw": "",
        "location_display": "",
        "ad_url": "https://example.com/empty-display-1",
    }, send_photos=False)

    assert bot.message_calls == 1
    text = bot.sent_messages[0]["kwargs"]["text"]
    assert text == "🏷️ <b>Название:</b> iPhone 13 Pro\n💰 <b>Цена:</b> Не указана\n📍 <b>Место:</b> Не указано"


@pytest.mark.asyncio
async def test_process_filter_skips_unknown_price_when_price_filter_is_set(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (22, 1, 10)")
    await db.commit()

    await parser.save_ad({
        "id": "unknown-price-1",
        "title": "iPhone 16 Pro Max",
        "price": "",
        "price_value": 0,
        "currency": "BYR",
        "city": "",
        "region": "",
        "location_raw": "",
        "location_display": "",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://www.kufar.by/item/unknown-price-1",
        "created_at": "2026-03-27 10:00:00",
    })

    result = await parser.process_filter({
        "id": 302,
        "user_id": 22,
        "category": "phones",
        "category_id": "17010",
        "keywords": "iphone",
        "region": "all",
        "city": "",
        "price_min": 100,
        "price_max": 1000,
        "send_photos": 0,
        "is_active": 1,
    })

    assert result == []
    assert bot.message_calls == 0


@pytest.mark.asyncio
async def test_process_filter_applies_item_condition_for_general_only(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (23, 1, 10)")
    await db.commit()

    await parser.save_ads([
        {
            "id": "process-general-new",
            "title": "iPhone 16 Pro Max",
            "price": "2600 BYN",
            "price_value": 2600,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "general",
            "category_id": "general",
            "item_condition": "new",
            "image_url": None,
            "ad_url": "https://example.com/process-general-new",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "process-general-used",
            "title": "iPhone 16 Pro Max",
            "price": "2400 BYN",
            "price_value": 2400,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "general",
            "category_id": "general",
            "item_condition": "used",
            "image_url": None,
            "ad_url": "https://example.com/process-general-used",
            "created_at": "2026-03-27 10:00:01",
        },
        {
            "id": "process-phones-used",
            "title": "iPhone 16 Pro Max",
            "price": "2300 BYN",
            "price_value": 2300,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "item_condition": "used",
            "image_url": None,
            "ad_url": "https://example.com/process-phones-used",
            "created_at": "2026-03-27 10:00:02",
        },
    ])

    general_result = await parser.process_filter({
        "id": 303,
        "user_id": 23,
        "category": "general",
        "category_id": "general",
        "keywords": "iphone",
        "region": "minsk",
        "city": "minsk",
        "price_min": 0,
        "price_max": 0,
        "send_photos": 0,
        "is_active": 1,
        "item_condition": "new",
    })
    non_general_result = await parser.process_filter({
        "id": 304,
        "user_id": 23,
        "category": "phones",
        "category_id": "17010",
        "keywords": "iphone",
        "region": "minsk",
        "city": "minsk",
        "price_min": 0,
        "price_max": 0,
        "send_photos": 0,
        "is_active": 1,
        "item_condition": "new",
    }, sent_ids=set(general_result))

    assert general_result == ["process-general-new"]
    assert non_general_result == ["process-phones-used"]


@pytest.mark.asyncio
async def test_find_matching_ads_skips_unknown_price_when_price_filter_is_set(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    await parser.save_ads([
        {
            "id": "unknown-price-search",
            "title": "iPhone 16 Pro Max",
            "price": "",
            "price_value": 0,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/unknown-price-search",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "known-price-search",
            "title": "iPhone 16 Pro Max",
            "price": "2500 BYN",
            "price_value": 2500,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/known-price-search",
            "created_at": "2026-03-27 10:00:01",
        },
    ])

    matches = await parser.find_matching_ads(
        category_id="17010",
        keywords="iphone",
        region="minsk",
        city="minsk",
        price_min=1000,
        price_max=3000,
        limit=10,
    )

    assert [match["id"] for match in matches] == ["known-price-search"]


@pytest.mark.asyncio
async def test_mark_notifications_sent_skips_removed_filter_without_crashing(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (31, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (401, 31, 'phones', '17010', 'iphone', 'minsk', 'minsk', 0, 0, 1, 1)
    """)
    await db.commit()

    await parser.save_ad({
        "id": "removed-filter-ad",
        "title": "iPhone 15",
        "price": "2000 BYN",
        "price_value": 2000,
        "currency": "BYN",
        "city": "minsk",
        "region": "minsk",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/removed-filter-ad",
        "created_at": "2026-03-27 10:00:00",
    })

    await db.execute("DELETE FROM user_filters WHERE id = 401")
    await db.commit()

    await parser.mark_notifications_sent(31, ["removed-filter-ad"], 401)

    rows = await db.execute_fetchall("SELECT user_id, ad_id, filter_id FROM sent_notifications")
    assert rows == []


@pytest.mark.asyncio
async def test_mark_notifications_sent_skips_missing_ads_without_crashing(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (32, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (402, 32, 'phones', '17010', 'iphone', 'minsk', 'minsk', 0, 0, 1, 1)
    """)
    await db.commit()

    await parser.save_ad({
        "id": "deleted-ad-before-mark",
        "title": "iPhone 15",
        "price": "2000 BYN",
        "price_value": 2000,
        "currency": "BYN",
        "city": "minsk",
        "region": "minsk",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/deleted-ad-before-mark",
        "created_at": "2026-03-27 10:00:00",
    })

    await db.execute("DELETE FROM ads WHERE id = ?", ("deleted-ad-before-mark",))
    await db.commit()

    await parser.mark_notifications_sent(32, ["deleted-ad-before-mark"], 402)

    rows = await db.execute_fetchall("SELECT user_id, ad_id, filter_id FROM sent_notifications")
    assert rows == []


@pytest.mark.asyncio
async def test_mark_matching_ads_as_seen_uses_validated_matches(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (33, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (403, 33, 'phones', '17010', 'iphone', 'minsk', 'minsk', 1000, 3000, 1, 1)
    """)
    await db.commit()

    await parser.save_ads([
        {
            "id": "seen-invalid-price",
            "title": "iPhone 15",
            "price": "",
            "price_value": 0,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/seen-invalid-price",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "seen-valid-price",
            "title": "iPhone 15",
            "price": "2500 BYN",
            "price_value": 2500,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/seen-valid-price",
            "created_at": "2026-03-27 10:00:01",
        },
    ])

    await parser.mark_matching_ads_as_seen(
        user_id=33,
        filter_id=403,
        category_id="17010",
        keywords="iphone",
        region="minsk",
        city="minsk",
        price_min=1000,
        price_max=3000,
    )

    rows = await db.execute_fetchall(
        "SELECT ad_id FROM sent_notifications WHERE user_id = 33 ORDER BY ad_id"
    )
    assert rows == [("seen-valid-price",)]


@pytest.mark.asyncio
async def test_mark_matching_ads_as_seen_marks_more_than_default_fetch_limit(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (34, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (404, 34, 'phones', '17010', 'iphone', 'all', '', 0, 0, 1, 1)
    """)
    await db.commit()

    await parser.save_ads([
        {
            "id": f"bulk-seen-{index:03d}",
            "title": f"iPhone bulk {index}",
            "price": "1000 BYN",
            "price_value": 1000,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": f"https://example.com/bulk-seen-{index:03d}",
            "created_at": f"2026-03-27 10:00:{index % 60:02d}",
        }
        for index in range(75)
    ])

    await parser.mark_matching_ads_as_seen(
        user_id=34,
        filter_id=404,
        category_id="17010",
        keywords="iphone",
        region="all",
        city="",
        price_min=0,
        price_max=0,
    )

    rows = await db.execute_fetchall(
        "SELECT COUNT(*) FROM sent_notifications WHERE user_id = 34 AND filter_id = 404"
    )
    assert rows[0][0] == 75


@pytest.mark.asyncio
async def test_mark_matching_ads_as_seen_applies_item_condition_for_general(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (35, 1, 10)")
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active, item_condition)
        VALUES (405, 35, 'general', 'general', 'iphone', 'all', '', 0, 0, 1, 1, 'used')
    """)
    await db.commit()

    await parser.save_ads([
        {
            "id": "seen-general-new",
            "title": "iPhone 15",
            "price": "2500 BYN",
            "price_value": 2500,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "general",
            "category_id": "general",
            "item_condition": "new",
            "image_url": None,
            "ad_url": "https://example.com/seen-general-new",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "seen-general-used",
            "title": "iPhone 15",
            "price": "2200 BYN",
            "price_value": 2200,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "general",
            "category_id": "general",
            "item_condition": "used",
            "image_url": None,
            "ad_url": "https://example.com/seen-general-used",
            "created_at": "2026-03-27 10:00:01",
        },
    ])

    await parser.mark_matching_ads_as_seen(
        user_id=35,
        filter_id=405,
        category_id="general",
        keywords="iphone",
        region="all",
        city="",
        price_min=0,
        price_max=0,
        item_condition="used",
    )

    rows = await db.execute_fetchall(
        "SELECT ad_id FROM sent_notifications WHERE user_id = 35 AND filter_id = 405 ORDER BY ad_id"
    )
    assert rows == [("seen-general-used",)]


@pytest.mark.asyncio
async def test_build_location_raw_ignores_non_location_account_parameters(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)

    item = {
        "ad_id": "phone-1",
        "subject": "iPhone 13 Pro 128 GB",
        "price_byn": 125000,
        "currency": "BYN",
        "category": "phones",
        "ad_link": "https://www.kufar.by/item/phone-1",
        "account_parameters": [
            {"pl": "Имя", "p": "name", "v": "Алексей"},
            {"pl": "УНП", "p": "vat_number", "v": "123456789"},
            {"pl": "Адрес торговой точки", "p": "shop_address", "v": "Минск, Фрунзенский район"},
        ],
    }

    parsed = parser.parse_listing_item(item, "17010")

    assert parsed["location_raw"] == "Минск, Фрунзенский район"
    assert parsed["location_display"] == "Минск, Фрунзенский район"


@pytest.mark.asyncio
async def test_backfill_existing_ads_populates_display_and_price(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await parser.save_ad({
        "id": "backfill-1",
        "title": "iPhone 13 Pro",
        "price": "",
        "price_value": 2500,
        "currency": "BYN",
        "city": "minsk",
        "region": "minsk",
        "location_raw": "",
        "location_display": "",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/backfill-1",
        "created_at": "2026-03-28 10:00:00",
    })

    await parser.backfill_existing_ads()

    cursor = await db.execute(
        "SELECT price, location_display FROM ads WHERE id = ?",
        ("backfill-1",),
    )
    row = await cursor.fetchone()
    assert row == ("2500 BYN", "Минск")


async def _seed_ads_for_business_filters(parser):
    await parser.save_ads([
        {
            "id": "garage-ok",
            "title": "Гараж в Минске",
            "price": "20000 BYN",
            "price_value": 20000,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "garages",
            "category_id": "20800",
            "image_url": None,
            "ad_url": "https://example.com/garage-ok",
            "created_at": "2026-03-27 10:00:00",
        },
        {
            "id": "garage-expensive",
            "title": "Гараж в Минске дорогой",
            "price": "70000 BYN",
            "price_value": 70000,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "garages",
            "category_id": "20800",
            "image_url": None,
            "ad_url": "https://example.com/garage-expensive",
            "created_at": "2026-03-27 10:00:01",
        },
        {
            "id": "iphone-ok",
            "title": "iPhone 14 Pro 256GB",
            "price": "3200 BYN",
            "price_value": 3200,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/iphone-ok",
            "created_at": "2026-03-27 10:00:02",
        },
        {
            "id": "iphone-expensive",
            "title": "iPhone 15 Pro Max 1TB",
            "price": "6500 BYN",
            "price_value": 6500,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "phones",
            "category_id": "17010",
            "image_url": None,
            "ad_url": "https://example.com/iphone-expensive",
            "created_at": "2026-03-27 10:00:03",
        },
        {
            "id": "ps-ok",
            "title": "PlayStation 5 Slim",
            "price": "1800 BYN",
            "price_value": 1800,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "electronics",
            "category_id": "15000",
            "image_url": None,
            "ad_url": "https://example.com/ps-ok",
            "created_at": "2026-03-27 10:00:04",
        },
        {
            "id": "ps-wrong-category",
            "title": "PlayStation 5 Slim",
            "price": "1700 BYN",
            "price_value": 1700,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "computers",
            "category_id": "16000",
            "image_url": None,
            "ad_url": "https://example.com/ps-wrong-category",
            "created_at": "2026-03-27 10:00:05",
        },
        {
            "id": "audi-ok",
            "title": "Audi A6 C7",
            "price": "45000 BYN",
            "price_value": 45000,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "cars",
            "category_id": "10100",
            "image_url": None,
            "ad_url": "https://example.com/audi-ok",
            "created_at": "2026-03-27 10:00:06",
        },
        {
            "id": "audi-expensive",
            "title": "Audi Q8",
            "price": "150000 BYN",
            "price_value": 150000,
            "currency": "BYN",
            "city": "minsk",
            "region": "minsk",
            "category": "cars",
            "category_id": "10100",
            "image_url": None,
            "ad_url": "https://example.com/audi-expensive",
            "created_at": "2026-03-27 10:00:07",
        },
    ])


@pytest.mark.asyncio
async def test_find_matching_ads_for_requested_business_filters(db):
    parser = SharedParserService(db, None, DummyBot(), create_session=False)
    await _seed_ads_for_business_filters(parser)

    garages = await parser.find_matching_ads(category_id="20800", keywords="гараж", price_min=0, price_max=50000, limit=10)
    iphones = await parser.find_matching_ads(category_id="17010", keywords="iphone", price_min=0, price_max=5000, limit=10)
    playstations = await parser.find_matching_ads(category_id="15000", keywords="playstation", price_min=0, price_max=3000, limit=10)
    audis = await parser.find_matching_ads(category_id="10100", keywords="audi", price_min=0, price_max=100000, limit=10)

    assert [ad["id"] for ad in garages] == ["garage-ok"]
    assert [ad["id"] for ad in iphones] == ["iphone-ok"]
    assert [ad["id"] for ad in playstations] == ["ps-ok"]
    assert [ad["id"] for ad in audis] == ["audi-ok"]


@pytest.mark.asyncio
async def test_process_filter_sends_only_expected_ads_for_business_filters(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)
    await _seed_ads_for_business_filters(parser)

    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (10, 1, 10)")
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (11, 1, 10)")
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (12, 1, 10)")
    await db.execute("INSERT INTO users (id, allowed, subscription_limit) VALUES (13, 1, 10)")

    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (101, 10, 'garages', '20800', 'гараж', 'all', '', 0, 50000, 0, 1)
    """)
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (102, 11, 'phones', '17010', 'iphone', 'all', '', 0, 5000, 0, 1)
    """)
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (103, 12, 'electronics', '15000', 'playstation', 'all', '', 0, 3000, 0, 1)
    """)
    await db.execute("""
        INSERT INTO user_filters (id, user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active)
        VALUES (104, 13, 'cars', '10100', 'audi', 'all', '', 0, 100000, 0, 1)
    """)
    await db.commit()

    cursor = await db.execute("SELECT * FROM user_filters ORDER BY id")
    rows = await cursor.fetchall()
    columns = [col[0] for col in cursor.description]

    for row in rows:
        await parser.process_filter(dict(zip(columns, row)))

    sent_urls = [
        call["kwargs"]["reply_markup"].inline_keyboard[0][0].url
        for call in bot.sent_messages
    ]

    assert sent_urls == [
        "https://example.com/garage-ok",
        "https://example.com/iphone-ok",
        "https://example.com/ps-ok",
        "https://example.com/audi-ok",
    ]


@pytest.mark.asyncio
async def test_process_filter_skips_invalid_filter_without_required_fields(db):
    bot = DummyBot()
    parser = SharedParserService(db, None, bot, create_session=False)

    await parser.save_ad({
        "id": "any-ad",
        "title": "iPhone 15",
        "price": "3000 BYN",
        "price_value": 3000,
        "currency": "BYN",
        "city": "minsk",
        "region": "minsk",
        "category": "phones",
        "category_id": "17010",
        "image_url": None,
        "ad_url": "https://example.com/any-ad",
        "created_at": "2026-03-27 10:00:00",
    })

    invalid_filter = {
        "id": 1,
        "user_id": 1,
        "category": "",
        "category_id": "",
        "keywords": "",
        "region": "",
        "city": "",
        "price_min": 0,
        "price_max": 0,
        "send_photos": 0,
        "is_active": 1,
    }

    sent = await parser.process_filter(invalid_filter)

    assert sent == []
    assert bot.message_calls == 0
