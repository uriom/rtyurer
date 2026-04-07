import sqlite3

import pytest

from db.database import init_db


@pytest.mark.asyncio
async def test_init_db_migrates_legacy_schema(tmp_path):
    db_path = tmp_path / "legacy.db"
    connection = sqlite3.connect(db_path)
    cursor = connection.cursor()
    cursor.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    cursor.execute("""
        CREATE TABLE ads (
            id TEXT PRIMARY KEY,
            title TEXT,
            price TEXT,
            price_value INTEGER,
            currency TEXT,
            city TEXT,
            region TEXT,
            category TEXT,
            subcategory TEXT,
            image_url TEXT,
            ad_url TEXT,
            created_at TEXT,
            parsed_at TEXT DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT TRUE
        )
    """)
    cursor.execute("""
        CREATE TABLE user_filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            category TEXT,
            subcategory TEXT,
            keywords TEXT,
            region TEXT,
            city TEXT,
            price_min INTEGER DEFAULT 0,
            price_max INTEGER DEFAULT 0,
            send_photos INTEGER DEFAULT 1,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    connection.commit()
    connection.close()

    db = await init_db(str(db_path))

    ads_columns = await db.execute_fetchall("PRAGMA table_info(ads)")
    user_filter_columns = await db.execute_fetchall("PRAGMA table_info(user_filters)")
    ads_indexes = await db.execute_fetchall("PRAGMA index_list(ads)")
    user_filter_indexes = await db.execute_fetchall("PRAGMA index_list(user_filters)")

    assert "category_id" in {column[1] for column in ads_columns}
    assert "location_raw" in {column[1] for column in ads_columns}
    assert "location_display" in {column[1] for column in ads_columns}
    assert "item_condition" in {column[1] for column in ads_columns}
    assert "category_id" in {column[1] for column in user_filter_columns}
    assert "item_condition" in {column[1] for column in user_filter_columns}
    assert "idx_ads_category_id_item_condition" in {index[1] for index in ads_indexes}
    assert "idx_user_filters_category_id_item_condition" in {index[1] for index in user_filter_indexes}

    await db.close()


@pytest.mark.asyncio
async def test_init_db_removes_invalid_filters(tmp_path):
    db_path = tmp_path / "invalid_filters.db"
    connection = sqlite3.connect(db_path)
    cursor = connection.cursor()
    cursor.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    cursor.execute("""
        CREATE TABLE user_filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            category TEXT,
            category_id TEXT,
            keywords TEXT,
            region TEXT,
            city TEXT,
            price_min INTEGER DEFAULT 0,
            price_max INTEGER DEFAULT 0,
            send_photos INTEGER DEFAULT 1,
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("INSERT INTO users (id) VALUES (1)")
    cursor.execute("INSERT INTO user_filters (user_id, category, category_id, keywords) VALUES (1, '', '', '')")
    cursor.execute("INSERT INTO user_filters (user_id, category, category_id, keywords) VALUES (1, 'phones', '17010', 'iphone')")
    connection.commit()
    connection.close()

    db = await init_db(str(db_path))
    rows = await db.execute_fetchall("SELECT category_id, keywords FROM user_filters ORDER BY id")

    assert rows == [("17010", "iphone")]

    await db.close()


@pytest.mark.asyncio
async def test_init_db_normalizes_legacy_item_conditions(tmp_path):
    db_path = tmp_path / "item_conditions.db"
    connection = sqlite3.connect(db_path)
    cursor = connection.cursor()
    cursor.execute("CREATE TABLE users (id INTEGER PRIMARY KEY)")
    cursor.execute("""
        CREATE TABLE ads (
            id TEXT PRIMARY KEY,
            title TEXT,
            item_condition TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE user_filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            category TEXT,
            category_id TEXT,
            keywords TEXT,
            item_condition TEXT
        )
    """)
    cursor.execute("INSERT INTO users (id) VALUES (1)")
    cursor.execute("INSERT INTO ads (id, title, item_condition) VALUES ('ad-1', 'Phone', 'broken')")
    cursor.execute("""
        INSERT INTO user_filters (user_id, category, category_id, keywords, item_condition)
        VALUES (1, 'cars', '10100', 'audi', 'used')
    """)
    connection.commit()
    connection.close()

    db = await init_db(str(db_path))

    ad_rows = await db.execute_fetchall("SELECT item_condition FROM ads")
    filter_rows = await db.execute_fetchall("SELECT item_condition FROM user_filters")

    assert ad_rows == [("",)]
    assert filter_rows == [("all",)]

    await db.close()
