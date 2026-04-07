import pytest

from handlers.user_handlers import add_subscription_start


class DummyUser:
    def __init__(self, user_id):
        self.id = user_id


class DummyMessage:
    def __init__(self, user_id):
        self.from_user = DummyUser(user_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append((text, kwargs))


class DummyState:
    def __init__(self):
        self.states = []

    async def set_state(self, state):
        self.states.append(state)


@pytest.mark.asyncio
async def test_add_subscription_start_blocks_when_limit_reached(subscription_service):
    await subscription_service.set_user_limit(1, 1)
    await subscription_service.create_user_filter(user_id=1, category="Phones", category_id="17010", keywords="iphone")
    message = DummyMessage(1)
    state = DummyState()

    await add_subscription_start(message, state, subscription_service)

    assert state.states == []
    assert len(message.answers) == 1
