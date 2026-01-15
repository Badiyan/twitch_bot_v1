from __future__ import annotations
import asyncio
import random

from bot.core.plugin_manager import PluginBase
from bot.core.state import now


class IdleLurkPlugin(PluginBase):
    name = "plugins.idle_lurk"

    async def setup(self, bot):
        cfg = bot.cfg.get("idle_lurk") or {}
        idle_seconds = int(cfg.get("idle_seconds", 300))
        check_period = int(cfg.get("check_period_seconds", 5))
        cooldown = int(cfg.get("cooldown_seconds", 300))

        def get_lurk_list() -> list[str]:
            # pools optional; fallback to lurk_messages
            pools = bot.cfg.get("lurk_pools") or {}
            active = (bot.cfg.get("lurk_active_pool") or "default").strip()
            lst = pools.get(active) or pools.get("default") or bot.cfg.get("lurk_messages") or []
            return lst if isinstance(lst, list) and lst else ["Привіт чат! 👋"]

        self.log.info(
            f"IdleLurk enabled | idle_seconds={idle_seconds} check_period={check_period} cooldown={cooldown}"
        )

        async def loop():
            self.log.info("IdleLurk LOOP started")
            while True:
                await asyncio.sleep(check_period)
                try:
                    age = now() - bot.state.last_chat_activity
                    #self.log.info(f"IdleLurk tick | last_activity_age={age:.1f}s")

                    if age < idle_seconds:
                        continue

                    if not bot.state.cooldown_ready("idle_lurk", cooldown):
                        self.log.info("IdleLurk: cooldown active, skip")
                        continue

                    msg = self.pick_no_repeat(get_lurk_list(), bot.state.lurk_history, window=10)
                    self.log.info(f"IdleLurk: sending -> {msg!r}")

                    # надсилання в Twitch чат
                    await bot.chat.send_message(bot.channel_login_lower, msg)

                except Exception as e:
                    self.log.exception(f"IdleLurk loop error: {e}")

        bot._idle_task = asyncio.create_task(loop())
        self.log.info("IdleLurk task started")

        def _done(t: asyncio.Task):
            try:
                t.result()
            except Exception as e:
                self.log.exception(f"IdleLurk TASK crashed: {e}")

        bot._idle_task.add_done_callback(_done)

    def pick_no_repeat(self, options: list[str], history, window: int = 10) -> str:
        if not options:
            return "Привіт чат! 👋"
        recent = set(list(history)[-window:])
        candidates = [m for m in options if m not in recent]
        pool = candidates if candidates else options
        msg = random.choice(pool)
        history.append(msg)
        return msg

    async def teardown(self, bot):
        t = getattr(bot, "_idle_task", None)
        if t:
            t.cancel()
