from __future__ import annotations
from bot.core.plugin_manager import PluginBase
from bot.core.permissions import user_roles, is_allowed

class GPTPlugin(PluginBase):
    name = "plugins.gpt"

    async def setup(self, bot):
        if not bot.openai.available():
            self.log.warning("OpenAI not configured -> GPT disabled")
            return

        async def cmd_ask(cmd):
            roles = user_roles(cmd, bot.channel_login_lower)
            ok, cd = is_allowed(bot.cfg, "шо", roles)
            if not ok:
                return
            if cd and not bot.state.cooldown_ready("cmd:шо", cd):
                return
            q = (cmd.parameter or "").strip()
            if not q:
                await cmd.reply("Формат: !шо твоє питання 🙂")
                return
            ans = await bot.openai.ask(
                question,
                stream_ctx=getattr(bot.state, "stream_ctx", None),
                user_ctx={"user": cmd.user_display_name or cmd.user_name or ""}
            )
            await cmd.reply(ans)

        bot.chat.register_command("шо", cmd_ask)
