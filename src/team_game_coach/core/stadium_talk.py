"""Understand short spoken updates during a Stadium match, such as "we lost, I have 9k".

Plain rules, so it answers at once and needs no API key. Speech recognition drops punctuation and
mishears hero names, so everything here works on bare words.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher

from .stadium import STARTING_CASH, load

TEAM = 5
LONGEST_GEAR = 5  # words in the longest item or power name

# Nicknames, and what speech recognition tends to write instead of the name.
SOUNDS_LIKE = {
    "Ana": "anna",
    "Ashe": "ash",
    "Brigitte": "brig brigg bridget brigid brigitta brigette",
    "Cassidy": "cass cas mccree",
    "D.Va": "diva deva dva",
    "Doomfist": "doom",
    "Freja": "freya freyja",
    "Genji": "gengi genjy",
    "Jetpack Cat": "cat",
    "Junker Queen": "jq queen junkerqueen junkqueen",
    "Junkrat": "junk",
    "Juno": "juneau junot",
    "Kiriko": "kirico kiko kiri",
    "Lúcio": "lucio lucia luccio lucho",
    "Mei": "may mae",
    "Moira": "moyra maura",
    "Orisa": "arisa orissa",
    "Pharah": "farah fara farrah pharaoh pharoah",
    "Ramattra": "ram ramatra rama",
    "Reinhardt": "rein reign rain rhein reinhart rhinehart reinheart rheinhardt",
    "Sigma": "sig",
    "Sojourn": "sojo sojourner",
    "Soldier: 76": "soldier soldier76 soldierseventysix",
    "Torbjörn": "torb torbjorn torbyorn",
    "Winston": "monkey monke",
    "Wuyang": "wooyang wuyong",
    "Zarya": "zaria zaria",
    "Zenyatta": "zen",
}

UNITS = dict(
    zip(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
        " fifteen sixteen seventeen eighteen nineteen".split(),
        range(20),
        strict=True,
    )
)
TENS = dict(
    zip(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),
        range(20, 100, 10),
        strict=True,
    )
)
FILLER = set("and a an the plus uh um like also then or their is are".split())
PLAIN_WORDS = FILLER | set(
    "i im we me my our you they them he she it its team enemy against into with have has got bought"
    " took sold keep keeps kept killing lost won round to in on of for that this".split()
)

# The last of these before a hero's name says which list the name belongs to.
GROUPS = [
    ("remove", r"remove|not|no|isnt|instead of|without"),
    ("killed_by", r"killed by|dying to|died to|die to|dies to|destroyed by|deleted by"),
    ("enemies", r"against|versus|vs|into|enemy|enemies|they|theyre|theyve|facing|fighting|their"),
    ("allies", r"my team|our team|teammates?|allies|ally|we have|we got|weve got|were running|our"),
    ("hero", r"im|i am|playing|i play|my hero"),
]
KILLS_ME = re.compile(
    r"^(\w+ ){0,3}(kill(s|ed|ing)?|destroy(s|ed|ing)?|farm(s|ed|ing)?|delet(es|ed|ing)) "
    r"(me|us)\b|^(just )?(keeps?|kept) killing"
)

ON_OUR_TEAM = re.compile(r"^((is|are) )?(on|with) (my|our) team\b|^(is|are) with (me|us)\b")

TROUBLE = {
    "stunned": r"stun\w*|slept|sleep\w*|hinder\w*|froze\w*|cc|cced|whipped|bashed",
    "pushed_around": r"boop\w*|push(ed|ing) (me|around|off)|getting pushed|knock(ed|back|ing)",
    "dying_fast": r"(dying|die) (too |so |really )?(fast|quick\w*|instantly)|i keep dying|one ?shot"
    r"|burst\w*|melt\w*|blown up|insta\w*",
    "worn_down": r"poked|worn down|chip\w*|spammed|no heal\w*|not getting heal\w*",
    "cant_finish_kills": r"cant (kill|finish|get (any )?kills)|outheal\w*|heal\w* through"
    r"|(too much|so much) heal\w*|wont die|not dying",
    "cant_reach_targets": r"cant (reach|get to|catch)|r[ua]ns? away|gets? away|too far",
    "team_dies_first": r"(team|teammates|supports?|healers?|backline|back line)"
    r"( \w+){0,2} (dying|dies|die|died)",
    "losing_tank_duel": r"(los\w+|cant (win|beat))( \w+){0,2} tank|tank( \w+){0,2} beat\w*",
    "blocked_by_barrier": r"(cant|stuck|block\w*|break\w*)( \w+){0,4} (shields?|barriers?)"
    r"|(shields?|barriers?)( \w+){0,2} block\w*",
}

RESET = re.compile(r"\b(new|next) (match|game)\b|\bstart over\b")
UNDO = re.compile(r"\bundo\b|\bscratch that\b|\bnever ?mind\b")
AGAIN = re.compile(r"\brepeat\b|\bsay (that|it) again\b|\bwhat (should|do) i (buy|get|take)\b")
FOCUS = re.compile(r"\bwho\b.*\b(kill|focus|target|dive|jump)\b")
ASKING = re.compile(r"\b(how do|how should|what about|tips?|help with|what do i do)\b")
SCORE = re.compile(
    r"\b(up|ahead|winning|down|behind|losing|score is|its|were) (?:by )?(\d) (?:to |and )?(\d)\b"
)
WON_LOST = re.compile(r"\bwon (\d) (?:and )?(?:we )?lost (\d)\b")
WIN = re.compile(r"\b(won|we win|we one|thats a win|round win)\b")
LOSS = re.compile(r"\b(lost|we lose|thats a loss|round loss)\b")
BUY = re.compile(r"\b(bought|buy|buying|got|picked|took|taking|take|grabbed|have|own)\b")
# One word of a longer name is only enough with these. "I have extra cash" isn't Extra Charge.
SHOPPED = re.compile(r"\b(bought|buying|picked|took|taking|grabbed|sold|sell|selling)\b")
TOO_COMMON = set(
    "control damage double friendly ground healing second shield target ultimate".split()
)
WHAT_IS = re.compile(r"^(what (does|do|is|are)|whats|explain|tell me about|how does)\b")
BUILD_AS = re.compile(r"\b(what|whats|how|which|best)\b.*\b(on|as|playing)$")
BUILD_FOR = re.compile(
    r"\b(what|whats|how|which|best)\b.*\b(on|as|for|playing)$|\bhow (do|should|to|would)"
    r"( i| you)? play$|^(tell me about|what about)$"
)
SELL = re.compile(r"\b(sold|sell|selling|remove|undo)\b")
ALL_BOUGHT = re.compile(
    r"\b(bought|got|grabbed) (it|that|them|those|all|everything)\b|^(all )?(done|bought)$"
)
POWER_TAKEN = re.compile(r"\b(took|got|picked|taking|grabbed|and) (the|that|your) power\b")


@dataclass(frozen=True)
class Match:
    hero: str = ""
    enemies: tuple[str, ...] = ()
    allies: tuple[str, ...] = ()
    cash: int = STARTING_CASH
    items: tuple[str, ...] = ()
    powers: tuple[str, ...] = ()
    won: int = 0
    lost: int = 0
    problems: tuple[str, ...] = ()
    killed_by: tuple[str, ...] = ()


@dataclass
class Heard:
    """What an update meant. `match` is the new state, and `action` is anything beyond that."""

    match: Match
    action: str = ""  # reset, undo, again, focus, tip, build, explain, bought_all
    about: str = ""  # the hero, item or power asked about
    round_won: bool | None = None
    new_cash: bool = False
    power_taken: bool = False
    bought: list[str] = field(default_factory=list)
    problems_added: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class _Mention:
    start: int
    end: int
    name: str


def words(text: str) -> list[str]:
    """Lower-case words without accents or punctuation, with every number written in digits."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’]", "", text).replace("cannot", "cant").replace("can not", "cant")
    text = re.sub(r"\bd[. ]?va\b", "diva", text)
    text = re.sub(r"(\d),(?=\d{3}\b)", r"\1", text)
    text = re.sub(
        r"\b(\d+(?:\.\d+)?) ?(?:k|grand|thousand)\b",
        lambda m: str(round(float(m[1]) * 1000)),
        text,
    )
    return _digits(re.findall(r"[a-z0-9]+", text))


def _digits(tokens: list[str]) -> list[str]:
    """Turn "nine thousand five hundred" into "9500"."""
    out: list[str] = []
    total = current = 0
    open_number = tens_open = False

    def close() -> None:
        nonlocal total, current, open_number, tens_open
        if open_number:
            out.append(str(total + current))
        total = current = 0
        open_number = tens_open = False

    for i, token in enumerate(tokens):
        if token in TENS:
            if open_number and current % 100:
                close()
            current += TENS[token]
            open_number = tens_open = True
        elif token in UNITS:
            if open_number and current % 100 and not (tens_open and UNITS[token] < 10):
                close()
            current += UNITS[token]
            open_number, tens_open = True, False
        elif token == "hundred" and open_number and current:
            current, tens_open = current * 100, False
        elif token in ("thousand", "grand", "k") and open_number and current:
            total, current, tens_open = total + current * 1000, 0, False
        elif token == "and" and total + current >= 100 and tokens[i + 1 : i + 2]:
            follows = tokens[i + 1]
            if follows not in UNITS and follows not in TENS:
                close()
                out.append(token)
        elif token.isdigit():
            if out and out[-1].isdigit() and int(out[-1]) >= 1000 and int(out[-1]) % 1000 == 0:
                if 100 <= int(token) < 1000 and not open_number:
                    out[-1] = str(int(out[-1]) + int(token))  # "9 thousand 500"
                    continue
            close()
            out.append(token)
        else:
            close()
            out.append(token)
    close()
    return out


def hear(match: Match, text: str, waiting_for: str = "") -> Heard:
    """Work out what changed. `waiting_for` is what the coach just asked: hero, enemies or cash."""
    tokens = words(text)
    said = " ".join(tokens)
    heard = Heard(match)
    if RESET.search(said):
        return Heard(Match(), "reset")
    if UNDO.search(said):
        return Heard(match, "undo")

    if WHAT_IS.search(said) and (asked := _asked_about(match, tokens)):
        return Heard(match, "explain", about=asked)
    gear, tokens = _gear(match, tokens)
    heroes = _heroes(tokens)
    if FOCUS.search(said):
        return Heard(match, "focus")
    if heroes and match.hero:
        # "Get for Genji" may be about facing him if he's an enemy, but "get on Genji" can't be.
        asks = BUILD_AS if heroes[0].name in match.enemies else BUILD_FOR
        if asks.search(" ".join(tokens[: heroes[0].start])):
            return Heard(match, "build", about=heroes[0].name)
    if (ASKING.search(said) or WHAT_IS.search(said)) and heroes and match.hero:
        return Heard(match, "tip", about=heroes[0].name)

    _score(heard, said)
    _sort_heroes(heard, tokens, heroes, waiting_for)
    found = [p for p, pattern in TROUBLE.items() if re.search(rf"\b(?:{pattern})\b", said)]
    if found:
        heard.match = replace(heard.match, problems=_add(heard.match.problems, found))
        heard.problems_added = True
    _shopping(heard, said, gear)
    _cash(heard, tokens)
    if not heard.action and AGAIN.search(said):
        heard.action = "again"
    return heard


QUIZ = re.compile(r"\b(quiz|test) me\b|\bstart (a |the |my )?quiz\b")
NEXT = re.compile(
    r"^(ok |okay )?(next|skip|another|go on|continue|keep going)( question| 1| this| it| please)*$"
)
STOP = re.compile(
    r"^(stop|quit|end|exit|im done|done|enough)( the| this)?( quiz)?$|\bstop (the )?quiz"
)
DISAGREE = re.compile(r"\b(disagree|dont agree|youre wrong|thats wrong|bad question)\b")
DONT_KNOW = re.compile(r"\b(dont know|no idea|not sure|give up)\b|^pass$")
# Speech recognition often writes these for a bare number.
NUMBERS = {"1": 0, "won": 0, "first": 0, "2": 1, "to": 1, "too": 1, "second": 1}
NUMBERS |= {"3": 2, "free": 2, "tree": 2, "third": 2}
ANSWER_FILLER = set(
    "number option answer its it is i think say pick choose the go with maybe".split()
)


def quiz_request(text: str) -> tuple[str, list[str]] | None:
    """The hero and enemies in "quiz me on Winston into Reaper", or None if it isn't asking."""
    tokens = words(text)
    if not QUIZ.search(" ".join(tokens)):
        return None
    hero, enemies = "", []
    for mention in _heroes(tokens):
        before = " ".join(tokens[: mention.start])
        if enemies or _marker(before) == "enemies":
            enemies.append(mention.name)
        else:
            hero = hero or mention.name
    return hero, enemies


def quiz_reply(text: str, options: list[str]) -> str | int | None:
    """A word for the quiz (next, stop, disagree, again), an option from 0, -1 for "I don't know",
    or None if this was about something else."""
    tokens = words(text)
    said = " ".join(tokens)
    for action, pattern in (("next", NEXT), ("stop", STOP), ("disagree", DISAGREE)):
        if pattern.search(said):
            return action
    if AGAIN.search(said):
        return "again"
    if DONT_KNOW.search(said):
        return -1
    left = [t for t in tokens if t not in ANSWER_FILLER]
    if left[:1] and left[0] in ("first", "second", "third") and left[1:] in ([], ["1"]):
        return NUMBERS[left[0]]
    if len(left) == 1 and left[0] in NUMBERS:
        return NUMBERS[left[0]]
    names = {_joined(option): i for i, option in enumerate(options)}
    heard = "".join(left)
    people = _heroes(left)
    if len(people) == 1 and people[0].start == 0 and people[0].end == len(left):
        heard = _joined(people[0].name)
    close = {n: SequenceMatcher(None, heard, n).ratio() for n in names}
    best = max(close, key=close.__getitem__)
    return names[best] if close[best] >= 0.84 else None


def _add(old: Iterable[str], new: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys([*old, *new]))


def _joined(name: str) -> str:
    return "".join(words(name))


def _hero_names() -> dict[str, str]:
    names = {}
    for hero in load()["opponents"]:
        names[_joined(hero)] = hero
        for other in SOUNDS_LIKE.get(hero, "").split():
            names[other] = hero
    return names


def _heroes(tokens: list[str]) -> list[_Mention]:
    return _find(tokens, _hero_names(), longest=3)


def _gear(match: Match, tokens: list[str]) -> tuple[list[_Mention], list[str]]:
    """Items and powers named while buying or selling. Their words are blanked out."""
    said = " ".join(tokens)
    if not match.hero or not (BUY.search(said) or SELL.search(said)):
        return [], tokens
    names = _gear_names(match.hero, shortcuts=bool(SHOPPED.search(said)))
    found = _find(tokens, names, LONGEST_GEAR, avoid=_not_gear())
    if not found and (last := SHOPPED.search(said)):  # "took On Me", all everyday words
        start = len(said[: last.end()].split())
        if name := names.get("".join(tokens[start:])):
            found = [_Mention(start, len(tokens), name)]
    left = list(tokens)
    for mention in found:
        left[mention.start : mention.end] = [""] * (mention.end - mention.start)
    return found, left


def _not_gear() -> set[str]:
    return TOO_COMMON | set(_hero_names())


def _gear_names(hero: str, shortcuts: bool) -> dict[str, str]:
    options = [i["name"] for i in load()["items"] if i.get("hero", hero) == hero]
    options += [p["name"] for p in load()["heroes"][hero]["powers"]]
    names = {_joined(o): o for o in options}
    if shortcuts:  # one word is enough if no other option has it, such as "greaves"
        parts: dict[str, list[str]] = {}
        for option in options:
            for word in words(option):
                parts.setdefault(word, []).append(option)
        skip = TOO_COMMON | {w for person in load()["opponents"] for w in words(person)}
        names |= {w: o[0] for w, o in parts.items() if len(w) >= 6 and len(o) == 1} | names
        names = {w: o for w, o in names.items() if w not in skip}
    return names


def _asked_about(match: Match, tokens: list[str]) -> str:
    """The item or power in a question. The player's own hero comes first, then everyone's."""
    mine = _gear_names(match.hero, shortcuts=True) if match.hero else {}
    if found := _find(tokens, mine, LONGEST_GEAR, avoid=_not_gear()):
        return found[0].name
    everything: dict[str, str] = {}
    for hero in load()["heroes"]:
        everything |= _gear_names(hero, shortcuts=False)
    found = _find(tokens, everything, LONGEST_GEAR, avoid=_not_gear())
    return found[0].name if found else ""


def _find(
    tokens: list[str], names: dict[str, str], longest: int, avoid: Iterable[str] = ()
) -> list[_Mention]:
    """Every name in the text. Words in `avoid` mean something else, so they are never guesses."""
    found = []
    i = 0
    while i < len(tokens):
        sizes = range(min(longest, len(tokens) - i), 0, -1)
        # Skip runs of everyday words, or "killing me I keep" has "Mei" in it.
        real = [n for n in sizes if not set(tokens[i : i + n]) <= PLAIN_WORDS]
        size, name = next(
            ((n, hit) for n in real if (hit := _known("".join(tokens[i : i + n]), names))),
            (1, None),
        )
        if not name:
            size, name = next(
                ((n, hit) for n in sizes if (hit := _guess(tokens[i : i + n], names, avoid))),
                (1, None),
            )
        if name and tokens[i]:
            found.append(_Mention(i, i + size, name))
        i += size
    return found


def _known(heard: str, names: dict[str, str]) -> str | None:
    return names.get(heard) or names.get(heard.removesuffix("s"))


def _guess(tokens: list[str], names: dict[str, str], avoid: Iterable[str]) -> str | None:
    """The closest name, unless a word in here already means something by itself."""
    heard = "".join(tokens)
    if len(heard) < 6 or any(t in PLAIN_WORDS or t in avoid or _known(t, names) for t in tokens):
        return None
    close = {n: SequenceMatcher(None, heard, n).ratio() for n in names if len(n) >= 6}
    best = max(close, key=close.__getitem__, default="")
    return names[best] if best and close[best] >= 0.84 else None


def _sort_heroes(heard: Heard, tokens: list[str], heroes: list[_Mention], waiting: str) -> None:
    runs: list[list[_Mention]] = []
    for mention in heroes:
        gap = tokens[runs[-1][-1].end : mention.start] if runs else []
        if runs and set(gap) <= FILLER:
            runs[-1].append(mention)
        else:
            runs.append([mention])

    named: dict[str, list[str]] = {g: [] for g in ("remove", "hero", "enemies", "allies")}
    named["killed_by"] = []
    group = ""
    end = 0
    for run in runs:
        before = " ".join(tokens[end : run[0].start])
        after = " ".join(t for t in tokens[run[-1].end :] if t)
        end = run[-1].end
        names = [m.name for m in run]
        if KILLS_ME.search(after):
            named["killed_by"] += names
            continue
        marker = "allies" if ON_OUR_TEAM.search(after) else _marker(before)
        if not marker and before.split()[-1:] == ["with"]:
            # "Rein with Juno" is still their team, unless that would make too many.
            full = len(named["enemies"]) + len(names) > TEAM
            if group in ("", "hero") or group == "enemies" and full:
                marker = "allies"
        if marker == "hero" and len(names) > 1:  # "I'm Winston, Ana and Juno are with me"
            named["hero"] += names[:1]
            names, marker = names[1:], "allies"
        if group == "remove":  # "not Moira, it's Kiriko"
            group = "enemies"
        group = marker or group or waiting
        if group not in ("hero", "enemies", "allies", "killed_by", "remove"):
            group = "enemies" if heard.match.hero else "hero"
        if group == "hero" and not marker and (heard.match.hero or named["hero"]):
            group = "enemies"
        named[group] += names
    for group, names in named.items():  # removals first, to make room
        if names:
            _put(heard, group, list(dict.fromkeys(names)))


def _marker(before: str) -> str:
    best, where = "", -1
    for group, pattern in GROUPS:
        for m in re.finditer(rf"\b(?:{pattern})\b", before):
            if m.end() > where:
                best, where = group, m.end()
    return best


def _put(heard: Heard, group: str, names: list[str]) -> None:
    m = heard.match
    if group == "hero":
        if names[0] != m.hero:
            heard.match = replace(m, hero=names[0], items=(), powers=())
    elif group == "remove":
        heard.match = replace(
            m,
            enemies=tuple(n for n in m.enemies if n not in names),
            allies=tuple(n for n in m.allies if n not in names or n in m.enemies),
            killed_by=tuple(n for n in m.killed_by if n not in names),
        )
    elif group == "killed_by":
        enemies = _add(m.enemies, names)
        if len(enemies) > TEAM:
            heard.warnings.append(f"I don't have {' or '.join(names)} on their team.")
            names = [n for n in names if n in m.enemies]
            enemies = m.enemies
        heard.match = replace(m, enemies=enemies, killed_by=_add(m.killed_by, names))
        heard.problems_added = True
    else:
        limit = TEAM if group == "enemies" else TEAM - 1
        # Three or more names is the whole team again, not an addition.
        team = _add(() if len(names) >= 3 else getattr(m, group), names)
        if len(team) > limit:
            side = "enemies" if group == "enemies" else "teammates"
            heard.warnings.append(f"That's more than {limit} {side}. Say remove, then a name.")
            return
        heard.match = replace(m, **{group: team})
        kept = tuple(n for n in m.killed_by if n in heard.match.enemies)
        heard.match = replace(heard.match, killed_by=kept)


def _score(heard: Heard, said: str) -> None:
    m = heard.match
    if exact := WON_LOST.search(said):
        heard.match = replace(m, won=int(exact[1]), lost=int(exact[2]))
    elif score := SCORE.search(said):
        first, second = int(score[2]), int(score[3])
        if score[1] in ("up", "ahead", "winning"):
            first, second = max(first, second), min(first, second)
        elif score[1] in ("down", "behind", "losing"):
            first, second = min(first, second), max(first, second)
        heard.match = replace(m, won=first, lost=second)
    elif re.search(r"\b(didnt|havent|not) (win|won|lose|lost)\b", said):
        return
    elif WIN.search(said) or LOSS.search(said):
        won = bool(WIN.search(said))
        heard.round_won = won
        # What went wrong last round is dealt with, so start the list again.
        heard.match = replace(
            m, won=m.won + won, lost=m.lost + (not won), problems=(), killed_by=()
        )


def _shopping(heard: Heard, said: str, gear: list[_Mention]) -> None:
    data = load()
    costs = {i["name"]: i["cost"] for i in data["items"]}
    selling = SELL.search(said)
    for mention in gear:
        m = heard.match
        if mention.name not in costs:
            powers = [p for p in m.powers if p != mention.name]
            heard.match = replace(m, powers=tuple(powers if selling else [*powers, mention.name]))
        elif selling and mention.name in m.items:
            kept = tuple(i for i in m.items if i != mention.name)
            heard.match = replace(m, items=kept, cash=m.cash + costs[mention.name])
        elif not selling and mention.name not in m.items:
            if len(m.items) >= 6:
                heard.warnings.append("You already have six items, so tell me what you sold.")
                break
            cash = max(0, m.cash - costs[mention.name])
            heard.match = replace(m, items=(*m.items, mention.name), cash=cash)
        if not selling:
            heard.bought.append(mention.name)
    heard.power_taken = bool(POWER_TAKEN.search(said))
    if not gear and ALL_BOUGHT.search(said):
        heard.action = "bought_all"


def _cash(heard: Heard, tokens: list[str]) -> None:
    for i, token in enumerate(tokens):
        if token.isdigit() and 100 <= int(token) <= 200_000 and tokens[i - 1 : i] != ["for"]:
            heard.match = replace(heard.match, cash=int(token))
            heard.new_cash = True
    if re.search(r"\b(im broke|no (cash|money))\b", " ".join(tokens)):
        heard.match = replace(heard.match, cash=0)
        heard.new_cash = True
