from __future__ import annotations
from typing import Dict, Any, Set, Tuple

def user_roles(cmd, channel_login_lower: str) -> Set[str]:
    roles = {"viewer"}
    uname = (cmd.user.name or cmd.user.display_name or "").lower()
    if uname == channel_login_lower:
        roles.add("broadcaster")
    if getattr(cmd.user, "mod", False):
        roles.add("mod")

    badges = getattr(cmd.user, "badges", None)
    if isinstance(badges, dict):
        if "vip" in badges:
            roles.add("vip")
        if "subscriber" in badges:
            roles.add("sub")
    return roles

def is_allowed(cfg: Dict[str, Any], cmd_name: str, roles: Set[str]) -> Tuple[bool, int]:
    entry = (((cfg.get("permissions") or {}).get("commands") or {}).get(cmd_name))
    if not entry:
        return True, 0
    allowed_roles = set(entry.get("roles", ["viewer"]))
    cd = int(entry.get("cooldown", 0))
    return (bool(roles & allowed_roles), cd)
