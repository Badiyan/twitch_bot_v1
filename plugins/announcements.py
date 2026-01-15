from __future__ import annotations
import asyncio
import random
from typing import Any, Dict, List

from bot.core.plugin_manager import PluginBase
from bot.core.state import now


class AnnouncementsPlugin(PluginBase):
    name = "plugins.announcements"

    async def setup(self, bot):
        cfg = bot.cfg.get("announcements") or {}
        enabled = bool(cfg.get("enabled", True))
        if not enabled:
            self.log.warning("Announcements disabled in config")
            return

        interval = int(cfg.get("interval_seconds", 900))
        min_age = int(cfg.get("min_chat_activity_age", 20))
        cooldown = int(cfg.get("cooldown_seconds", interval))
        allow_idle = bool(cfg.get("allow_send_when_idle", True))

        sequences = cfg.get("sequences") or []
        if not sequences:
            self.log.warning("Announcements: no sequences in config -> disabled")
            return

        self.log.info(
            f"Announcements enabled | interval={interval}s min_chat_age={min_age}s cooldown={cooldown}s allow_idle={allow_idle}"
        )

        def pick_sequence() -> Dict[str, Any]:
            weighted: List[Dict[str, Any]] = []
            for s in sequences:
                if not isinstance(s, dict):
                    continue
                w = int(s.get("weight", 1))
                if w <= 0:
                    continue
                weighted.extend([s] * w)
            return random.choice(weighted) if weighted else random.choice(sequences)

        async def loop():
            self.log.info("Announcements LOOP started")
            while True:
                await asyncio.sleep(interval)
                try:
                    age = now() - bot.state.last_chat_activity

                    # якщо не хочемо писати в тиші — то чекаємо поки буде “живий” чат
                    if not allow_idle and age > min_age:
                        self.log.info(f"Announcements skip: chat idle (age={age:.1f}s)")
                        continue

                    # якщо хочемо не перебивати активну розмову — чекаємо, поки не буде 20с тиші
                    if age < min_age:
                        self.log.info(f"Announcements skip: too recent chat activity (age={age:.1f}s)")
                        continue

                    if not bot.state.cooldown_ready("announcements", cooldown):
                        self.log.info("Announcements skip: cooldown")
                        continue

                    seq = pick_sequence()
                    msgs = seq.get("messages") or []
                    msgs = [m for m in msgs if isinstance(m, str) and m.strip()]
                    if not msgs:
                        continue

                    self.log.info(f"Announcements send sequence: {seq.get('name', 'noname')} ({len(msgs)} msg)")

                    for m in msgs:
                        await bot.send(m)  # використовує твій global_bot_cooldown_seconds
                        await asyncio.sleep(1.0)

                except Exception as e:
                    self.log.exception(f"Announcements loop error: {e}")

        bot._announce_task = asyncio.create_task(loop())
        self.log.info("Announcements task started")

        def _done(t: asyncio.Task):
            try:
                t.result()
            except asyncio.CancelledError:
                return  # норм при зупинці бота
            except Exception as e:
                self.log.exception(f"Announcements TASK crashed: {e}")

        bot._announce_task.add_done_callback(_done)

    async def teardown(self, bot):
        t = getattr(bot, "_announce_task", None)
        if t:
            t.cancel()
