"""Command line entry point: `tgc`."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .adapters import AdapterError, deadlock
from .agents import draft_coach, matchup_tutor, patch_impact, post_match_coach, vod_review
from .core.llm import ClaudeLLM
from .core.memory import Memory

AGENTS = {
    "post-match-coach": post_match_coach,
    "vod-review": vod_review,
    "draft-coach": draft_coach,
    "matchup-tutor": matchup_tutor,
    "patch-impact": patch_impact,
}
DEFAULT_DB = "~/.team-game-coach/history.db"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    # Windows consoles may not default to UTF-8.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if args.command == "agents":
        for name, module in AGENTS.items():
            print(f"{name:18} {module.STATUS:8} {module.SUMMARY}")
        return 0

    memory = None
    try:
        memory = Memory(args.db)
        if args.command == "history":
            _print_history(memory)
        else:
            llm = ClaudeLLM() if args.llm else None
            print(post_match_coach.review(deadlock.load(args.replay, args.player), memory, llm))
    except (AdapterError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        if memory:
            memory.close()
    return 0


def _print_history(memory: Memory) -> None:
    rows = memory.history()
    if not rows:
        print("No matches reviewed yet.")
    for row in rows:
        result = {1: "win", 0: "loss", None: "?"}[row["won"]]
        found = ", ".join(f"{k}={v}" for k, v in json.loads(row["counts"]).items()) or "clean"
        print(f"{row['game']} {row['match_id']} {row['character']} {result}: {found}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tgc", description="Post-match coaching for team games")
    parser.add_argument("--db", default=os.environ.get("TGC_DB") or DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)

    coach = commands.add_parser("coach", help="review a finished Deadlock replay")
    coach.add_argument("replay", help="path to a .dem file")
    coach.add_argument("--player", required=True, help="your Steam ID or exact in-game name")
    coach.add_argument("--llm", action="store_true", help="add notes written by Claude")

    commands.add_parser("history", help="list reviewed matches")
    commands.add_parser("agents", help="list the agents and their status")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
