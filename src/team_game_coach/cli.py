"""Command line entry point: `tgc`."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .adapters import AdapterError, deadlock, patch_notes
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
        elif args.command == "roster":
            _roster(memory, args)
        elif args.command == "patch":
            return _patch(memory, args)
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


def _patch(memory: Memory, args: argparse.Namespace) -> int:
    llm = ClaudeLLM() if args.llm else None
    failed = False
    for game in patch_notes.GAMES if args.game == "all" else [args.game]:
        try:
            characters = args.character or memory.characters(game)
            for patch in patch_notes.latest(game, args.last):
                print(patch_impact.brief(patch, characters, llm), end="\n\n")
            if not characters:
                print(f'Tip: tgc roster add {game} "Name" shows your characters first.\n')
        except AdapterError as error:  # one site being down shouldn't hide the others
            print(f"Error: {game}: {error}", file=sys.stderr)
            failed = True
    return int(failed)


def _roster(memory: Memory, args: argparse.Namespace) -> None:
    if args.action == "add":
        memory.add_characters(args.game, args.names)
    elif args.action == "remove":
        memory.remove_characters(args.game, args.names)
    for game in [args.game] if args.action != "list" else patch_notes.GAMES:
        print(f"{game}: {', '.join(memory.characters(game)) or '-'}")


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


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

    patch = commands.add_parser("patch", help="show what the latest patch changes")
    patch.add_argument("game", choices=[*patch_notes.GAMES, "all"])
    patch.add_argument("--last", type=_positive, default=1, help="how many patches (default 1)")
    patch.add_argument("--character", action="append", help="use instead of your saved roster")
    patch.add_argument("--llm", action="store_true", help="have Claude write the summary")

    roster = commands.add_parser("roster", help="save the characters you play")
    actions = roster.add_subparsers(dest="action", required=True)
    actions.add_parser("list")
    for action in ("add", "remove"):
        command = actions.add_parser(action)
        command.add_argument("game", choices=patch_notes.GAMES)
        command.add_argument("names", nargs="+", metavar="character")

    commands.add_parser("history", help="list reviewed matches")
    commands.add_parser("agents", help="list the agents and their status")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
