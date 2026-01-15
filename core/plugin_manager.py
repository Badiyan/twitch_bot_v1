from __future__ import annotations
from dataclasses import dataclass
from typing import Callable, Awaitable, List, Optional, Set, Any
import logging

@dataclass
class PluginSpec:
    name: str
    enabled: bool
    factory: Callable[[], "PluginBase"]

class PluginBase:
    name: str = "plugin"

    def __init__(self):
        self.log = logging.getLogger(self.name)

    def get_required_scopes(self, cfg: dict) -> set:
        """Override if scopes depend on YAML (commands)."""
        return set()

    async def setup(self, bot: "TwitchBot") -> None:
        raise NotImplementedError

    async def teardown(self, bot: "TwitchBot") -> None:
        return

class PluginManager:
    def __init__(self, bot: "TwitchBot"):
        self.bot = bot
        self.plugins = []
    def required_scopes(self, cfg: dict) -> set:
        scopes = set()
        for p in self.plugins:
            try:
                scopes |= set(p.get_required_scopes(cfg))
            except Exception:
                pass
        return scopes

    async def load(self, specs: List[PluginSpec]):
        for spec in specs:
            if not spec.enabled:
                continue
            try:
                plugin = spec.factory()
                self.plugins.append(plugin)
                self.bot.log.info(f"Plugin enabled: {plugin.name}")
            except Exception as e:
                self.bot.log.exception(f"Failed to create plugin {spec.name}: {e}")

    async def setup_all(self):
        for p in self.plugins:
            try:
                await p.setup(self.bot)
                self.bot.log.info(f"Plugin setup OK: {p.name}")
            except Exception as e:
                self.bot.log.exception(f"Plugin setup FAILED: {p.name}: {e}")

    async def teardown_all(self):
        for p in reversed(self.plugins):
            try:
                await p.teardown(self.bot)
            except Exception:
                pass
