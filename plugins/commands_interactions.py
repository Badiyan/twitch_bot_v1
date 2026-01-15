from __future__ import annotations
import random
from bot.core.plugin_manager import PluginBase
from bot.core.permissions import user_roles, is_allowed

def normalize_target(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    target = raw.split()[0]
    if target.startswith("@"):
        target = target[1:]
    return target.strip()

def build_interaction(cfg: dict, kind: str, actor: str, target_display: str) -> str:
    p = ((cfg.get("interactions") or {}).get(kind) or {})
    emojis = p.get("emojis", ["✨"])
    verbs  = p.get("verbs", ["робить щось"])
    adjs   = p.get("adjs", [""])
    tails  = p.get("tails", [""])

    emo = random.choice(emojis)
    verb = random.choice(verbs)
    adj = random.choice(adjs) if adjs else ""
    tail = random.choice(tails) if tails else ""

    adj_part = f" {adj}" if adj else ""
    tail_part = f" — {tail}" if tail else ""
    return f"{emo} {actor} {verb} {target_display}{adj_part}{tail_part}"

class InteractionsPlugin(PluginBase):
    name = "plugins.interactions"

    async def setup(self, bot):
        # if no config section -> disable silently
        if not (bot.cfg.get("interactions")):
            self.log.warning("No interactions section in config -> disabled")
            return

        async def cmd_interaction(cmd, kind: str):
            roles = user_roles(cmd, bot.channel_login_lower)
            ok, cd = is_allowed(bot.cfg, kind, roles)
            if not ok:
                return
            if cd and not bot.state.cooldown_ready(f"cmd:{kind}", cd):
                return

            actor = cmd.user.display_name or cmd.user.name or "Хтось"
            target = normalize_target(cmd.parameter)

            if not target:
                # pick recent user (30 min) excluding actor
                cutoff = bot.state.last_chat_activity - 30 * 60
                candidates = [
                    u for u, t in bot.state.recent_users.items()
                    if t >= cutoff and u != (cmd.user.name or "").lower()
                ]
                target = random.choice(candidates) if candidates else "чат"

            target_display = "чат" if target == "чат" else f"@{target}"
            await cmd.reply(build_interaction(bot.cfg, kind, actor, target_display))

        # register cyrillic commands
        bot.chat.register_command("тиць", lambda c: cmd_interaction(c, "тиць"))
        bot.chat.register_command("кусь", lambda c: cmd_interaction(c, "кусь"))
        bot.chat.register_command("боньк", lambda c: cmd_interaction(c, "боньк"))
