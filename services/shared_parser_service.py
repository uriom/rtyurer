import aiohttp
import asyncio
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from bs4 import BeautifulSoup

from handlers.constants import AD_AGE_LIMIT_DAYS, ADS_TTL_DAYS, DEFAULT_SEARCH_SOURCES, KUFAR_CATEGORIES, KUFAR_REGIONS

logger = logging.getLogger(__name__)
DEFAULT_SOURCE_BY_URL = {source["url"]: source for source in DEFAULT_SEARCH_SOURCES}
REGION_KEY_BY_NAME = {region_name.casefold(): region_data["key"] for region_name, region_data in KUFAR_REGIONS.items()}
REGION_NAME_BY_KEY = {region_data["key"]: region_name for region_name, region_data in KUFAR_REGIONS.items()}
CITY_KEY_BY_NAME = {}
CITY_TO_REGION_KEY = {}
CITY_NAME_BY_KEY = {}
for region_name, region_data in KUFAR_REGIONS.items():
    region_key = region_data["key"]
    for city_name, city_key in region_data.get("cities", {}).items():
        CITY_KEY_BY_NAME[city_name.casefold()] = city_key
        CITY_TO_REGION_KEY[city_key] = region_key
        CITY_NAME_BY_KEY[city_key] = city_name


def _build_inflected_aliases(label: str) -> set[str]:
    normalized = str(label or "").strip().casefold()
    if not normalized:
        return set()

    aliases = {normalized}
    if normalized.endswith("а") and len(normalized) > 3:
        aliases.add(normalized[:-1] + "е")
    if normalized.endswith("я") and len(normalized) > 3:
        aliases.add(normalized[:-1] + "е")
    if normalized.endswith("ь") and len(normalized) > 3:
        aliases.add(normalized[:-1] + "е")
    if normalized[-1].isalpha() and normalized[-1] not in {"а", "я", "ь", "е", "о", "и", "ы", "у", "ю"}:
        aliases.add(normalized + "е")
    if normalized.endswith("и") and len(normalized) > 4:
        aliases.add(normalized[:-1] + "ях")
        aliases.add(normalized[:-1] + "ах")
    return aliases


CITY_KEY_BY_ALIAS = {}
for city_name, city_key in CITY_KEY_BY_NAME.items():
    for alias in _build_inflected_aliases(city_name):
        CITY_KEY_BY_ALIAS[alias] = city_key

REGION_KEY_BY_ALIAS = {}
for region_name, region_key in REGION_KEY_BY_NAME.items():
    for alias in _build_inflected_aliases(region_name):
        REGION_KEY_BY_ALIAS[alias] = region_key

SOFT_LOCATION_CATEGORY_IDS = {"10100", "20800"}
DEFAULT_NOTIFICATION_TTL_DAYS = 30
DEFAULT_MAX_NOTIFICATIONS_PER_FILTER_CYCLE = 20


class SharedParserService:
    ORDER_BY_FRESHNESS_SQL = (
        " ORDER BY "
        "COALESCE(NULLIF(REPLACE(REPLACE(created_at, 'T', ' '), 'Z', ''), ''), parsed_at) DESC, "
        "parsed_at DESC"
    )

    def __init__(self, db, config, bot, create_session=True):
        self.db = db
        self.bot = bot
        self.config = config
        self.session = None
        self._owns_session = create_session

        if create_session:
            self.session = aiohttp.ClientSession(
                headers={
                    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "ru-RU,ru;q=0.9",
                },
                timeout=aiohttp.ClientTimeout(total=15),
            )

    async def close(self):
        if self.session and self._owns_session:
            await self.session.close()

    async def start(self):
        if self.config is None:
            raise ValueError("SharedParserService requires config to start")

        logger.info("Shared parser started")
        while True:
            started_at = time.perf_counter()
            try:
                await self.cleanup_old_ads()
                await self.cleanup_old_notifications()
                await self.backfill_existing_ads()
                await self.parse_all_categories()
                await self.match_and_notify()
                await self.maintain_database()
                logger.info("Parser cycle finished in %.3fs", time.perf_counter() - started_at)
                await asyncio.sleep(self.config.PARSER_INTERVAL)
            except Exception as exc:
                logger.exception("Parser cycle failed: %s", exc)
                await asyncio.sleep(self.config.PARSER_INTERVAL)

    async def cleanup_old_ads(self):
        cutoff = (datetime.now() - timedelta(days=ADS_TTL_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
        await self.db.execute("DELETE FROM ads WHERE parsed_at < ?", (cutoff,))
        await self.db.commit()

    async def cleanup_old_notifications(self):
        ttl_days = int(os.getenv("SENT_NOTIFICATIONS_TTL_DAYS") or DEFAULT_NOTIFICATION_TTL_DAYS)
        if ttl_days <= 0:
            return

        cutoff = (datetime.now() - timedelta(days=ttl_days)).strftime("%Y-%m-%d %H:%M:%S")
        await self.db.execute("DELETE FROM sent_notifications WHERE sent_at < ?", (cutoff,))
        await self.db.commit()

    async def maintain_database(self):
        try:
            await self.db.execute("PRAGMA optimize")
            checkpoint_cursor = await self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            checkpoint_row = await checkpoint_cursor.fetchone()
            await checkpoint_cursor.close()
            await self.db.commit()
            logger.info("Database maintenance finished: wal_checkpoint=%s", checkpoint_row)
        except Exception as exc:
            logger.warning("Database maintenance skipped: %s", exc)

    async def parse_all_categories(self):
        sources = await self._get_active_search_sources()
        tasks = [self.parse_category(source) for source in sources]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for source, result in zip(sources, results):
            if isinstance(result, Exception):
                logger.exception("Category parsing failed for %s: %s", source["url"], result)

    async def _get_active_search_sources(self) -> list[dict]:
        cursor = await self.db.execute(
            """
            SELECT id, url, category, category_id
            FROM search_sources
            WHERE is_active = 1
            ORDER BY sort_order ASC, id ASC
            """
        )
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) for row in await cursor.fetchall()]

    async def parse_category(self, source: dict | str):
        source_data = self._resolve_source_data(source)
        url = source_data["url"]
        async with self.session.get(url) as response:
            html = await response.text()
        items = self.extract_items_from_html(html, source_data)
        await self.save_ads(items)
        logger.info("Parsed %s ads from %s", len(items), url)

    def _resolve_source_data(self, source: dict | str) -> dict:
        if isinstance(source, dict):
            return {
                "url": source.get("url", ""),
                "category": source.get("category", ""),
                "category_id": source.get("category_id", ""),
            }

        fallback = DEFAULT_SOURCE_BY_URL.get(str(source), {})
        return {
            "url": str(source or ""),
            "category": fallback.get("category", ""),
            "category_id": fallback.get("category_id", ""),
        }

    def extract_items_from_html(self, html, source):
        source_data = self._resolve_source_data(source)
        soup = BeautifulSoup(html, "html.parser")
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            return []
        try:
            data = json.loads(script.string)
        except Exception as exc:
            logger.exception("JSON parsing failed for %s: %s", source_data["url"], exc)
            return []
        return self.extract_ads_from_json(data, source_data)

    def extract_ads_from_json(self, data, source):
        source_data = self._resolve_source_data(source)
        listing = data.get("props", {}).get("initialState", {}).get("listing", {})
        ads = listing.get("ads", [])
        category_id = source_data.get("category_id", "")
        category_name = source_data.get("category", "")
        result = []
        for item in ads:
            parsed = self.parse_listing_item(item, category_id, category_name)
            if parsed:
                result.append(parsed)
        return result

    def parse_listing_item(self, item, category_id=None, category_name=""):
        try:
            ad_id = str(item.get("ad_id", ""))
            if not ad_id:
                return None

            image_url = None
            images = item.get("images", [])
            if images and isinstance(images, list) and isinstance(images[0], dict):
                media_storage = images[0].get("media_storage", "rms")
                path = images[0].get("path", "")
                if path:
                    domain = "yams" if "yams" in media_storage.lower() else "rms"
                    image_url = f"https://{domain}.kufar.by/v1/list_thumbs_2x/{path}"

            price_value, currency, price_text = self._extract_price_fields(item)
            city, region = self._extract_location(item)
            location_raw = self._build_location_raw(item)
            location_display = self._build_location_display(item, str(category_id or item.get("category", "")), city, region, location_raw)
            item_condition = self._extract_item_condition(item)

            return {
                "id": ad_id,
                "title": item.get("subject", "") or item.get("body_short", "") or "",
                "price": price_text,
                "price_value": price_value,
                "currency": currency,
                "city": city,
                "region": region,
                "location_raw": location_raw,
                "location_display": location_display,
                "category": category_name or str(item.get("category", "")),
                "category_id": str(category_id or item.get("category", "")),
                "item_condition": item_condition,
                "image_url": image_url,
                "ad_url": item.get("ad_link", ""),
                "created_at": item.get("list_time", ""),
            }
        except Exception as exc:
            logger.exception("Ad parsing failed: %s", exc)
            return None

    @staticmethod
    def _normalize_filter_item_condition(category_id: str, item_condition: str = "all") -> str:
        if str(category_id or "").strip() != "general":
            return "all"

        normalized = str(item_condition or "all").strip().casefold()
        if normalized in {"new", "used"}:
            return normalized
        return "all"

    @staticmethod
    def _normalize_listing_item_condition(parameter: dict | None) -> str:
        if not isinstance(parameter, dict):
            return ""

        value_code = str(parameter.get("v") or "").strip().casefold()
        value_label = str(parameter.get("vl") or parameter.get("value") or "").strip().casefold()

        if value_code == "2" or "нов" in value_label:
            return "new"
        if value_code == "1" or "б/у" in value_label or "с пробегом" in value_label:
            return "used"
        return ""

    def _extract_item_condition(self, item) -> str:
        ad_parameters = item.get("ad_parameters")
        if not isinstance(ad_parameters, list):
            return ""

        priority_parameter = None
        fallback_parameter = None
        for parameter in ad_parameters:
            if not isinstance(parameter, dict):
                continue

            unit_key = str(parameter.get("pu") or "").strip().casefold()
            param_key = str(parameter.get("p") or "").strip().casefold()
            if unit_key == "cnd" and priority_parameter is None:
                priority_parameter = parameter
            if param_key == "condition" and fallback_parameter is None:
                fallback_parameter = parameter

        return self._normalize_listing_item_condition(priority_parameter or fallback_parameter)

    def _extract_price_fields(self, item) -> tuple[int, str, str]:
        currency = str(item.get("currency") or "BYN")

        raw_price_byn = item.get("price_byn", 0) or 0
        if isinstance(raw_price_byn, str):
            cleaned = re.sub(r"[^\d]", "", raw_price_byn)
            raw_price_byn = int(cleaned) if cleaned else 0
        if isinstance(raw_price_byn, (int, float)) and raw_price_byn > 0:
            price_value = int(raw_price_byn) // 100
            return price_value, "BYN", f"{price_value} BYN"

        raw_price = item.get("price")
        if isinstance(raw_price, dict):
            raw_value = raw_price.get("value") or raw_price.get("amount") or 0
            raw_currency = str(raw_price.get("currency") or raw_price.get("curr") or raw_price.get("currency_code") or currency or "BYN")
            if isinstance(raw_value, str):
                cleaned = re.sub(r"[^\d]", "", raw_value)
                raw_value = int(cleaned) if cleaned else 0
            if isinstance(raw_value, (int, float)) and raw_value > 0:
                divisor = 100 if raw_currency.upper() == "BYN" else 1
                price_value = int(raw_value) // divisor
                return price_value, raw_currency.upper(), f"{price_value} {raw_currency.upper()}"

        return 0, currency, ""

    def _extract_location(self, item):
        city = item.get("city") or item.get("locality") or item.get("location_name") or ""
        region = item.get("region") or item.get("region_name") or item.get("area") or ""
        location = item.get("location")
        address = ""

        if isinstance(location, dict):
            city = city or location.get("city") or location.get("name") or ""
            region = region or location.get("region") or location.get("area") or ""
        elif isinstance(location, str):
            city = city or location

        account_parameters = item.get("account_parameters")
        if isinstance(account_parameters, list):
            for parameter in account_parameters:
                if not isinstance(parameter, dict):
                    continue
                label = str(parameter.get("pl") or parameter.get("label") or "").lower()
                value = str(
                    parameter.get("vl")
                    or parameter.get("value")
                    or parameter.get("v")
                    or ""
                ).strip()
                if not value:
                    continue
                if parameter.get("p") == "address" or "адрес" in label or "местоположение" in label or "address" in label:
                    address = value
                if not city and ("город" in label or "city" in label):
                    city = value
                if not region and ("регион" in label or "область" in label or "region" in label):
                    region = value

        ad_parameters = item.get("ad_parameters")
        if isinstance(ad_parameters, list):
            for parameter in ad_parameters:
                if not isinstance(parameter, dict):
                    continue
                param_key = str(parameter.get("p") or "").strip().casefold()
                label = str(parameter.get("pl") or parameter.get("label") or "").lower()
                value = str(parameter.get("vl") or parameter.get("value") or parameter.get("v") or "").strip()
                if not value:
                    continue
                if not city and (param_key == "area" or "город" in label or "район" in label or "area" in label):
                    city = value
                if not region and (param_key == "region" or "регион" in label or "область" in label or "region" in label):
                    region = value

        return self._normalize_location(city, region, address)

    def _build_location_raw(self, item) -> str:
        raw_parts = []

        def append_raw(value):
            text = str(value or "").strip()
            if text and text not in raw_parts:
                raw_parts.append(text)

        append_raw(item.get("city"))
        append_raw(item.get("locality"))
        append_raw(item.get("location_name"))
        append_raw(item.get("region"))
        append_raw(item.get("region_name"))
        append_raw(item.get("area"))

        location = item.get("location")
        if isinstance(location, dict):
            append_raw(location.get("city"))
            append_raw(location.get("name"))
            append_raw(location.get("region"))
            append_raw(location.get("area"))
        elif isinstance(location, str):
            append_raw(location)

        account_parameters = item.get("account_parameters")
        if isinstance(account_parameters, list):
            for parameter in account_parameters:
                if not isinstance(parameter, dict):
                    continue
                if self._is_location_parameter(parameter):
                    append_raw(parameter.get("vl") or parameter.get("value") or parameter.get("v"))

        ad_parameters = item.get("ad_parameters")
        if isinstance(ad_parameters, list):
            for parameter in ad_parameters:
                if not isinstance(parameter, dict):
                    continue
                param_key = str(parameter.get("p") or "").strip().casefold()
                label = str(parameter.get("pl") or parameter.get("label") or "").strip().casefold()
                if param_key in {"region", "area"} or "город" in label or "район" in label or "область" in label or "region" in label or "area" in label:
                    append_raw(parameter.get("vl") or parameter.get("value") or parameter.get("v"))

        return ", ".join(raw_parts)

    @staticmethod
    def _is_location_parameter(parameter: dict) -> bool:
        key = str(parameter.get("p") or "").strip().casefold()
        label = str(parameter.get("pl") or parameter.get("label") or "").strip().casefold()

        if key in {"address", "shop_address", "company_address", "location", "location_name"}:
            return True

        location_markers = (
            "address",
            "адрес",
            "место",
            "локац",
            "location",
            "город",
            "район",
            "область",
            "регион",
            "сельсовет",
        )
        return any(marker in label for marker in location_markers)

    def _build_location_display(self, item, category_id: str, city_key: str, region_key: str, location_raw: str) -> str:
        if location_raw and category_id in SOFT_LOCATION_CATEGORY_IDS:
            return location_raw
        if location_raw:
            return location_raw
        return self._format_location_from_keys(city_key, region_key)

    def _normalize_location(self, raw_city, raw_region, raw_address=""):
        city_value = str(raw_city or "").strip()
        region_value = str(raw_region or "").strip()
        address_value = str(raw_address or "").strip()

        city_key = self._extract_city_key(city_value)
        region_key = self._extract_region_key(region_value)

        if address_value:
            address_city_key = self._extract_city_key(address_value)
            address_region_key = self._extract_region_key(address_value)
            city_key = city_key or address_city_key
            region_key = region_key or address_region_key

        if city_key and not region_key:
            region_key = CITY_TO_REGION_KEY.get(city_key, "")

        return city_key, region_key

    @staticmethod
    def _tokenize_location(value: str):
        return [part.strip() for part in value.replace(";", ",").split(",") if part.strip()]

    @staticmethod
    def _candidate_location_forms(value: str) -> set[str]:
        text = str(value or "").strip().casefold()
        if not text:
            return set()

        candidates = {text}
        words = text.split()
        if words:
            first = words[0]
            candidates.add(first)
            if first.endswith("е") and len(first) > 3:
                candidates.add(first[:-1])
            if first.endswith("ах") and len(first) > 4:
                candidates.add(first[:-2] + "и")
            if first.endswith("ой") and len(first) > 4:
                candidates.add(first[:-2] + "ая")
            if first.endswith("ом") and len(first) > 4:
                candidates.add(first[:-2])
        return {candidate for candidate in candidates if candidate}

    def _extract_city_key(self, value: str) -> str:
        lowered = value.casefold()
        if lowered in CITY_TO_REGION_KEY:
            return lowered
        if lowered in CITY_KEY_BY_NAME:
            return CITY_KEY_BY_NAME[lowered]
        if lowered in CITY_KEY_BY_ALIAS:
            return CITY_KEY_BY_ALIAS[lowered]

        for candidate in self._candidate_location_forms(value):
            if candidate in CITY_TO_REGION_KEY:
                return candidate
            if candidate in CITY_KEY_BY_NAME:
                return CITY_KEY_BY_NAME[candidate]
            if candidate in CITY_KEY_BY_ALIAS:
                return CITY_KEY_BY_ALIAS[candidate]

        for part in self._tokenize_location(value):
            part_lowered = part.casefold()
            if part_lowered in CITY_TO_REGION_KEY:
                return part_lowered
            if part_lowered in CITY_KEY_BY_NAME:
                return CITY_KEY_BY_NAME[part_lowered]
            if part_lowered in CITY_KEY_BY_ALIAS:
                return CITY_KEY_BY_ALIAS[part_lowered]
            for candidate in self._candidate_location_forms(part):
                if candidate in CITY_TO_REGION_KEY:
                    return candidate
                if candidate in CITY_KEY_BY_NAME:
                    return CITY_KEY_BY_NAME[candidate]
                if candidate in CITY_KEY_BY_ALIAS:
                    return CITY_KEY_BY_ALIAS[candidate]
        return ""

    def _extract_region_key(self, value: str) -> str:
        lowered = value.casefold()
        if lowered in REGION_KEY_BY_NAME.values():
            return lowered
        if lowered in REGION_KEY_BY_NAME:
            return REGION_KEY_BY_NAME[lowered]
        if lowered in REGION_KEY_BY_ALIAS:
            return REGION_KEY_BY_ALIAS[lowered]

        for candidate in self._candidate_location_forms(value):
            if candidate in REGION_KEY_BY_NAME.values():
                return candidate
            if candidate in REGION_KEY_BY_NAME:
                return REGION_KEY_BY_NAME[candidate]
            if candidate in REGION_KEY_BY_ALIAS:
                return REGION_KEY_BY_ALIAS[candidate]

        for part in self._tokenize_location(value):
            part_lowered = part.casefold()
            if part_lowered in REGION_KEY_BY_NAME.values():
                return part_lowered
            if part_lowered in REGION_KEY_BY_NAME:
                return REGION_KEY_BY_NAME[part_lowered]
            if part_lowered in REGION_KEY_BY_ALIAS:
                return REGION_KEY_BY_ALIAS[part_lowered]
            for candidate in self._candidate_location_forms(part):
                if candidate in REGION_KEY_BY_NAME.values():
                    return candidate
                if candidate in REGION_KEY_BY_NAME:
                    return REGION_KEY_BY_NAME[candidate]
                if candidate in REGION_KEY_BY_ALIAS:
                    return REGION_KEY_BY_ALIAS[candidate]
        return ""

    @staticmethod
    def _normalize_location_text(value: str) -> str:
        return str(value or "").casefold().replace(";", ",").strip()

    def _build_aliases(self, key: str, label: str | None) -> set[str]:
        aliases = {str(key or "").casefold()}
        normalized_label = self._normalize_location_text(label or "")
        if not normalized_label:
            return {alias for alias in aliases if alias}

        aliases.add(normalized_label)

        for part in self._tokenize_location(normalized_label):
            aliases.add(part.casefold())

        first_part = normalized_label.split(" и ", 1)[0].strip()
        if first_part:
            aliases.add(first_part)
            first_word = first_part.split()[0]
            aliases.add(first_word)
            for suffix in ("ская", "ский", "ской", "ская область", "ская обл.", "ская обл", "ая", "ий", "ый"):
                if first_word.endswith(suffix) and len(first_word) > len(suffix) + 2:
                    aliases.add(first_word[: -len(suffix)])

        return {alias for alias in aliases if alias}

    def _build_ascii_safe_aliases(self, key: str, label: str | None) -> set[str]:
        aliases = {str(key or "").casefold()}
        normalized_label = self._normalize_location_text(label or "")
        if not normalized_label:
            return {alias for alias in aliases if alias}

        aliases.add(normalized_label)

        for part in self._tokenize_location(normalized_label):
            aliases.add(part.casefold())

        first_word = normalized_label.split()[0]
        aliases.add(first_word)
        if len(first_word) >= 5:
            aliases.add(first_word[:5])
        if len(first_word) >= 6:
            aliases.add(first_word[:-2])
        if len(first_word) >= 7:
            aliases.add(first_word[:-3])

        return {alias for alias in aliases if alias}

    def _location_aliases_for_city(self, city_key: str) -> set[str]:
        return self._build_ascii_safe_aliases(city_key, CITY_NAME_BY_KEY.get(city_key))

    def _location_aliases_for_region(self, region_key: str) -> set[str]:
        return self._build_ascii_safe_aliases(region_key, REGION_NAME_BY_KEY.get(region_key))

    def _raw_location_matches_key(self, raw_location: str, aliases: set[str]) -> bool:
        normalized_raw = self._normalize_location_text(raw_location)
        return any(alias and alias in normalized_raw for alias in aliases)

    def _resolve_ad_location(self, ad: dict) -> tuple[str, str, str]:
        raw_location = str(ad.get("location_raw") or "").strip()
        resolved_city = str(ad.get("city") or "").strip()
        resolved_region = str(ad.get("region") or "").strip()

        if not resolved_city and raw_location:
            resolved_city = self._extract_city_key(raw_location)

        if not resolved_region and raw_location:
            resolved_region = self._extract_region_key(raw_location)

        if resolved_city and not resolved_region:
            resolved_region = CITY_TO_REGION_KEY.get(resolved_city, "")

        return resolved_city, resolved_region, raw_location

    def _format_location_from_keys(self, city_key: str = "", region_key: str = "") -> str:
        city_label = CITY_NAME_BY_KEY.get(str(city_key or "").strip(), "")
        region_label = REGION_NAME_BY_KEY.get(str(region_key or "").strip(), "")

        if city_label and region_label:
            if city_key == region_key:
                return city_label
            return f"{city_label}, {region_label}"
        if city_label:
            return city_label
        if region_label:
            return region_label
        return ""

    def _get_display_location(self, ad: dict) -> str:
        display_location = str(ad.get("location_display") or "").strip()
        if display_location:
            return display_location

        raw_location = str(ad.get("location_raw") or "").strip()
        if raw_location:
            return raw_location

        return self._format_location_from_keys(ad.get("city", ""), ad.get("region", ""))

    def _format_price_for_display(self, ad: dict) -> str:
        price = str(ad.get("price") or "").strip()
        if price:
            return price

        price_value = ad.get("price_value")
        if isinstance(price_value, int) and price_value > 0:
            return f"{price_value} BYN"

        return "Не указана"

    async def backfill_existing_ads(self):
        cursor = await self.db.execute("""
            SELECT id, city, region, location_raw, location_display, price, price_value
            FROM ads
            WHERE (location_display IS NULL OR trim(location_display) = '')
               OR ((price IS NULL OR trim(price) = '') AND price_value > 0)
        """)
        rows = await cursor.fetchall()
        if not rows:
            return

        updates = []
        for ad_id, city, region, location_raw, location_display, price, price_value in rows:
            ad_dict = {
                "city": city or "",
                "region": region or "",
                "location_raw": location_raw or "",
                "location_display": location_display or "",
                "price": price or "",
                "price_value": price_value or 0,
            }
            next_location_display = self._get_display_location(ad_dict)
            next_price = self._format_price_for_display(ad_dict)
            updates.append((next_location_display, next_price, ad_id))

        await self.db.executemany(
            "UPDATE ads SET location_display = ?, price = ? WHERE id = ?",
            updates,
        )
        await self.db.commit()

    def _matches_location(self, ad: dict, filter_region: str = "", filter_city: str = "") -> bool:
        if not filter_region and not filter_city:
            return True

        ad_city, ad_region, raw_location = self._resolve_ad_location(ad)

        if filter_region and filter_region != "all":
            if ad_region:
                if ad_region != filter_region:
                    return False
            elif self._raw_location_matches_key(raw_location, self._location_aliases_for_region(filter_region)):
                pass
            else:
                return False

        if filter_city:
            if ad_city:
                if ad_city != filter_city:
                    return False
            elif self._raw_location_matches_key(raw_location, self._location_aliases_for_city(filter_city)):
                pass
            else:
                return False

        return True

    def _matches_item_condition(self, ad: dict, category_id: str = "", item_condition: str = "all") -> bool:
        normalized_filter = self._normalize_filter_item_condition(category_id, item_condition)
        if normalized_filter == "all":
            return True
        return str(ad.get("item_condition") or "").strip().casefold() == normalized_filter

    async def save_ad(self, ad):
        await self.save_ads([ad])

    async def save_ads(self, ads):
        valid_ads = [ad for ad in ads if ad and ad.get("id")]
        if not valid_ads:
            return

        await self.db.executemany("""
            INSERT INTO ads
            (id, title, title_search, price, price_value, currency, city, region, location_raw, location_display, category, category_id, item_condition, image_url, ad_url, created_at, parsed_at, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), TRUE)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                title_search = excluded.title_search,
                price = excluded.price,
                price_value = excluded.price_value,
                currency = excluded.currency,
                city = excluded.city,
                region = excluded.region,
                location_raw = excluded.location_raw,
                location_display = excluded.location_display,
                category = excluded.category,
                category_id = excluded.category_id,
                item_condition = excluded.item_condition,
                image_url = excluded.image_url,
                ad_url = excluded.ad_url,
                created_at = excluded.created_at,
                parsed_at = datetime('now'),
                is_active = TRUE
        """, [
            (
                ad["id"],
                ad.get("title", ""),
                self._normalize_search_text(ad.get("title", "")),
                ad.get("price", ""),
                ad.get("price_value", 0),
                ad.get("currency", "BYN"),
                ad.get("city", ""),
                ad.get("region", ""),
                ad.get("location_raw", ""),
                ad.get("location_display", ""),
                ad.get("category", ""),
                ad.get("category_id", ""),
                str(ad.get("item_condition", "") or "").strip().casefold(),
                ad.get("image_url"),
                ad.get("ad_url", ""),
                ad.get("created_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            )
            for ad in valid_ads
        ])
        await self.db.commit()

    @staticmethod
    def _normalize_search_text(value) -> str:
        return str(value or "").casefold()

    def _append_item_condition_filter(self, query, params, category_id, item_condition):
        normalized_item_condition = self._normalize_filter_item_condition(category_id, item_condition)
        if str(category_id or "").strip() == "general" and normalized_item_condition in {"new", "used"}:
            query += " AND item_condition = ?"
            params.append(normalized_item_condition)
        return query, params

    async def find_matching_ads(self, category="", category_id="", keywords="", region="", city="", price_min=0, price_max=0, limit=10, item_condition="all"):
        try:
            query = "SELECT * FROM ads WHERE is_active = 1"
            params = []

            if category_id:
                query += " AND category_id = ?"
                params.append(category_id)
            if keywords:
                query += " AND title_search LIKE ?"
                params.append(f"%{self._normalize_search_text(keywords)}%")

            query, params = self._append_price_filters(query, params, price_min, price_max)
            query, params = self._append_item_condition_filter(query, params, category_id, item_condition)
            query += self.ORDER_BY_FRESHNESS_SQL

            cursor = await self.db.execute(query, params)
            rows = await cursor.fetchall()
            columns = [col[0] for col in cursor.description]
            matches = []
            for row in rows:
                ad = dict(zip(columns, row))
                if not self._matches_location(ad, region, city):
                    continue
                if not self._matches_item_condition(ad, category_id, item_condition):
                    continue
                matches.append(ad)
                if len(matches) >= limit:
                    break
            return matches
        except Exception as exc:
            logger.exception("Ad search failed: %s", exc)
            return []

    async def find_validated_matching_ads(self, category_id="", keywords="", region="", city="", price_min=0, price_max=0, limit=10, fetch_limit=50, item_condition="all"):
        effective_fetch_limit = max(int(fetch_limit or 0), int(limit or 0), 1)
        raw_matches = await self.find_matching_ads(
            category_id=category_id,
            keywords=keywords,
            region=region,
            city=city,
            price_min=price_min,
            price_max=price_max,
            limit=effective_fetch_limit,
            item_condition=item_condition,
        )

        validated = []
        filter_dict = {
            "category_id": category_id,
            "keywords": keywords,
            "region": region,
            "city": city,
            "price_min": price_min,
            "price_max": price_max,
            "item_condition": item_condition,
        }
        for ad in raw_matches:
            if not self._price_matches_filter(int(ad.get("price_value") or 0), price_min, price_max):
                continue
            if not self._matches_location(ad, region, city):
                continue
            if not self._matches_item_condition(ad, category_id, item_condition):
                continue
            validated.append(ad)
            if len(validated) >= limit:
                break

        return validated

    def _append_price_filters(self, query, params, price_min, price_max):
        if price_min > 0 and price_max > 0:
            query += " AND price_value > 0 AND price_value BETWEEN ? AND ?"
            params.extend([price_min, price_max])
        elif price_min > 0:
            query += " AND price_value >= ?"
            params.append(price_min)
        elif price_max > 0:
            query += " AND price_value > 0 AND price_value <= ?"
            params.append(price_max)
        return query, params

    async def match_and_notify(self):
        cursor = await self.db.execute("SELECT * FROM user_filters WHERE is_active = 1")
        filters = await cursor.fetchall()
        columns = [col[0] for col in cursor.description]
        filters_by_user = {}
        for filter_row in filters:
            filter_dict = dict(zip(columns, filter_row))
            filters_by_user.setdefault(filter_dict["user_id"], []).append(filter_dict)

        await asyncio.gather(*[
            self.process_user_filters(user_id, user_filters)
            for user_id, user_filters in filters_by_user.items()
        ])

    async def process_user_filters(self, user_id, filters):
        sent_cursor = await self.db.execute("SELECT ad_id FROM sent_notifications WHERE user_id = ?", (user_id,))
        sent_ids = {row[0] for row in await sent_cursor.fetchall()}

        ordered_filters = sorted(filters, key=lambda current_filter: current_filter["id"])
        for filter_dict in ordered_filters:
            sent_before = set(sent_ids)
            new_sent = await self.process_filter(filter_dict, sent_ids=sent_ids)
            if new_sent:
                sent_ids.update(new_sent)

            # If a filter matched ads that were already claimed by a sibling filter for the same user,
            # we intentionally skip resending them.
            if sent_ids == sent_before:
                continue

    async def process_filter(self, filter_dict, sent_ids=None):
        user_id = filter_dict["user_id"]
        filter_id = filter_dict["id"]

        if not str(filter_dict.get("category_id") or "").strip():
            logger.warning("Skipping invalid filter %s for user %s: empty category_id", filter_id, user_id)
            return []
        if not str(filter_dict.get("keywords") or "").strip():
            logger.warning("Skipping invalid filter %s for user %s: empty keywords", filter_id, user_id)
            return []

        query = "SELECT * FROM ads WHERE is_active = 1 AND parsed_at > datetime('now', ?)"
        params = [f"-{AD_AGE_LIMIT_DAYS} days"]

        if filter_dict.get("category_id"):
            query += " AND category_id = ?"
            params.append(filter_dict["category_id"])
        if filter_dict.get("keywords"):
            query += " AND title_search LIKE ?"
            params.append(f"%{self._normalize_search_text(filter_dict['keywords'])}%")

        query, params = self._append_price_filters(query, params, filter_dict.get("price_min", 0) or 0, filter_dict.get("price_max", 0) or 0)
        query, params = self._append_item_condition_filter(
            query,
            params,
            filter_dict.get("category_id", ""),
            filter_dict.get("item_condition", "all"),
        )
        query += self.ORDER_BY_FRESHNESS_SQL

        cursor = await self.db.execute(query, params)
        ads = await cursor.fetchall()
        ad_columns = [col[0] for col in cursor.description]

        if sent_ids is None:
            sent_cursor = await self.db.execute("SELECT ad_id FROM sent_notifications WHERE user_id = ?", (user_id,))
            sent_ids = {row[0] for row in await sent_cursor.fetchall()}

        new_ads = []
        for ad_row in ads:
            ad_dict = dict(zip(ad_columns, ad_row))
            if ad_dict["id"] in sent_ids:
                continue
            price_value = int(ad_dict.get("price_value") or 0)
            if not self._price_matches_filter(price_value, filter_dict.get("price_min", 0) or 0, filter_dict.get("price_max", 0) or 0):
                continue
            if not self._matches_location(ad_dict, filter_dict.get("region", ""), filter_dict.get("city", "")):
                continue
            if not self._matches_item_condition(ad_dict, filter_dict.get("category_id", ""), filter_dict.get("item_condition", "all")):
                continue
            new_ads.append(ad_dict)

        if not new_ads:
            logger.info("Filter %s for user %s matched 0 new ad(s)", filter_id, user_id)
            return []

        max_notifications = int(os.getenv("MAX_NOTIFICATIONS_PER_FILTER_CYCLE") or DEFAULT_MAX_NOTIFICATIONS_PER_FILTER_CYCLE)
        if max_notifications > 0 and len(new_ads) > max_notifications:
            logger.info(
                "Filter %s for user %s matched %s new ad(s), sending only %s to avoid spam",
                filter_id,
                user_id,
                len(new_ads),
                max_notifications,
            )
            new_ads = new_ads[:max_notifications]

        sent_ad_ids = await self.send_initial_ads(user_id, filter_dict, new_ads)
        await self.mark_notifications_sent(user_id, sent_ad_ids, filter_id)
        logger.info(
            "Filter %s for user %s sent %s ad(s), matched %s candidate(s)",
            filter_id,
            user_id,
            len(sent_ad_ids),
            len(new_ads),
        )
        return sent_ad_ids

    @staticmethod
    def _price_matches_filter(price_value: int, price_min: int, price_max: int) -> bool:
        if (price_min > 0 or price_max > 0) and price_value <= 0:
            return False
        if price_min > 0 and price_max > 0:
            return price_min <= price_value <= price_max
        if price_min > 0:
            return price_value >= price_min
        if price_max > 0:
            return price_value <= price_max
        return True

    async def send_initial_ads(self, user_id, filter_dict, ads):
        send_photos = filter_dict.get("send_photos", 1) == 1
        sent_ad_ids = []
        for ad in ads:
            if await self.send_ad_to_user(user_id, ad, send_photos):
                sent_ad_ids.append(ad["id"])
        return sent_ad_ids

    async def send_ad_to_user(self, user_id, ad, send_photos=True):
        try:
            title = str(ad.get("title") or "").strip()[:200] or "-"
            price = self._format_price_for_display(ad)
            place = self._get_display_location(ad) or "Не указано"

            message = "\n".join([
                f"🏷️ <b>Название:</b> {title}",
                f"💰 <b>Цена:</b> {price}",
                f"📍 <b>Место:</b> {place}",
            ])
            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="Открыть на Kufar", url=ad.get("ad_url", ""))]
            ])

            if send_photos and ad.get("image_url"):
                try:
                    await self.bot.send_photo(
                        chat_id=user_id,
                        photo=ad["image_url"],
                        caption=message[:1024],
                        parse_mode="HTML",
                        reply_markup=keyboard,
                    )
                    return True
                except Exception:
                    pass

            await self.bot.send_message(
                chat_id=user_id,
                text=message,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
            return True
        except Exception as exc:
            logger.exception("Send ad failed for user %s: %s", user_id, exc)
            return False

    async def mark_notification_sent(self, user_id, ad_id, filter_id):
        await self.mark_notifications_sent(user_id, [ad_id], filter_id)

    async def mark_notifications_sent(self, user_id, ad_ids, filter_id):
        if not ad_ids:
            return

        filter_cursor = await self.db.execute(
            "SELECT 1 FROM user_filters WHERE id = ? AND user_id = ?",
            (filter_id, user_id),
        )
        if await filter_cursor.fetchone() is None:
            logger.info("Skipping sent_notifications insert for removed filter %s", filter_id)
            return

        ad_placeholders = ",".join("?" for _ in ad_ids)
        ads_cursor = await self.db.execute(
            f"SELECT id FROM ads WHERE id IN ({ad_placeholders})",
            ad_ids,
        )
        existing_ad_ids = {row[0] for row in await ads_cursor.fetchall()}
        valid_ad_ids = [ad_id for ad_id in ad_ids if ad_id in existing_ad_ids]
        if not valid_ad_ids:
            return

        try:
            await self.db.executemany("""
                INSERT OR IGNORE INTO sent_notifications (user_id, ad_id, filter_id)
                VALUES (?, ?, ?)
            """, [(user_id, ad_id, filter_id) for ad_id in valid_ad_ids])
            await self.db.commit()
        except sqlite3.IntegrityError:
            logger.info("Skipping sent_notifications insert for removed filter %s", filter_id)

    async def mark_matching_ads_as_seen(
        self,
        user_id,
        filter_id,
        category_id="",
        keywords="",
        region="",
        city="",
        price_min=0,
        price_max=0,
        item_condition="all",
    ):
        matching_ads = await self.find_validated_matching_ads(
            category_id=category_id,
            keywords=keywords,
            region=region,
            city=city,
            price_min=price_min,
            price_max=price_max,
            limit=1000,
            item_condition=item_condition,
        )
        await self.mark_notifications_sent(user_id, [ad["id"] for ad in matching_ads], filter_id)
        logger.info(
            "Marked %s existing ad(s) as seen for filter %s user %s",
            len(matching_ads),
            filter_id,
            user_id,
        )

    async def notify_admins(self, message: str):
        if self.config is None:
            return
        for admin_id in self.config.ADMIN_IDS:
            try:
                if admin_id.strip():
                    await self.bot.send_message(chat_id=int(admin_id.strip()), text=f"⚠️ {message}")
            except Exception as exc:
                logger.exception("Failed to notify admin %s: %s", admin_id, exc)
