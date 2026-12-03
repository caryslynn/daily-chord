"""Relevance scoring and the accuracy & bias check.

These are transparent rules of thumb, not fact-checking. They tell a reader *how much
to trust a card and why*, so they know when to click through and read critically.
"""
import re

from .config import (RELEVANCE_BOTH_BONUS, RELEVANCE_COMPANY_POINTS, RELEVANCE_COVERAGE_POINTS, RELEVANCE_FOCUS,
                     RELEVANCE_SEARCH_POINTS, RELEVANCE_SOURCE_POINTS, SOURCE_PROFILES)

_FOCUS_RX = {name: (pts, re.compile(rx, re.IGNORECASE)) for name, (pts, rx) in RELEVANCE_FOCUS.items()}

UNKNOWN_PROFILE = ("newsroom", None, "No profile on file for this source.")

HYPE_RX = re.compile(
    r"\b(shocking|massive|huge|slams?|destroys?|insane|game[- ]?changer|revolutionary|unprecedented|"
    r"nightmare|apocalyp\w*|chaos|panic|bombshell|explosive|crush(es|ing)?|terrifying|stunning|"
    r"you won'?t believe|everything you need)\b|!", re.IGNORECASE)
SPECULATIVE_RX = re.compile(
    r"\b(reportedly|allegedly|alleged|rumou?r\w*|unconfirmed|sources (say|said|claim)|is said to|"
    r"claims?|purported\w*|speculat\w*)\b", re.IGNORECASE)


def profile(source: str) -> tuple:
    return SOURCE_PROFILES.get(source, UNKNOWN_PROFILE)


def independent_sources(sources: list[str]) -> list[str]:
    """Outlets that count as independent confirmation (aggregators just link to others)."""
    return [s for s in sources if profile(s)[0] != "aggregator"]


def relevance(story: dict, q: str = "") -> int:
    text = " ".join(f"{a['title']} {a['summary'] or ''}" for a in story["members"])
    hits = {name for name, (_, rx) in _FOCUS_RX.items() if rx.search(text)}
    score = sum(_FOCUS_RX[name][0] for name in hits)
    if {"AI", "Security"} <= hits:
        score += RELEVANCE_BOTH_BONUS
    first, extra, cap = RELEVANCE_COMPANY_POINTS
    if story["companies"]:
        score += min(cap, first + extra * (len(story["companies"]) - 1))
    score += max((RELEVANCE_SOURCE_POINTS.get(profile(s)[0], 0) for s in story["sources"]), default=0)
    per, cap = RELEVANCE_COVERAGE_POINTS
    score += min(cap, per * max(0, len(independent_sources(story["sources"])) - 1))
    if q and any(q.lower() in a["title"].lower() for a in story["members"]):
        score += RELEVANCE_SEARCH_POINTS
    return min(100, score)


def _short(source: str) -> str:
    return {"CISA KEV": "CISA", "CISA Advisories": "CISA", "Unit 42 (Palo Alto)": "Unit 42",
            "The Register Security": "The Register"}.get(source, source)


def assess(story: dict) -> dict:
    """The card's trust badge plus a plain-English take, shown on the card face.

    Returns {"level", "label", "line", "sources", "caveats"}:
      line     - one or two short sentences a person would actually say
      sources  - [(source, note)] for the expanded view
      caveats  - any extra flags that didn't fit in the line
    """
    sources = story["sources"]
    independent = independent_sources(sources)
    types = {profile(s)[0] for s in sources}
    titles = " ".join(a["title"] for a in story["members"])
    official = "gov" in types
    corroborated = len(independent) >= 2

    # Red flags, most important first: (is_serious, sentence)
    flags: list[tuple[bool, str]] = []
    # Only flag self-interest when the company is the main voice; once independent
    # outlets confirm the story, a company blog joining in isn't a warning sign.
    for s in ([] if corroborated else sources):
        kind, company, _ = profile(s)
        if kind == "vendor" and company and company in story["companies"]:
            flags.append((True, f"Heads up: this is {company} talking about {company}, so expect it to lean positive."))
            break
    if m := SPECULATIVE_RX.search(f"{titles} {story['summary'] or ''}"):
        flags.append((True, f"Parts of this aren't confirmed yet (it says “{m.group(0).lower()}”)."))
    if HYPE_RX.search(titles):
        flags.append((True, "The headline is a bit dramatic, so the details may be less alarming than it sounds."))
    if story["title"].rstrip().endswith("?"):
        flags.append((False, "The headline is a question, which usually means opinion more than fact."))
    research = next((s for s in sources if profile(s)[0] == "research"), None)
    if research and not official:
        flags.append((False, f"This comes from {_short(research)}'s own researchers. Usually solid, though they also sell protection against it."))
    if story.get("caution"):
        flags.append((True, story["caution"]))

    # How well-supported is it?
    if official:
        support = "Straight from CISA, so this one's solid."
    elif corroborated:
        names = [_short(s) for s in independent]
        who = f"{names[0]} and {names[1]}" if len(names) == 2 else f"{len(names)} different outlets"
        support = f"{who} both reported this independently, so it's likely accurate." if len(names) == 2 \
            else f"{who} reported this independently, so it's likely accurate."
    elif independent:
        support = f"Only {_short(independent[0])} has this so far, so details could still change."
    else:
        support = "This came through Hacker News, so check the actual article before repeating it."

    serious = any(is_serious for is_serious, _ in flags)
    if serious:
        level, label = "caution", "⚠ Read critically"
        line = flags[0][1]
    else:
        level, label = ("strong", "✓ Official source") if official else \
                       ("strong", "✓ Confirmed") if corroborated else ("ok", "◐ One source")
        line = support + (f" {flags[0][1]}" if flags else "")
    caveats = [text for _, text in flags if text not in line]
    if serious:
        caveats.append(support)

    return {"level": level, "label": label, "line": line,
            "sources": [(s, profile(s)[2]) for s in sources], "caveats": caveats}
