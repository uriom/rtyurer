"""Legacy parser kept for reference.

The runtime flow uses SharedParserService from services/shared_parser_service.py.
This module should not be treated as the primary source of truth for new code
or tests.
"""

import aiohttp
import asyncio
import json
import re
from bs4 import BeautifulSoup
from urllib.parse import urlencode, urljoin
from datetime import datetime
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

class ParserService:
    def __init__(self, db, config, bot):
        self.db = db
        self.bot = bot
        self.config = config
        
        # Добавляем User-Agent, чтобы снизить вероятность блокировки со стороны Kufar
        headers = {
            'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
            'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
        }
        self.session = aiohttp.ClientSession(
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=15) # Устанавливаем таймаут 15 секунд на запрос
        )
        # Убираем self.seen_ads - теперь храним в БД

    async def init_sent_ads_table(self):
        """Проверяем и создаем таблицу при необходимости"""
        try:
            await self.db.execute("""
            CREATE TABLE IF NOT EXISTS sent_ads (
                subscription_id INTEGER NOT NULL,
                ad_id TEXT NOT NULL,
                sent_time TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (subscription_id) REFERENCES subscriptions(id) ON DELETE CASCADE,
                PRIMARY KEY (subscription_id, ad_id)
            )""")
            await self.db.execute("""
            CREATE TABLE IF NOT EXISTS sent_ads_users (
                chat_id INTEGER NOT NULL,
                ad_id TEXT NOT NULL,
                sent_time TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (chat_id) REFERENCES users(id) ON DELETE CASCADE,
                PRIMARY KEY (chat_id, ad_id)
            )""")
            # Добавляем индексы для ускорения работы
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_sent_ads_sub_id ON sent_ads(subscription_id)")
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_sent_ads_users_chat_id ON sent_ads_users(chat_id)")
            await self.db.commit()
        except Exception as e:
            print(f"Ошибка при создании таблицы sent_ads: {e}")

    async def cleanup_old_sent_ads(self, days_to_keep=7):
        """Очищает базу от отправленных объявлений старше N дней"""
        try:
            # Очистка таблицы sent_ads
            await self.db.execute(
                "DELETE FROM sent_ads WHERE sent_time < datetime('now', ?)",
                (f'-{days_to_keep} days',)
            )
            # Очистка таблицы sent_ads_users
            await self.db.execute(
                "DELETE FROM sent_ads_users WHERE sent_time < datetime('now', ?)",
                (f'-{days_to_keep} days',)
            )
            await self.db.commit()
            print(f"База данных очищена от объявлений старше {days_to_keep} дней")
        except Exception as e:
            print(f"Ошибка при очистке старых объявлений: {e}")

    async def start(self):
        """Запускает периодическую проверку подписок"""
        await self.init_sent_ads_table()
        print("Парсер запущен")
        cleanup_counter = 0
        while True:
            try:
                await self.check_subscriptions()
                
                # Запускаем очистку базы примерно раз в сутки
                # Если PARSER_INTERVAL = 60 сек, то 1440 итераций = 24 часа
                cleanup_counter += 1
                intervals_in_day = (24 * 60 * 60) // self.config.PARSER_INTERVAL
                if cleanup_counter >= intervals_in_day:
                    await self.cleanup_old_sent_ads(days_to_keep=7)
                    cleanup_counter = 0
                    
                await asyncio.sleep(self.config.PARSER_INTERVAL)
            except Exception as e:
                print(f"Ошибка в основном цикле: {e}")
                await asyncio.sleep(self.config.PARSER_INTERVAL)

    async def stop(self):
        """Корректно останавливает парсер и закрывает сессию"""
        if hasattr(self, 'session') and self.session:
            await self.session.close()
            print("Сессия парсера закрыта")
        if hasattr(self, '_running'):
            self._running = False

    async def mark_ads_as_sent(self, subscription_id, chat_id, ads):
        """Помечает несколько объявлений как отправленные"""
        if not ads:
            return
            
        try:
            await self.db.executemany(
                "INSERT OR IGNORE INTO sent_ads (subscription_id, ad_id) VALUES (?, ?)",
                [(subscription_id, ad['ad_id']) for ad in ads]
            )
            await self.db.executemany(
                "INSERT OR IGNORE INTO sent_ads_users (chat_id, ad_id) VALUES (?, ?)",
                [(chat_id, ad['ad_id']) for ad in ads]
            )
            await self.db.commit()
        except Exception as e:
            print(f"Ошибка при сохранении отправленных объявлений: {e}")

    async def fetch_kufar_items(self, sub):
        """Основной метод получения и фильтрации объявлений"""
        try:
            city_filter = sub.get('city', '').lower()

            if sub.get("source_url"):
                parsed_items = await self.fetch_kufar_items_by_url(sub["source_url"])
            else:
                url = self.build_kufar_url(sub)
                async with self.session.get(url) as response:
                    html = await response.text()
                    parsed_items = self.parse_html(html, sub, url)

            if not parsed_items:
                return []

            if city_filter:
                parsed_items = [item for item in parsed_items
                               if city_filter in str(item.get('location', '')).lower()
                               or city_filter in str(item.get('city', '')).lower()]

            cursor = await self.db.execute(
                "SELECT ad_id FROM sent_ads_users WHERE chat_id = ?",
                (sub['chat_id'],)
            )
            sent_ad_ids = {str(row[0]) async for row in cursor}

            new_items = [item for item in parsed_items if str(item['ad_id']) not in sent_ad_ids]

            if len(new_items) > 50:
                items_to_skip = new_items[50:]
                if items_to_skip:
                    await self.mark_ads_as_sent(sub['id'], sub['chat_id'], items_to_skip)
                new_items = new_items[:50]

            if new_items:
                await self.mark_ads_as_sent(sub['id'], sub['chat_id'], new_items)
                print(f"Для подписки {sub['id']} найдено {len(new_items)} новых объявлений")

            return new_items

        except Exception as e:
            print(f"Ошибка парсинга: {e}")
            return []

    async def fetch_kufar_items_by_url(self, url):
        try:
            async with self.session.get(url) as response:
                html = await response.text()
                return self.parse_html(html, {"keywords": "", "filter": "1"}, url)
        except Exception as e:
            print(f"Ошибка парсинга по ссылке: {e}")
            return []

    def parse_html(self, html, sub, source_url=None):
        """Синхронный парсинг HTML с полным извлечением данных.
        Приоритетно использует __NEXT_DATA__, HTML-парсинг как fallback.
        """
        soup = BeautifulSoup(html, 'html.parser')
        current_time = datetime.now().strftime("%H:%M %d.%m.%Y")

        keywords = sub.get('keywords', '').lower().split() if sub.get('keywords') else []
        filter_type = str(sub.get('filter', '1'))

        next_data_items = self._extract_items_from_next_data(html, sub, source_url, current_time)

        if next_data_items:
            return self._filter_by_keywords(next_data_items, keywords, filter_type)

        items = self._parse_html_fallback(soup, sub, source_url, current_time)

        return self._filter_by_keywords(items, keywords, filter_type)

    def _filter_by_keywords(self, items, keywords, filter_type):
        """Фильтрует объявления по ключевым словам"""
        if not keywords:
            return items

        filtered = []
        for item in items:
            title_lower = item.get('title', '').lower()
            desc_lower = item.get('description', '').lower()

            if filter_type == '0':
                if any(kw in title_lower for kw in keywords):
                    filtered.append(item)
            else:
                if any(kw in title_lower or kw in desc_lower for kw in keywords):
                    filtered.append(item)

        return filtered

    def _parse_html_fallback(self, soup, sub, source_url, current_time):
        """Fallback HTML-парсинг для разных доменов Kufar"""
        items = []

        link_patterns = ['/item/', '/vi/', '/p/']

        for card in soup.find_all('a', href=True):
            href = card.get('href')
            if not href or not any(p in href for p in link_patterns):
                continue

            if self._is_in_recommended_section(card):
                continue

            link = urljoin(source_url, href) if source_url else href

            ad_id = self._extract_ad_id(href)
            if not ad_id:
                continue

            title = self._find_title(card)
            if not title:
                continue

            price = self._find_price(card)
            location = self._find_location(card)
            image = self._find_image(card)
            description = self._find_description(card)

            items.append({
                'title': title,
                'price': price,
                'link': link,
                'region': location,
                'time': current_time,
                'image': image,
                'ad_id': ad_id,
                'description': description
            })

        return items

    def _is_in_recommended_section(self, element):
        """Проверяет, находится ли элемент в секции рекомендаций"""
        section = element.find_parent('section')
        if section:
            header = section.find('h2')
            if header:
                text = header.text.lower()
                if 'рекоменд' in text or 'похожие' in text or 'similar' in text:
                    return True
        return False

    def _extract_ad_id(self, href):
        """Извлекает ID объявления из URL"""
        if not href:
            return None

        patterns = [
            r'/item/(\d+)',
            r'/vi/(\d+)',
            r'/p/(\d+)',
            r'(\d+)\?',
        ]

        for pattern in patterns:
            match = re.search(pattern, href)
            if match:
                return match.group(1)

        parts = href.split('/')
        for part in reversed(parts):
            if part and part.isdigit():
                return part

        return None

    def _find_title(self, card):
        """Ищет заголовок объявления"""
        for tag in ['h3', 'h2', 'h4', 'span', 'div']:
            for cls in ['title', 'heading', 'subject', 'name']:
                el = card.find(tag, class_=lambda c: c and cls in c.lower() if c else False)
                if el:
                    return el.text.strip()

                el = card.find(class_=lambda c: c and 'title' in c.lower() if c else False)
                if el and el.name in ['h3', 'h2', 'h4', 'span']:
                    return el.text.strip()

        title_el = card.find(['h3', 'h2', 'h4'])
        if title_el:
            return title_el.text.strip()

        return ""

    def _find_price(self, card):
        """Ищет цену объявления"""
        for cls in ['price', 'cost', 'amount']:
            el = card.find(class_=lambda c: c and cls in c.lower() if c else False)
            if el:
                return el.text.strip()

        price_el = card.find(['p', 'span', 'div'])
        if price_el:
            text = price_el.text.strip()
            if any(c.isdigit() for c in text):
                return text

        return ""

    def _find_location(self, card):
        """Ищет местоположение"""
        for cls in ['region', 'location', 'address', 'city']:
            el = card.find(class_=lambda c: c and cls in ' '.join(c).lower() if c else False)
            if el:
                text = el.get_text(separator=' ', strip=True)
                if text:
                    return text

        return ""

    def _find_image(self, card):
        """Ищет изображение"""
        img = card.find('img')
        if img and 'src' in img.attrs:
            return img['src']
        if img and 'data-src' in img.attrs:
            return img['data-src']
        if img and 'srcset' in img.attrs:
            srcset = img['srcset']
            first_src = srcset.split(',')[0].split()[0]
            return first_src
        return None

    def _find_description(self, card):
        """Ищет описание"""
        for cls in ['description', 'body', 'text', 'content']:
            el = card.find(class_=lambda c: c and cls in c.lower() if c else False)
            if el:
                return el.text.strip()
        return ""

    def _extract_items_from_next_data(self, html, sub, source_url, current_time):
        soup = BeautifulSoup(html, 'html.parser')
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            return []
        try:
            data = json.loads(script.string)
        except Exception:
            return []

        raw_ads = []

        def visit_list(lst):
            for item in lst:
                if isinstance(item, dict):
                    visit_dict(item)
                elif isinstance(item, list):
                    visit_list(item)

        def visit_dict(d):
            if not isinstance(d, dict):
                return

            has_ad_id = "ad_id" in d or "id" in d
            has_link = any(k in d for k in ["ad_link", "ad_url", "url", "link", "href"])
            has_subject = any(k in d for k in ["subject", "title", "name", "heading"])

            if has_ad_id and (has_link or has_subject):
                ad_id_val = d.get("ad_id") or d.get("id")
                if ad_id_val:
                    raw_ads.append(d)

            for value in d.values():
                if isinstance(value, dict):
                    visit_dict(value)
                elif isinstance(value, list):
                    visit_list(value)

        visit_dict(data)

        if not raw_ads:
            return []

        unique_ads = []
        seen_ad_ids = set()
        for ad in raw_ads:
            ad_id = str(ad.get("ad_id") or ad.get("id") or "")
            if ad_id and ad_id not in seen_ad_ids:
                seen_ad_ids.add(ad_id)
                unique_ads.append(ad)
        raw_ads = unique_ads

        items = []
        seen_links = set()
        for ad in raw_ads:
            title = ad.get("subject") or ad.get("title") or ad.get("name") or ad.get("heading") or ""

            link = ad.get("ad_link") or ad.get("ad_url") or ad.get("url") or ad.get("link") or ad.get("href") or ""
            if link and source_url:
                link = urljoin(source_url, link)
            if not link:
                continue
            if link in seen_links:
                continue
            seen_links.add(link)

            ad_id = str(ad.get("ad_id") or ad.get("id") or link.split("/")[-1].split("?")[0])
            if not ad_id:
                continue

            description = self._extract_description_from_ad(ad)
            if not description:
                description = "нет"

            price = self._format_price(ad)
            region = self._extract_region_from_ad(ad)

            items.append({
                'title': title,
                'price': price,
                'link': link,
                'region': region,
                'time': current_time,
                'image': self._extract_image(ad),
                'ad_id': ad_id,
                'description': description
            })

        return items

    def _extract_description_from_ad(self, ad):
        for key in ["body_short", "body", "description", "text", "content"]:
            val = ad.get(key)
            if val:
                return val

        for nested_key in ["account_parameters", "ad_parameters", "parameters", "props"]:
            nested = ad.get(nested_key)
            if isinstance(nested, list):
                for param in nested:
                    if isinstance(param, dict):
                        p_key = param.get("p") or param.get("key") or param.get("name") or ""
                        p_val = param.get("v") or param.get("value") or ""
                        if "body" in str(p_key).lower() and p_val:
                            return p_val
            elif isinstance(nested, dict):
                for k, v in nested.items():
                    if "body" in str(k).lower() and v:
                        return v

        return ""

    def _extract_region_from_ad(self, ad):
        ad_params = ad.get("ad_parameters", [])
        if isinstance(ad_params, list):
            region = ""
            area = ""
            for param in ad_params:
                if isinstance(param, dict):
                    p_key = param.get("p", "")
                    p_val = param.get("vl", "") or param.get("v", "")
                    if p_key == "region" and p_val:
                        region = str(p_val)
                    elif p_key == "area" and p_val:
                        area = str(p_val)
            if region and area:
                return f"{area}, {region}"
            elif region:
                return region
            elif area:
                return area
        return ad.get("location") or ad.get("address") or ad.get("city") or ""

    def _format_price(self, ad):
        price_byn = ad.get("price_byn")
        if price_byn:
            return f"{self._format_price_value(price_byn, 'BYN')} BYN"
        price_usd = ad.get("price_usd")
        if price_usd:
            return f"{self._format_price_value(price_usd, 'USD')} USD"
        price = ad.get("price")
        if isinstance(price, dict):
            value = price.get("value") or price.get("amount")
            currency = price.get("currency") or price.get("curr") or price.get("currency_code")
            if value and currency:
                return f"{self._format_price_value(value, currency)} {currency}"
            if value:
                return self._format_price_value(value)
        if price:
            return self._format_price_value(price)
        return ""

    def _extract_image(self, ad):
        image = ad.get("image") or ad.get("img")
        if image:
            if not image.startswith("http"):
                image = self._construct_image_url(image, ad)
            return image

        images = ad.get("images")
        if isinstance(images, list) and images:
            first = images[0]
            if isinstance(first, dict):
                path = first.get("url") or first.get("image") or first.get("path")
                if path:
                    if not path.startswith("http"):
                        path = self._construct_image_url(path, first)
                    return path
            elif isinstance(first, str):
                if first:
                    if not first.startswith("http"):
                        first = self._construct_image_url(first, {})
                    return first
        return None

    def _construct_image_url(self, path, image_data):
        """Конструирует полный URL изображения"""
        if not path:
            return None

        media_storage = image_data.get("media_storage", "")

        if "rms" in media_storage.lower() or "yams" not in media_storage.lower():
            return f"https://rms.kufar.by/v1/list_thumbs_2x/{path}"

        if "yams" in media_storage.lower():
            return f"https://yams.kufar.by/v1/list_thumbs_2x/{path}"

        return f"https://rms.kufar.by/v1/list_thumbs_2x/{path}"

    def _format_price_value(self, value, currency=None):
        if value is None:
            return ""
        if isinstance(value, str):
            cleaned = value.replace(" ", "").replace("\xa0", "")
            if cleaned.isdigit():
                value = int(cleaned)
            else:
                return value
        if isinstance(value, (int, float)):
            if currency == "BYN":
                value = round(value / 100)
            if isinstance(value, float):
                if value.is_integer():
                    value = int(value)
                else:
                    return f"{value:.2f}".rstrip("0").rstrip(".")
            return str(value)
        return str(value)

    async def send_items(self, chat_id, items, market_price=0, silent=False):
        """Отправка объявлений - только фото и ссылка"""
        sent_count = 0
        for item in items[:50]:
            try:
                link = self._normalize_url(item.get("link"), "")
                image = self._normalize_url(item.get("image"), link)
                price_text = item.get("price") or ""

                import html
                safe_title = html.escape(item.get("title") or "")[:200]
                safe_price = html.escape(price_text)

                message_parts = []
                if safe_price:
                    message_parts.append(f"💵 {safe_price}")
                if safe_title:
                    message_parts.append(f"🏷️ {safe_title}")

                location = item.get("city") or item.get("location") or ""
                if location:
                    message_parts.append(f"📍 {location}")

                message = "\n".join([p for p in message_parts if p])

                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🛒 Открыть на Kufar", url=link)]
                ])

                disable_notification = silent

                if image:
                    try:
                        await self._send_with_retry(
                            self.bot.send_photo,
                            chat_id=chat_id,
                            photo=image,
                            caption=message[:1024],
                            parse_mode="HTML",
                            reply_markup=keyboard,
                            disable_notification=disable_notification
                        )
                        sent_count += 1
                    except Exception as photo_err:
                        print(f"Ошибка отправки фото: {photo_err}")
                        try:
                            await self._send_with_retry(
                                self.bot.send_message,
                                chat_id=chat_id,
                                text=f"{message}\n\n🔗 {link}",
                                parse_mode="HTML",
                                disable_notification=disable_notification
                            )
                            sent_count += 1
                        except Exception as text_err:
                            print(f"Ошибка отправки текста: {text_err}")
                else:
                    try:
                        await self._send_with_retry(
                            self.bot.send_message,
                            chat_id=chat_id,
                            text=f"{message}\n\n🔗 {link}",
                            parse_mode="HTML",
                            disable_notification=disable_notification
                        )
                        sent_count += 1
                    except Exception as text_err:
                        print(f"Ошибка отправки текста: {text_err}")

            except Exception as e:
                print(f"Ошибка отправки объявления: {e}")

        print(f"📤 Отправлено объявлений: {sent_count}")
        return sent_count

    async def _fetch_description_by_id(self, ad_id):
        """Получает описание объявления по ID со страницы объявления"""
        print(f"[DEBUG] _fetch_description_by_id called for {ad_id}")
        try:
            url = f'https://www.kufar.by/item/{ad_id}'
            print(f"[DEBUG] Fetching URL: {url}")
            async with self.session.get(url) as resp:
                print(f"[DEBUG] Response status: {resp.status}")
                if resp.status == 200:
                    html = await resp.text()
                    from bs4 import BeautifulSoup
                    soup = BeautifulSoup(html, 'html.parser')

                    desc = soup.find("div", class_=lambda x: x and 'description' in x.lower() if x else False)
                    if desc:
                        text = desc.get_text(strip=True)
                        print(f"[DEBUG] Found desc div, text length: {len(text)}")
                        if text and len(text) > 5:
                            return text

                    desc_divs = soup.find_all("div")
                    for d in desc_divs:
                        cls = d.get('class', [])
                        text = d.get_text(strip=True)
                        if 'description' in str(cls).lower() and len(text) > 20:
                            print(f"[DEBUG] Found alt desc div: class={cls}, text={text[:50]}")
                            return text
                else:
                    print(f"[DEBUG] Response not 200: {resp.status}")

        except Exception as e:
            print(f"[DEBUG] Exception in _fetch_description_by_id: {type(e).__name__}: {e}")
        return None

    async def _send_with_retry(self, send_func, *args, **kwargs):
        """Отправка сообщения с обработкой Flood Control"""
        try:
            return await send_func(*args, **kwargs)
        except Exception as err:
            err_str = str(err)
            if "Too Many Requests" in err_str or "Flood control" in err_str:
                import re
                wait_time = 9
                match = re.search(r"retry after (\d+)", err_str)
                if match:
                    wait_time = int(match.group(1))
                else:
                    match = re.search(r"Retry in (\d+) seconds", err_str)
                    if match:
                        wait_time = int(match.group(1))
                print(f"Флуд-контроль Telegram, ждем {wait_time} сек...")
                await asyncio.sleep(wait_time)
                return await send_func(*args, **kwargs)
            raise err

    def build_kufar_url(self, sub):
        """Генерация URL"""
        params = {
            'query': sub['keywords'],
            'prc': f"r:{sub['pmin']*100},{sub['pmax']*100}",
            'sort': 'lst.d'
        }
        if sub['condition'] != 0:
            params['cnd'] = sub['condition']
            
        return f"https://www.kufar.by/l/r~{sub['region']}/{sub['category']}?{urlencode(params)}"

    async def get_active_subscriptions(self):
        """Получаем ВСЕ активные подписки"""
        cursor = await self.db.execute(
            #"SELECT * FROM subscriptions WHERE allowed = 1 ORDER BY last_seen ASC"
            "SELECT * FROM subscriptions ORDER BY last_seen ASC"
        )
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row)) async for row in cursor]

    async def update_last_seen(self, sub_id):
        """Обновляем время последней проверки"""
        await self.db.execute(
            "UPDATE subscriptions SET last_seen = datetime('now') WHERE id = ?",
            (sub_id,)
        )
        await self.db.commit()

    async def check_subscriptions(self):
        """Проверка всех подписок параллельно"""
        try:
            subs = await self.get_active_subscriptions()
            print(f"🔍 Найдено подписок в БД: {len(subs)}")

            if not subs:
                return

            async def check_single_subscription(sub):
                try:
                    print(f"\n🔎 Проверяем подписку ID {sub['id']}:")
                    print(f"• Регион: {sub['region']}")
                    print(f"• Город: {sub.get('city', 'не указан')}")
                    print(f"• Ключевые слова: {sub['keywords']}")

                    items = await self.fetch_kufar_items(sub)
                    print(f"Найдено объявлений: {len(items)}")

                    if items:
                        await self.send_items(
                            sub['chat_id'],
                            items,
                            market_price=sub.get('market_price', 0)
                        )
                        await self.update_last_seen(sub['id'])
                except Exception as e:
                    print(f"Ошибка проверки подписки {sub['id']}: {e}")

            batch_size = 20
            for i in range(0, len(subs), batch_size):
                batch = subs[i:i + batch_size]
                await asyncio.gather(*[check_single_subscription(sub) for sub in batch])
                print(f"✅ Обработано {min(i + batch_size, len(subs))}/{len(subs)} подписок")

        except Exception as e:
            print(f"🔥 Ошибка в check_subscriptions: {e}")
            await self.notify_admins(f"Ошибка проверки подписок: {str(e)}")
            raise

    async def notify_admins(self, message: str):
        """Отправка сообщения всем администраторам"""
        for admin_id in self.config.ADMIN_IDS:
            try:
                if admin_id.strip():
                    await self.bot.send_message(
                        chat_id=int(admin_id.strip()),
                        text=f"⚠️ Парсер: {message}"
                    )
            except Exception as e:
                print(f"Не удалось уведомить админа {admin_id}: {e}")

    async def _fetch_description_and_phone(self, url):
        """Получает описание, телефон и местоположение за один запрос"""
        try:
            async with self.session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status == 429:
                    return None, None, None, True
                if resp.status != 200:
                    return "", False, "", False
                html = await resp.text()
                soup = BeautifulSoup(html, 'html.parser')

                for br in soup.find_all("br"):
                    br.replace_with(" ")

                phone_text = soup.find_all(string=lambda t: t and 'позвонить' in t.lower())
                phone_available = len(phone_text) > 0

                location = ""
                loc_div = soup.find("div", class_=lambda x: x and 'location' in str(x).lower())
                if loc_div:
                    location = loc_div.get_text(strip=True)
                if not location:
                    loc_divs = soup.find_all("div")
                    for d in loc_divs:
                        cls = d.get('class', [])
                        if 'address' in str(cls).lower() or 'location' in str(cls).lower():
                            text = d.get_text(strip=True)
                            if len(text) > 2 and len(text) < 100:
                                location = text
                                break

                desc_div = soup.find("div", {"itemprop": "description"})
                if desc_div:
                    text = desc_div.get_text(separator=' ', strip=True)
                    if text.startswith("Описание"):
                        text = text[len("Описание"):].strip()
                    if text and len(text) > 10:
                        return text[:500] if text else "", phone_available, location, False

                desc_div = soup.find("div", class_=lambda x: x and 'description' in str(x).lower())
                if desc_div:
                    text = desc_div.get_text(separator=' ', strip=True)
                    if text.startswith("Описание"):
                        text = text[len("Описание"):].strip()
                    if text and len(text) > 10:
                        return text[:500] if text else "", phone_available, location, False

                p_tags = soup.find_all('p')
                for p in p_tags:
                    text = p.get_text(separator=' ', strip=True)
                    if len(text) > 50 and len(text) < 500:
                        if 'позвонить' not in text.lower() and 'написать' not in text.lower():
                            return text, phone_available, location, False

                return "", phone_available, location, False
        except Exception as e:
            print(f"Ошибка получения данных со страницы: {e}")
            return "", False, "", False

    async def _check_phone_available(self, url):
        """Проверяет наличие кнопки 'Позвонить' на странице объявления"""
        try:
            async with self.session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status != 200:
                    return False
                html = await resp.text()
                soup = BeautifulSoup(html, 'html.parser')
                phone_text = soup.find_all(string=lambda t: t and 'позвонить' in t.lower())
                return len(phone_text) > 0
        except Exception as e:
            print(f"Ошибка проверки телефона: {e}")
            return False

    def _build_below_market_line(self, price_text, market_price):
        if not market_price:
            return ""
        price_value = self._parse_price_byn(price_text)
        if price_value is None:
            return ""
        diff = int(market_price) - int(price_value)
        if diff <= 0:
            return ""
        return f"!НИЖЕ РЫНКА на {diff} рублей!"

    def _parse_price_byn(self, price_text):
        if not price_text:
            return None
        text = str(price_text).replace("\xa0", " ").strip()
        lowered = text.lower()
        if "usd" in lowered or "$" in text or "eur" in lowered or "€" in text:
            return None
        matches = re.findall(r"\d+(?:[.,]\d+)?", text.replace(" ", ""))
        if not matches:
            return None
        value = matches[0].replace(",", ".")
        try:
            number = float(value)
        except ValueError:
            return None
        return int(number)

    def _truncate_text(self, text, max_len):
        if text is None:
            return ""
        text = str(text)
        if len(text) <= max_len:
            return text
        return text[:max_len - 1] + "…"

    def _normalize_url(self, url, source_url=""):
        if not url:
            return ""

        url = str(url).strip()
        url = url.rstrip(':').rstrip('/')

        if url.startswith("//"):
            url = "https:" + url

        if url.startswith("http://") or url.startswith("https://"):
            return url

        if source_url:
            from urllib.parse import urlparse
            parsed = urlparse(source_url)
            base = f"{parsed.scheme}://{parsed.netloc}"
            return urljoin(base, url)

        return urljoin("https://www.kufar.by/", url)
