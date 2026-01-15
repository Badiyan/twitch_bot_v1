from __future__ import annotations
import random
import re
from bot.core.plugin_manager import PluginBase

class ReactionsPlugin(PluginBase):
    name = "plugins.reactions"

    async def setup(self, bot):
        cfg = bot.cfg.get("reactions") or {}
        rules = (cfg.get("word_triggers") or [])
        if not rules:
            self.log.warning("No reactions.word_triggers -> disabled")
            return

        ignore_commands = bool(cfg.get("ignore_commands", True))
        prefix = getattr(bot, "prefix", "!")

        compiled = []
        for r in rules:
            once = bool(r.get("once_per_stream", False))

            pat = r.get("pattern")
            if not pat:
                continue

            # ✅ ОЦЕ І Є rx
            rx = re.compile(pat, re.IGNORECASE)

            cd = int(r.get("cooldown", 30))
            variants = r.get("responses", []) or []

            users = [u.lower() for u in (r.get("users") or []) if isinstance(u, str)]
            key = r.get("key") or f"rx:{pat}"

            compiled.append((rx, cd, variants, key, users, once))

        async def on_msg(msg):
            text = msg.text or ""
            if ignore_commands and text.strip().startswith(prefix):
                return

            author = (msg.user.name or "").lower()

            for rx, cd, variants, key, users, once in compiled:
                if users and author not in users:
                    continue

                if rx.search(text):
                    once_key = f"once:{key}:{author}"

                    if once and once_key in bot.state.one_time:
                        break  # вже виконували — більше не реагуємо

                    if variants and bot.state.cooldown_ready(key, cd):
                        out = random.choice(variants)
                        out = out.replace("{user}", msg.user.display_name or msg.user.name or "хтось")
                        await bot.send(out)
                        if once:
                            bot.state.one_time.add(once_key)

                    break

        from twitchAPI.type import ChatEvent
        bot.chat.register_event(ChatEvent.MESSAGE, on_msg)

        self.log.info(f"Reactions enabled: {len(compiled)} rules")
