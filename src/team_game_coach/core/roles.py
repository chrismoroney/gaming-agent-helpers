"""The roles each game uses, for labelling saved characters."""

from __future__ import annotations

ROLES = {
    "league": ("top", "jungle", "mid", "bottom", "support"),
    "valorant": ("duelist", "initiator", "controller", "sentinel"),
    "overwatch": ("tank", "damage", "support"),
    # Hero types in the game's own data. Deadlock has no fixed team positions.
    "deadlock": ("assassin", "brawler", "healer", "marksman", "mystic"),
}


class RoleError(ValueError):
    """The game has no such role. The message is shown as is."""


def parse(game: str, role: str) -> str:
    role = role.strip().lower()
    if role not in ROLES[game]:
        raise RoleError(f"{game} has no role {role!r}. Use one of: {', '.join(ROLES[game])}.")
    return role
