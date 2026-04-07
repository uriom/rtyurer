import pytest

from services.subscription_service import InvalidFilterError, SubscriptionLimitExceeded


@pytest.mark.asyncio
async def test_create_user_filter_enforces_limit(subscription_service):
    await subscription_service.set_user_limit(1, 1)
    await subscription_service.create_user_filter(user_id=1, category="Phones", category_id="17010", keywords="iphone")

    with pytest.raises(SubscriptionLimitExceeded):
        await subscription_service.create_user_filter(user_id=1, category="Cars", category_id="10100", keywords="audi")


@pytest.mark.asyncio
async def test_block_user_creates_missing_user(subscription_service):
    await subscription_service.block_user(99)

    user = await subscription_service.get_user_by_id(99)

    assert user is not None
    assert user["allowed"] == 0


@pytest.mark.asyncio
async def test_update_filter_supports_category_id(subscription_service):
    filter_id = await subscription_service.create_user_filter(
        user_id=5,
        category="Phones",
        category_id="17010",
        keywords="iphone",
    )

    await subscription_service.update_filter(filter_id, category_id="17010")

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["category_id"] == "17010"


@pytest.mark.asyncio
async def test_create_user_filter_ignores_item_condition(subscription_service):
    filter_id = await subscription_service.create_user_filter(
        user_id=6,
        category="General",
        category_id="general",
        keywords="iphone",
        item_condition="new",
    )

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["item_condition"] == "all"


@pytest.mark.asyncio
async def test_update_filter_keeps_item_condition_disabled(subscription_service):
    filter_id = await subscription_service.create_user_filter(
        user_id=8,
        category="General",
        category_id="general",
        keywords="iphone",
        item_condition="used",
    )

    await subscription_service.update_filter(filter_id, category_id="17010")

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["category_id"] == "17010"
    assert saved_filter["item_condition"] == "all"


@pytest.mark.asyncio
async def test_create_user_filter_rejects_empty_required_fields(subscription_service):
    with pytest.raises(InvalidFilterError):
        await subscription_service.create_user_filter(user_id=1, category="", category_id="17010", keywords="iphone")

    with pytest.raises(InvalidFilterError):
        await subscription_service.create_user_filter(user_id=1, category="Phones", category_id="", keywords="iphone")

    with pytest.raises(InvalidFilterError):
        await subscription_service.create_user_filter(user_id=1, category="Phones", category_id="17010", keywords="")


@pytest.mark.asyncio
async def test_create_user_filter_respects_is_active_flag(subscription_service):
    filter_id = await subscription_service.create_user_filter(
        user_id=7,
        category="Phones",
        category_id="17010",
        keywords="iphone",
        is_active=0,
    )

    saved_filter = await subscription_service.get_filter_by_id(filter_id)
    assert saved_filter["is_active"] == 0
