# Architecture

```text
replay -> adapter -> Match -> analysis (plain code) -> agent -> report
                                                        |  \
                                                     memory  LLM (optional)
```

- **`adapters/`** turn one game's data into `core.models.Match`. Nothing else knows about file formats.
- **`core/analysis.py`** finds patterns with plain code. The LLM explains findings and never creates them.
- **`core/memory.py`** keeps reviewed matches and one focus goal per game. It also stores
  your roster, with one optional role per character from `core/roles.py`.
- **`agents/`** can use `core` and `adapters`, but not each other. A test enforces this.

`None` in a `Match` means the source didn't record a value. Rules skip it, and a goal is not marked
as met when the data to check it is missing.

## MCP server

`mcp_server.py` is a second front end beside `cli.py`, using the same agents and database. Its tools
return facts and leave the explaining to the Claude session that calls them, so it never uses
`core/llm.py`. Expected failures raise `ToolError`, which passes the message to Claude.

## Patch notes

`adapters/patch_notes.py` downloads the official pages and `core/patches.py` turns them into lines
that keep their headings (`Champions > Lee Sin > Q > Cooldown: ...`). It reads headings and lists
rather than CSS classes, so small site redesigns shouldn't break it.

| Game | Source |
|---|---|
| League, Valorant | Newest links on the official patch notes page |
| Overwatch | Official patch notes page, split by dated heading |
| Deadlock | Steam news feed, skipping event posts |

## Champion data

`core/champions.py` scores junglers from two files in `src/team_game_coach/reference/`:

| File | Source | Updating |
|---|---|---|
| `league_champions.json` | Riot's game client data, through CommunityDragon | `python -m team_game_coach.adapters.league_champions`, then read the diff |
| `league_jungle_styles.json` | Guides, with a source per champion | By hand. Leave a champion out if no source says |

Which basic abilities have crowd control or a dash is read from the ability text. Mistakes go in
`CORRECTIONS` with a reason.

## Live page

`live.py` is a third front end, for talking during a match. `core/stadium_talk.py` turns loose speech
into changes to a `Match` using plain rules, so it answers at once with no API key. `live.html` does
the listening and speaking through the browser. When a hero is misheard, add what the page showed to
`SOUNDS_LIKE`. The server only accepts requests from the computer it runs on.

## Stadium data

`core/stadium.py` plans from `reference/overwatch_stadium.json`, which is kept by hand:

| Part | Holds |
|---|---|
| `items`, `heroes` | Cost, a short description, and tags for the needs each option covers, from 0 to 1 |
| `opponents` | What each enemy threatens, how easy they are to kill, how much they heal, and a tip for tanks (`note`) and for everyone else (`note_back`) |
| `combos` | What changes when two enemies are together |

Costs and effects are facts to check against each patch. Tags and threats are judgement, so change
them when real rounds disagree. After a patch, read its "Stadium Updates", edit the file and move
`checked` forward. To add a hero, add its styles and powers under `heroes`, its items, and an entry
under `opponents`. List the way it is mostly played first. A test fails if a style is never chosen.

Community wiki pages can be vandalized, so check anything surprising against the page's history.

## Quiz

`core/stadium_quiz.py` builds each question from the planner and the data file, so a patch update
reaches the quiz too. It only asks when the right answer is well ahead of the wrong ones by the
planner's own scoring. Wrong answers for "how do you play into X" come from `mistakes` under
`opponents`: write two that are clearly wrong for every role.

`agents/matchup_tutor.py` chooses what to ask and saves every question with its answer. Read
`tgc quiz --results` for disputed answers when deciding which tags or threats to change.

## Add a rule

1. Add its title, advice and weight to `RULES`, and its check to `analyze`.
2. If it needs optional data, add it to `measurable`.
3. Add a case to `evals/cases` with the counts you expect.

## Data access by game

Checked December 2026. Read the current policy before building an adapter.

| Game | Source | Notes |
|---|---|---|
| Deadlock | Local replays through [Boon](https://github.com/pnxenopoulos/boon) | Community parser, not an official Valve tool |
| League of Legends | [Riot API](https://support-developer.riotgames.com/hc/en-us/articles/22698698001939-League-of-Legends) | Personal keys exist. No enemy cooldown tracking |
| Valorant | Your own recordings or notes | [Riot](https://developer.riotgames.com/docs/valorant) offers no personal keys and doesn't approve personal-use apps |
| Overwatch | Your own recordings or notes | No official stats API found |
