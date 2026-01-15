from __future__ import annotations
import os
import yaml
from typing import Any, Dict, Iterable


def _read_yaml(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _deep_merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(a)
    for k, v in (b or {}).items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str = "config.yaml") -> Dict[str, Any]:
    base_path = os.path.abspath(path)
    base_dir = os.path.dirname(base_path)

    cfg = _read_yaml(base_path)

    # підтримка: include: [...] або includes: [...]
    includes: Iterable[str] = cfg.get("include") or cfg.get("includes") or []

    merged: Dict[str, Any] = {}
    for rel in includes:
        inc_path = rel if os.path.isabs(rel) else os.path.join(base_dir, rel)
        inc_path = os.path.abspath(inc_path)
        inc_cfg = _read_yaml(inc_path)

        # дозволимо вкладені include/includes у підконфігах
        nested = inc_cfg.get("include") or inc_cfg.get("includes")
        if nested:
            # рекурсивно підмерджуємо include-файл як “base”
            inc_cfg = _deep_merge(load_config(inc_path), inc_cfg)

        merged = _deep_merge(merged, inc_cfg)

    cfg = _deep_merge(merged, cfg)
    cfg.pop("include", None)
    cfg.pop("includes", None)
    return cfg


def cfg_get(cfg: Dict[str, Any], *keys, default=None):
    cur: Any = cfg
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            return default
        cur = cur[k]
    return cur


def env_or_cfg(cfg: Dict[str, Any], env_key: str, *keys, default=""):
    v = cfg_get(cfg, *keys, default=default)
    return (v or os.getenv(env_key, default) or "").strip()
