import asyncio
import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from handlers.constants import KUFAR_CATEGORIES, KUFAR_REGIONS
from services.subscription_service import SubscriptionLimitExceeded, SubscriptionService
from utils.keyboard import (
    BUTTON_ADD_SUBSCRIPTION,
    BUTTON_BACK,
    BUTTON_DELETE_SUBSCRIPTION,
    BUTTON_HELP,
    BUTTON_MY_SUBSCRIPTIONS,
    LEGACY_BUTTON_ADD_SUBSCRIPTION,
    LEGACY_BUTTON_DELETE_SUBSCRIPTION,
    confirm_keyboard,
    main_menu,
)

router = Router()
logger = logging.getLogger(__name__)


class SubscriptionStates(StatesGroup):
    SELECT_CATEGORY = State()
    ENTER_KEYWORDS = State()
    SELECT_REGION = State()
    SELECT_CITY = State()
    SELECT_PHOTO = State()
    ENTER_PRICE = State()
    DELETE_FILTER = State()


BLOCKED_MESSAGE = (
    "⛔ Доступ к боту сейчас ограничен.\n\n"
    "Напишите администратору @kilupob, чтобы уточнить статус доступа."
)


HELP_TEXT = (
    "<b>Как работает бот</b>\n\n"
    "1. Вы создаёте подписку по одной из базовых категорий.\n"
    "2. Указываете точную фразу для поиска в заголовке объявления.\n"
    "3. При желании добавляете регион, город и диапазон цены.\n"
    "4. Бот почти сразу присылает новые объявления, которые подходят под фильтр.\n\n"
    "Важно:\n"
    "• ключевая фраза ищется только в заголовке\n"
    "• цена задаётся только в формате <code>мин-макс</code>\n"
    "• при создании подписки бот присылает одно самое свежее подходящее объявление для проверки"
)


GENERAL_CATEGORY_NAME = "🛍 Остальной Kufar"


def category_prompt():
    return "📂 <b>Шаг 1 из 5. Категория</b>\n\nВыберите раздел, который нужно отслеживать."


def keywords_prompt(category_name: str):
    return (
        f"📂 <b>Категория:</b> {category_name}\n\n"
        "🔎 <b>Шаг 2 из 5. Ключевая фраза</b>\n\n"
        "Введите точную фразу, которую нужно искать в заголовке объявления.\n"
        "Например: <code>iphone 13 pro</code>\n\n"
        "Поиск выполняется по заголовку и по точной фразе целиком.\n"
        "Чтобы вернуться назад, используйте /back."
    )


def region_prompt():
    return (
        "📍 <b>Шаг 3 из 5. Регион</b>\n\n"
        "Выберите регион. Если нужен поиск по всей стране, выберите вариант со всеми регионами."
    )


def city_prompt(region_name: str):
    return (
        f"📍 <b>Регион:</b> {region_name}\n\n"
        "🏙 <b>Шаг 4 из 5. Город</b>\n\n"
        "Выберите город. Если нужен весь регион, просто выберите общий вариант без города."
    )


def photo_prompt():
    return (
        "🖼 <b>Шаг 5 из 5. Фото</b>\n\n"
        "Выберите, присылать объявления с фото или только текстом и ссылкой."
    )


def price_prompt():
    return (
        "💰 <b>Фильтр по цене</b>\n\n"
        "Введите диапазон только в формате <code>мин-макс</code>.\n"
        "Например: <code>200-400</code>\n\n"
        "Если цена не важна, используйте /skip.\n"
        "Чтобы вернуться назад, используйте /back."
    )


def category_uses_item_condition(category_name: str) -> bool:
    return False


def item_condition_value(raw_value: str | None) -> str:
    return "all"


def item_condition_summary(category_name: str, raw_value: str | None) -> str:
    return "не используется"


async def check_not_blocked(message: Message, subscription_service: SubscriptionService) -> bool:
    if await subscription_service.is_user_blocked(message.from_user.id):
        await message.answer(BLOCKED_MESSAGE, reply_markup=main_menu())
        return False
    return True


@router.message(Command("start"))
async def on_start(message: Message, subscription_service: SubscriptionService):
    if not await check_not_blocked(message, subscription_service):
        return

    await subscription_service.ensure_user(message.from_user.id)
    await message.answer(
        "👋 <b>Добро пожаловать.</b>\n\n"
        "Этот бот отслеживает новые объявления на Kufar по выбранным категориям и сразу присылает то, что подходит под ваши фильтры.\n\n"
        "Начните с кнопки «Добавить подписку» или откройте раздел «Как это работает».",
        parse_mode="HTML",
        reply_markup=main_menu(),
    )


@router.message(Command("help"))
@router.message(F.text == BUTTON_HELP)
async def show_help(message: Message, subscription_service: SubscriptionService):
    if not await check_not_blocked(message, subscription_service):
        return
    await message.answer(HELP_TEXT, parse_mode="HTML", reply_markup=main_menu())


@router.message(F.text == BUTTON_BACK)
async def back_to_menu(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    if not await check_not_blocked(message, subscription_service):
        await state.clear()
        return
    await state.clear()
    await message.answer("Главное меню. Здесь можно управлять подписками и посмотреть подсказки.", reply_markup=main_menu())


@router.message(F.text == BUTTON_MY_SUBSCRIPTIONS)
async def my_subscriptions(message: Message, subscription_service: SubscriptionService):
    if not await check_not_blocked(message, subscription_service):
        return

    filters = await subscription_service.get_user_filters(message.from_user.id)
    if not filters:
        await message.answer(
            "📭 У вас пока нет подписок.\n\nНажмите «Добавить подписку», чтобы начать отслеживание.",
            reply_markup=main_menu(),
        )
        return

    lines = ["📋 <b>Ваши подписки</b>\n"]
    for current_filter in filters:
        lines.append(
            f"{'🟢' if current_filter.get('is_active') else '🔴'} <b>{current_filter.get('category', 'Без категории')}</b>\n"
            f"ID: <code>{current_filter['id']}</code>\n"
            f"Фраза: {current_filter.get('keywords') or '-'}\n"
            f"Регион: {current_filter.get('region') or 'все'}\n"
            f"Город: {current_filter.get('city') or 'все'}\n"
            f"Цена: {format_price_range(current_filter.get('price_min', 0), current_filter.get('price_max', 0))}\n"
            f"Фото: {'да' if current_filter.get('send_photos') == 1 else 'нет'}\n"
        )
    lines.append("Чтобы удалить фильтр, нажмите «Удалить подписку».")
    await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=main_menu())


def format_price_range(price_min: int, price_max: int) -> str:
    if price_min > 0 and price_max > 0:
        return f"{price_min}-{price_max} BYN"
    return "без ограничения"


@router.message(F.text == BUTTON_ADD_SUBSCRIPTION)
@router.message(F.text == LEGACY_BUTTON_ADD_SUBSCRIPTION)
async def add_subscription_start(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    if not await check_not_blocked(message, subscription_service):
        return

    user = await subscription_service.get_user_by_id(message.from_user.id)
    filters = await subscription_service.get_user_filters(message.from_user.id)
    subscription_limit = user.get("subscription_limit", 10) if user else 10
    if len(filters) >= subscription_limit:
        await message.answer(
            "⛔ Вы достигли лимита подписок.\n\n"
            f"Сейчас доступно: {subscription_limit} фильтр(ов).\n"
            "Удалите одну из текущих подписок или обратитесь к администратору.",
            reply_markup=main_menu(),
        )
        return

    await message.answer(category_prompt(), parse_mode="HTML", reply_markup=build_category_keyboard())
    await state.set_state(SubscriptionStates.SELECT_CATEGORY)


def build_category_keyboard():
    buttons = [[InlineKeyboardButton(text=name, callback_data=f"cat:{name}")] for name in KUFAR_CATEGORIES]
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("cat:"), SubscriptionStates.SELECT_CATEGORY)
async def process_category(callback: CallbackQuery, state: FSMContext):
    category_name = callback.data.replace("cat:", "")
    await state.update_data(category=category_name)
    await state.set_state(SubscriptionStates.ENTER_KEYWORDS)
    await callback.message.edit_text(keywords_prompt(category_name), parse_mode="HTML")
    await callback.answer()


@router.message(SubscriptionStates.ENTER_KEYWORDS)
async def process_keywords(message: Message, state: FSMContext):
    keywords = (message.text or "").strip()
    if keywords == "/back":
        await go_back(message, state)
        return
    if keywords.startswith("/"):
        await message.answer("На этом шаге доступна только команда /back. Введите ключевую фразу или вернитесь назад.")
        return
    if not keywords:
        await message.answer("Ключевая фраза обязательна. Введите её целиком.")
        return
    await state.update_data(keywords=keywords)
    await state.set_state(SubscriptionStates.SELECT_REGION)
    await message.answer(region_prompt(), parse_mode="HTML", reply_markup=build_region_keyboard())


@router.message(Command("skip"))
async def skip_step(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state == SubscriptionStates.ENTER_PRICE:
        await state.update_data(price_min=0, price_max=0)
        await confirm_and_save(message, state)
        return
    await message.answer("Пропуск доступен только на шаге цены.")


@router.message(Command("back"))
async def go_back(message: Message, state: FSMContext):
    current_state = await state.get_state()
    data = await state.get_data()

    if current_state == SubscriptionStates.ENTER_KEYWORDS:
        await state.set_state(SubscriptionStates.SELECT_CATEGORY)
        await message.answer(category_prompt(), parse_mode="HTML", reply_markup=build_category_keyboard())
        return
    if current_state == SubscriptionStates.SELECT_REGION:
        await state.set_state(SubscriptionStates.ENTER_KEYWORDS)
        await message.answer(keywords_prompt(data.get("category", "")), parse_mode="HTML")
        return
    if current_state == SubscriptionStates.SELECT_CITY:
        await state.set_state(SubscriptionStates.SELECT_REGION)
        await message.answer(region_prompt(), parse_mode="HTML", reply_markup=build_region_keyboard())
        return
    if current_state == SubscriptionStates.SELECT_PHOTO:
        region_name = data.get("region_name", "")
        cities = KUFAR_REGIONS.get(region_name, {}).get("cities", {})
        if cities:
            await state.set_state(SubscriptionStates.SELECT_CITY)
            await message.answer(city_prompt(region_name), parse_mode="HTML", reply_markup=build_city_keyboard(cities))
        else:
            await state.set_state(SubscriptionStates.SELECT_REGION)
            await message.answer(region_prompt(), parse_mode="HTML", reply_markup=build_region_keyboard())
        return
    if current_state == SubscriptionStates.ENTER_PRICE:
        await state.set_state(SubscriptionStates.SELECT_PHOTO)
        await message.answer(photo_prompt(), parse_mode="HTML", reply_markup=build_photo_keyboard(photo_back_callback(data)))
        return

    await message.answer("Сейчас вы не в мастере подписки. Нажмите «Добавить подписку».", reply_markup=main_menu())


def build_region_keyboard():
    buttons = [[InlineKeyboardButton(text=name, callback_data=f"region:{name}")] for name in KUFAR_REGIONS]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back:cat")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("region:"), SubscriptionStates.SELECT_REGION)
async def process_region(callback: CallbackQuery, state: FSMContext):
    region_name = callback.data.replace("region:", "")
    region_data = KUFAR_REGIONS.get(region_name, {})
    await state.update_data(region_name=region_name, region_key=region_data.get("key", ""))
    cities = region_data.get("cities", {})
    if cities:
        await state.set_state(SubscriptionStates.SELECT_CITY)
        await callback.message.edit_text(city_prompt(region_name), parse_mode="HTML", reply_markup=build_city_keyboard(cities))
    else:
        await state.update_data(city_name="", city_key="")
        await state.set_state(SubscriptionStates.SELECT_PHOTO)
        await callback.message.edit_text(photo_prompt(), parse_mode="HTML", reply_markup=build_photo_keyboard(photo_back_callback(region_data)))
    await callback.answer()


def build_city_keyboard(cities):
    buttons = [[InlineKeyboardButton(text="🌐 Весь регион (без города)", callback_data="city:__all__")]]
    buttons.extend([[InlineKeyboardButton(text=name, callback_data=f"city:{name}")] for name in cities])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="back:region")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("city:"), SubscriptionStates.SELECT_CITY)
async def process_city(callback: CallbackQuery, state: FSMContext):
    city_name = callback.data.replace("city:", "")
    if city_name == "__all__":
        await state.update_data(city_name="", city_key="")
        await state.set_state(SubscriptionStates.SELECT_PHOTO)
        await callback.message.edit_text(
            "🌐 <b>Город:</b> не выбран\n\n" + photo_prompt(),
            parse_mode="HTML",
            reply_markup=build_photo_keyboard("back:city"),
        )
        await callback.answer()
        return

    data = await state.get_data()
    city_key = KUFAR_REGIONS.get(data.get("region_name", ""), {}).get("cities", {}).get(city_name, "")
    await state.update_data(city_name=city_name, city_key=city_key)
    await state.set_state(SubscriptionStates.SELECT_PHOTO)
    await callback.message.edit_text(
        f"🏙 <b>Город:</b> {city_name}\n\n{photo_prompt()}",
        parse_mode="HTML",
        reply_markup=build_photo_keyboard("back:city"),
    )
    await callback.answer()


def photo_back_callback(data):
    region_name = data.get("region_name", "")
    cities = KUFAR_REGIONS.get(region_name, {}).get("cities", {})
    return "back:city" if cities else "back:region"


def build_photo_keyboard(back_callback: str = "back:city"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ С фото", callback_data="photo:yes")],
        [InlineKeyboardButton(text="📝 Только текст и ссылка", callback_data="photo:no")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
    ])


@router.callback_query(F.data.startswith("photo:"), SubscriptionStates.SELECT_PHOTO)
async def process_photo(callback: CallbackQuery, state: FSMContext):
    await state.update_data(send_photos=1 if callback.data.replace("photo:", "") == "yes" else 0)
    await state.update_data(item_condition="all")
    await state.set_state(SubscriptionStates.ENTER_PRICE)
    await callback.message.edit_text(price_prompt(), parse_mode="HTML")
    await callback.answer()


@router.message(SubscriptionStates.ENTER_PRICE)
async def process_price(message: Message, state: FSMContext):
    price_text = (message.text or "").strip()
    if not price_text or price_text == "/skip":
        await state.update_data(price_min=0, price_max=0)
        await confirm_and_save(message, state)
        return

    parts = price_text.replace(",", "-").split("-")
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        await message.answer("Цена задаётся только в формате <code>мин-макс</code>, например <code>200-400</code>.", parse_mode="HTML")
        return

    try:
        price_min = int(parts[0].strip())
        price_max = int(parts[1].strip())
    except ValueError:
        await message.answer("Цена задаётся только цифрами в формате <code>мин-макс</code>.", parse_mode="HTML")
        return

    if price_min > price_max:
        await message.answer("Минимальная цена не может быть больше максимальной.")
        return

    await state.update_data(price_min=price_min, price_max=price_max)
    await confirm_and_save(message, state)


async def confirm_and_save(message: Message, state: FSMContext):
    data = await state.get_data()
    category_name = data.get("category", "")
    summary_lines = [
        "✅ <b>Подписка готова к сохранению</b>\n",
        f"Категория: {category_name or '-'}",
        f"Ключевая фраза: {data.get('keywords', '-')}",
        f"Регион: {data.get('region_name', 'все регионы')}",
        f"Город: {data.get('city_name') or 'все города'}",
        f"Фото: {'да' if data.get('send_photos') == 1 else 'нет'}",
        f"Цена: {format_price_range(data.get('price_min', 0), data.get('price_max', 0))}",
        "Если нужно что-то исправить, нажмите «Назад».",
        "После сохранения бот сразу пришлёт одно самое свежее подходящее объявление из базы, если оно есть.",
    ]
    await message.answer("\n".join(summary_lines), parse_mode="HTML", reply_markup=confirm_keyboard())


@router.callback_query(F.data == "save_filter")
async def save_filter(callback: CallbackQuery, state: FSMContext, subscription_service: SubscriptionService):
    data = await state.get_data()
    category_name = data.get("category", "")
    category_id = KUFAR_CATEGORIES.get(category_name, {}).get("id", "")
    item_condition = item_condition_value(data.get("item_condition"))

    if not category_name or not data.get("keywords"):
        await state.clear()
        await callback.message.edit_text("Сессия мастера устарела. Начните создание подписки заново.")
        await callback.message.answer("Главное меню.", reply_markup=main_menu())
        await callback.answer()
        return

    try:
        filter_id = await subscription_service.create_user_filter(
            user_id=callback.from_user.id,
            category=category_name,
            category_id=category_id,
            keywords=data.get("keywords", ""),
            region=data.get("region_key", ""),
            city=data.get("city_key", ""),
            price_min=data.get("price_min", 0),
            price_max=data.get("price_max", 0),
            send_photos=data.get("send_photos", 1),
            is_active=0,
        )
        logger.info(
            "Created filter %s for user %s as inactive: category_id=%s keywords=%r region=%r city=%r send_photos=%s",
            filter_id,
            callback.from_user.id,
            category_id,
            data.get("keywords", ""),
            data.get("region_key", ""),
            data.get("city_key", ""),
            data.get("send_photos", 1),
        )
    except SubscriptionLimitExceeded:
        await state.clear()
        await callback.message.edit_text(
            "⛔ Лимит подписок достигнут. Удалите одну из текущих подписок или обратитесь к администратору.",
        )
        await callback.message.answer("Главное меню.", reply_markup=main_menu())
        await callback.answer()
        return

    await state.clear()
    from services.shared_parser_service import SharedParserService

    parser = SharedParserService(subscription_service.db, None, callback.bot, create_session=False)
    matching_ads = await parser.find_validated_matching_ads(
        category_id=category_id,
        keywords=data.get("keywords", ""),
        region=data.get("region_key", ""),
        city=data.get("city_key", ""),
        price_min=data.get("price_min", 0),
        price_max=data.get("price_max", 0),
        limit=1,
        fetch_limit=25,
        item_condition=item_condition,
    )
    logger.info(
        "Initial preview for filter %s user %s found %s ad(s)",
        filter_id,
        callback.from_user.id,
        len(matching_ads),
    )

    await parser.mark_matching_ads_as_seen(
        user_id=callback.from_user.id,
        filter_id=filter_id,
        category_id=category_id,
        keywords=data.get("keywords", ""),
        region=data.get("region_key", ""),
        city=data.get("city_key", ""),
        price_min=data.get("price_min", 0),
        price_max=data.get("price_max", 0),
        item_condition=item_condition,
    )
    logger.info("Marked backlog as seen for filter %s user %s", filter_id, callback.from_user.id)
    await subscription_service.update_filter(filter_id, is_active=1)
    logger.info("Activated filter %s for user %s", filter_id, callback.from_user.id)

    if matching_ads:
        await callback.message.edit_text(
            "✅ <b>Подписка сохранена</b>\n\n"
            f"ID подписки: <code>{filter_id}</code>\n"
            "Для проверки фильтра отправляю самое свежее подходящее объявление из базы.",
            parse_mode="HTML",
        )
        await callback.answer()
        await parser.send_ad_to_user(callback.from_user.id, matching_ads[0], send_photos=data.get("send_photos", 1) == 1)
        await asyncio.sleep(0.2)
        await callback.message.answer("Подписка активна. Новые объявления будут приходить автоматически.", reply_markup=main_menu())
        return

    await callback.message.edit_text(
        "✅ <b>Подписка сохранена</b>\n\n"
        f"ID подписки: <code>{filter_id}</code>\n"
        "Сейчас подходящих объявлений в базе нет. Как только появится новое — бот отправит его автоматически.",
        parse_mode="HTML",
    )
    await callback.answer()
    await callback.message.answer("Подписка активна. Можно вернуться в меню и продолжить работу.", reply_markup=main_menu())


@router.message(F.text == BUTTON_DELETE_SUBSCRIPTION)
@router.message(F.text == LEGACY_BUTTON_DELETE_SUBSCRIPTION)
async def delete_subscription_start(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    if not await check_not_blocked(message, subscription_service):
        return
    filters = await subscription_service.get_user_filters(message.from_user.id)
    if not filters:
        await message.answer("Удалять пока нечего: у вас нет сохранённых подписок.", reply_markup=main_menu())
        return
    await message.answer(
        "🗑️ <b>Удаление подписки</b>\n\nВыберите фильтр из списка ниже.",
        parse_mode="HTML",
        reply_markup=build_delete_keyboard(filters),
    )
    await state.set_state(SubscriptionStates.DELETE_FILTER)


def build_delete_keyboard(filters):
    buttons = []
    for current_filter in filters:
        category = current_filter.get("category", "Все")[:20]
        keywords = current_filter.get("keywords", "")[:12]
        text = category if not keywords else f"{category} | {keywords}"
        buttons.append([InlineKeyboardButton(text=text, callback_data=f"delfilter:{current_filter['id']}")])
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.callback_query(F.data.startswith("delfilter:"), SubscriptionStates.DELETE_FILTER)
async def confirm_delete_filter(callback: CallbackQuery, state: FSMContext, subscription_service: SubscriptionService):
    filter_id = int(callback.data.replace("delfilter:", ""))
    await subscription_service.delete_user_filter(filter_id, callback.from_user.id)
    await state.clear()
    await callback.message.edit_text("✅ Подписка удалена.")
    await callback.message.answer("Главное меню.", reply_markup=main_menu())
    await callback.answer("Удалено")


@router.callback_query(F.data == "cancel")
async def cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text("Действие отменено.")
    await callback.message.answer("Возвращаю вас в главное меню.", reply_markup=main_menu())
    await callback.answer("Отменено")


@router.callback_query(F.data == "back:price")
async def back_to_price(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SubscriptionStates.ENTER_PRICE)
    await callback.message.edit_text(price_prompt(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "back:photo")
async def back_to_photo(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(SubscriptionStates.SELECT_PHOTO)
    await callback.message.edit_text(
        photo_prompt(),
        parse_mode="HTML",
        reply_markup=build_photo_keyboard(photo_back_callback(data)),
    )
    await callback.answer()


@router.callback_query(F.data == "back:cat")
async def back_to_categories(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SubscriptionStates.SELECT_CATEGORY)
    await callback.message.edit_text(category_prompt(), parse_mode="HTML", reply_markup=build_category_keyboard())
    await callback.answer()


@router.callback_query(F.data == "back:region")
async def back_to_regions(callback: CallbackQuery, state: FSMContext):
    await state.set_state(SubscriptionStates.SELECT_REGION)
    await callback.message.edit_text(region_prompt(), parse_mode="HTML", reply_markup=build_region_keyboard())
    await callback.answer()


@router.callback_query(F.data == "back:city")
async def back_to_cities(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    region_name = data.get("region_name", "")
    cities = KUFAR_REGIONS.get(region_name, {}).get("cities", {})
    await state.set_state(SubscriptionStates.SELECT_CITY)
    await callback.message.edit_text(city_prompt(region_name), parse_mode="HTML", reply_markup=build_city_keyboard(cities))
    await callback.answer()
