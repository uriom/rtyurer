import sqlite3
from textwrap import shorten
from urllib.parse import urlparse

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import load_config
from handlers.constants import AD_AGE_LIMIT_DAYS, ADS_TTL_DAYS, KUFAR_CATEGORIES, KUFAR_REGIONS
from services.subscription_service import SubscriptionService

router = Router()

REGION_NAME_BY_KEY = {region_data["key"]: region_name for region_name, region_data in KUFAR_REGIONS.items()}
CATEGORY_NAME_BY_ID = {category_data["id"]: category_name for category_name, category_data in KUFAR_CATEGORIES.items()}

ACCESS_DENIED_TEXT = "Нет доступа."
BACK_BUTTON_TEXT = "⬅️ Назад"
GENERAL_CATEGORY_NAME = "🛍 Остальной Kufar"


class AdminStates(StatesGroup):
    SET_LIMIT = State()
    SEARCH_AD = State()
    ADD_USER = State()
    EDIT_FILTER = State()
    ADD_SOURCE_URL = State()
    EDIT_SOURCE_URL = State()


def format_filter_price(price_min: int, price_max: int) -> str:
    if price_min > 0 and price_max > 0:
        return f"{price_min}-{price_max}"
    if price_min > 0:
        return f"от {price_min}"
    if price_max > 0:
        return f"до {price_max}"
    return "без ограничений"


def normalize_region_value(raw_value: str) -> str | None:
    normalized = raw_value.strip()
    if not normalized:
        return None

    lowered = normalized.lower()
    if lowered in {"all", "все", "все регионы"}:
        return "all"

    if normalized in KUFAR_REGIONS:
        return KUFAR_REGIONS[normalized]["key"]

    if normalized in REGION_NAME_BY_KEY:
        return normalized

    return None


def normalize_city_value(raw_value: str, region_value: str) -> str | None:
    normalized = raw_value.strip()
    if not normalized or normalized.lower() in {"all", "все", "без города", "все города"}:
        return ""

    region_name = REGION_NAME_BY_KEY.get(region_value)
    if not region_name:
        return None

    cities = KUFAR_REGIONS.get(region_name, {}).get("cities", {})
    if normalized in cities:
        return cities[normalized]

    if normalized in cities.values():
        return normalized

    return None


def category_uses_item_condition(category_name: str) -> bool:
    return False


def is_admin(query_or_message):
    config = load_config()
    chat_id = query_or_message.message.chat.id if hasattr(query_or_message, "message") else query_or_message.chat.id
    return str(chat_id) in config.ADMIN_IDS


def is_valid_source_url(value: str) -> bool:
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def back_keyboard(callback_data: str = "admin:back") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data=callback_data)]]
    )


def result_keyboard(
    primary_text: str,
    primary_callback: str,
    secondary_text: str | None = None,
    secondary_callback: str | None = None,
):
    rows = [[InlineKeyboardButton(text=primary_text, callback_data=primary_callback)]]
    if secondary_text and secondary_callback:
        rows.append([InlineKeyboardButton(text=secondary_text, callback_data=secondary_callback)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="admin:stats"),
                InlineKeyboardButton(text="🏓 Проверка бота", callback_data="admin:ping"),
            ],
            [
                InlineKeyboardButton(text="👥 Пользователи", callback_data="admin:users"),
                InlineKeyboardButton(text="➕ Добавить пользователя", callback_data="admin:add_user"),
            ],
            [
                InlineKeyboardButton(text="🔎 Поиск объявления", callback_data="admin:search_ads"),
                InlineKeyboardButton(text="🔗 Источники поиска", callback_data="admin:sources"),
            ],
            [
                InlineKeyboardButton(text="🗄 База данных", callback_data="admin:db"),
                InlineKeyboardButton(text="⚙️ Настройки", callback_data="admin:settings"),
                InlineKeyboardButton(text="📖 Команды", callback_data="admin:commands"),
            ],
        ]
    )


def build_source_category_keyboard(prefix: str):
    buttons = [
        [InlineKeyboardButton(text=name, callback_data=f"{prefix}:{data['id']}")]
        for name, data in KUFAR_CATEGORIES.items()
    ]
    buttons.append([InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data="admin:sources")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def build_source_details_keyboard(source_id: int, is_active: int):
    toggle_text = "⏸ Поставить на паузу" if is_active == 1 else "▶️ Возобновить"
    toggle_action = "pause" if is_active == 1 else "resume"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Изменить ссылку", callback_data=f"admin:source:editurl:{source_id}")],
            [InlineKeyboardButton(text="🧩 Изменить категорию", callback_data=f"admin:source:editcat:{source_id}")],
            [InlineKeyboardButton(text=toggle_text, callback_data=f"admin:source:{toggle_action}:{source_id}")],
            [InlineKeyboardButton(text="🗑 Удалить ссылку", callback_data=f"admin:source:delete:{source_id}")],
            [InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data="admin:sources")],
        ]
    )


def source_summary_label(source: dict) -> str:
    marker = "🟢" if source.get("is_active") == 1 else "⏸"
    category = source.get("category") or "без категории"
    return f"{marker} {source['id']} · {shorten(category, width=28, placeholder='…')}"


def user_summary_label(user: dict, filters_count: int) -> str:
    status = "активен" if user.get("allowed") else "заблокирован"
    return f"{user['id']} · {status} · {filters_count} подписок"


def filter_summary_label(current_filter: dict) -> str:
    category = current_filter.get("category") or "без категории"
    keywords = current_filter.get("keywords") or "без фразы"
    return f"{shorten(category, width=16, placeholder='…')} · {shorten(keywords, width=18, placeholder='…')}"


def user_action_keyboard(user_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔒 Заблокировать", callback_data=f"admin:block:{user_id}"),
                InlineKeyboardButton(text="🔓 Разблокировать", callback_data=f"admin:unblock:{user_id}"),
            ],
            [InlineKeyboardButton(text="🧮 Изменить лимит", callback_data=f"admin:limit:{user_id}")],
            [InlineKeyboardButton(text="📋 Подписки пользователя", callback_data=f"admin:filters:{user_id}")],
            [InlineKeyboardButton(text="🗑 Удалить все подписки", callback_data=f"admin:delall:{user_id}")],
            [InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data="admin:users")],
        ]
    )


def filter_action_keyboard(filter_id: int, user_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Категория", callback_data=f"admin:edit:{filter_id}:category")],
            [InlineKeyboardButton(text="ID категории", callback_data=f"admin:edit:{filter_id}:category_id")],
            [InlineKeyboardButton(text="Ключевая фраза", callback_data=f"admin:edit:{filter_id}:keywords")],
            [InlineKeyboardButton(text="Регион", callback_data=f"admin:edit:{filter_id}:region")],
            [InlineKeyboardButton(text="Город", callback_data=f"admin:edit:{filter_id}:city")],
            [InlineKeyboardButton(text="Цена", callback_data=f"admin:edit:{filter_id}:price")],
            [InlineKeyboardButton(text="Фото", callback_data=f"admin:edit:{filter_id}:photo")],
            [InlineKeyboardButton(text="Активность", callback_data=f"admin:edit:{filter_id}:active")],
            [InlineKeyboardButton(text="Удалить подписку", callback_data=f"admin:delete_filter:{filter_id}")],
            [InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data=f"admin:filters:{user_id}")],
        ]
    )


ADMIN_PANEL_TEXT = (
    "<b>Админ-панель</b>\n\n"
    "Короткий доступ к пользователям, подпискам, источникам и настройкам.\n"
    "Выбирайте действие в меню ниже."
)


@router.message(Command("admin"))
async def admin_panel(message: Message):
    if not is_admin(message):
        return await message.answer(ACCESS_DENIED_TEXT)
    await message.answer(ADMIN_PANEL_TEXT, parse_mode="HTML", reply_markup=admin_keyboard())


@router.callback_query(F.data == "admin:ping")
async def ping_admin(callback: CallbackQuery):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    await callback.message.edit_text(
        "<b>Проверка бота</b>\n\n"
        "Если это сообщение видно, бот отвечает на команды и кнопки.",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await callback.answer("Готово")


@router.callback_query(F.data == "admin:commands")
async def show_commands(callback: CallbackQuery):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    await callback.message.edit_text(
        "<b>Команды администратора</b>\n\n"
        "<code>/admin</code> — открыть админ-панель\n"
        "<code>/ping</code> — проверить ответ бота\n"
        "<code>/stats</code> — открыть краткую статистику\n\n"
        "Большинство действий также доступно кнопками в меню.",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:stats")
async def show_stats(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_count = await subscription_service.get_user_count()
    filter_count = await subscription_service.get_filter_count()
    ad_count = await subscription_service.get_ad_count()
    await callback.message.edit_text(
        "<b>Статистика</b>\n\n"
        f"Пользователей: {user_count}\n"
        f"Подписок: {filter_count}\n"
        f"Объявлений: {ad_count}",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:add_user")
async def add_user_start(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    await state.set_state(AdminStates.ADD_USER)
    await callback.message.edit_text(
        "<b>Добавление пользователя</b>\n\n"
        "Отправьте Telegram user_id следующим сообщением.\n"
        "Пользователь будет сразу добавлен в базу и получит доступ.",
        parse_mode="HTML",
        reply_markup=back_keyboard(),
    )
    await callback.answer()


@router.message(AdminStates.ADD_USER)
async def add_user_process(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    try:
        user_id = int((message.text or "").strip())
    except ValueError:
        await message.answer("Введите целый Telegram user_id.")
        return

    await subscription_service.ensure_user(user_id)
    await state.clear()
    await message.answer(
        f"Пользователь <code>{user_id}</code> добавлен в базу.",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )


@router.callback_query(F.data == "admin:sources")
async def show_search_sources(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)

    sources = await subscription_service.get_search_sources()
    if not sources:
        await callback.message.edit_text(
            "<b>Источники поиска</b>\n\nПока нет ни одной ссылки.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[
                    [InlineKeyboardButton(text="➕ Добавить ссылку", callback_data="admin:source:add")],
                    [InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data="admin:back")],
                ]
            ),
        )
        return await callback.answer()

    lines = [
        "<b>Источники поиска</b>",
        "",
        "Нажмите на источник, чтобы открыть карточку и изменить его.",
    ]
    buttons = []
    for source in sources:
        label = source_summary_label(source)
        lines.append(label)
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"admin:source:{source['id']}")])

    buttons.append([InlineKeyboardButton(text="➕ Добавить ссылку", callback_data="admin:source:add")])
    buttons.append([InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data="admin:back")])
    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:source:add")
async def add_source_start(callback: CallbackQuery):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    await callback.message.edit_text(
        "<b>Добавление ссылки</b>\n\n"
        "Шаг 1 из 2: выберите пользовательскую категорию для этой ссылки.",
        parse_mode="HTML",
        reply_markup=build_source_category_keyboard("admin:source:addcat"),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:source:addcat:"))
async def add_source_choose_category(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    category_id = callback.data.rsplit(":", 1)[1]
    category_name = CATEGORY_NAME_BY_ID.get(category_id, "")
    await state.update_data(source_category_id=category_id, source_category_name=category_name)
    await state.set_state(AdminStates.ADD_SOURCE_URL)
    await callback.message.edit_text(
        "<b>Добавление ссылки</b>\n\n"
        f"Категория: {category_name or 'не выбрана'}\n"
        "Шаг 2 из 2: отправьте URL следующим сообщением.",
        parse_mode="HTML",
        reply_markup=back_keyboard("admin:source:add"),
    )
    await callback.answer()


@router.message(AdminStates.ADD_SOURCE_URL)
async def add_source_process(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    url = (message.text or "").strip()
    if not is_valid_source_url(url):
        await message.answer("Введите корректный URL, начинающийся с http:// или https://.")
        return

    data = await state.get_data()
    try:
        source_id = await subscription_service.create_search_source(
            url=url,
            category=data.get("source_category_name", ""),
            category_id=data.get("source_category_id", ""),
        )
    except sqlite3.IntegrityError:
        await message.answer("Такая ссылка уже есть в списке источников.")
        return

    await state.clear()
    await message.answer(
        f"Источник <code>{source_id}</code> добавлен и активирован.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть источник", f"admin:source:{source_id}", BACK_BUTTON_TEXT, "admin:sources"),
    )


@router.callback_query(F.data.startswith("admin:source:editurl:"))
async def edit_source_url_start(callback: CallbackQuery, state: FSMContext, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    source_id = int(callback.data.rsplit(":", 1)[1])
    source = await subscription_service.get_search_source_by_id(source_id)
    if not source:
        await callback.message.edit_text("Источник не найден.", reply_markup=admin_keyboard())
        return await callback.answer()

    await state.update_data(source_id=source_id)
    await state.set_state(AdminStates.EDIT_SOURCE_URL)
    await callback.message.edit_text(
        "<b>Редактирование ссылки</b>\n\n"
        f"Текущий URL:\n{source['url']}\n\n"
        "Отправьте новый URL следующим сообщением.",
        parse_mode="HTML",
        reply_markup=back_keyboard(f"admin:source:{source_id}"),
    )
    await callback.answer()


@router.message(AdminStates.EDIT_SOURCE_URL)
async def edit_source_url_process(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    url = (message.text or "").strip()
    if not is_valid_source_url(url):
        await message.answer("Введите корректный URL, начинающийся с http:// или https://.")
        return

    data = await state.get_data()
    source_id = int(data["source_id"])
    try:
        await subscription_service.update_search_source(source_id, url=url)
    except sqlite3.IntegrityError:
        await message.answer("Такая ссылка уже есть в списке источников.")
        return

    await state.clear()
    await message.answer(
        f"URL источника <code>{source_id}</code> обновлён.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть источник", f"admin:source:{source_id}", BACK_BUTTON_TEXT, "admin:sources"),
    )


@router.callback_query(F.data.startswith("admin:source:editcat:"))
async def edit_source_category_start(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    source_id = int(callback.data.rsplit(":", 1)[1])
    source = await subscription_service.get_search_source_by_id(source_id)
    if not source:
        await callback.message.edit_text("Источник не найден.", reply_markup=admin_keyboard())
        return await callback.answer()

    buttons = [
        [InlineKeyboardButton(text=name, callback_data=f"admin:source:setcat:{source_id}:{data['id']}")]
        for name, data in KUFAR_CATEGORIES.items()
    ]
    buttons.append([InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data=f"admin:source:{source_id}")])
    await callback.message.edit_text(
        "<b>Изменение категории источника</b>\n\n"
        f"Текущая категория: {source.get('category') or 'без категории'}\n"
        "Выберите новую категорию.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:source:setcat:"))
async def edit_source_category_apply(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    _, _, _, source_id_text, category_id = callback.data.split(":", 4)
    source_id = int(source_id_text)
    category_name = CATEGORY_NAME_BY_ID.get(category_id, "")
    await subscription_service.update_search_source(source_id, category=category_name, category_id=category_id)
    await callback.message.edit_text(
        f"Категория источника <code>{source_id}</code> изменена на {category_name}.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть источник", f"admin:source:{source_id}", BACK_BUTTON_TEXT, "admin:sources"),
    )
    await callback.answer("Сохранено")


@router.callback_query(F.data.startswith("admin:source:pause:"))
async def pause_source(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    source_id = int(callback.data.rsplit(":", 1)[1])
    await subscription_service.update_search_source(source_id, is_active=0)
    await callback.message.edit_text(
        f"Источник <code>{source_id}</code> поставлен на паузу.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть источник", f"admin:source:{source_id}", BACK_BUTTON_TEXT, "admin:sources"),
    )
    await callback.answer("Пауза")


@router.callback_query(F.data.startswith("admin:source:resume:"))
async def resume_source(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    source_id = int(callback.data.rsplit(":", 1)[1])
    await subscription_service.update_search_source(source_id, is_active=1)
    await callback.message.edit_text(
        f"Источник <code>{source_id}</code> снова активен.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть источник", f"admin:source:{source_id}", BACK_BUTTON_TEXT, "admin:sources"),
    )
    await callback.answer("Активен")


@router.callback_query(F.data.startswith("admin:source:delete:"))
async def delete_source(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    source_id = int(callback.data.rsplit(":", 1)[1])
    await subscription_service.delete_search_source(source_id)
    await callback.message.edit_text(
        f"Источник <code>{source_id}</code> удалён.",
        parse_mode="HTML",
        reply_markup=result_keyboard("К списку источников", "admin:sources", BACK_BUTTON_TEXT, "admin:back"),
    )
    await callback.answer("Удалено")


@router.callback_query(F.data.startswith("admin:source:"))
async def source_details(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)

    tail = callback.data.replace("admin:source:", "")
    if not tail.isdigit():
        return

    source_id = int(tail)
    source = await subscription_service.get_search_source_by_id(source_id)
    if not source:
        await callback.message.edit_text("Источник не найден.", reply_markup=admin_keyboard())
        return await callback.answer()

    await callback.message.edit_text(
        "<b>Источник поиска</b>\n\n"
        f"ID: <code>{source['id']}</code>\n"
        f"Категория: {source.get('category') or 'без категории'}\n"
        f"Статус: {'активен' if source.get('is_active') == 1 else 'на паузе'}\n"
        f"Порядок: {source.get('sort_order', 0)}\n"
        f"URL:\n{source.get('url', '')}",
        parse_mode="HTML",
        reply_markup=build_source_details_keyboard(source_id, source.get("is_active", 1)),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:users")
async def show_users(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    users = await subscription_service.get_all_users()
    if not users:
        await callback.message.edit_text(
            "<b>Пользователи</b>\n\nПока пользователей нет.",
            parse_mode="HTML",
            reply_markup=admin_keyboard(),
        )
        return await callback.answer()

    text = "<b>Пользователи</b>\n\nВыберите пользователя, чтобы открыть карточку."
    keyboard = []
    for user in users[:20]:
        filters = await subscription_service.get_user_filters(user["id"])
        keyboard.append([InlineKeyboardButton(text=user_summary_label(user, len(filters)), callback_data=f"admin:user:{user['id']}")])
    keyboard.append([InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data="admin:back")])

    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:user:"))
async def user_details(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_id = int(callback.data.replace("admin:user:", ""))
    user = await subscription_service.get_user_by_id(user_id)
    if not user:
        await callback.message.edit_text("Пользователь не найден.", reply_markup=admin_keyboard())
        return await callback.answer()

    filters = await subscription_service.get_user_filters(user_id)
    status = "активен" if user.get("allowed") else "заблокирован"
    limit = user.get("subscription_limit", 10)
    text = (
        "<b>Карточка пользователя</b>\n\n"
        f"ID: <code>{user_id}</code>\n"
        f"Статус: {status}\n"
        f"Лимит подписок: {limit}\n"
        f"Подписок: {len(filters)}\n\n"
        "Отсюда можно управлять доступом, лимитом и подписками пользователя."
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=user_action_keyboard(user_id))
    await callback.answer()


@router.callback_query(F.data.startswith("admin:filters:"))
async def user_filters(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_id = int(callback.data.replace("admin:filters:", ""))
    filters = await subscription_service.get_user_filters(user_id)
    if not filters:
        await callback.message.edit_text(
            "<b>Подписки пользователя</b>\n\nПодписок пока нет.",
            parse_mode="HTML",
            reply_markup=back_keyboard(f"admin:user:{user_id}"),
        )
        return await callback.answer()

    buttons = [
        [InlineKeyboardButton(text=filter_summary_label(current_filter), callback_data=f"admin:filter:{current_filter['id']}")]
        for current_filter in filters
    ]
    buttons.append([InlineKeyboardButton(text=BACK_BUTTON_TEXT, callback_data=f"admin:user:{user_id}")])
    await callback.message.edit_text(
        f"<b>Подписки пользователя {user_id}</b>\n\nВыберите подписку, чтобы открыть карточку и редактировать поля.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:filter:"))
async def filter_details(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    filter_id = int(callback.data.replace("admin:filter:", ""))
    current_filter = await subscription_service.get_filter_by_id(filter_id)
    if not current_filter:
        await callback.message.edit_text("Подписка не найдена.", reply_markup=admin_keyboard())
        return await callback.answer()

    user_id = current_filter["user_id"]
    text = (
        "<b>Подписка</b>\n\n"
        f"ID: <code>{filter_id}</code>\n"
        f"Категория: {current_filter.get('category', '-')}\n"
        f"ID категории: {current_filter.get('category_id', '-') or '-'}\n"
        f"Фраза: {current_filter.get('keywords', '-')}\n"
        f"Регион: {current_filter.get('region') or 'все'}\n"
        f"Город: {current_filter.get('city') or 'все'}\n"
        f"Цена: {format_filter_price(current_filter.get('price_min', 0), current_filter.get('price_max', 0))}\n"
        f"Фото: {'да' if current_filter.get('send_photos') == 1 else 'нет'}\n"
        f"Активна: {'да' if current_filter.get('is_active') == 1 else 'нет'}\n\n"
        "Выберите поле для редактирования."
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=filter_action_keyboard(filter_id, user_id))
    await callback.answer()


@router.callback_query(F.data.startswith("admin:edit:"))
async def edit_filter_start(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    _, _, filter_id, field = callback.data.split(":", 3)
    await state.update_data(filter_id=int(filter_id), edit_field=field)
    await state.set_state(AdminStates.EDIT_FILTER)

    hints = {
        "category": "Введите название категории ровно как в кнопке бота.",
        "category_id": "Введите ID одной из базовых категорий Kufar. Категория синхронизируется автоматически.",
        "keywords": "Введите новую точную фразу.",
        "region": "Введите название региона, его ключ или all.",
        "city": "Введите название города, его ключ или all.",
        "price": "Введите диапазон в формате min-max, например 200-400.",
        "photo": "Введите yes или no.",
        "active": "Введите on или off.",
    }
    await callback.message.edit_text(
        f"<b>Редактирование поля: {field}</b>\n\n{hints.get(field, 'Введите новое значение.')}",
        parse_mode="HTML",
        reply_markup=back_keyboard(f"admin:filter:{filter_id}"),
    )
    await callback.answer()


@router.message(AdminStates.EDIT_FILTER)
async def edit_filter_process(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    data = await state.get_data()
    filter_id = data["filter_id"]
    field = data["edit_field"]
    raw_value = (message.text or "").strip()
    updates = {}
    current_filter = await subscription_service.get_filter_by_id(filter_id)

    if not current_filter:
        await state.clear()
        await message.answer("Подписка больше не найдена.", reply_markup=admin_keyboard())
        return

    if field == "category":
        category = next((name for name in KUFAR_CATEGORIES if name == raw_value), None)
        if not category:
            await message.answer("Категория не найдена. Введите название ровно как в кнопке бота.")
            return
        updates["category"] = category
        updates["category_id"] = KUFAR_CATEGORIES[category]["id"]
    elif field == "category_id":
        category_name = CATEGORY_NAME_BY_ID.get(raw_value)
        if not category_name:
            await message.answer("Неизвестный ID категории. Используйте один из базовых ID Kufar.")
            return
        updates["category_id"] = raw_value
        updates["category"] = category_name
    elif field == "keywords":
        if not raw_value:
            await message.answer("Ключевая фраза не может быть пустой.")
            return
        updates["keywords"] = raw_value
    elif field == "region":
        region_value = normalize_region_value(raw_value)
        if region_value is None:
            await message.answer("Регион не распознан. Используйте название, ключ региона или all.")
            return
        updates["region"] = region_value
        if region_value == "all":
            updates["city"] = ""
    elif field == "city":
        region_value = current_filter.get("region") or "all"
        if region_value == "all":
            await message.answer("Сначала задайте конкретный регион, затем можно выбрать город.")
            return
        city_value = normalize_city_value(raw_value, region_value)
        if city_value is None:
            await message.answer("Город не распознан для выбранного региона. Используйте название, ключ города или all.")
            return
        updates["city"] = city_value
    elif field == "price":
        parts = raw_value.replace(",", "-").split("-")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            await message.answer("Цена задается в формате min-max, например 200-400.")
            return
        try:
            price_min = int(parts[0].strip())
            price_max = int(parts[1].strip())
        except ValueError:
            await message.answer("Цена должна состоять только из чисел.")
            return
        if price_min > price_max:
            await message.answer("Минимальная цена не может быть больше максимальной.")
            return
        updates["price_min"] = price_min
        updates["price_max"] = price_max
    elif field == "photo":
        lowered = raw_value.lower()
        if lowered not in {"yes", "no"}:
            await message.answer("Введите yes или no.")
            return
        updates["send_photos"] = 1 if lowered == "yes" else 0
    elif field == "active":
        lowered = raw_value.lower()
        if lowered not in {"on", "off"}:
            await message.answer("Введите on или off.")
            return
        updates["is_active"] = 1 if lowered == "on" else 0
    else:
        await state.clear()
        await message.answer("Это поле пока нельзя изменить из админки.", reply_markup=admin_keyboard())
        return

    await subscription_service.update_filter(filter_id, **updates)
    await state.clear()
    await message.answer(
        f"Подписка <code>{filter_id}</code> обновлена.",
        parse_mode="HTML",
        reply_markup=result_keyboard(
            "Открыть подписку",
            f"admin:filter:{filter_id}",
            BACK_BUTTON_TEXT,
            f"admin:filters:{current_filter['user_id']}",
        ),
    )


@router.callback_query(F.data.startswith("admin:delete_filter:"))
async def delete_filter(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    filter_id = int(callback.data.replace("admin:delete_filter:", ""))
    current_filter = await subscription_service.get_filter_by_id(filter_id)
    if not current_filter:
        await callback.message.edit_text("Подписка уже удалена.", reply_markup=admin_keyboard())
        return await callback.answer()
    await subscription_service.delete_user_filter(filter_id, current_filter["user_id"])
    await callback.message.edit_text(
        "Подписка удалена.",
        reply_markup=result_keyboard(
            "К списку подписок",
            f"admin:filters:{current_filter['user_id']}",
            BACK_BUTTON_TEXT,
            f"admin:user:{current_filter['user_id']}",
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:block:"))
async def block_user(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_id = int(callback.data.replace("admin:block:", ""))
    await subscription_service.block_user(user_id)
    await callback.message.edit_text(
        f"Пользователь <code>{user_id}</code> заблокирован.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть карточку", f"admin:user:{user_id}", BACK_BUTTON_TEXT, "admin:users"),
    )
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("admin:unblock:"))
async def unblock_user(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_id = int(callback.data.replace("admin:unblock:", ""))
    await subscription_service.unblock_user(user_id)
    await callback.message.edit_text(
        f"Пользователь <code>{user_id}</code> разблокирован.",
        parse_mode="HTML",
        reply_markup=result_keyboard("Открыть карточку", f"admin:user:{user_id}", BACK_BUTTON_TEXT, "admin:users"),
    )
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("admin:limit:"))
async def set_limit_start(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_id = int(callback.data.replace("admin:limit:", ""))
    await state.update_data(user_id=user_id)
    await state.set_state(AdminStates.SET_LIMIT)
    await callback.message.edit_text(
        "<b>Изменение лимита</b>\n\n"
        f"Пользователь: <code>{user_id}</code>\n"
        "Отправьте новый целый лимит больше 0.",
        parse_mode="HTML",
        reply_markup=back_keyboard(f"admin:user:{user_id}"),
    )
    await callback.answer()


@router.message(AdminStates.SET_LIMIT)
async def set_limit_process(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    try:
        limit = int((message.text or "").strip())
        data = await state.get_data()
        user_id = data.get("user_id")
        await subscription_service.set_user_limit(user_id, limit)
        await state.clear()
        await message.answer(
            f"Лимит пользователя <code>{user_id}</code> изменён на {limit}.",
            parse_mode="HTML",
            reply_markup=result_keyboard("Открыть карточку", f"admin:user:{user_id}", BACK_BUTTON_TEXT, "admin:users"),
        )
    except ValueError:
        await message.answer("Введите целое число больше 0.")


@router.callback_query(F.data.startswith("admin:delall:"))
async def delete_all_filters(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_id = int(callback.data.replace("admin:delall:", ""))
    filters = await subscription_service.get_user_filters(user_id)
    for current_filter in filters:
        await subscription_service.delete_user_filter(current_filter["id"], user_id)
    await callback.message.edit_text(
        f"Удалено подписок: {len(filters)}.",
        reply_markup=result_keyboard("К карточке пользователя", f"admin:user:{user_id}", BACK_BUTTON_TEXT, "admin:users"),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:db")
async def show_db(callback: CallbackQuery, subscription_service: SubscriptionService):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    user_count = await subscription_service.get_user_count()
    filter_count = await subscription_service.get_filter_count()
    ad_count = await subscription_service.get_ad_count()
    await callback.message.edit_text(
        "<b>База данных</b>\n\n"
        f"Пользователи: {user_count}\n"
        f"Подписки: {filter_count}\n"
        f"Объявления: {ad_count}\n\n"
        "База используется как оперативное хранилище для быстрых уведомлений.",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:search_ads")
async def search_ads(callback: CallbackQuery, state: FSMContext):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    await state.set_state(AdminStates.SEARCH_AD)
    await callback.message.edit_text(
        "<b>Поиск объявления по ID</b>\n\n"
        "Отправьте ID объявления следующим сообщением.\n"
        "Бот покажет карточку: заголовок, цену, регион и ссылку.",
        parse_mode="HTML",
        reply_markup=back_keyboard(),
    )
    await callback.answer()


@router.message(AdminStates.SEARCH_AD)
async def search_ads_process(message: Message, state: FSMContext, subscription_service: SubscriptionService):
    ad_id = (message.text or "").strip()
    if not ad_id:
        await message.answer("Введите ID объявления.")
        return
    ad = await subscription_service.get_ad_by_id(ad_id)
    await state.clear()
    if not ad:
        await message.answer("Объявление не найдено.", reply_markup=admin_keyboard())
        return
    await message.answer(
        "<b>Карточка объявления</b>\n\n"
        f"ID: <code>{ad['id']}</code>\n"
        f"Заголовок: {ad.get('title', '')}\n"
        f"Цена: {ad.get('price', '')}\n"
        f"Город: {ad.get('city', '') or '-'}\n"
        f"Регион: {ad.get('region', '') or '-'}\n"
        f"Категория: {ad.get('category', '')}\n"
        f"Ссылка: {ad.get('ad_url', '')}",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )


@router.callback_query(F.data == "admin:back")
async def back_to_admin(callback: CallbackQuery):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    await callback.message.edit_text(ADMIN_PANEL_TEXT, parse_mode="HTML", reply_markup=admin_keyboard())
    await callback.answer()


@router.callback_query(F.data == "admin:settings")
async def show_settings(callback: CallbackQuery):
    if not is_admin(callback):
        return await callback.answer(ACCESS_DENIED_TEXT, show_alert=True)
    config = load_config()
    await callback.message.edit_text(
        "<b>Настройки</b>\n\n"
        f"Интервал парсинга: {int(config.PARSER_INTERVAL)} сек\n"
        f"Срок хранения объявлений: {ADS_TTL_DAYS} дней\n"
        f"Максимальный возраст для уведомлений: {AD_AGE_LIMIT_DAYS} дней\n\n"
        "Бот настроен как быстрый оперативный парсер, а не как аналитическое хранилище.",
        parse_mode="HTML",
        reply_markup=admin_keyboard(),
    )
    await callback.answer()
