"""The "AI demand" tab: what security products the big AI companies may be shopping for,
inferred from what's in the news. Signals, not purchase data.

For each product area we score the matching stories: more important stories count more,
and stories that involve a big AI company count extra. The strongest few stories matter most,
so one government directive outweighs dozens of routine malware write-ups. Trends compare
each area's SHARE of this week's news with last week's (feeds and volume change over time).
"""
import re
from datetime import datetime, timedelta, timezone

from .config import AI_LEADERS, DEMAND_AREAS

# How much a story counts toward a product area: importance x how AI-related it is.
AI_COMPANY_WEIGHT = 2.0   # involves a big AI company
AI_TOPIC_WEIGHT = 1.3     # about AI, but no big AI company named
OTHER_WEIGHT = 0.5        # general security news still hints at demand, just less
TOP_N = 5                 # the strongest 5 stories count fully...
REST_SHARE = 0.2          # ...the rest count a little, so volume alone can't win
TREND_MIN_DAYS = 13
SPIKE_HOURS = 48          # "breaking": this area's share of the last 48h of news...
SPIKE_RATIO = 2.0         # ...is at least 2x its share of the last 2 weeks
SPIKE_MIN_OUTLETS = 3     # ...backed by must-know stories from at least 3 outlets combined       # need ~2 weeks of history before "up/down vs last week" means anything
_AI_RX = re.compile(r"\b(AI|LLMs?|GenAI|chatbots?|agentic|AI agents?|machine learning|models?|ChatGPT|Gemini|Claude|Copilot)\b")


def _text(story) -> str:
    return " ".join(f"{a['title']} {a.get('summary') or ''}" for a in story["members"])


def demand(stories: list[dict], breaking: list[dict] | None = None) -> tuple[list[dict], bool]:
    """Returns (areas sorted hottest first, whether week-over-week trends are meaningful)."""
    now = datetime.now(timezone.utc)
    oldest = min((a["published"] for s in stories for a in s["members"]), default=now.isoformat())
    has_trend = now - datetime.fromisoformat(oldest) >= timedelta(days=TREND_MIN_DAYS)
    week, fortnight = (now - timedelta(days=7)).isoformat(), (now - timedelta(days=14)).isoformat()
    def weight(s):
        ai = any(c in AI_LEADERS for c in s["companies"])
        return s["importance"] * (AI_COMPANY_WEIGHT if ai else AI_TOPIC_WEIGHT if _AI_RX.search(_text(s)) else OTHER_WEIGHT)

    def score(ws):
        ws = sorted(ws, reverse=True)
        return sum(ws[:TOP_N]) + REST_SHARE * sum(ws[TOP_N:])

    recent = [s for s in stories if s["published"] >= fortnight]
    w = {id(s): weight(s) for s in recent}
    total_this = sum(w[id(s)] for s in recent if s["published"] >= week) or 1
    total_last = sum(w[id(s)] for s in recent if s["published"] < week) or 1
    spike_cut = (now - timedelta(hours=SPIKE_HOURS)).isoformat()
    total_spike = sum(w[id(s)] for s in recent if s["published"] >= spike_cut) or 1
    total_all = sum(w.values()) or 1
    breaking_ids = {id(b) for b in (breaking or [])}

    areas = []
    for name, (icon, rx, why, products) in DEMAND_AREAS.items():
        pattern = re.compile(rx, re.IGNORECASE)
        matched = [s for s in recent if pattern.search(_text(s))]
        hits = [s for s in matched if s["published"] >= week]
        prev = [s for s in matched if s["published"] < week]
        leaders: dict[str, int] = {}
        for s in hits:
            for c in s["companies"]:
                if c in AI_LEADERS:
                    leaders[c] = leaders.get(c, 0) + 1
        hits.sort(key=lambda s: (w[id(s)], s["relevance"], s["published"]), reverse=True)
        share_this = sum(w[id(s)] for s in hits) / total_this
        share_last = sum(w[id(s)] for s in prev) / total_last
        if not hits:
            trend = "quiet"
        elif not has_trend:
            trend = None
        elif not prev:
            trend = "new"
        else:
            ratio = share_this / share_last
            trend = "up" if ratio >= 1.3 else "down" if ratio <= 0.77 else "steady"
        # Breaking vs emerging vs longstanding
        fresh = [s for s in matched if s["published"] >= spike_cut]
        spike = (sum(w[id(s)] for s in fresh) / total_spike) / max(1e-9, sum(w[id(s)] for s in matched) / total_all) if matched else 0
        if any(id(s) in breaking_ids for s in matched) or (
                spike >= SPIKE_RATIO and sum(len(s["sources"]) for s in fresh if s["importance"] >= 4) >= SPIKE_MIN_OUTLETS):
            pace = "breaking"
        elif trend in ("new", "up"):
            pace = "emerging"
        elif hits and prev:
            pace = "longstanding"
        else:
            pace = None
        areas.append({
            "name": name, "icon": icon, "why": why, "products": products, "pace": pace,
            "fresh": sorted(fresh, key=lambda s: (s["importance"], s["published"]), reverse=True)[:1],
            "signal": round(score([w[id(s)] for s in hits]), 1), "count": len(hits),
            "must_know": sum(s["importance"] >= 4 for s in hits), "trend": trend,
            "stories": hits[:3], "leaders": sorted(leaders, key=leaders.get, reverse=True),
        })
    top = max((a["signal"] for a in areas), default=0) or 1
    for a in areas:  # 1-5 "heat", relative to the hottest area this week
        a["heat"] = 0 if not a["signal"] else max(1, round(5 * a["signal"] / top))
    return sorted(areas, key=lambda a: a["signal"], reverse=True), has_trend
