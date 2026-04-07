import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from db.database import init_db
from services.subscription_service import SubscriptionService


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
async def db(tmp_path):
    db_path = tmp_path / "test.db"
    database = await init_db(str(db_path))
    yield database
    await database.close()


@pytest.fixture
async def subscription_service(db):
    return SubscriptionService(db)
