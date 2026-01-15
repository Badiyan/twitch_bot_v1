from __future__ import annotations
import shutil
from bot.core.plugin_manager import PluginBase
from bot.services.screenshot import make_stream_screenshot


class ShotPlugin(PluginBase):
    name = "plugins.shot"

    def get_required_scopes(self, cfg: dict) -> set:
        # shot не потребує twitch scopes, але потребує ffmpeg/streamlink локально
        return set()

    async def setup(self, bot):
        feats = bot.cfg.get("features") or {}
        if not feats.get("shot", True):
            return

        # перевіряємо залежності
        if not shutil.which("streamlink") or not shutil.which("ffmpeg"):
            self.log.warning("Shot disabled (streamlink/ffmpeg not found in PATH)")
            return

        async def shot_capability(cmd):
            out_path = "shots/shot.jpg"
            ok = await make_stream_screenshot(bot.channel, out_path)
            if not ok:
                await cmd.reply("Не зміг зробити скрін 😅 (стрім офлайн або HLS недоступний).")
                return

            # Відправляємо в TG/Discord (якщо налаштовано)
            sent_any = False
            if bot.tg.available():
                try:
                    # мінімально: просто текст (фото можна додати пізніше)
                    await bot.tg.send(f"📸 Screenshot зі стріму {bot.channel}: {out_path}")
                    sent_any = True
                except Exception:
                    pass

            if bot.dc.available():
                try:
                    await bot.dc.send(f"📸 Screenshot зі стріму {bot.channel}: {out_path}")
                    sent_any = True
                except Exception:
                    pass

            # І в чат — підтвердження
            if sent_any:
                await cmd.reply("📸 Скрін зробив. Відправив у TG/Discord (як налаштовано).")
            else:
                await cmd.reply("📸 Скрін зробив, але TG/Discord не налаштовані.")

        bot.capabilities["shot"] = shot_capability
        self.log.info("Shot capability enabled")
