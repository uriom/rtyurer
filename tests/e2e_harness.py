from __future__ import annotations

import importlib
from dataclasses import dataclass
from datetime import datetime

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage, SendPhoto
from aiogram.types import CallbackQuery, Chat, Message, MessageEntity, Update, User

class RecordingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[object] = []
        self.sent_messages: list[Message] = []
        self._message_id = 1000
        self.bot_user = User(id=999001, is_bot=True, first_name="TestBot", username="test_bot")

    async def close(self) -> None:
        return None

    async def stream_content(self, *args, **kwargs):
        if False:
            yield b""

    async def make_request(self, bot: Bot, method, timeout: int | None = None):
        self.requests.append(method)

        if isinstance(method, SendMessage):
            message = self._build_outgoing_message(chat_id=method.chat_id, text=method.text)
            self.sent_messages.append(message)
            return message

        if isinstance(method, EditMessageText):
            text = method.text or ""
            message_id = method.message_id or self._next_message_id()
            message = self._build_outgoing_message(
                chat_id=method.chat_id,
                text=text,
                message_id=message_id,
            )
            self.sent_messages.append(message)
            return message

        if isinstance(method, SendPhoto):
            caption = method.caption or ""
            message = self._build_outgoing_message(chat_id=method.chat_id, text=caption)
            self.sent_messages.append(message)
            return message

        if isinstance(method, AnswerCallbackQuery):
            return True

        return True

    def _next_message_id(self) -> int:
        self._message_id += 1
        return self._message_id

    def _build_outgoing_message(self, chat_id: int | str, text: str, message_id: int | None = None) -> Message:
        return Message(
            message_id=message_id or self._next_message_id(),
            date=datetime.now(),
            chat=Chat(id=int(chat_id), type="private"),
            from_user=self.bot_user,
            text=text,
        )


@dataclass
class BotAppHarness:
    dispatcher: Dispatcher
    bot: Bot
    session: RecordingSession
    update_id: int = 1

    async def send_message(self, user_id: int, text: str, subscription_service):
        update = Update(
            update_id=self._next_update_id(),
            message=Message(
                message_id=self.update_id + 10_000,
                date=datetime.now(),
                chat=Chat(id=user_id, type="private"),
                from_user=User(id=user_id, is_bot=False, first_name="User"),
                text=text,
                entities=self._command_entities(text),
            ),
        )
        await self.dispatcher.feed_update(self.bot, update, subscription_service=subscription_service)

    async def click_callback(self, user_id: int, data: str, subscription_service, message: Message | None = None):
        callback_message = message or self.last_bot_message(chat_id=user_id)
        update = Update(
            update_id=self._next_update_id(),
            callback_query=CallbackQuery(
                id=str(self._next_update_id()),
                from_user=User(id=user_id, is_bot=False, first_name="User"),
                chat_instance=str(user_id),
                data=data,
                message=callback_message,
            ),
        )
        await self.dispatcher.feed_update(self.bot, update, subscription_service=subscription_service)

    def last_bot_message(self, chat_id: int | None = None) -> Message:
        messages = self.session.sent_messages
        if chat_id is not None:
            messages = [message for message in messages if message.chat.id == chat_id]
        if not messages:
            raise AssertionError("No bot messages were sent")
        return messages[-1]

    def texts_for_chat(self, chat_id: int) -> list[str]:
        return [message.text or "" for message in self.session.sent_messages if message.chat.id == chat_id]

    def _next_update_id(self) -> int:
        self.update_id += 1
        return self.update_id

    @staticmethod
    def _command_entities(text: str) -> list[MessageEntity] | None:
        if text.startswith("/"):
            command = text.split()[0]
            return [MessageEntity(type="bot_command", offset=0, length=len(command))]
        return None


def build_test_app() -> BotAppHarness:
    user_handlers = importlib.import_module("handlers.user_handlers")
    admin_handlers = importlib.import_module("handlers.admin_handlers")
    user_handlers = importlib.reload(user_handlers)
    admin_handlers = importlib.reload(admin_handlers)

    session = RecordingSession()
    bot = Bot(
        token="123456:TESTTOKEN",
        session=session,
        default=DefaultBotProperties(parse_mode="HTML"),
    )
    dispatcher = Dispatcher()
    dispatcher.include_router(user_handlers.router)
    dispatcher.include_router(admin_handlers.router)
    return BotAppHarness(dispatcher=dispatcher, bot=bot, session=session)
