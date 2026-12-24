"""Invented patch notes that copy each site's heading and list structure, as of December 2026."""

from html import escape

import pytest

from team_game_coach.adapters import AdapterError, patch_notes
from team_game_coach.agents.patch_impact import brief
from team_game_coach.cli import main
from team_game_coach.core.memory import Memory
from team_game_coach.core.patches import mentions

LEAGUE = """<nav><ul><li>Lee Sin nav junk</li></ul></nav><p>Menu</p>
<h1>League Patch 1.2 Notes</h1>
<h2>Champions</h2><h3><a>Lee Sin</a></h3><blockquote>Some context.</blockquote>
<h4>Q - Kick</h4><ul><li><strong>Cooldown</strong>: 10 ⇒ 8</li></ul>
<h3>Kai’Sa</h3><h4>Base Stats</h4><ul><li>Health: 1 ⇒ 2</li></ul>
<h2>Upcoming Skins &amp; Chromas</h2><ul><li>Sparkly Lee Sin</li></ul>
<h2>Related Articles</h2><p>Lee Sin story</p>"""

VALORANT = """<h1>VALORANT Patch Notes 1.2</h1><h1><strong>ALL PLATFORMS</strong></h1>
<h2>AGENTS UPDATES</h2><ul><li><p>Raze</p><ul><li><strong>Blast Pack</strong>
<ul><li>Damage 1 &gt;&gt;&gt; 2</li></ul></li></ul></li>
<li>Omen<ul><li>Effects now fade sooner</li></ul></li></ul>"""

OVERWATCH = """<h1>Patch Notes</h1>
<h3>Retail Patch Notes – December 18, 2026</h3>
<h4>6v6 Hero Updates</h4><h4>Tank</h4><h5>D.Va</h5><div>Cannons</div><ul><li>Damage up</li></ul>
<h4>5v5 Hero Updates</h4><h4>Tank</h4><h5>D.Va</h5><div>Cannons</div><ul><li>Damage down</li></ul>
<h4>Maps</h4><p>One map is back.</p>
<div><blz-button href="#patch">Top of post<blz-icon></blz-icon></blz-button></div>
<div><div>December 8, 2026</div></div>
<h3>Retail Patch Notes – December 8, 2026</h3><h4>Bug fixes</h4><ul><li>Fixed it</li></ul>"""


def deadlock_feed():
    def item(title, body):
        return f"<item><title>{title}</title><link>https://x/{len(title)}</link>" + (
            f"<description>{escape(body)}</description></item>"
        )

    return (
        "<rss><channel>"
        + item("Holiday Greetings", "<p>Haze says hi</p>")
        + item(
            " Minor Update - 11-30-2026",
            '<div class="bb_h3">Heroes</div><p class="bb_paragraph">- Haze: Dagger damage 1 to 2'
            "<br>- Kelvin: Slower</p><p><b>[ Items ]</b></p><p>- Boots: Cheaper</p>",
        )
        + item("Update - 11-01-2026", "<p>- Haze: Old change</p>")
        + "</channel></rss>"
    )


def site(url):
    listing = '<a href="/en-us/news/tags/patch-notes">All</a>'
    pages = {
        patch_notes.LISTINGS["league"]: listing
        + '<a href="/en-us/news/game-updates/league-of-legends-patch-1-2-notes">New</a>'
        + '<a href="/en-us/news/game-updates/league-of-legends-patch-1-1-notes">Old</a>',
        patch_notes.LISTINGS["valorant"]: listing
        + '<a href="https://playvalorant.com/en-us/news/game-updates/valorant-patch-notes-1-2">',
        "https://www.leagueoflegends.com/en-us/news/game-updates/"
        "league-of-legends-patch-1-2-notes": LEAGUE,
        "https://playvalorant.com/en-us/news/game-updates/valorant-patch-notes-1-2": VALORANT,
        patch_notes.OVERWATCH: OVERWATCH,
        patch_notes.DEADLOCK: deadlock_feed(),
    }
    return pages[url]


def newest(game):
    [patch] = patch_notes.latest(game, get=site)
    return patch


def test_league():
    report = brief(newest("league"), ["lee sin", "Kai'Sa", "Lillia"])
    assert report.startswith("# League Patch 1.2 Notes")
    assert "Champions › Q - Kick › Cooldown: 10 ⇒ 8" in report
    assert "Champions › Base Stats › Health: 1 ⇒ 2" in report
    assert "No direct changes: Lillia" in report
    assert "Sparkly" not in report and "junk" not in report and "story" not in report


def test_valorant_nested_bullets():
    report = brief(newest("valorant"), ["Raze", "Fade"])
    assert "AGENTS UPDATES › Blast Pack › Damage 1 >>> 2" in report
    assert "No direct changes: Fade" in report  # "now fade" is a verb


def test_overwatch_keeps_modes_and_patches_apart():
    report = brief(newest("overwatch"), ["DVa"])
    assert "6v6 Hero Updates › Tank › Cannons › Damage up" in report
    assert "5v5 Hero Updates › Tank › Cannons › Damage down" in report
    assert "**Maps**" in report
    assert "Fixed it" not in report
    texts = [line.text for line in newest("overwatch").lines]
    assert "Top of post" not in texts and "December 8, 2026" not in texts
    assert len(patch_notes.latest("overwatch", 5, site)) == 2


def test_overwatch_labels_changes_shared_by_both_modes():
    note = "<p>Note: Changes which apply to both 5v5 and 6v6 are italicized.</p>"
    changes = (
        "<h4>Tank</h4><h5>D.Va</h5><ul>\n<li><em>Cooldown up.</em></li>\n"
        "<li>Damage <em>slightly</em> up.</li><li>Health up.</li></ul>"
    )
    page = (
        f"<h3>Notes – December 18, 2026</h3><h4>5v5 Hero Updates</h4>{note}{changes}"
        f"<h3>Notes – December 8, 2026</h3><h4>5v5 Hero Updates</h4>{changes}"
    )
    new, old = patch_notes.latest("overwatch", 2, lambda url: page)
    plain = ["Cooldown up.", "Damage slightly up.", "Health up."]
    assert [line.text for line in new.lines[1:]] == [
        "Cooldown up. (applies to both 5v5 and 6v6)",
        *plain[1:],
    ]
    assert [line.text for line in old.lines] == plain  # no note, so italics are just emphasis


def test_deadlock_skips_event_posts():
    patch = newest("deadlock")
    assert patch.title == "Minor Update - 11-30-2026"
    report = brief(patch, ["Haze"])
    assert "Heroes › Haze: Dagger damage 1 to 2" in report
    assert "**Items** (1 line): Boots" in report


def test_changed_layout_is_an_error():
    with pytest.raises(AdapterError, match="layout"):
        patch_notes.latest("overwatch", get=lambda url: "<html></html>")


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("Nunu", "Nunu & Willump", True),
        ("Torbjorn", "Torbjörn", True),
        ("Vi", "Viego", False),
        ("Omen", "including Omen's From the Shadows", True),
        ("Lee Sin", "Lee Sin’s Q", True),
        ("Kai'Sa", "Kai'Sa's Q", True),
        ("", "anything", False),
    ],
)
def test_names(name, text, expected):
    assert mentions(name, text) is expected


def test_llm_prompt_has_notes_and_characters():
    class Fake:
        def complete(self, system, prompt):
            self.prompt = prompt
            return "Buffed."

    fake = Fake()
    assert brief(newest("league"), ["Lee Sin"], fake).endswith("Buffed.")
    assert "Champions > Lee Sin > Q - Kick > Cooldown: 10 ⇒ 8" in fake.prompt


def test_cli_roster_and_partial_failure(tmp_path, capsys, monkeypatch):
    db = ["--db", str(tmp_path / "h.db")]
    assert main([*db, "roster", "add", "league", "Lee Sin", "Nunu"]) == 0
    assert main([*db, "roster", "add", "league", "lee sin"]) == 0
    assert main([*db, "roster", "remove", "league", "NUNU"]) == 0
    memory = Memory(db[1])
    assert memory.characters("league") == ["Lee Sin"]
    memory.close()

    real = patch_notes.latest

    def latest(game, count):
        if game == "valorant":
            raise AdapterError("site down")
        return real(game, count, site)

    monkeypatch.setattr(patch_notes, "latest", latest)
    capsys.readouterr()
    assert main([*db, "patch", "all"]) == 1
    output = capsys.readouterr()
    assert "Q - Kick" in output.out and "Minor Update" in output.out
    assert "valorant: site down" in output.err
