from __future__ import annotations
import random
import re
from typing import Any, Dict

from twitchAPI.type import AuthScope
from bot.core.plugin_manager import PluginBase
from bot.core.permissions import user_roles, is_allowed


def _first_word_as_target(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    target = raw.split()[0]
    if target.startswith("@"):
        target = target[1:]
    return target.strip()

def pick_no_repeat(options: list[str], history, window: int = 10) -> str:
    """Pick random message avoiding repeats from last `window` messages stored in history (deque)."""
    if not options:
        return "Привіт чат! 👋"

    # history is expected to be a deque (or list-like)
    recent = set(list(history)[-window:])
    candidates = [m for m in options if m not in recent]
    pool = candidates if candidates else options

    msg = random.choice(pool)
    try:
        history.append(msg)  # deque
    except Exception:
        pass
    return msg

def _build_interaction(cfg: dict, kind: str, actor: str, target_display: str) -> str:
    p = ((cfg.get("interactions") or {}).get(kind) or {})
    emojis = p.get("emojis", ["✨"])
    verbs = p.get("verbs", ["робить щось"])
    adjs = p.get("adjs", [""])
    tails = p.get("tails", [""])

    emo = random.choice(emojis)
    verb = random.choice(verbs)
    adj = random.choice(adjs) if adjs else ""
    tail = random.choice(tails) if tails else ""

    adj_part = f" {adj}" if adj else ""
    tail_part = f" — {tail}" if tail else ""
    return f"{emo} {actor} {verb} {target_display}{adj_part}{tail_part}"


class CommandRouterPlugin(PluginBase):
    name = "plugins.command_router"

    def get_required_scopes(self, cfg: dict) -> set:
        # базово чат-скоупи завжди потрібні в main.py
        scopes = set()

        feats = cfg.get("features") or {}
        if not feats.get("command_router", True):
            return scopes

        commands = cfg.get("commands") or {}
        # якщо у YAML є clip — додаємо clips:edit (AuthScope.CLIPS_EDIT)
        if any((c.get("type") == "clip") for c in commands.values() if isinstance(c, dict)):
            if feats.get("clip", True):
                scopes.add(AuthScope.CLIPS_EDIT)

        # інші можуть додаватись тут за потреби
        return scopes

    async def setup(self, bot):
        feats = bot.cfg.get("features") or {}
        if not feats.get("command_router", True):
            self.log.warning("command_router disabled in config")
            return

        commands: Dict[str, Dict[str, Any]] = bot.cfg.get("commands") or {}
        if not commands:
            self.log.warning("No commands section in config -> router disabled")
            return

        lurks = bot.cfg.get("lurk_messages") or ["Привіт чат! 👋"]
        info_links = bot.cfg.get("info_links") or {}

        def get_lurk_list() -> list[str]:
            pools = bot.cfg.get("lurk_pools") or {}
            active = (bot.cfg.get("lurk_active_pool") or "default").strip()
            lst = pools.get(active) or pools.get("default") or bot.cfg.get("lurk_messages") or lurks
            return lst if isinstance(lst, list) and lst else lurks

        async def run_command(cmd_name: str, cmd, spec: dict):
            # permissions + cooldown (прив'язані до реальної назви команди)
            roles = user_roles(cmd, bot.channel_login_lower)
            ok, cd = is_allowed(bot.cfg, cmd_name, roles)
            if not ok:
                return
            if cd and not bot.state.cooldown_ready(f"cmd:{cmd_name}", cd):
                return

            ctype = (spec.get("type") or "").lower()

            # alias
            if ctype == "alias":
                to = spec.get("to")
                if not to or to not in commands:
                    await cmd.reply("❌ Аліас зламаний в config.yaml")
                    return
                await run_command(to, cmd, commands[to])
                return

            # reply
            if ctype == "reply":
                msgs = spec.get("messages") or []
                if not msgs:
                    return
                text = random.choice(msgs) if spec.get("random", False) else str(msgs[0])
                await cmd.reply(text)
                return

            # lurk
            if ctype == "lurk":
                lurk_list = get_lurk_list()  # або lurks
                msg = pick_no_repeat(lurk_list, bot.state.lurk_history, window=10)
                await cmd.reply(msg)
                return

            # info
            if ctype == "info":
                key = spec.get("key") or cmd_name
                await cmd.reply(info_links.get(key, "Немає лінку в config.yaml 😅"))
                return
            # help / list commands
            if ctype == "help":
                meta = bot.cfg.get("commands_meta") or {}

                roles = user_roles(cmd, bot.channel_login_lower)
                # буде фільтрувати по permissions, щоб глядач не бачив mod-only
                visible = []
                for name, spec2 in commands.items():
                    if not isinstance(spec2, dict):
                        continue

                    m = meta.get(name) or {}
                    if m.get("show", True) is False:
                        continue

                    # перевіримо чи ця команда дозволена цим ролям
                    ok, _cd = is_allowed(bot.cfg, name, roles)
                    if not ok:
                        continue

                    # красивий вигляд + usage якщо є
                    usage = m.get("usage")
                    desc = m.get("desc")
                    if usage and desc:
                        item = f"!{name} — {desc} ({usage})"
                    elif desc:
                        item = f"!{name} — {desc}"
                    else:
                        item = f"!{name}"

                    visible.append(item)

                visible = sorted(set(visible))

                if not visible:
                    await cmd.reply("Команд поки нема 😅")
                    return

                # щоб не спамити — 2 повідомлення по ~350 символів
                prefix_txt = "🧾 Доступні команди: "
                line = prefix_txt + ", ".join([v.split(" — ")[0] for v in visible])  # коротко тільки назви
                # якщо хочеш з описами — скажи, зроблю пагінацію
                await cmd.reply(line[:430])
                return

            # interaction (!бонк bogra4)
            if ctype == "interaction":
                kind = spec.get("kind") or cmd_name
                actor = cmd.user.display_name or cmd.user.name or "Хтось"
                target = _first_word_as_target(cmd.parameter)

                if not target:
                    # random from recent users (30 min)
                    cutoff = bot.state.last_chat_activity - 30 * 60
                    candidates = [
                        u for u, t in bot.state.recent_users.items()
                        if t >= cutoff and u != (cmd.user.name or "").lower()
                    ]
                    target = random.choice(candidates) if candidates else "чат"

                target_display = "чат" if target == "чат" else f"@{target}"
                await cmd.reply(_build_interaction(bot.cfg, kind, actor, target_display))
                return

            # gpt (!шо ...)
            if ctype == "gpt":
                uname = (cmd.user.name or "").lower() or "anon"
                if not bot.state.cooldown_ready(f"gpt_user:{uname}", 20):
                    bot.log.info(f"GPT cooldown for user {uname}")
                    return
                if not feats.get("gpt", True) or not bot.openai.available():
                    await cmd.reply("⚠️ GPT не налаштований.")
                    return
                q = (cmd.parameter or "").strip()
                if not q:
                    await cmd.reply("Формат: !шо твоє питання 🙂")
                    return
                # username
                uname = (cmd.user.name or "").lower() or "anon"

                # контекст юзера (ти маєш це зберігати в bot.state або в окремому store)
                #user_ctx = bot.state.user_context.get(uname, []) if hasattr(bot.state, "user_context") else []

                uname = (cmd.user.name or "").lower() or "anon"

                # (опційно) короткий контекст на юзера:
                hist = bot.state.user_context.get(uname, [])

                ans = await bot.openai.ask(
                    q,
                    user_login=uname,
                    user_display=cmd.user.display_name or "",
                    stream_ctx=getattr(bot, "stream_ctx", None),
                    history=hist,
                )
                await cmd.reply(ans)

                # ✅ зберегти відповідь у контекст (щоб наступне питання пам’ятало це)
                if hasattr(bot.state, "ctx_push"):
                    bot.state.ctx_push(uname, "assistant", ans)
                # і збережи в історію (див. пункт C)

                return

            # clip / shot capabilities
            if ctype in ("clip", "shot"):
                cap = bot.capabilities.get(ctype)
                if not cap:
                    await cmd.reply(f"⚠️ {ctype} вимкнено/не налаштовано.")
                    return
                await cap(cmd)  # plugin provided handler
                return

            # say to TG/DC
            if ctype == "say_tg":
                text = (cmd.parameter or "").strip()
                if not text:
                    await cmd.reply("Формат: !втг текст")
                    return
                if bot.tg.available():
                    await bot.tg.send(text)
                    await cmd.reply("✅ Відправив у Telegram.")
                else:
                    await cmd.reply("⚠️ Telegram не налаштований.")
                return

            if ctype == "say_dc":
                text = (cmd.parameter or "").strip()
                if not text:
                    await cmd.reply("Формат: !вдс текст")
                    return
                if bot.dc.available():
                    await bot.dc.send(text)
                    await cmd.reply("✅ Відправив у Discord.")
                else:
                    await cmd.reply("⚠️ Discord не налаштований.")
                return

            await cmd.reply("⚠️ Невідомий тип команди в config.yaml")

        # register all commands
        def make_handler(_name: str, _spec: dict):
            async def handler(cmd):
                bot.log.info(
                    f"CMD  | {cmd.user.display_name} -> !{_name} {cmd.parameter or ''}".rstrip()
                )
                await run_command(_name, cmd, _spec)

            return handler

        for name, spec in commands.items():
            if not isinstance(spec, dict):
                continue
            bot.chat.register_command(name, make_handler(name, spec))

        self.log.info(f"Registered {len(commands)} commands from YAML")
        self.log.info("Commands: " + ", ".join(sorted(commands.keys())))

