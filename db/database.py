import os

import aiosqlite

from handlers.constants import DEFAULT_SEARCH_SOURCES

DB = "kufar_ads.db"
DEFAULT_JOURNAL_MODE = "DELETE"
DEFAULT_WAL_AUTOCHECKPOINT = 200
DEFAULT_JOURNAL_SIZE_LIMIT_MB = 32


async def _get_columns(db, table_name: str) -> set[str]:
    cursor = await db.execute(f"PRAGMA table_info({table_name})")
    rows = await cursor.fetchall()
    return {row[1] for row in rows}


async def _ensure_column(db, table_name: str, column_name: str, definition: str):
    columns = await _get_columns(db, table_name)
    if column_name not in columns:
        await db.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


async def _run_migrations(db):
    await _ensure_column(db, "users", "allowed", "BOOLEAN DEFAULT TRUE")
    await _ensure_column(db, "users", "subscription_limit", "INTEGER DEFAULT 10")
    await _ensure_column(db, "users", "created_at", "TEXT")

    await _ensure_column(db, "ads", "city", "TEXT")
    await _ensure_column(db, "ads", "region", "TEXT")
    await _ensure_column(db, "ads", "location_raw", "TEXT")
    await _ensure_column(db, "ads", "location_display", "TEXT")
    await _ensure_column(db, "ads", "category", "TEXT")
    await _ensure_column(db, "ads", "category_id", "TEXT")
    await _ensure_column(db, "ads", "title_search", "TEXT")
    await _ensure_column(db, "ads", "image_url", "TEXT")
    await _ensure_column(db, "ads", "ad_url", "TEXT")
    await _ensure_column(db, "ads", "created_at", "TEXT")
    await _ensure_column(db, "ads", "parsed_at", "TEXT")
    await _ensure_column(db, "ads", "is_active", "BOOLEAN DEFAULT TRUE")
    await _ensure_column(db, "ads", "item_condition", "TEXT DEFAULT ''")

    await _ensure_column(db, "user_filters", "category", "TEXT")
    await _ensure_column(db, "user_filters", "category_id", "TEXT")
    await _ensure_column(db, "user_filters", "keywords", "TEXT")
    await _ensure_column(db, "user_filters", "region", "TEXT")
    await _ensure_column(db, "user_filters", "city", "TEXT")
    await _ensure_column(db, "user_filters", "price_min", "INTEGER DEFAULT 0")
    await _ensure_column(db, "user_filters", "price_max", "INTEGER DEFAULT 0")
    await _ensure_column(db, "user_filters", "send_photos", "INTEGER DEFAULT 1")
    await _ensure_column(db, "user_filters", "is_active", "INTEGER DEFAULT 1")
    await _ensure_column(db, "user_filters", "created_at", "TEXT")
    await _ensure_column(db, "user_filters", "item_condition", "TEXT DEFAULT 'all'")

    await _ensure_column(db, "search_sources", "category", "TEXT")
    await _ensure_column(db, "search_sources", "category_id", "TEXT")
    await _ensure_column(db, "search_sources", "is_active", "INTEGER DEFAULT 1")
    await _ensure_column(db, "search_sources", "sort_order", "INTEGER DEFAULT 0")
    await _ensure_column(db, "search_sources", "created_at", "TEXT")


async def _backfill_ads_title_search(db):
    cursor = await db.execute("SELECT id, title FROM ads WHERE title_search IS NULL OR title_search = ''")
    rows = await cursor.fetchall()
    if not rows:
        return

    await db.executemany(
        "UPDATE ads SET title_search = ? WHERE id = ?",
        [(str(title or "").casefold(), ad_id) for ad_id, title in rows],
    )


async def _deduplicate_sent_notifications(db):
    await db.execute("""
        DELETE FROM sent_notifications
        WHERE id NOT IN (
            SELECT MIN(id)
            FROM sent_notifications
            GROUP BY user_id, ad_id
        )
    """)


async def _delete_invalid_filters(db):
    await db.execute("""
        DELETE FROM user_filters
        WHERE category_id IS NULL
           OR trim(category_id) = ''
           OR keywords IS NULL
           OR trim(keywords) = ''
    """)


async def _normalize_item_conditions(db):
    await db.execute("""
        UPDATE ads
        SET item_condition = ''
        WHERE item_condition IS NULL
           OR trim(item_condition) = ''
           OR item_condition NOT IN ('new', 'used')
    """)
    await db.execute("""
        UPDATE user_filters
        SET item_condition = 'all'
        WHERE item_condition IS NULL
           OR trim(item_condition) = ''
           OR item_condition NOT IN ('new', 'used', 'all')
           OR COALESCE(category_id, '') <> 'general'
    """)


async def _seed_default_search_sources(db):
    cursor = await db.execute("SELECT COUNT(*) FROM search_sources")
    row = await cursor.fetchone()
    if row and row[0]:
        return

    await db.executemany(
        """
        INSERT INTO search_sources (url, category, category_id, is_active, sort_order)
        VALUES (?, ?, ?, 1, ?)
        """,
        [
            (
                source["url"],
                source["category"],
                source["category_id"],
                source.get("sort_order", 0),
            )
            for source in DEFAULT_SEARCH_SOURCES
        ],
    )


async def init_db(db_path: str | None = None):
    resolved_db_path = db_path or os.getenv("DB_PATH") or DB
    db = await aiosqlite.connect(resolved_db_path)
    journal_mode = str(os.getenv("DB_JOURNAL_MODE") or DEFAULT_JOURNAL_MODE).strip().upper() or DEFAULT_JOURNAL_MODE
    wal_autocheckpoint = int(os.getenv("DB_WAL_AUTOCHECKPOINT") or DEFAULT_WAL_AUTOCHECKPOINT)
    journal_size_limit_mb = int(os.getenv("DB_JOURNAL_SIZE_LIMIT_MB") or DEFAULT_JOURNAL_SIZE_LIMIT_MB)
    journal_size_limit_bytes = max(journal_size_limit_mb, 1) * 1024 * 1024

    await db.execute("PRAGMA foreign_keys = ON")
    await db.execute(f"PRAGMA journal_mode = {journal_mode}")
    await db.execute("PRAGMA synchronous = NORMAL")
    await db.execute("PRAGMA temp_store = MEMORY")
    await db.execute("PRAGMA cache_size = -20000")
    await db.execute(f"PRAGMA wal_autocheckpoint = {max(wal_autocheckpoint, 1)}")
    await db.execute(f"PRAGMA journal_size_limit = {journal_size_limit_bytes}")
    await db.execute("PRAGMA busy_timeout = 5000")

    await db.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        allowed BOOLEAN DEFAULT TRUE,
        subscription_limit INTEGER DEFAULT 10,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    await db.execute("""
    CREATE TABLE IF NOT EXISTS ads (
        id TEXT PRIMARY KEY,
        title TEXT,
        title_search TEXT,
        price TEXT,
        price_value INTEGER,
        currency TEXT,
        city TEXT,
        region TEXT,
        location_raw TEXT,
        location_display TEXT,
        category TEXT,
        category_id TEXT,
        image_url TEXT,
        ad_url TEXT,
        created_at TEXT,
        parsed_at TEXT DEFAULT CURRENT_TIMESTAMP,
        is_active BOOLEAN DEFAULT TRUE,
        item_condition TEXT DEFAULT ''
    )""")

    await db.execute("""
    CREATE TABLE IF NOT EXISTS user_filters (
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
        item_condition TEXT DEFAULT 'all',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    )""")

    await db.execute("""
    CREATE TABLE IF NOT EXISTS sent_notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        ad_id TEXT NOT NULL,
        filter_id INTEGER NOT NULL,
        sent_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (ad_id) REFERENCES ads(id) ON DELETE CASCADE,
        FOREIGN KEY (filter_id) REFERENCES user_filters(id) ON DELETE CASCADE,
        UNIQUE(user_id, ad_id, filter_id)
    )""")

    await db.execute("""
    CREATE TABLE IF NOT EXISTS search_sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        url TEXT NOT NULL UNIQUE,
        category TEXT,
        category_id TEXT,
        is_active INTEGER DEFAULT 1,
        sort_order INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")

    await _run_migrations(db)
    await _backfill_ads_title_search(db)
    await _deduplicate_sent_notifications(db)
    await _delete_invalid_filters(db)
    await _normalize_item_conditions(db)
    await _seed_default_search_sources(db)

    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_parsed_at ON ads(parsed_at)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_category ON ads(category)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_category_id ON ads(category_id)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_title_search ON ads(title_search)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_city ON ads(city)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_region ON ads(region)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_ads_category_id_item_condition ON ads(category_id, item_condition)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_user_filters_user ON user_filters(user_id)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_user_filters_category_id ON user_filters(category_id)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_user_filters_region ON user_filters(region)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_user_filters_category_id_item_condition ON user_filters(category_id, item_condition)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_search_sources_active_order ON search_sources(is_active, sort_order, id)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_sent_notifications_user ON sent_notifications(user_id)")
    await db.execute("CREATE INDEX IF NOT EXISTS idx_sent_notifications_user_ad ON sent_notifications(user_id, ad_id)")
    await db.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_sent_notifications_user_ad ON sent_notifications(user_id, ad_id)")

    await db.commit()
    return db
