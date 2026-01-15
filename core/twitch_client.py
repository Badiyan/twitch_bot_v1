from __future__ import annotations
import asyncio
from typing import Any, Set, Optional
from twitchAPI.chat import Chat
from twitchAPI.oauth import UserAuthenticator
from twitchAPI.twitch import Twitch

class TwitchSession:
    def __init__(self, app_id: str, app_secret: str):
        self.app_id = app_id
        self.app_secret = app_secret
        self.twitch: Optional[Twitch] = None
        self.chat: Optional[Chat] = None

    async def connect(self, scopes: Set[Any]):
        self.twitch = await Twitch(self.app_id, self.app_secret)

        auth = UserAuthenticator(self.twitch, list(scopes))
        token, refresh_token = await auth.authenticate()
        await self.twitch.set_user_authentication(token, list(scopes), refresh_token)

        self.chat = await Chat(self.twitch)
        return self.twitch, self.chat

    async def close(self):
        if self.chat:
            self.chat.stop()
        if self.twitch:
            await self.twitch.close()
