import pytest

from handlers.admin_handlers import (
    add_user_process,
    delete_all_filters,
    edit_filter_process,
    filter_details,
    search_ads_process,
    set_limit_process,
)
from handlers.constants import KUFAR_CATEGORIES, KUFAR_REGIONS


class DummyUser:
    def __init__(self, user_id):
        self.id = user_id


class DummyChat:
    def __init__(self, chat_id):
        self.id = chat_id


class DummyMessage:
    def __init__(self, user_id, text=""):
        self.from_user = DummyUser(user_id)
        self.chat = DummyChat(user_id)
        self.text = text
        self.answers = []
        self.edits = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))

    async def edit_text(self, text, **kwargs):
        self.edits.append((text, kwargs))


class DummyCallback:
    def __init__(self, user_id, data):
        self.from_user = DummyUser(user_id)
        self.message = DummyMessage(user_id)
        self.data = data
        self.answer_calls = []

    async def answer(self, text=None, **kwargs):
        self.answer_calls.append((text, kwargs))


class DummyState:
    def __init__(self, data=None):
        self.data = data or {}
        self.cleared = False

    async def get_data(self):
        return dict(self.data)

    async def update_data(self, **kwargs):
        self.data.update(kwargs)

    async def set_state(self, _state):
        return None

    async def clear(self):
        self.cleared = True
        self.data.clear()


@pytest.mark.asyncio
async def test_add_user_process_creates_user(subscription_service):
    state = DummyState()
    message = DummyMessage(user_id=777, text="123456")

    await add_user_process(message, state, subscription_service)

    saved_user = await subscription_service.get_user_by_id(123456)
    assert saved_user is not None
    assert state.cleared is True
    assert "123456" in message.answers[0][0]


@pytest.mark.asyncio
async def test_set_limit_process_updates_limit(subscription_service):
    state = DummyState({"user_id": 55})
    message = DummyMessage(user_id=1, text="3")

    await set_limit_process(message, state, subscription_service)

    saved_user = await subscription_service.get_user_by_id(55)
    assert saved_user["subscription_limit"] == 3
    assert state.cleared is True
    assert "3" in message.answers[0][0]


@pytest.mark.asyncio
async def test_delete_all_filters_removes_everything(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("ADMIN_IDS", "9001")

    user_id = 77
    await subscription_service.create_user_filter(user_id=user_id, category="A", category_id="1", keywords="alpha")
    await subscription_service.create_user_filter(user_id=user_id, category="B", category_id="2", keywords="beta")
    callback = DummyCallback(user_id=9001, data=f"admin:delall:{user_id}")

    await delete_all_filters(callback, subscription_service)

    assert await subscription_service.get_user_filters(user_id) == []
    assert "Удалено подписок: 2." in callback.message.edits[0][0]


@pytest.mark.asyncio
async def test_search_ads_process_returns_ad_card(subscription_service, db):
    await db.execute(
        """
        INSERT INTO ads (
            id, title, price, price_value, currency, city, region, category,
            category_id, image_url, ad_url, created_at, is_active
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), 1)
        """,
        (
            "ad-1",
            "iPhone 15 Pro",
            "3000 BYN",
            3000,
            "BYN",
            "minsk",
            "minsk",
            "📱 Телефоны и планшеты",
            "17010",
            "",
            "https://example.com/ad-1",
        ),
    )
    await db.commit()

    state = DummyState()
    message = DummyMessage(user_id=1, text="ad-1")

    await search_ads_process(message, state, subscription_service)

    assert state.cleared is True
    assert "iPhone 15 Pro" in message.answers[0][0]
    assert "https://example.com/ad-1" in message.answers[0][0]


@pytest.mark.asyncio
async def test_edit_filter_process_updates_category_id_and_region(subscription_service, db):
    filter_id = await subscription_service.create_user_filter(
        user_id=88,
        category="🛍 Остальной Kufar",
        category_id="general",
        region="minsk",
        city="minsk",
        keywords="iphone",
    )

    state = DummyState({"filter_id": filter_id, "edit_field": "category_id"})
    message = DummyMessage(user_id=1, text="10100")
    await edit_filter_process(message, state, subscription_service)

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["category_id"] == "10100"
    assert saved_filter["category"] == CATEGORY_NAME_BY_ID_FIXTURE("10100")

    region_state = DummyState({"filter_id": filter_id, "edit_field": "region"})
    region_message = DummyMessage(user_id=1, text="Все регионы")
    await edit_filter_process(region_message, region_state, subscription_service)

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["region"] == "all"
    assert saved_filter["city"] == ""


def CATEGORY_NAME_BY_ID_FIXTURE(category_id: str) -> str:
    for category_name, category_data in KUFAR_CATEGORIES.items():
        if category_data["id"] == category_id:
            return category_name
    raise AssertionError(f"Unknown category id in test fixture: {category_id}")


@pytest.mark.asyncio
async def test_edit_filter_process_validates_city_for_region(subscription_service):
    region_key = KUFAR_REGIONS["Минск и область"]["key"]
    filter_id = await subscription_service.create_user_filter(
        user_id=99,
        category="🚗 Авто",
        category_id="10100",
        region=region_key,
        city="minsk",
        keywords="bmw",
    )

    state = DummyState({"filter_id": filter_id, "edit_field": "city"})
    message = DummyMessage(user_id=1, text="Несуществующий город")

    await edit_filter_process(message, state, subscription_service)

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["city"] == "minsk"
    assert "Город не распознан" in message.answers[0][0]


@pytest.mark.asyncio
async def test_filter_details_shows_filter_card(subscription_service, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "test-token")
    monkeypatch.setenv("ADMIN_IDS", "9001")
    filter_id = await subscription_service.create_user_filter(
        user_id=103,
        category="🏠 Гараж",
        category_id="20800",
        region="minsk",
        city="minsk",
        keywords="гараж",
    )

    callback = DummyCallback(user_id=9001, data=f"admin:filter:{filter_id}")
    await filter_details(callback, subscription_service)

    assert "Подписка" in callback.message.edits[0][0]


@pytest.mark.asyncio
async def test_search_sources_service_crud(subscription_service):
    source_id = await subscription_service.create_search_source(
        url="https://example.com/kufar/general",
        category="🛍 Остальной Kufar",
        category_id="general",
    )

    source = await subscription_service.get_search_source_by_id(source_id)
    assert source["category_id"] == "general"
    assert source["is_active"] == 1

    await subscription_service.update_search_source(source_id, is_active=0, category="🚗 Авто", category_id="10100")
    source = await subscription_service.get_search_source_by_id(source_id)
    assert source["is_active"] == 0
    assert source["category_id"] == "10100"

    await subscription_service.delete_search_source(source_id)
    assert await subscription_service.get_search_source_by_id(source_id) is None
