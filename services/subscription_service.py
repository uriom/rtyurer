class SubscriptionLimitExceeded(ValueError):
    pass


class InvalidFilterError(ValueError):
    pass


class SubscriptionService:
    def __init__(self, db):
        self.db = db

    async def is_user_blocked(self, user_id: int) -> bool:
        cursor = await self.db.execute(
            "SELECT allowed FROM users WHERE id = ?",
            (user_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return False
        return row[0] == 0

    async def ensure_user(self, user_id: int, default_limit: int = 10):
        await self.db.execute(
            "INSERT OR IGNORE INTO users (id, allowed, subscription_limit) VALUES (?, TRUE, ?)",
            (user_id, default_limit)
        )
        await self.db.commit()

    async def get_all_users(self):
        cursor = await self.db.execute("SELECT * FROM users")
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in await cursor.fetchall()]

    async def get_user_filters(self, user_id: int):
        cursor = await self.db.execute(
            "SELECT * FROM user_filters WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,)
        )
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in await cursor.fetchall()]

    @staticmethod
    def _normalize_item_condition(category_id: str, item_condition: str = "all") -> str:
        _ = category_id
        _ = item_condition
        return "all"

    async def create_user_filter(
        self,
        user_id: int,
        category: str = "",
        category_id: str = "",
        keywords: str = "",
        region: str = "",
        city: str = "",
        price_min: int = 0,
        price_max: int = 0,
        send_photos: int = 1,
        is_active: int = 1,
        item_condition: str = "all",
    ) -> int:
        if not str(category).strip():
            raise InvalidFilterError("Category is required")
        if not str(category_id).strip():
            raise InvalidFilterError("Category ID is required")
        if not str(keywords).strip():
            raise InvalidFilterError("Keywords are required")

        await self.ensure_user(user_id)
        user = await self.get_user_by_id(user_id)
        current_filters = await self.get_user_filters(user_id)
        subscription_limit = user.get("subscription_limit", 10) if user else 10

        if len(current_filters) >= subscription_limit:
            raise SubscriptionLimitExceeded(
                f"User {user_id} reached subscription limit {subscription_limit}"
            )

        normalized_item_condition = self._normalize_item_condition(category_id, item_condition)

        await self.db.execute("""
            INSERT INTO user_filters
            (user_id, category, category_id, keywords, region, city, price_min, price_max, send_photos, is_active, item_condition)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            category,
            category_id,
            keywords,
            region,
            city,
            price_min,
            price_max,
            send_photos,
            is_active,
            normalized_item_condition,
        ))
        await self.db.commit()

        cursor = await self.db.execute("SELECT last_insert_rowid()")
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def delete_user_filter(self, filter_id: int, user_id: int):
        await self.db.execute(
            "DELETE FROM user_filters WHERE id = ? AND user_id = ?",
            (filter_id, user_id)
        )
        await self.db.commit()

    async def get_all_filters(self):
        cursor = await self.db.execute("SELECT * FROM user_filters")
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in await cursor.fetchall()]

    async def get_filter_by_id(self, filter_id: int):
        cursor = await self.db.execute(
            "SELECT * FROM user_filters WHERE id = ?",
            (filter_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return None
        columns = [col[0] for col in cursor.description]
        return dict(zip(columns, row))

    async def update_filter(self, filter_id: int, **kwargs):
        existing_filter = await self.get_filter_by_id(filter_id)
        if not existing_filter:
            return

        allowed_fields = ['category', 'category_id', 'keywords', 'region', 'city',
                         'price_min', 'price_max', 'send_photos', 'is_active', 'item_condition']

        effective_category_id = kwargs.get("category_id", existing_filter.get("category_id", ""))
        effective_item_condition = kwargs.get(
            "item_condition",
            existing_filter.get("item_condition", "all"),
        )
        normalized_item_condition = self._normalize_item_condition(
            effective_category_id,
            effective_item_condition,
        )

        updates = []
        values = []
        for key, value in kwargs.items():
            if key in allowed_fields:
                if key == "item_condition":
                    value = normalized_item_condition
                updates.append(f"{key} = ?")
                values.append(value)

        if "category_id" in kwargs and "item_condition" not in kwargs:
            updates.append("item_condition = ?")
            values.append(normalized_item_condition)

        if updates:
            values.append(filter_id)
            query = f"UPDATE user_filters SET {', '.join(updates)} WHERE id = ?"
            await self.db.execute(query, values)
            await self.db.commit()

    async def set_user_limit(self, user_id: int, limit: int):
        if limit < 1:
            raise ValueError("Subscription limit must be at least 1")
        await self.ensure_user(user_id)
        await self.db.execute(
            "UPDATE users SET subscription_limit = ? WHERE id = ?",
            (limit, user_id)
        )
        await self.db.commit()

    async def block_user(self, user_id: int):
        await self.ensure_user(user_id)
        await self.db.execute(
            "UPDATE users SET allowed = FALSE WHERE id = ?",
            (user_id,)
        )
        await self.db.commit()

    async def unblock_user(self, user_id: int):
        await self.ensure_user(user_id)
        await self.db.execute(
            "UPDATE users SET allowed = TRUE WHERE id = ?",
            (user_id,)
        )
        await self.db.commit()

    async def get_user_by_id(self, user_id: int):
        cursor = await self.db.execute(
            "SELECT * FROM users WHERE id = ?",
            (user_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return None
        columns = [col[0] for col in cursor.description]
        return dict(zip(columns, row))

    async def get_user_count(self):
        cursor = await self.db.execute("SELECT COUNT(*) FROM users")
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def get_filter_count(self):
        cursor = await self.db.execute("SELECT COUNT(*) FROM user_filters")
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def get_ad_count(self):
        cursor = await self.db.execute("SELECT COUNT(*) FROM ads WHERE is_active = 1")
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def get_ad_by_id(self, ad_id: str):
        cursor = await self.db.execute(
            "SELECT * FROM ads WHERE id = ?",
            (ad_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return None
        columns = [col[0] for col in cursor.description]
        return dict(zip(columns, row))

    async def get_search_sources(self, active_only: bool = False):
        query = "SELECT * FROM search_sources"
        params = []
        if active_only:
            query += " WHERE is_active = 1"
        query += " ORDER BY sort_order ASC, id ASC"
        cursor = await self.db.execute(query, params)
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in await cursor.fetchall()]

    async def get_search_source_by_id(self, source_id: int):
        cursor = await self.db.execute(
            "SELECT * FROM search_sources WHERE id = ?",
            (source_id,),
        )
        row = await cursor.fetchone()
        if not row:
            return None
        columns = [col[0] for col in cursor.description]
        return dict(zip(columns, row))

    async def create_search_source(
        self,
        url: str,
        category: str,
        category_id: str,
        is_active: int = 1,
        sort_order: int | None = None,
    ) -> int:
        if sort_order is None:
            cursor = await self.db.execute("SELECT COALESCE(MAX(sort_order), 0) + 10 FROM search_sources")
            row = await cursor.fetchone()
            sort_order = int(row[0] if row and row[0] is not None else 10)

        await self.db.execute(
            """
            INSERT INTO search_sources (url, category, category_id, is_active, sort_order)
            VALUES (?, ?, ?, ?, ?)
            """,
            (url, category, category_id, is_active, sort_order),
        )
        await self.db.commit()
        cursor = await self.db.execute("SELECT last_insert_rowid()")
        row = await cursor.fetchone()
        return row[0] if row else 0

    async def update_search_source(self, source_id: int, **kwargs):
        allowed_fields = ["url", "category", "category_id", "is_active", "sort_order"]
        updates = []
        values = []
        for key, value in kwargs.items():
            if key in allowed_fields:
                updates.append(f"{key} = ?")
                values.append(value)

        if not updates:
            return

        values.append(source_id)
        await self.db.execute(
            f"UPDATE search_sources SET {', '.join(updates)} WHERE id = ?",
            values,
        )
        await self.db.commit()

    async def delete_search_source(self, source_id: int):
        await self.db.execute("DELETE FROM search_sources WHERE id = ?", (source_id,))
        await self.db.commit()
