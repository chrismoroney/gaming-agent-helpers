"""Command line entry point: `tgc`."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import live
from .adapters import AdapterError, deadlock, patch_notes
from .agents import (
    draft_coach,
    matchup_tutor,
    patch_impact,
    post_match_coach,
    stadium_coach,
    vod_review,
)
from .core.champions import STYLE
from .core.llm import ClaudeLLM
from .core.memory import DEFAULT_DB, Memory, NoReviewError
from .core.roles import ROLES, RoleError
from .core.stadium import PROBLEMS, STARTING_CASH, Situation, StadiumError

AGENTS = {
    "post-match-coach": post_match_coach,
    "vod-review": vod_review,
    "draft-coach": draft_coach,
    "matchup-tutor": matchup_tutor,
    "patch-impact": patch_impact,
    "stadium-coach": stadium_coach,
}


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
            if args.match_id is None:
                _print_history(memory, args.limit)
            else:
                _print_reviews(memory, args.match_id)
        elif args.command == "progress":
            print(post_match_coach.progress(memory, "deadlock", args.player))
        elif args.command == "roster":
            _roster(memory, args)
        elif args.command == "style":
            _style(memory, args)
        elif args.command == "pick":
            print(draft_coach.recommend(memory, args.team))
        elif args.command == "live":
            live.serve(args.db, args.port, open_browser=not args.no_browser)
        elif args.command == "stadium":
            _stadium(memory, args)
        elif args.command == "record":
            print(stadium_coach.results(memory, args.hero or "", args.enemy))
        elif args.command == "rounds":
            _rounds(memory, args)
        elif args.command == "quiz":
            _quiz(memory, args)
        elif args.command == "patch":
            return _patch(memory, args)
        else:
            llm = ClaudeLLM() if args.llm else None
            print(post_match_coach.review(deadlock.load(args.replay, args.player), memory, llm))
    except (
        AdapterError,
        draft_coach.DraftError,
        NoReviewError,
        post_match_coach.ProgressError,
        RoleError,
        StadiumError,
        RuntimeError,
    ) as error:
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
        memory.add_characters(args.game, args.names, args.role)
    elif args.action == "remove":
        memory.remove_characters(args.game, args.names)
    for game in [args.game] if args.action != "list" else patch_notes.GAMES:
        names = [f"{n} ({role})" if role else n for n, role in memory.roster(game).items()]
        print(f"{game}: {', '.join(names) or '-'}")


def _stadium(memory: Memory, args: argparse.Namespace) -> None:
    situation = Situation(
        args.hero,
        args.enemy,
        args.ally,
        args.cash,
        args.item,
        args.power,
        args.won,
        args.lost,
        args.problem,
        args.killed_by,
    )
    if args.log and not args.enemy:
        raise StadiumError("Add --enemy to log a round, so later plans can match it.")
    if args.log:
        stadium_coach.record(memory, situation, args.log == "win", args.note)
        print("Saved. Later plans against similar teams will use it.")
    else:
        print(stadium_coach.advise(memory, situation))


def _rounds(memory: Memory, args: argparse.Namespace) -> None:
    number = args.delete or args.flip
    if number and args.hero:
        raise StadiumError("Use --delete or --flip with just a round number, without a hero.")
    if args.flip:
        print(f"Changed to:\n{stadium_coach.flip(memory, number)}")
    elif args.delete:
        print(stadium_coach.saved_round(memory, number))
        try:
            reply = input("Delete this round? It can't be undone. [y/N] ").strip().lower()
        except EOFError as error:
            raise StadiumError("There was no answer, so nothing was deleted.") from error
        if reply in {"y", "yes"}:
            memory.delete_stadium_round(number)
            print(f"Deleted round {number}.")
        else:
            print("Nothing was deleted.")
    else:
        print(stadium_coach.rounds(memory, args.hero or "", args.limit))


def _quiz(memory: Memory, args: argparse.Namespace) -> None:
    if args.results:
        print(matchup_tutor.results(memory))
        return
    print("Type a number, ? if you don't know, or q to stop. Answers are the coach's judgement.")
    right = total = 0
    try:
        for _ in range(args.count):
            seq, question = matchup_tutor.ask(memory, args.hero or "", args.enemy)
            print(f"\n{question.text}")
            for number, option in enumerate(question.options, 1):
                print(f"  {number}. {option}")
            reply = _quiz_input("> ", {"1", "2", "3", "?", "q"})
            if reply == "q":
                break
            choice = matchup_tutor.DONT_KNOW if reply == "?" else int(reply) - 1
            correct, said = matchup_tutor.answer(memory, seq, choice)
            print(said)
            reply = _quiz_input("Enter for the next one, d to disagree: ", {"", "d", "q"})
            if reply == "d":
                print(matchup_tutor.dispute(memory, seq, input("Why? ")))
            else:
                total += 1
                right += correct
            if reply == "q":
                break
    except EOFError:
        print()
    print(f"\n{right} of {total} right. See everything with: tgc quiz --results")


def _quiz_input(prompt: str, allowed: set[str]) -> str:
    while (reply := input(prompt).strip().lower()) not in allowed:
        print(f"Please type one of: {', '.join(sorted(a or 'Enter' for a in allowed))}.")
    return reply


def _style(memory: Memory, args: argparse.Namespace) -> None:
    weights = {trait: getattr(args, trait) for trait in STYLE}
    if all(weight is None for weight in weights.values()):
        print("How much do you enjoy each of these? 0 = not at all, 3 = love it")
        for trait, question in STYLE.items():
            weights[trait] = _ask(f"{question}: ")
    weights = {trait: weight or 0 for trait, weight in weights.items()}
    if not any(weights.values()):
        raise draft_coach.DraftError("Give at least one answer above 0.")
    memory.set_style(args.game, weights)
    print("Saved. Next: tgc pick league")


def _ask(prompt: str) -> int:
    while True:
        try:
            answer = input(prompt).strip()
        except EOFError as error:
            raise draft_coach.DraftError(
                "The quiz was not finished, so nothing changed."
            ) from error
        if answer in {"0", "1", "2", "3"}:
            return int(answer)
        print("Please type 0, 1, 2 or 3.")


def _positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    if number >= 2**63:  # more than SQLite can hold
        raise argparse.ArgumentTypeError("is too large")
    return number


def _print_history(memory: Memory, limit: int) -> None:
    rows = memory.history(limit)
    if not rows:
        print("No matches reviewed yet.")
    for row in rows:
        result = {1: "win", 0: "loss", None: "?"}[row["won"]]
        found = ", ".join(f"{k}={v}" for k, v in json.loads(row["counts"]).items()) or "clean"
        print(f"{row['game']} {row['match_id']} {row['character']} {result}: {found}")


def _print_reviews(memory: Memory, match_id: str) -> None:
    rows = memory.reviews(match_id)
    for number, row in enumerate(rows, 1):
        if len(rows) > 1:  # one match, reviewed for several players
            gap = "\n" if number > 1 else ""
            print(f"{gap}--- Review {number} of {len(rows)}: {row['character']} ---\n")
        print(row["report"])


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
        if action == "add":
            choices = "; ".join(f"{game}: {', '.join(names)}" for game, names in ROLES.items())
            command.add_argument("--role", help=f"role for all of these. {choices}")

    style = commands.add_parser("style", help="answer a short quiz about how you like to play")
    style.add_argument("game", choices=["league"])
    for trait, question in STYLE.items():
        style.add_argument(f"--{trait}", type=int, choices=range(4), help=question)

    pick = commands.add_parser("pick", help="suggest junglers you don't play yet")
    pick.add_argument("game", choices=["league"])
    pick.add_argument("--team", nargs="+", metavar="champion", help="allies to fit in with")

    talk = commands.add_parser("live", help="talk to the Stadium coach while you play")
    talk.add_argument("--port", type=_positive, default=live.PORT)
    talk.add_argument("--no-browser", action="store_true", help="only print the address")

    stadium = commands.add_parser("stadium", help="plan an Overwatch Stadium round")
    stadium.add_argument("hero", help="who you play, any Stadium hero")
    stadium.add_argument("--enemy", nargs="+", default=[], metavar="hero")
    stadium.add_argument("--ally", nargs="+", default=[], metavar="hero")
    stadium.add_argument("--cash", type=int, default=STARTING_CASH, help="what you can spend")
    stadium.add_argument("--item", nargs="+", default=[], help="items you own")
    stadium.add_argument("--power", nargs="+", default=[], help="powers you have")
    stadium.add_argument("--won", type=int, default=0, help="rounds won so far")
    stadium.add_argument("--lost", type=int, default=0, help="rounds lost so far")
    stadium.add_argument(
        "--problem",
        nargs="+",
        default=[],
        choices=PROBLEMS,
        metavar="problem",
        help=f"what is going wrong: {', '.join(PROBLEMS)}",
    )
    stadium.add_argument("--killed-by", nargs="+", default=[], metavar="hero")
    stadium.add_argument("--log", choices=["win", "loss"], help="save how the round went instead")
    stadium.add_argument("--note", default="", help="a short note to save with --log")

    record = commands.add_parser("record", help="show your saved Stadium results")
    record.add_argument("hero", nargs="?", help="show this hero in detail (default: list all)")
    record.add_argument(
        "--enemy", nargs="+", default=[], metavar="hero", help="only rounds against all of these"
    )

    rounds = commands.add_parser("rounds", help="list your saved Stadium rounds, or fix one")
    rounds.add_argument("hero", nargs="?", help="only rounds on this hero (default: all)")
    rounds.add_argument("--limit", type=_positive, default=20, help="how many (default 20)")
    fix = rounds.add_mutually_exclusive_group()
    fix.add_argument("--delete", type=_positive, metavar="NUMBER", help="delete a round")
    fix.add_argument("--flip", type=_positive, metavar="NUMBER", help="swap its win or loss")

    quiz = commands.add_parser("quiz", help="practise Stadium matchups")
    quiz.add_argument("hero", nargs="?", help="who you play (default: your saved heroes)")
    quiz.add_argument("--enemy", nargs="+", default=[], metavar="hero", help="who to practise into")
    quiz.add_argument("--count", type=_positive, default=5, help="how many questions (default 5)")
    quiz.add_argument("--results", action="store_true", help="show how you're doing instead")

    history = commands.add_parser("history", help="list reviewed matches, or read one review")
    history.add_argument(
        "match_id",
        nargs="?",
        metavar="MATCH_ID",
        help='show the saved review of this match, or "last" for the newest (default: list all)',
    )
    history.add_argument(
        "--limit", type=_positive, default=20, help="how many to list (default 20)"
    )
    trend = commands.add_parser(
        "progress", help="compare your newest 5 Deadlock reviews with the 5 before them"
    )
    trend.add_argument("--player", help="a Steam ID, if you reviewed more than one player")
    commands.add_parser("agents", help="list the agents and their status")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())
