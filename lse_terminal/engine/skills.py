"""Skills: playbooks the person, or an agent on their word, saves once and runs again by name.

A skill is one text file in the person's workspace, `skills/<name>/SKILL.md`: two lines of front matter (its name and
one sentence saying when to use it) and then the steps, in the person's own words or the agent's. It is the same
shape Claude Code and OpenBB's servers use, so a skill written for one reads in the other.

Who uses it:
- the person, from the chat's "/" menu or by typing `/name`: the page sends that one turn with the skill's steps in
  front of it (the way a mode's brief rides with a turn), so it works with every agent, tools or none;
- an agent, by itself, when a request matches a skill: `list_skills` names them, `read_skill` gives the steps;
- an agent, to keep what it has just worked out: `save_skill` writes the file. It goes through the workspace's own
  write (the same Allow/Deny card as any file an agent writes there), and the page says a skill was saved.

Nothing here runs code. A skill is words an agent reads; what the agent then does is held by the rules its tools
already have (the approvals of a write, of a run, of a vendor's charge).

Failure handling: a name that is not a skill's is refused in a sentence that lists the ones there are; a file that has
lost its front matter is still listed, under its folder's name, with its first line as the description; a skill
larger than MAX_CHARS is refused when saved and cut, with a line saying so, when read.
Verify: tests/test_skills.py.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

FOLDER = "skills"
FILE = "SKILL.md"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,39}")
MAX_CHARS = 12_000          # one skill's steps; it travels in front of a turn
MAX_DESCRIPTION = 200
MAX_SKILLS = 200
SEEDED = ".starters"        # the starters this workspace was given once: one deleted since does not come back
# How a model on LSE credits should take a skill, said in its front matter (`task`, `depth`): the hosted assistant's
# own kinds of work and their depths. Without them a request to test an idea is taken as a commission to build a
# strategy in stages: /backtest-idea ran past twenty minutes on 2026-12-09. Other agents do not read them.
TASKS = {"chat", "backtest", "review", "improve", "convert", "research"}
DEPTHS = {"quick", "full", "screen"}
# A starter as an earlier build wrote it (the sha256 of its file): a copy the person has not changed is brought up
# to the present text; one they have changed is theirs and is left.
SUPERSEDED = {"backtest-idea": {"d4fcce4970606ccbf0d5bf8f79251f7b136e14143ac31b256967dafa64a21c0a"}}

# What a new workspace starts with, so that the menu is not empty and each shows what a skill is for. Each names
# only tools the Terminal's agents have; an agent without one of them says so and goes on.
STARTERS = {
    "market-brief": (
        "A morning brief for one instrument: where it is, what moved it, what is due today.",
        """# Market brief

The person names an instrument (if not, use the one on their chart).

1. Find its exact symbol and market with `lse_data` (tool `search_instruments`).
2. Read the last 30 daily candles and the last two days of hourly candles (`lse_data`, tool `get_candles`).
   Work out: last close, change on the day and on the week in per cent, the 30-day high and low, and where
   today's range sits against the average daily range.
3. Read today's and tomorrow's releases for the instrument's country or currencies
   (`lse_data`, tool `get_economic_calendar`). Keep only those that matter to this instrument.
4. If you can search the web, find the one or two headlines that explain the last session's move. Give each
   source's name. If you cannot search, say so in one line and go on.
5. Answer in this shape, nothing else:
   - **Now:** price, day and week change, where it sits in its 30-day range.
   - **Why:** what moved it, with the source.
   - **Due:** the releases to watch, each with its time in UTC, the previous value and the consensus.
   - **Levels:** the 30-day high and low and yesterday's high and low.
   Every figure comes from a tool's answer. If a tool refused, say what it refused and why, in its own words.
"""),
    "earnings-preview": (
        "Before a company reports: what it does, its last eight reports against estimates, the trend in its "
        "figures, what insiders did and how the share moved after past reports.",
        """# Earnings preview

The person names a company or a ticker.

1. `lse_data` tool `get_company`: what it does, sector, market value. Two lines.
2. `lse_data` tool `get_earnings` for the symbol: the next report date, and the last eight reports. For each:
   earnings per share estimated and actual, revenue estimated and actual, the surprise in per cent.
3. `lse_data` tool `get_financial_reports` (statement `income`, period `quarter`, the last eight): revenue,
   operating income and net income by quarter; say the trend in one sentence with the numbers.
4. `lse_data` tool `get_insider_trades` for the last six months: net bought or sold, and by whom.
5. `lse_data` tool `get_candles`, daily, covering the last eight report dates: the share's close-to-close move
   on the session after each report. Give the average size of the move and how often it rose.
6. Answer as a table of the eight reports (date, EPS estimate, EPS actual, surprise, next-day move) and then
   five lines: what the market expects this time, the trend, the insiders, the usual move, and what would
   surprise. Do not forecast the result. Say which figures, if any, a tool could not give.
"""),
    "backtest-idea": (
        "Turn a trading idea in words into one tested strategy: the rule, a backtest with costs, and an honest "
        "read of it.",
        """# Backtest an idea

The person describes an idea in words and names a market (if not, use the one on their chart).

This is ONE test of the rule as they said it. Do not build it up in stages and do not try filters, stops,
sizing or other timeframes unless they ask for that afterwards.

1. Say the idea back in one sentence as a rule: when it enters, when it leaves, which way.
2. Test that rule once, with costs, on hourly bars over the last two years unless the idea needs another
   bar, using the backtesting tools you have:
   - with run_backtest: check the data is in the library (list_datasets), download it with import_lse_data
     if it is not and say what was saved, write the strategy as plain Python (`df` is in scope, leave a
     list `trades`, read tunable numbers from `params`, decide each bar only from bars before it), save it
     with write_workspace_file under strategies/, and run it; with at least 30 trades also run
     run_walkforward over the tunable numbers;
   - with your own backtester: one file and one run of the rule, in-sample and out-of-sample.
3. Report: trades, win rate, net profit after costs, profit factor, maximum drawdown, the out-of-sample
   figures beside the in-sample ones, and the same period simply held.
4. End with three lines: whether the idea beat holding after costs, what the result depends on most, and
   the one thing most likely to make it fail live. Fewer than 30 trades: say the sample is too small to
   conclude anything. Then ask whether to build it up.
""", {"task": "backtest", "depth": "quick"}),
}


def folder(workspace: Path) -> Path:
    return Path(workspace) / FOLDER


def text_of(name: str, description: str, steps: str, hints: dict | None = None) -> str:
    """A skill's file, from its parts."""
    more = "".join(f"{key}: {value}\n" for key, value in (hints or {}).items())
    return f"---\nname: {name}\ndescription: {description}\n{more}---\n\n{steps.strip()}\n"


def name_of(rel: str) -> str:
    """The skill a workspace path is the file of (`skills/<name>/SKILL.md`), or empty."""
    parts = str(rel or "").replace("\\", "/").strip("/").split("/")
    return parts[1] if len(parts) == 3 and parts[0] == FOLDER and parts[2] == FILE and NAME.fullmatch(parts[1]) else ""


def clean_name(raw) -> str:
    """A name as it is kept: lower case, words joined by hyphens. Empty when nothing of it can be kept."""
    name = re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")[:40].strip("-")
    return name if NAME.fullmatch(name) else ""


def parse(text: str, fallback: str) -> dict:
    """Name, description and steps of a skill's file. Front matter that is missing or broken costs nothing but the
    description: the file's first line of words stands in for it."""
    name, description, steps = fallback, "", text
    task = depth = ""
    if text.startswith("---"):
        head, sep, rest = text[3:].partition("\n---")
        if sep:
            steps = rest.lstrip("-").lstrip("\n")
            for line in head.splitlines():
                key, colon, value = line.partition(":")
                if not colon:
                    continue
                value = value.strip().strip("\"'")
                if key.strip() == "description":
                    description = value
                elif key.strip() == "task" and value.lower() in TASKS:
                    task = value.lower()
                elif key.strip() == "depth" and value.lower() in DEPTHS:
                    depth = value.lower()
    if not description:
        description = next((line.lstrip("# ").strip() for line in steps.splitlines() if line.strip()), "")
    return {"name": name, "description": " ".join(description.split())[:MAX_DESCRIPTION], "steps": steps.strip(),
            **({"task": task} if task else {}), **({"depth": depth} if depth and task == "backtest" else {})}


def seed(workspace: Path, read=None) -> None:
    """Give a workspace the starter skills it has not been given before."""
    root = folder(workspace)
    marker = root / SEEDED
    try:
        given = set(marker.read_text(encoding="utf-8").split()) if marker.is_file() else set()
        for name, old in SUPERSEDED.items():
            path = root / name / FILE
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() in old:
                path.write_text(text_of(name, *STARTERS[name]), encoding="utf-8")
        new = [name for name in STARTERS if name not in given]
        if not new:
            return
        root.mkdir(parents=True, exist_ok=True)
        for name in new:
            path = root / name / FILE
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text_of(name, *STARTERS[name]), encoding="utf-8")
        marker.write_text("\n".join(sorted(given | set(new))) + "\n", encoding="utf-8")
    except OSError:
        pass        # a workspace that cannot be written still lists what it holds


def listing(workspace: Path, read=None, *, steps=False) -> list[dict]:
    """Every skill in the workspace, by name. `read` is the engine's text reader (a file an older build wrote in the
    machine's own encoding still reads)."""
    seed(workspace)
    read = read or (lambda path: Path(path).read_text(encoding="utf-8"))
    found = []
    root = folder(workspace)
    if not root.is_dir():
        return found
    for path in sorted(root.glob(f"*/{FILE}")):
        name = path.parent.name
        if not NAME.fullmatch(name) or len(found) >= MAX_SKILLS:
            continue
        try:
            skill = parse(read(path)[:MAX_CHARS * 2], name)
        except (OSError, UnicodeError):
            continue
        skill["path"] = f"{FOLDER}/{name}/{FILE}"
        if not steps:
            skill.pop("steps")
        found.append(skill)
    return found


def unlisted(workspace: Path) -> list[dict]:
    """A skill's file whose folder cannot be a skill's name (made by hand in WORKSPACE), with why, so
    the Toolbox shows it to be mended instead of passing over it in silence."""
    root = folder(workspace)
    if not root.is_dir():
        return []
    found = []
    for path in sorted(root.glob(f"*/{FILE}")):
        name = path.parent.name
        if NAME.fullmatch(name):
            continue
        why = (f"its folder's name is {len(name)} characters; a skill's name may be 40 at most" if len(name) > 40 else
               "its folder's name may hold only lower-case letters, digits and hyphens, at least two")
        found.append({"name": name, "path": f"{FOLDER}/{name}/{FILE}",
                      "problem": f"It is not listed: {why}. Rename the folder in WORKSPACE."})
    return found[:MAX_SKILLS]


def lines(workspace: Path, read=None) -> str:
    """What `list_skills` answers."""
    found = listing(workspace, read)
    if not found:
        return "No skills are saved yet. save_skill keeps one."
    return "\n".join(f"/{s['name']}: {s['description']}" for s in found) + (
        "\n\nread_skill(name) gives a skill's steps. The person runs one by typing /name in the chat.")


class NoSkill(LookupError):
    pass


def reading(workspace: Path, raw_name, read=None) -> str:
    """What `read_skill` answers: the steps, said as steps to carry out now."""
    name = clean_name(str(raw_name or "").lstrip("/"))
    found = {s["name"]: s for s in listing(workspace, read, steps=True)}
    if name not in found:
        have = ", ".join("/" + n for n in found) or "none yet"
        raise NoSkill(f"There is no skill named {str(raw_name)[:60]!r}. The skills are: {have}.")
    skill = found[name]
    steps = skill["steps"]
    cut = ""
    if len(steps) > MAX_CHARS:
        steps, cut = steps[:MAX_CHARS], "\n\n[The rest of this skill is not shown: it is longer than a skill may be.]"
    return (f"Skill /{name}: {skill['description']}\nCarry out these steps now, in order, with the tools you have. "
            f"If a step cannot be done, say which and why, and go on.\n\n{steps}{cut}")


def saving(raw_name, description, steps) -> tuple[str, str, str]:
    """A skill to save, checked: its name, the workspace path it goes to, and its file's text. ValueError says, in a
    sentence for the agent, what is wrong with it."""
    name = clean_name(raw_name)
    # A name too long is refused with its limit in the sentence, never cut short in silence
    whole = re.sub(r"[^a-z0-9]+", "-", str(raw_name or "").strip().lower()).strip("-")
    if len(whole) > 40:
        raise ValueError(f"A skill's name may be 40 characters at most; {whole!r} is {len(whole)}. Choose a shorter "
                         "name, such as " + (whole[:40].rsplit("-", 1)[0] if "-" in whole[:40] else whole[:24]) + ".")
    if not name:
        raise ValueError("A skill needs a name of 2 to 40 letters, digits and hyphens, such as earnings-preview.")
    description = " ".join(str(description or "").split())
    if len(description) < 8:
        raise ValueError("A skill needs a description: one sentence saying when to use it.")
    steps = str(steps or "").strip()
    if len(steps) < 40:
        raise ValueError("A skill needs its steps: what to do, in order, and what the answer should hold.")
    if len(steps) > MAX_CHARS:
        raise ValueError(f"A skill's steps may be {MAX_CHARS:,} characters at most; these are {len(steps):,}. Shorten them.")
    return name, f"{FOLDER}/{name}/{FILE}", text_of(name, description[:MAX_DESCRIPTION], steps)


def remove(workspace: Path, raw_name) -> str:
    """Delete a skill's file and its folder if that leaves it empty. Returns the name removed."""
    name = clean_name(str(raw_name or "").lstrip("/"))
    path = folder(workspace) / name / FILE
    if not name or not path.is_file():
        raise NoSkill(f"There is no skill named {str(raw_name)[:60]!r}.")
    path.unlink()
    try:
        path.parent.rmdir()
    except OSError:
        pass
    return name
