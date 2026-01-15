# bot/services/telegram.py
from __future__ import annotations
import aiohttp
from typing import Optional


class TelegramService:
    def __init__(self, bot_token: str, chat_id: str):
        self.bot_token = bot_token
        self.chat_id = chat_id

    def available(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    async def _post(self, method: str, payload: dict) -> dict:
        url = f"https://api.telegram.org/bot{self.bot_token}/{method}"
        async with aiohttp.ClientSession() as s:
            async with s.post(url, json=payload) as r:
                # Telegram інколи повертає text/plain, але json там все одно валідний — пробуємо json
                try:
                    data = await r.json(content_type=None)
                except Exception:
                    txt = await r.text()
                    raise RuntimeError(f"Telegram API error: {r.status} {txt[:300]}")
        if not isinstance(data, dict) or not data.get("ok", False):
            raise RuntimeError(f"Telegram API not ok: {data}")
        return data

    async def send(self, text: str, disable_web_page_preview: bool = False) -> Optional[int]:
        """
        Returns: message_id (int) or None
        """
        if not self.available():
            return None

        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "disable_web_page_preview": bool(disable_web_page_preview),
        }
        data = await self._post("sendMessage", payload)
        return (data.get("result") or {}).get("message_id")

    async def send_photo(self, photo_url: str, caption: str = "") -> Optional[int]:
        """
        Returns: message_id (int) or None
        """
        if not self.available():
            return None

        payload = {
            "chat_id": self.chat_id,
            "photo": photo_url,
            "caption": (caption or "")[:1024],  # ліміт TG
            "disable_notification": False,
        }
        data = await self._post("sendPhoto", payload)
        return (data.get("result") or {}).get("message_id")

    async def edit_message_text(
        self,
        message_id: int,
        text: str,
        disable_web_page_preview: bool = False,
    ) -> bool:
        if not self.available() or not message_id:
            return False

        payload = {
            "chat_id": self.chat_id,
            "message_id": int(message_id),
            "text": text,
            "disable_web_page_preview": bool(disable_web_page_preview),
        }
        await self._post("editMessageText", payload)
        return True

    async def send_animation(self, animation_url: str, caption: str = "") -> Optional[int]:
        """
        Returns: message_id (int) or None
        """
        if not self.available():
            return None

        payload = {
            "chat_id": self.chat_id,
            "animation": animation_url,
            "caption": (caption or "")[:1024],
            "disable_notification": False,
        }
        data = await self._post("sendAnimation", payload)
        return (data.get("result") or {}).get("message_id")

    async def edit_message_media(self, message_id: int, media_kind: str, media_url: str, caption: str = "") -> bool:
        """
        media_kind: 'photo' or 'animation'
        """
        if not self.available() or not message_id:
            return False

        media_kind = (media_kind or "").strip().lower()
        if media_kind not in ("photo", "animation"):
            return False

        payload = {
            "chat_id": self.chat_id,
            "message_id": int(message_id),
            "media": {
                "type": media_kind,
                "media": media_url,
                "caption": (caption or "")[:1024],
            },
        }
        await self._post("editMessageMedia", payload)
        return True

    async def delete_message(self, message_id: int) -> bool:
        if not self.available() or not message_id:
            return False
        payload = {
            "chat_id": self.chat_id,
            "message_id": int(message_id),
        }
        await self._post("deleteMessage", payload)
        return True


    async def edit_message_caption(self, message_id: int, caption: str) -> bool:
        if not self.available() or not message_id:
            return False

        payload = {
            "chat_id": self.chat_id,
            "message_id": int(message_id),
            "caption": (caption or "")[:1024],
        }
        await self._post("editMessageCaption", payload)
        return True
