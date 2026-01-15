from __future__ import annotations
from dataclasses import dataclass, field
import time
from collections import deque
from typing import Dict, Deque, Set, List

def now() -> float:
    return time.monotonic()

@dataclass
class BotState:
    user_context: Dict[str, Deque[dict]] = field(default_factory=dict)
    last_chat_activity: float = field(default_factory=now)
    last_bot_message: float = 0.0
    recent_users: Dict[str, float] = field(default_factory=dict)
    user_context: Dict[str, Deque[str]] = field(default_factory=dict)
    cooldowns: Dict[str, float] = field(default_factory=dict)

    lurk_history: Deque[str] = field(default_factory=lambda: deque(maxlen=10))  # <-- ДОДАТИ
    one_time: Set[str] = field(default_factory=set)

    def ctx_get(self, uname: str, max_items: int = 6) -> list[dict]:
        dq = self.user_context.get(uname)
        return list(dq)[-max_items:] if dq else []

    def ctx_push(self, uname: str, role: str, content: str, maxlen: int = 6):
        from collections import deque
        dq = self.user_context.setdefault(uname, deque(maxlen=maxlen))
        dq.append({"role": role, "content": content})
    def cooldown_ready(self, key: str, seconds: int) -> bool:
        t = now()
        if t < self.cooldowns.get(key, 0.0):
            return False
        self.cooldowns[key] = t + seconds
        return True
