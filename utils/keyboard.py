from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

BUTTON_MY_SUBSCRIPTIONS = "📋 Мои подписки"
BUTTON_DELETE_SUBSCRIPTION = "🗑️ Удалить подписку"
BUTTON_ADD_SUBSCRIPTION = "➕ Добавить подписку"
BUTTON_HELP = "ℹ️ Как это работает"
BUTTON_BACK = "⬅️ Назад"

LEGACY_BUTTON_ADD_SUBSCRIPTION = "✨ Новая подписка"
LEGACY_BUTTON_DELETE_SUBSCRIPTION = "🗑 Удалить подписку"


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BUTTON_ADD_SUBSCRIPTION),
                KeyboardButton(text=BUTTON_MY_SUBSCRIPTIONS),
            ],
            [
                KeyboardButton(text=BUTTON_DELETE_SUBSCRIPTION),
                KeyboardButton(text=BUTTON_HELP),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие",
    )


def back_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BUTTON_BACK)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Вернуться назад",
    )


def confirm_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Сохранить подписку", callback_data="save_filter")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="back:price")],
            [InlineKeyboardButton(text="❌ Отменить", callback_data="cancel")],
        ]
    )
