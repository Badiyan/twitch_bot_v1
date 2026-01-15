from __future__ import annotations
import aiohttp

class DiscordService:
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url

    def available(self) -> bool:
        return bool(self.webhook_url)

    async def send(self, text: str):
        if not self.available():
            return
        async with aiohttp.ClientSession() as s:
            await s.post(self.webhook_url, json={"content": text})
