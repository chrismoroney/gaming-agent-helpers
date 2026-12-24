# gaming-agent-helpers

Coaching agents for team games. They work on **finished** matches, not live ones: no autoplay, no
overlays, and no reading game memory.

| Agent | Status | What it does |
|---|---|---|
| Post-match coach | Working (Deadlock) | Finds recurring mistakes and sets one goal for the next match |
| Patch impact | Working (League, Valorant, Overwatch, Deadlock) | Shows what a patch changes, starting with your characters |
| VOD review | Planned | Finds moments to rewatch in your own recordings |
| Draft coach | Planned | Drills hero pool, synergies and win conditions between games |
| Matchup tutor | Planned | Quizzes you on abilities and your hardest matchups |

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
tgc roster add league "Lee Sin" "Nunu & Willump"
tgc patch league
tgc patch deadlock --last 3
tgc patch all
```

This downloads the official notes and shows the changes to your characters, then an outline of the
rest. It needs no API key. With `--llm`, Claude writes the summary instead, including whether each
change is a buff or a nerf. That sends the public notes and your character list.

## Ask Claude Code

The repo includes an MCP server, so Claude Code can use your roster, patch notes and match history
as tools. It needs no API key of its own.

```bash
pip install -e ".[mcp]"
```

Open this folder in Claude Code, approve the `gaming-coach` server from [.mcp.json](.mcp.json), and
ask things like "what changed for my junglers?" On Windows, change the command in that file to
`.venv/Scripts/python.exe`.

| Tool | What it does |
|---|---|
| `get_roster` | Lists your saved characters |
| `update_roster` | Adds or removes characters |
| `get_patch_notes` | Shows changes to your characters, or one section in full |
| `get_match_history` | Lists reviewed matches, with full reports if asked |

What these tools return becomes part of your Claude conversation. Match history leaves out player
names and Steam IDs.

## Review a match

Use an uncompressed Deadlock `.dem` replay, and your Steam ID or exact in-game name:

```bash
tgc coach path/to/match.dem --player "YourName"
tgc history
tgc agents
```

Review matches in the order you played them, because each one is checked against the goal set by the
one before. History is stored in `~/.team-game-coach/history.db`. Set `TGC_DB` to move it.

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
- Only standard 6v6 Deadlock matches are supported.

## Develop

```bash
pytest
ruff check .
```

See [docs/architecture.md](docs/architecture.md) for the design and the data rules for each game.
