# gaming-agent-helpers

Coaching agents for team games. They never touch the game itself: no autoplay, no overlays, and no
reading game memory. Most work on finished matches. The Stadium coach can be used between rounds,
and knows only what you tell it.

| Agent | Status | What it does |
|---|---|---|
| Post-match coach | Working (Deadlock) | Finds recurring mistakes and sets one goal for the next match |
| Patch impact | Working (League, Valorant, Overwatch, Deadlock) | Shows what a patch changes, starting with your characters |
| VOD review | Planned | Finds moments to rewatch in your own recordings |
| Draft coach | Working (League jungle) | Suggests new junglers that suit how you like to play |
| Stadium coach | Working (all 33 Overwatch Stadium heroes) | Plans powers and items around both teams, the score and your feedback |
| Matchup tutor | Working (Overwatch Stadium) | Quizzes you on builds, powers and your hardest matchups |

## Set up

Needs Python 3.11 or newer.

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS or Linux:     source .venv/bin/activate
pip install -e ".[deadlock,dev]"
```

## Read the latest patch

```bash
tgc roster add league "Lee Sin" "Nunu & Willump" --role jungle
tgc patch league
tgc patch deadlock --last 3
tgc patch all
```

This downloads the official notes and shows the changes to your characters, then an outline of the
rest. It needs no API key. With `--llm`, Claude writes the summary instead, including whether each
change is a buff or a nerf. That sends the public notes and your character list.

Roles are optional. To set or change one, add the character again with `--role`:

| Game | Roles |
|---|---|
| League | top, jungle, mid, bottom, support |
| Valorant | duelist, initiator, controller, sentinel |
| Overwatch | tank, damage, support |
| Deadlock | assassin, brawler, healer, marksman, mystic |

## Find a new jungler

```bash
tgc style league                       # four quick questions
tgc pick league                        # three champions you don't play yet
tgc pick league --team Jinx Lulu Ornn  # practise drafting around allies
```

Style fit, your results and draft fit are scored separately, using plain code. Champions on your
roster are left out.

## Talk to the Stadium coach

Double-click `Stadium Coach.command` on a Mac or `Stadium Coach.bat` on Windows, or run `tgc live`.
A page opens in your browser. Click **Start listening** once, then start each update with "Coach":

- "Coach, I'm Winston against Rein, Reaper, Ashe, Brig and Juno."
- "Coach, my team is Tracer, Cassidy, Ana and Lúcio."
- "Coach, we lost, I have nine thousand, Reaper keeps killing me."
- "Coach, bought it." "Coach, undo." "Coach, new match."
- "Coach, how do I play into Brig?" "Coach, what should I get on Ana?"
- "Coach, what does Lightning Rod do?"

It remembers the match, saves each result for next time, and reads its answers out. There are buttons
and a text box too. It follows set kinds of updates rather than open conversation.

Voice needs Chrome, Edge or Safari. The browser turns speech into text and may send the audio to its
maker to do it. The page itself only runs on your computer.

## Practise Stadium matchups

Between matches, say "Coach, quiz me on Winston into Reaper" or click **Quiz me** on the same page.
Answer with a number, then say "next", "I disagree" or "stop". Or use the terminal:

```bash
tgc quiz                          # five questions on your saved Overwatch heroes
tgc quiz Winston --enemy Reaper
tgc quiz --results                # scores, what to go over, and answers you disagreed with
```

Questions you miss come back until you get them right, and enemies you have lost rounds to come up
more often. What a power does is fact. Which choice is best is the coach's judgement, so say so when
you disagree: it stops counting as a miss, and your reason is saved.

## Plan a Stadium round by typing

```bash
tgc stadium Winston --enemy Reinhardt Brigitte Juno --ally Tracer Ana --cash 10000
# After a bad round, say what went wrong:
tgc stadium Winston --enemy Reinhardt Brigitte Juno --cash 9000 --lost 1 \
  --item "Repulsion Greaves" --problem stunned --killed-by Brigitte
# Save how it went, for next time:
tgc stadium Winston --enemy Reinhardt Brigitte Juno --log loss --problem stunned
```

There are no fixed builds. Each enemy, enemy pairing, teammate and problem adds weight to a list of
needs, and the coach picks what covers them best for your cash. It's easier through Claude Code,
where you can describe the match in your own words.

## See your Stadium record

```bash
tgc record            # wins, losses and rounds played for each hero
tgc record Winston    # Winston by enemy, problem, power and item
tgc record Winston --enemy Reaper Ana    # only rounds with both on the other team
```

This uses the rounds you saved with `tgc live`, `tgc stadium --log` or Claude Code. Matchups are
listed worst first. Those with fewer than 5 rounds are marked too few to judge and listed last.
Every enemy on the other team counts, so one round adds to several matchups.

Each power and item you had is listed with its win rate next to your overall rate on that hero,
highest first. The same 5-round minimum applies. Rounds saved without powers or items are left out
of that section, and the report says how many. Add `--power` and `--item` when you use
`tgc stadium --log` to have them counted.

This shows what went together with winning. It is not proof of the cause, because items are bought
more in rounds that are already going well. The coach doesn't use these win rates to pick powers or
items.

`--enemy` limits the whole report, including the overall rate, and says how many rounds are left. If
you name several heroes, only rounds against all of them at once count. It also works without a
hero: `tgc record --enemy Reaper`.

## Fix a wrongly saved round

```bash
tgc rounds                # your 20 newest rounds, each with its number
tgc rounds Winston --limit 50
tgc rounds --flip 12      # change a win to a loss, or the reverse, and keep the rest
tgc rounds --delete 12    # show the round, then ask before deleting it
```

Plans, quizzes and your record use the corrected rounds straight away. A round keeps its number when
others are deleted. While a match is open in `tgc live`, say "Coach, undo" there instead: the page
remembers its latest round and could save it again.

## Ask Claude Code

The repo includes an MCP server, so Claude Code can use your roster, patch notes and match history
as tools. It needs no API key of its own.

```bash
pip install -e ".[mcp]"
```

Open this folder in Claude Code, approve the `gaming-coach` server from [.mcp.json](.mcp.json), and
ask things like "what changed for my junglers?"

On Windows, Python sits in a different folder, so run this once, then restart Claude Code:

```powershell
setx TGC_VENV_BIN Scripts
```

| Tool | What it does |
|---|---|
| `get_roster` | Lists your saved characters and their roles |
| `update_roster` | Adds or removes characters, and sets their roles |
| `get_patch_notes` | Shows changes to your characters, or one section in full |
| `set_league_style` | Saves your play style quiz answers |
| `suggest_junglers` | Suggests three new junglers, with reasons |
| `plan_stadium_round` | Plans an Overwatch Stadium round for your matchup |
| `log_stadium_round` | Saves how a round went, for later plans |
| `ask_stadium_quiz` | Asks one Stadium question, without giving away the answer |
| `answer_stadium_quiz` | Marks your answer and explains it |
| `dispute_stadium_quiz` | Saves why you disagree with an answer |
| `get_stadium_quiz_results` | Shows your scores and what to go over |
| `get_match_history` | Lists reviewed matches, or returns one saved review in full |

What these tools return becomes part of your Claude conversation. Match history leaves out player
names and Steam IDs.

## Review a match

Use an uncompressed Deadlock `.dem` replay, and your Steam ID or exact in-game name:

```bash
tgc coach path/to/match.dem --player "YourName"
tgc history               # your 20 newest reviewed matches, each with its ID
tgc history --limit 50
tgc history 12345678      # read the saved review of that match again
tgc history last          # the newest one
tgc agents
```

If you reviewed the same match for more than one player, `tgc history MATCH_ID` shows each review
under its character.

### See your progress

```bash
tgc progress                       # your newest 5 reviewed matches against the 5 before them
tgc progress --player 7656119...   # needed if you reviewed matches for more than one player
```

For each kind of mistake, this shows the average per match in both groups and whether it is better,
worse or about the same. "About the same" means the groups differ by fewer than 3 in total, or by
less than a quarter of the higher one. It also shows your current goal, and your wins where the
result is known. With fewer than 10 matches, it shows the averages so far and how many more you
need.

Some replays lack the data for deaths alone or deaths with unspent currency. The saved counts don't
say when that happened, so those two are marked with `†` and only ever say "maybe".

`--player` takes a Steam ID here, because names aren't saved. Leave it out to see the IDs you have.

### Review in order

Review matches in the order you played them, because each one is checked against the goal set by the
one before. History is stored in `~/.team-game-coach/history.db`. Set `TGC_DB` to move it.

### Play on one computer, review on another

Replays are ordinary files, so either computer can review them:

- **On the gaming PC:** set up the project there and pass the replay's path to `tgc coach`.
- **On another computer:** copy the `.dem` file over and pass its new path.

Your roster, goals and history stay on the computer that saved them. Pick one for reviewing, because
goals carry over from match to match. To move everything, copy `history.db` from
`~/.team-game-coach` (`%USERPROFILE%\.team-game-coach` on Windows) while nothing is using it. This
replaces the other computer's data; it doesn't merge the two.

### Notes from Claude (optional)

The findings come from ordinary code and need no API key. To add coaching
notes written by Claude:

```bash
pip install -e ".[llm]"
# Set ANTHROPIC_API_KEY in your shell first
tgc coach path/to/match.dem --player "YourName" --llm
```

This sends your character, match result, goal progress and flagged events. It does not send player
names or Steam IDs. API usage is billed to your key.

## Known limits

- The patch reader depends on each site's headings and lists. If a site changes, it may need a fix.
- The Deadlock adapter has not been checked against a real replay yet. Its tests use hand-written
  rows that follow the parser's documented columns.
- The thresholds in `core/analysis.py` are starting guesses, not benchmarks. A flagged death is
  something to rewatch, not proof of a mistake.
- Champion picks show how a jungler plays, not how strong it is this patch. Only 15 have a source
  for whether they gank or farm, and some of those guides are from 2024. The rest score neutral.
- Stadium advice is reasoning about each matchup, not measured win rates. Costs and effects are kept
  by hand, so a new patch can make them wrong until the data file is updated.
- Your results stay empty for League until match import exists.
- Only standard 6v6 Deadlock matches are supported.

## Develop

```bash
pytest
ruff check .
```

See [docs/architecture.md](docs/architecture.md) for the design and the data rules for each game.
