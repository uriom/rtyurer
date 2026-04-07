import pytest

from tests.e2e_harness import build_test_app


GENERAL_CATEGORY = "🛍 Остальной Kufar"
AUTO_CATEGORY = "🚗 Авто"
GARAGE_CATEGORY = "🏠 Гараж"


@pytest.mark.asyncio
async def test_e2e_start_command_shows_welcome_and_menu(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()

    await app.send_message(user_id=555, text="/start", subscription_service=subscription_service)

    texts = app.texts_for_chat(555)
    assert len(texts) == 1
    assert "Добро пожаловать" in texts[0]
    assert "Добавить подписку" in texts[0]

    user = await subscription_service.get_user_by_id(555)
    assert user is not None


@pytest.mark.asyncio
async def test_e2e_create_subscription_flow_persists_filter(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()
    user_id = 556

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data=f"cat:{GENERAL_CATEGORY}", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="iphone 13 pro", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="region:Минск и область", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="city:Минск", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="photo:yes", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="200-400", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="save_filter", subscription_service=subscription_service)

    filters = await subscription_service.get_user_filters(user_id)
    assert len(filters) == 1

    saved_filter = filters[0]
    assert saved_filter["category"] == GENERAL_CATEGORY
    assert saved_filter["category_id"] == "general"
    assert saved_filter["keywords"] == "iphone 13 pro"
    assert saved_filter["region"] == "minsk"
    assert saved_filter["city"] == "minsk"
    assert saved_filter["price_min"] == 200
    assert saved_filter["price_max"] == 400
    assert saved_filter["send_photos"] == 1
    assert saved_filter["is_active"] == 1

    texts = app.texts_for_chat(user_id)
    assert any("Шаг 1 из 5" in text for text in texts)
    assert any("Подписка готова к сохранению" in text for text in texts)
    assert any("Подписка сохранена" in text for text in texts)


@pytest.mark.asyncio
async def test_e2e_back_from_keywords_returns_to_category(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()
    user_id = 562

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data=f"cat:{GENERAL_CATEGORY}", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="/back", subscription_service=subscription_service)

    texts = app.texts_for_chat(user_id)
    assert any("Шаг 1 из 5. Категория" in text for text in texts)
    filters = await subscription_service.get_user_filters(user_id)
    assert filters == []


@pytest.mark.asyncio
async def test_e2e_new_subscription_marks_existing_backlog_as_seen(subscription_service, db, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    await db.executemany(
        """
        INSERT INTO ads (
            id, title, title_search, price, price_value, currency, city, region, category,
            category_id, image_url, ad_url, created_at, parsed_at, is_active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'), 1)
        """,
        [
            (
                "iphone-backlog-1",
                "iPhone 13",
                "iphone 13",
                "900 BYN",
                900,
                "BYN",
                "",
                "",
                GENERAL_CATEGORY,
                "general",
                "",
                "https://example.com/iphone-backlog-1",
            ),
            (
                "iphone-backlog-2",
                "iPhone XR",
                "iphone xr",
                "0 BYN",
                0,
                "BYN",
                "",
                "",
                GENERAL_CATEGORY,
                "general",
                "",
                "https://example.com/iphone-backlog-2",
            ),
        ],
    )
    await db.commit()

    app = build_test_app()
    user_id = 558

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data=f"cat:{GENERAL_CATEGORY}", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="iphone", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="region:Все регионы", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="photo:no", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="0-1000", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="save_filter", subscription_service=subscription_service)

    rows = await db.execute_fetchall(
        "SELECT ad_id FROM sent_notifications WHERE user_id = ? ORDER BY ad_id",
        (user_id,),
    )
    assert rows == [("iphone-backlog-1",)]


@pytest.mark.asyncio
async def test_e2e_user_can_save_region_without_city(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()
    user_id = 559

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data=f"cat:{GENERAL_CATEGORY}", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="iphone", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="region:Минск и область", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="city:__all__", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="photo:no", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="100-500", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="save_filter", subscription_service=subscription_service)

    filters = await subscription_service.get_user_filters(user_id)
    assert len(filters) == 1
    assert filters[0]["region"] == "minsk"
    assert filters[0]["city"] == ""


@pytest.mark.asyncio
async def test_e2e_user_can_create_nine_requested_subscriptions(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()
    user_id = 560

    scenarios = [
        (GENERAL_CATEGORY, "Iphone", "Минск и область", "Минск", "100-500"),
        (AUTO_CATEGORY, "audi", "Минск и область", "Минск", "100-100000"),
        (GARAGE_CATEGORY, "гараж", "Минск и область", "Минск", "100-100000"),
        (GENERAL_CATEGORY, "Iphone", "Брестская область", "Брест", "100-500"),
        (AUTO_CATEGORY, "audi", "Брестская область", "Брест", "100-100000"),
        (GARAGE_CATEGORY, "гараж", "Брестская область", "Брест", "100-100000"),
        (GENERAL_CATEGORY, "Iphone", "Минск и область", "__all__", "100-500"),
        (AUTO_CATEGORY, "audi", "Минск и область", "__all__", "100-100000"),
        (GARAGE_CATEGORY, "гараж", "Минск и область", "__all__", "100-100000"),
    ]

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)

    for category, keywords, region, city, price in scenarios:
        await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
        await app.click_callback(user_id=user_id, data=f"cat:{category}", subscription_service=subscription_service)
        await app.send_message(user_id=user_id, text=keywords, subscription_service=subscription_service)
        await app.click_callback(user_id=user_id, data=f"region:{region}", subscription_service=subscription_service)
        await app.click_callback(user_id=user_id, data=f"city:{city}", subscription_service=subscription_service)
        await app.click_callback(user_id=user_id, data="photo:no", subscription_service=subscription_service)
        await app.send_message(user_id=user_id, text=price, subscription_service=subscription_service)
        await app.click_callback(user_id=user_id, data="save_filter", subscription_service=subscription_service)

    filters = await subscription_service.get_user_filters(user_id)
    assert len(filters) == 9
    assert sum(1 for current_filter in filters if current_filter["city"] == "") == 3


@pytest.mark.asyncio
async def test_e2e_initial_preview_respects_listing_price_without_detail_fetch(subscription_service, db, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    await db.execute(
        """
        INSERT INTO ads (
            id, title, title_search, price, price_value, currency, city, region, location_raw, location_display,
            category, category_id, image_url, ad_url, created_at, parsed_at, is_active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'), 1)
        """,
        (
            "iphone-16-preview",
            "iPhone 16 Pro",
            "iphone 16 pro",
            "2600 BYN",
            2600,
            "BYN",
            "minsk",
            "minsk",
            "Минск",
            "Минск",
            GENERAL_CATEGORY,
            "general",
            "",
            "https://www.kufar.by/item/iphone-16-preview",
        ),
    )
    await db.commit()

    app = build_test_app()
    user_id = 561

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data=f"cat:{GENERAL_CATEGORY}", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="iphone", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="region:Все регионы", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="photo:no", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="100-1000", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="save_filter", subscription_service=subscription_service)

    texts = app.texts_for_chat(user_id)
    assert not any("iPhone 16 Pro" in text for text in texts)


@pytest.mark.asyncio
async def test_e2e_user_can_delete_subscription(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()
    user_id = 557

    await subscription_service.create_user_filter(
        user_id=user_id,
        category=GENERAL_CATEGORY,
        category_id="general",
        keywords="iphone",
        region="minsk",
        city="minsk",
    )

    await app.send_message(user_id=user_id, text="🗑️ Удалить подписку", subscription_service=subscription_service)
    filters = await subscription_service.get_user_filters(user_id)
    await app.click_callback(user_id=user_id, data=f"delfilter:{filters[0]['id']}", subscription_service=subscription_service)

    assert await subscription_service.get_user_filters(user_id) == []
    assert any("Подписка удалена" in text for text in app.texts_for_chat(user_id))


@pytest.mark.asyncio
async def test_e2e_auto_subscription_keeps_flow_without_condition_step(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "1")
    monkeypatch.setenv("PARSER_INTERVAL", "60")
    app = build_test_app()
    user_id = 563

    await app.send_message(user_id=user_id, text="/start", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="➕ Добавить подписку", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data=f"cat:{AUTO_CATEGORY}", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="audi", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="region:Минск и область", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="city:Минск", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="photo:no", subscription_service=subscription_service)
    await app.send_message(user_id=user_id, text="100-100000", subscription_service=subscription_service)
    await app.click_callback(user_id=user_id, data="save_filter", subscription_service=subscription_service)

    texts = app.texts_for_chat(user_id)
    assert not any("Фильтр по состоянию" in text for text in texts)


@pytest.mark.asyncio
async def test_e2e_admin_can_add_user_and_change_limit(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "9001")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    app = build_test_app()

    await app.send_message(user_id=9001, text="/admin", subscription_service=subscription_service)
    await app.click_callback(user_id=9001, data="admin:add_user", subscription_service=subscription_service)
    await app.send_message(user_id=9001, text="777001", subscription_service=subscription_service)

    saved_user = await subscription_service.get_user_by_id(777001)
    assert saved_user is not None
    assert any("добавлен в базу" in text for text in app.texts_for_chat(9001))

    await app.click_callback(user_id=9001, data="admin:user:777001", subscription_service=subscription_service)
    await app.click_callback(user_id=9001, data="admin:limit:777001", subscription_service=subscription_service)
    await app.send_message(user_id=9001, text="7", subscription_service=subscription_service)

    saved_user = await subscription_service.get_user_by_id(777001)
    assert saved_user["subscription_limit"] == 7
    assert any("изменён на 7" in text for text in app.texts_for_chat(9001))


@pytest.mark.asyncio
async def test_e2e_admin_can_search_ad_by_id(subscription_service, db, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456:TESTTOKEN")
    monkeypatch.setenv("ADMIN_IDS", "9001")
    monkeypatch.setenv("PARSER_INTERVAL", "60")

    await db.execute(
        """
        INSERT INTO ads (
            id, title, price, price_value, currency, city, region, category,
            category_id, image_url, ad_url, created_at, is_active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), 1)
        """,
        (
            "garage-search-1",
            "Гараж в центре",
            "25000 BYN",
            25000,
            "BYN",
            "minsk",
            "minsk",
            GARAGE_CATEGORY,
            "20800",
            "",
            "https://example.com/garage-search-1",
        ),
    )
    await db.commit()

    app = build_test_app()

    await app.send_message(user_id=9001, text="/admin", subscription_service=subscription_service)
    await app.click_callback(user_id=9001, data="admin:search_ads", subscription_service=subscription_service)
    await app.send_message(user_id=9001, text="garage-search-1", subscription_service=subscription_service)

    texts = app.texts_for_chat(9001)
    assert any("Карточка объявления" in text for text in texts)
    assert any("garage-search-1" in text for text in texts)
    assert any("https://example.com/garage-search-1" in text for text in texts)
