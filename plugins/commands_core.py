from __future__ import annotations
import random
from bot.core.plugin_manager import PluginBase
from bot.core.permissions import user_roles, is_allowed

class CoreCommandsPlugin(PluginBase):
    name = "plugins.core_commands"

    async def setup(self, bot):
        lurks = bot.cfg.get("lurk_messages") or ["Привіт чат! 👋"]

        async def cmd_lurk(cmd):
            roles = user_roles(cmd, bot.channel_login_lower)
            ok, cd = is_allowed(bot.cfg, "луре", roles)
            if not ok:
                return
            if cd and not bot.state.cooldown_ready("cmd:лурк, cd):
                return
            await cmd.reply(random.choice(lurks))

        bot.chat.register_command("лурк", cmd_lurk)
