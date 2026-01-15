from __future__ import annotations
import asyncio
import random
from typing import Any, Set
from collections import deque

from twitchAPI.type import ChatEvent, AuthScope
from twitchAPI.chat import ChatMessage, EventData

from bot.core.config import load_config, cfg_get, env_or_cfg
from bot.core.logger import setup_logger
from bot.core.state import BotState, now
from bot.core.twitch_client import TwitchSession
from bot.core.plugin_manager import PluginManager, PluginSpec

# plugins
from bot.plugins.command_router import CommandRouterPlugin
from bot.plugins.idle_lurk import IdleLurkPlugin
from bot.plugins.reactions import ReactionsPlugin
from bot.plugins.commands_clip import ClipPlugin
from bot.plugins.commands_shot import ShotPlugin
from bot.plugins.notifications_eventsub import NotificationsPlugin
from bot.plugins.announcements import AnnouncementsPlugin


# services
from bot.services.openai_client import OpenAIService
from bot.services.telegram import TelegramService
from bot.services.discord import DiscordService


class TwitchBot:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.log = setup_logger()
        self.state = BotState()

        self.channel = cfg_get(cfg, "twitch", "channel", default="Bogra4")
        self.channel_login_lower = self.channel.lower()
        self.prefix = cfg_get(cfg, "twitch", "command_prefix", default="!")

        from bot.services.openai_client import StreamContext
        self.stream_ctx = StreamContext(channel=self.channel)

        # stream context (оновлюється notifications plugin)
        self.stream_title = ""
        self.stream_game = ""
        self.stream_description = ""

        self.capabilities = {}  # тут плагіни реєструють фічі (clip/shot/etc)
        self.broadcaster_id = None

        app_id = env_or_cfg(cfg, "TWITCH_APP_ID", "twitch", "app_id")
        app_secret = env_or_cfg(cfg, "TWITCH_APP_SECRET", "twitch", "app_secret")
        self.log.info(
            f"TWITCH creds loaded? app_id={'OK' if app_id else 'EMPTY'} app_secret={'OK' if app_secret else 'EMPTY'}")

        self.session = TwitchSession(
            env_or_cfg(cfg, "TWITCH_APP_ID", "twitch", "app_id"),
            env_or_cfg(cfg, "TWITCH_APP_SECRET", "twitch", "app_secret"),
        )

        # services (optional)
        self.openai = OpenAIService(
            env_or_cfg(cfg, "OPENAI_API_KEY", "openai", "api_key"),
            cfg_get(cfg, "openai", "model", default="gpt-4o-mini"),
            cfg,
        )
        self.tg = TelegramService(
            env_or_cfg(cfg, "TG_BOT_TOKEN", "telegram", "bot_token"),
            env_or_cfg(cfg, "TG_CHAT_ID", "telegram", "chat_id"),
        )
        self.dc = DiscordService(
            env_or_cfg(cfg, "DISCORD_WEBHOOK_URL", "discord", "webhook_url"),
        )

        self.twitch = None
        self.chat = None
        self.plugins = PluginManager(self)

    # safe send with global cooldown
    async def send(self, text: str):
        idle_cfg = self.cfg.get("idle_lurk") or {}
        global_cd = int(idle_cfg.get("global_bot_cooldown_seconds", 3))
        t = now()
        if t - self.state.last_bot_message < global_cd:
            return
        self.state.last_bot_message = t
        await self.chat.send_message(self.channel, text)

    async def start(self):
        # build plugin list from config
        feats = self.cfg.get("features") or {}
        specs = [
            PluginSpec("command_router", bool(feats.get("command_router", True)), CommandRouterPlugin),
            PluginSpec("idle_lurk", bool(feats.get("idle_lurk", True)), IdleLurkPlugin),
            PluginSpec("reactions", bool(feats.get("reactions", True)), ReactionsPlugin),
            PluginSpec("clip", bool(feats.get("clip", True)), ClipPlugin),
            PluginSpec("shot", bool(feats.get("shot", True)), ShotPlugin),
            PluginSpec("notifications", bool(feats.get("notifications", True)), NotificationsPlugin),
            PluginSpec("announcements", bool(feats.get("announcements", True)), AnnouncementsPlugin),
        ]
        await self.plugins.load(specs)

        # scope union (core always needs chat read/edit)
        base_scopes: Set[Any] = {AuthScope.CHAT_READ, AuthScope.CHAT_EDIT}
        scopes = base_scopes | self.plugins.required_scopes(self.cfg)

        # connect twitch
        try:
            self.twitch, self.chat = await self.session.connect(scopes)
            self.loop = asyncio.get_running_loop()
        except Exception as e:
            self.log.exception(f"Cannot connect Twitch (auth/scopes?): {e}")
            return

        # set prefix (optional)
        try:
            self.chat.set_prefix(self.prefix)
        except Exception:
            pass

        # base events
        async def on_ready(ev: EventData):
            await ev.chat.join_room(self.channel)
            self.log.info("BOT READY")

        async def on_msg(msg: ChatMessage):
            self.state.last_chat_activity = now()
            u = (msg.user.name or msg.user.display_name or "").lower()
            if u:
                if u:
                    dq = self.state.user_context.setdefault(u, deque(maxlen=6))
                    dq.append(msg.text or "")
                self.state.recent_users[u] = now()
                # ✅ зберігаємо останні повідомлення цього юзера (для GPT контексту)
                if hasattr(self.state, "ctx_push"):
                    self.state.ctx_push(u, "user", msg.text)
            self.log.info(f"CHAT | {msg.user.display_name}: {msg.text}")

        self.chat.register_event(ChatEvent.READY, on_ready)
        self.chat.register_event(ChatEvent.MESSAGE, on_msg)

        # LOG:


        # setup plugins (each handles its own “is available”)
        await self.plugins.setup_all()

        self.chat.start()

        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, lambda: input("press ENTER to stop\n"))
        finally:
            await self.plugins.teardown_all()
            await self.session.close()


async def main():
    cfg = load_config("config.yaml")
    bot = TwitchBot(cfg)
    await bot.start()

if __name__ == "__main__":
    asyncio.run(main())
