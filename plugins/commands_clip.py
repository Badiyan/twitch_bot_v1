from __future__ import annotations
import asyncio
import time

from twitchAPI.type import AuthScope
from twitchAPI.helper import first
from bot.core.plugin_manager import PluginBase


class ClipPlugin(PluginBase):
    name = "plugins.clip"

    def get_required_scopes(self, cfg: dict) -> set:
        feats = cfg.get("features") or {}
        if not feats.get("clip", True):
            return set()
        commands = cfg.get("commands") or {}
        need = any((isinstance(v, dict) and v.get("type") == "clip") for v in commands.values())
        return {AuthScope.CLIPS_EDIT} if need else set()

    async def setup(self, bot):
        feats = bot.cfg.get("features") or {}
        if not feats.get("clip", True):
            return

        # resolve broadcaster_id максимально “безпечним” способом
        try:
            user = await first(bot.twitch.get_users(logins=[bot.channel_login_lower]))
            # user може бути об'єктом або dict — обробимо обидва
            bot.broadcaster_id = getattr(user, "id", None) or (user.get("id") if isinstance(user, dict) else None)
            if not bot.broadcaster_id:
                raise RuntimeError(f"Cannot read broadcaster_id from: {type(user).__name__}")
        except Exception as e:
            self.log.warning(f"Clip disabled (cannot resolve broadcaster id): {e}")
            return

        async def clip_capability(cmd):
            try:
                data = await bot.twitch.create_clip(bot.broadcaster_id, has_delay=True)

                clip_id = None
                edit_url = ""

                # 1) якщо це об'єкт CreatedClip
                if hasattr(data, "id") or hasattr(data, "edit_url"):
                    clip_id = getattr(data, "id", None)
                    edit_url = getattr(data, "edit_url", "") or ""

                # 2) якщо це dict {"data":[{...}]}
                elif isinstance(data, dict):
                    row = (data.get("data") or [{}])[0]
                    clip_id = row.get("id")
                    edit_url = row.get("edit_url", "") or ""

                if clip_id:
                    await cmd.reply(f"🎬 Кліп створено: https://clips.twitch.tv/{clip_id}")
                elif edit_url:
                    await cmd.reply(f"🎬 Кліп створено: {edit_url}")
                else:
                    await cmd.reply("Не вийшло створити кліп 😅 (офлайн/токен/права)")
            except Exception as e:
                self.log.exception(f"Clip failed: {e}")
                await cmd.reply(f"Не вийшло створити кліп 😅 ({type(e).__name__})")

        bot.capabilities["clip"] = clip_capability
        self.log.info("Clip capability enabled")
