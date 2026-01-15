from __future__ import annotations
from bot.core.plugin_manager import PluginBase
from bot.core.permissions import user_roles, is_allowed

class InfoCommandsPlugin(PluginBase):
    name = "plugins.info"

    async def setup(self, bot):
        links = bot.cfg.get("info_links") or {}
        if not links:
            self.log.warning("No info_links -> disabled")
            return

        async def cmd_info(cmd, key: str):
            roles = user_roles(cmd, bot.channel_login_lower)
            ok, cd = is_allowed(bot.cfg, key, roles)
            if not ok:
                return
            if cd and not bot.state.cooldown_ready(f"cmd:{key}", cd):
                return
            await cmd.reply(links.get(key, "Немає лінку в config.yaml 😅"))

        bot.chat.register_command("тг", lambda c: cmd_info(c, "тг"))
        bot.chat.register_command("ют", lambda c: cmd_info(c, "ют"))
        bot.chat.register_command("меми", lambda c: cmd_info(c, "меми"))
