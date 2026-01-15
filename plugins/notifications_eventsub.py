from __future__ import annotations

import asyncio
import time
import re
import random
from typing import Optional, Dict, Any, Tuple

from aiohttp.client_exceptions import ContentTypeError
from twitchAPI.eventsub.websocket import EventSubWebsocket
from twitchAPI.helper import first

from bot.core.plugin_manager import PluginBase


class NotificationsPlugin(PluginBase):
    name = "plugins.notifications"

    def __init__(self):
        super().__init__()  # <<< ОЦЕ ГОЛОВНЕ, щоб з'явився self.log
        self.eventsub = None

        # "online post" tracking for edits
        self._tg_online_message_id: Optional[int] = None
        self._tg_online_media_kind: str = "text"   # text|photo|animation
        self._tg_online_media_url: str = ""

        self._last_online_sent_at = 0.0
        self._online_snapshot: Dict[str, str] = {"title": "", "game": "", "game_id": ""}

        # RAWG cache
        self._game_cache: Dict[str, Dict[str, Any]] = {}
        self._game_cache_ttl = 6 * 60 * 60  # 6 годин

        # throttling
        self._last_update_sent_at = 0.0

    def get_required_scopes(self, cfg: dict) -> set:
        return set()

    async def setup(self, bot):
        feats = bot.cfg.get("features") or {}
        notif_cfg = bot.cfg.get("notifications") or {}
        if not feats.get("notifications", True) or not notif_cfg.get("enabled", True):
            return

        self.eventsub = None

        # --- resolve broadcaster_id safely (object or dict) ---
        try:
            user = await first(bot.twitch.get_users(logins=[bot.channel_login_lower]))
            uid = getattr(user, "id", None) or (user.get("id") if isinstance(user, dict) else None)
            bot.broadcaster_id = bot.broadcaster_id or uid
            if not bot.broadcaster_id:
                raise RuntimeError(f"Cannot resolve broadcaster_id from {type(user).__name__}")
        except Exception as e:
            self.log.warning(f"Notifications disabled (cannot resolve broadcaster id): {e}")
            return

        # ---- config knobs ----
        online_fetch_delay = float(notif_cfg.get("online_fetch_delay_seconds", 2.0))
        send_cover = bool(notif_cfg.get("send_game_cover", True))
        send_desc = bool(notif_cfg.get("send_game_description", True))

        # "post-online refresh" (edit the online message)
        online_refresh_enabled = bool(notif_cfg.get("online_refresh_enabled", True))
        online_refresh_window = float(notif_cfg.get("online_refresh_window_seconds", 180.0))
        online_refresh_throttle = float(notif_cfg.get("online_refresh_throttle_seconds", 8.0))
        delete_old_on_replace = bool(notif_cfg.get("delete_old_on_replace", False))

        # optional separate channel.update notifications
        notify_channel_update_messages = bool(notif_cfg.get("notify_channel_update_messages", False))
        update_throttle_seconds = float(notif_cfg.get("channel_update_throttle_seconds", 45.0))

        # Just Chatting gifs
        just_chatting_gifs = (notif_cfg.get("just_chatting_gifs") or [])
        just_chatting_names = set(x.lower() for x in (notif_cfg.get("just_chatting_names") or ["Just Chatting"]))
        jc_use_gifs = bool(notif_cfg.get("just_chatting_use_gifs", True))

        async def send_all(text: str):
            # fallback (Discord + TG text)
            if bot.tg.available():
                try:
                    await bot.tg.send(text)
                except Exception:
                    pass
            if bot.dc.available():
                try:
                    await bot.dc.send(text)
                except Exception:
                    pass

        def _fmt_box_art(url: str, w: int = 285, h: int = 380) -> str:
            return (url or "").replace("{width}", str(w)).replace("{height}", str(h))

        def _strip_html(s: str) -> str:
            s = (s or "").strip()
            if not s:
                return ""
            s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
            s = re.sub(r"</p\s*>", "\n", s, flags=re.I)
            s = re.sub(r"<[^>]+>", "", s)
            s = re.sub(r"\s+", " ", s).strip()
            return s

        def _shorten(s: str, n: int) -> str:
            s = (s or "").strip()
            if len(s) <= n:
                return s
            return s[:n].rstrip(" .,;:—-") + "…"

        def _changed(a: str, b: str) -> bool:
            return (a or "").strip() != (b or "").strip()

        def cache_get(key: str) -> Optional[dict]:
            v = self._game_cache.get(key)
            if not v:
                return None
            if (time.time() - v.get("_ts", 0)) > self._game_cache_ttl:
                self._game_cache.pop(key, None)
                return None
            return v

        def cache_set(key: str, data: dict):
            data["_ts"] = time.time()
            self._game_cache[key] = data

        async def fetch_channel_snapshot():
            """
            Дістає актуальні title/game з Twitch.
            Працює і коли get_channel_information() -> list, і коли -> object з .data
            """
            try:
                res = await bot.twitch.get_channel_information(broadcaster_id=bot.broadcaster_id)

                # варіант 1: list
                if isinstance(res, list):
                    ch = res[0] if res else None
                else:
                    # варіант 2: object/dict з полем data
                    data = getattr(res, "data", None) or (res.get("data") if isinstance(res, dict) else None)
                    ch = (data[0] if isinstance(data, list) and data else None)

                title = getattr(ch, "title", "") if ch else ""
                game_name = getattr(ch, "game_name", "") if ch else ""
                game_id = getattr(ch, "game_id", "") if ch else ""

                return (title or ""), (game_name or ""), (game_id or "")
            except Exception as e:
                self.log.warning(f"fetch_channel_snapshot failed: {type(e).__name__}: {e}")
                return "", "", ""

        async def fetch_twitch_game_cover(game_id: str, game_name: str) -> str:
            try:
                g = None
                if game_id:
                    g = await first(bot.twitch.get_games(game_ids=[game_id]))
                elif game_name:
                    g = await first(bot.twitch.get_games(names=[game_name]))
                box = getattr(g, "box_art_url", "") if g else ""
                return _fmt_box_art(box) if box else ""
            except Exception:
                return ""

        async def rawg_lookup(game_name: str) -> dict:
            rawg_cfg = bot.cfg.get("rawg") or {}
            api_key = (rawg_cfg.get("api_key") or "").strip()
            lang = (rawg_cfg.get("lang") or "uk").strip()
            if not api_key or not game_name:
                return {}

            ck = f"rawg:{lang}:{game_name.lower()}"
            cached = cache_get(ck)
            if cached is not None:
                return cached

            import aiohttp
            base = "https://api.rawg.io/api"
            try:
                async with aiohttp.ClientSession() as s:
                    async with s.get(
                        f"{base}/games",
                        params={"key": api_key, "search": game_name, "page_size": 1, "lang": lang},
                    ) as r:
                        if r.status != 200:
                            cache_set(ck, {})
                            return {}
                        js = await r.json()

                    results = (js.get("results") or [])
                    if not results:
                        cache_set(ck, {})
                        return {}

                    slug = results[0].get("slug")
                    if not slug:
                        cache_set(ck, {})
                        return {}

                    async with s.get(
                        f"{base}/games/{slug}",
                        params={"key": api_key, "lang": lang},
                    ) as d:
                        if d.status != 200:
                            cache_set(ck, {})
                            return {}
                        dj = await d.json()

                desc = _strip_html(dj.get("description") or dj.get("description_raw") or "")
                desc = _shorten(desc, int(rawg_cfg.get("max_desc_chars", 220)))
                cover = (dj.get("background_image") or "").strip()

                out = {"desc": desc, "cover": cover}
                cache_set(ck, out)
                return out
            except Exception:
                cache_set(ck, {})
                return {}

        def update_stream_ctx(title: str, game_name: str):
            # keep for GPT / other plugins
            if getattr(bot, "stream_ctx", None):
                if title:
                    bot.stream_ctx.title = title
                if game_name:
                    bot.stream_ctx.category = game_name
                bot.stream_ctx.updated_at = time.time()

            if title:
                bot.stream_title = title
            if game_name:
                bot.stream_game = game_name

        def build_caption(url: str, title: str, game_name: str, desc: str) -> str:
            lines = [f"🔴 {bot.channel} в ефірі! {url}"]
            if game_name:
                lines.append(f"🎮 {game_name}")
            if title:
                lines.append(f"📝 {title}")
            if desc:
                lines.append(f"ℹ️ {desc}")
            return "\n".join(lines)

        def pick_just_chatting_gif() -> str:
            if not just_chatting_gifs:
                return ""
            return random.choice(just_chatting_gifs)

        def choose_media_for_category(game_name: str) -> Tuple[str, str]:
            """
            returns: (kind, url)
            kind: text|photo|animation
            """
            gn = (game_name or "").strip()
            if jc_use_gifs and gn and (gn.lower() in just_chatting_names):
                gif_url = pick_just_chatting_gif()
                if gif_url:
                    return "animation", gif_url
            return "photo", ""  # default: try to fill photo cover later (or fallback to text)

        async def ensure_media_and_desc(game_name: str, game_id: str) -> Tuple[str, str, str]:
            """
            returns (media_kind, media_url, desc)
            """
            media_kind, media_url = choose_media_for_category(game_name)

            desc = ""
            cover_url = ""

            if (send_cover or send_desc) and game_name and (media_kind != "animation"):
                rawg_data = await rawg_lookup(game_name)
                if rawg_data:
                    if send_desc:
                        desc = (rawg_data.get("desc") or "").strip()
                    if send_cover:
                        cover_url = (rawg_data.get("cover") or "").strip()

            if media_kind == "photo":
                if send_cover and not cover_url and game_name:
                    cover_url = await fetch_twitch_game_cover(game_id, game_name)
                # if still no cover — we can fall back to "text post"
                if cover_url:
                    media_url = cover_url
                else:
                    media_kind = "text"
                    media_url = ""

            # animation already has media_url (gif). desc allowed.
            if media_kind == "animation" and not media_url:
                media_kind = "text"

            return media_kind, media_url, desc

        async def tg_send_or_edit(media_kind: str, media_url: str, caption: str) -> None:
            """
            Updates existing TG online message if possible, else sends a new one.
            Also updates internal tracking fields.
            """
            if not bot.tg.available():
                return

            old_id = self._tg_online_message_id
            old_kind = self._tg_online_media_kind
            old_url = self._tg_online_media_url

            # If no prior message -> send fresh
            if not old_id:
                mid = await tg_send_new(media_kind, media_url, caption)
                self._tg_online_message_id = mid
                self._tg_online_media_kind = media_kind
                self._tg_online_media_url = media_url
                return

            # Try edit in-place if same "kind" OR edit media supported
            try:
                if media_kind == "text":
                    # If previously media -> need replace
                    if old_kind != "text":
                        mid = await tg_send_new(media_kind, media_url, caption)
                        if delete_old_on_replace:
                            try:
                                await bot.tg.delete_message(old_id)
                            except Exception:
                                pass
                        self._tg_online_message_id = mid
                        self._tg_online_media_kind = media_kind
                        self._tg_online_media_url = media_url
                        return

                    # text -> text: edit text
                    ok = await bot.tg.edit_message_text(old_id, caption, disable_web_page_preview=False)
                    if ok:
                        self._tg_online_media_kind = media_kind
                        self._tg_online_media_url = media_url
                        return

                else:
                    # media -> media: if url changed or kind changed -> edit media
                    # If old was text and new is media -> replace
                    if old_kind == "text":
                        mid = await tg_send_new(media_kind, media_url, caption)
                        if delete_old_on_replace:
                            try:
                                await bot.tg.delete_message(old_id)
                            except Exception:
                                pass
                        self._tg_online_message_id = mid
                        self._tg_online_media_kind = media_kind
                        self._tg_online_media_url = media_url
                        return

                    need_media_edit = (old_kind != media_kind) or (old_url != media_url)

                    if need_media_edit and media_url:
                        ok = await bot.tg.edit_message_media(old_id, media_kind=media_kind, media_url=media_url, caption=caption)
                        if ok:
                            self._tg_online_media_kind = media_kind
                            self._tg_online_media_url = media_url
                            return
                        # if cannot edit media -> replace
                        mid = await tg_send_new(media_kind, media_url, caption)
                        if delete_old_on_replace:
                            try:
                                await bot.tg.delete_message(old_id)
                            except Exception:
                                pass
                        self._tg_online_message_id = mid
                        self._tg_online_media_kind = media_kind
                        self._tg_online_media_url = media_url
                        return

                    # only caption changed -> edit caption (for photo/animation)
                    ok = await bot.tg.edit_message_caption(old_id, caption)
                    if ok:
                        self._tg_online_media_kind = media_kind
                        self._tg_online_media_url = media_url
                        return

            except Exception:
                # fallback: send new
                try:
                    mid = await tg_send_new(media_kind, media_url, caption)
                    if delete_old_on_replace and old_id:
                        try:
                            await bot.tg.delete_message(old_id)
                        except Exception:
                            pass
                    self._tg_online_message_id = mid
                    self._tg_online_media_kind = media_kind
                    self._tg_online_media_url = media_url
                except Exception:
                    pass

        async def tg_send_new(media_kind: str, media_url: str, caption: str) -> Optional[int]:
            """
            Returns new message_id or None
            """
            if not bot.tg.available():
                return None
            if media_kind == "photo" and media_url:
                return await bot.tg.send_photo(media_url, caption=caption)
            if media_kind == "animation" and media_url:
                # needs TelegramService.send_animation()
                if hasattr(bot.tg, "send_animation"):
                    return await bot.tg.send_animation(media_url, caption=caption)
                # fallback to photo (some urls may still work) or text
                mid = await bot.tg.send(caption, disable_web_page_preview=False)
                return mid
            # text
            return await bot.tg.send(caption, disable_web_page_preview=False)

        async def send_discord(caption: str):
            if bot.dc.available():
                try:
                    await bot.dc.send(caption)
                except Exception:
                    pass

        # --- handlers ---
        async def on_stream_online(data):
            if not notif_cfg.get("on_stream_online", True):
                return

            if online_fetch_delay > 0:
                await asyncio.sleep(online_fetch_delay)

            url = f"https://twitch.tv/{bot.channel}"

            try:
                title, game_name, game_id = await fetch_channel_snapshot()
            except Exception:
                title, game_name, game_id = "", "", ""

            update_stream_ctx(title, game_name)

            # snapshot for refresh window
            self._online_snapshot = {"title": title or "", "game": game_name or "", "game_id": game_id or ""}
            self._last_online_sent_at = time.time()

            media_kind, media_url, desc = await ensure_media_and_desc(game_name, game_id)
            caption = build_caption(url, title, game_name, desc)

            # TG: create initial online message (store msg_id + kind/url)
            if bot.tg.available():
                try:
                    mid = await tg_send_new(media_kind, media_url, caption)
                    self._tg_online_message_id = mid
                    self._tg_online_media_kind = media_kind
                    self._tg_online_media_url = media_url
                except Exception:
                    # fallback to text
                    try:
                        mid = await bot.tg.send(caption, disable_web_page_preview=False)
                        self._tg_online_message_id = mid
                        self._tg_online_media_kind = "text"
                        self._tg_online_media_url = ""
                    except Exception:
                        pass

            # Discord: send once (caption)
            await send_discord(caption)

        async def on_stream_offline(data):
            if not notif_cfg.get("on_stream_offline", True):
                return

            # reset
            self._tg_online_message_id = None
            self._tg_online_media_kind = "text"
            self._tg_online_media_url = ""
            self._online_snapshot = {"title": "", "game": "", "game_id": ""}
            self._last_online_sent_at = 0.0

            await send_all(f"⚫️ {bot.channel} офлайн.")

        async def on_channel_update(data):
            if not notif_cfg.get("on_channel_update", True):
                return

            ev = getattr(data, "event", None)
            if not ev:
                return

            title = getattr(ev, "title", None) or ""
            category = getattr(ev, "category_name", None) or getattr(ev, "game_name", None) or ""
            # NOTE: event може не давати game_id, тому беремо зі snapshot через API при refresh
            update_stream_ctx(title, category)

            now_ts = time.time()

            # 1) refresh the "online" TG message within window (and update MEDIA too)
            if online_refresh_enabled and self._last_online_sent_at > 0:
                if (now_ts - self._last_online_sent_at) <= online_refresh_window:
                    if (now_ts - self._last_update_sent_at) < online_refresh_throttle:
                        return  # throttle edits

                    # pull latest snapshot from Twitch (authoritative)
                    try:
                        snap_title, snap_game, snap_game_id = await fetch_channel_snapshot()
                    except Exception:
                        snap_title, snap_game, snap_game_id = title, category, self._online_snapshot.get("game_id", "")

                    # if nothing changed -> skip
                    if not (_changed(self._online_snapshot.get("title", ""), snap_title) or
                            _changed(self._online_snapshot.get("game", ""), snap_game)):
                        return

                    self._online_snapshot = {"title": snap_title or "", "game": snap_game or "", "game_id": snap_game_id or ""}
                    self._last_update_sent_at = now_ts

                    url = f"https://twitch.tv/{bot.channel}"
                    media_kind, media_url, desc = await ensure_media_and_desc(snap_game, snap_game_id)
                    caption = build_caption(url, snap_title, snap_game, desc)

                    # TG: edit message (text+media)
                    await tg_send_or_edit(media_kind, media_url, caption)

                    # Discord: optional – you can keep it silent, or send one line
                    # (I keep it silent by default)
                    return

            # 2) optional: send separate "📝 Зміна..." messages
            if not notify_channel_update_messages:
                return
            if (now_ts - self._last_update_sent_at) < update_throttle_seconds:
                return

            bits = []
            if category:
                bits.append(f"категорія: {category}")
            if title:
                bits.append(f"тайтл: {title}")

            if bits:
                self._last_update_sent_at = now_ts
                await send_all("📝 Зміна на стрімі: " + " | ".join(bits))

        # --- start + subscribe with retry ---
        max_tries = int(notif_cfg.get("retry_tries", 3))
        base_delay = float(notif_cfg.get("retry_delay_seconds", 2.0))

        for attempt in range(1, max_tries + 1):
            try:
                self.eventsub = EventSubWebsocket(bot.twitch, callback_loop=bot.loop)

                res = self.eventsub.start()
                if asyncio.iscoroutine(res):
                    await res

                await self.eventsub.listen_stream_online(bot.broadcaster_id, on_stream_online)
                await self.eventsub.listen_stream_offline(bot.broadcaster_id, on_stream_offline)
                await self.eventsub.listen_channel_update_v2(bot.broadcaster_id, on_channel_update)

                self.log.info(
                    "Notifications enabled "
                    f"| cover={send_cover} desc={send_desc} "
                    f"| refresh={online_refresh_enabled} window={online_refresh_window}s "
                    f"| jc_gifs={bool(just_chatting_gifs)}"
                )
                return

            except ContentTypeError as e:
                self.log.warning(
                    "Notifications: Twitch validate returned non-JSON (likely outage). "
                    f"attempt {attempt}/{max_tries}: {e}"
                )
                await self._safe_stop()
                if attempt < max_tries:
                    await asyncio.sleep(base_delay * attempt)
                else:
                    self.log.warning("Notifications disabled (Twitch auth/validate unstable right now).")
                    return

            except Exception as e:
                self.log.exception(f"Notifications setup error attempt {attempt}/{max_tries}: {e}")
                await self._safe_stop()
                if attempt < max_tries:
                    await asyncio.sleep(base_delay * attempt)
                else:
                    self.log.warning("Notifications disabled (setup failed).")
                    return

    async def _safe_stop(self):
        es = getattr(self, "eventsub", None)
        if es:
            try:
                await es.stop()
            except Exception:
                pass
        self.eventsub = None

    async def teardown(self, bot):
        await self._safe_stop()
