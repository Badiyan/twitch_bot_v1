from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

log = logging.getLogger("openai_guard")


@dataclass
class StreamContext:
    channel: str = ""
    title: str = ""
    category: str = ""      # game name
    description: str = ""
    updated_at: float = field(default_factory=lambda: time.time())

    def as_text(self) -> str:
        bits = []
        if self.title:
            bits.append(f"Title: {self.title}")
        if self.category:
            bits.append(f"Category: {self.category}")
        if self.description:
            bits.append(f"Description: {self.description}")
        return " | ".join(bits) if bits else ""


class OpenAIService:
    def __init__(self, api_key: str, model: str, cfg: dict | None = None):
        self.api_key = api_key
        self.model = model
        self.cfg = cfg or {}

    def _ctx_item_to_str(self, x) -> str:
        # підтримує різні формати, які могли зберігатися в user_context
        if x is None:
            return ""
        if isinstance(x, str):
            return x.strip()
        if isinstance(x, dict):
            # найчастіші варіанти
            for k in ("text", "message", "content", "q", "prompt"):
                v = x.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            # якщо це {role, content}
            role = x.get("role")
            content = x.get("content")
            if isinstance(content, str) and content.strip():
                if isinstance(role, str) and role.strip():
                    return f"{role}: {content.strip()}"
                return content.strip()
            # fallback: просто компактний repr
            return str(x)
        # якщо раптом tuple/list і т.п.
        return str(x).strip()

    def available(self) -> bool:
        return bool(self.api_key)

    def _guard(self) -> dict:
        return (self.cfg.get("gpt_guardrails") or {})

    def _gpt_cfg(self) -> dict:
        return (self.cfg.get("gpt") or {})

    def _is_blocked_question(self, q: str) -> bool:
        g = self._guard()
        if not g.get("enabled", True):
            return False

        qq = (q or "").strip()
        if len(qq) <= int(g.get("ignore_if_too_short", 0)):
            log.info(f"BLOCK GPT: too short ({len(qq)} chars) | q={qq!r}")
            return True

        patterns = g.get("block_if_contains", []) or []
        for p in patterns:
            try:
                if re.search(p, qq, flags=re.IGNORECASE):
                    log.info(f"BLOCK GPT: matched pattern {p!r} | q={qq!r}")
                    return True
            except re.error as e:
                log.warning(f"BAD REGEX in block_if_contains: {p!r} err={e}")
        return False

    def _postprocess(self, text: str) -> str:
        g = self._guard()
        text = re.sub(r"\s+", " ", (text or "")).strip()
        text = re.sub(r"(?i)\b(as an ai|я як штучний інтелект)\b.*?$", "", text).strip()

        max_chars = int(g.get("max_output_chars", 240))
        if len(text) > max_chars:
            text = text[:max_chars].rstrip(" .,;:—-") + "…"
        return text

    def _is_serious(self, prompt: str) -> bool:
        p = (prompt or "").lower()
        return ("серйозно" in p) or ("без жартів" in p)

    async def ask(
        self,
        prompt: str,
        *,
        user_login: str = "",
        user_display: str = "",
        stream_ctx: Optional[StreamContext] = None,
        history: Optional[list[str]] = None,
    ) -> str:
        g = self._guard()

        if self._is_blocked_question(prompt):
            return g.get("refuse_message", "🤖 Не можу з цим допомогти 🙂")

        if not self.api_key:
            return "⚠️ GPT не налаштований."

        try:
            from openai import OpenAI
            from openai import RateLimitError, APIError, APIConnectionError, AuthenticationError
        except Exception:
            return "⚠️ Немає пакета openai. Постав: pip install openai"

        system_rules = (self._gpt_cfg().get("system_rules") or "").strip()
        if not system_rules:
            system_rules = "You are a Twitch chat bot. Reply in Ukrainian. Be brief."

        # Динамічний контекст стріму (але вимикаємо, якщо “серйозно/без жартів”)
        serious = self._is_serious(prompt)
        if stream_ctx and stream_ctx.as_text() and not serious:
            system_rules += "\n\nSTREAM_CONTEXT:\n" + stream_ctx.as_text()

        # Історія юзера (дуже коротко)
        if history:
            hist_list = list(history)  # history може бути deque
            tail_raw = hist_list[-3:]

            tail = [self._ctx_item_to_str(i) for i in tail_raw]
            tail = [t for t in tail if t]  # прибрати пусті

            if tail:
                system_rules += "\n\nRECENT_USER_CONTEXT:\n" + " | ".join(tail)

        max_out = int(g.get("max_output_tokens", 110))

        try:
            client = OpenAI(api_key=self.api_key)
            resp = client.responses.create(
                model=self.model,
                instructions=system_rules,
                input=prompt,
                max_output_tokens=max_out,
            )
            txt = getattr(resp, "output_text", "") or ""
            txt = self._postprocess(txt)
            return txt if txt else "🤖 Мозок на паузі 😅"

        except RateLimitError as e:
            msg = str(e).lower()
            if "insufficient_quota" in msg or "quota" in msg:
                return "⚠️ GPT зараз недоступний (квота/білінг)."
            return "⚠️ GPT зайнятий. Спробуй пізніше."

        except AuthenticationError:
            return "⚠️ GPT: ключ не підходить."

        except (APIConnectionError, APIError):
            return "⚠️ GPT: проблеми з підключенням."

        except Exception:
            return "⚠️ GPT: помилка."
