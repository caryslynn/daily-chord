"""Real-world implications: who each story matters to, and the market picture."""
import re
from datetime import datetime, timedelta, timezone
from statistics import median

from .config import AUDIENCES, PEER_GROUPS, TICKERS, WATCHLIST
from .market import quotes, sparkline

MOVE_WORDS = re.compile(
    r"\b(soar\w*|jump\w*|pop\w*|surg\w*|rall\w*|climb\w*|gain\w*|rise[sn]?|rising|spike\w*|"
    r"fall\w*|fell|drop\w*|slump\w*|plung\w*|sink\w*|sank|tumbl\w*|slid\w*|slide\w*|"
    r"beat\w*|miss\w*|guidance|outlook|upgrad\w*|downgrad\w*|earnings|results|quarter\w*|"
    r"acqui\w*|deal|warns?|warning|probe|lawsuit|scandal)\b", re.IGNORECASE)
UP_WORDS = re.compile(r"\b(soar\w*|jump\w*|pop\w*|surg\w*|rall\w*|climb\w*|gain\w*|rise[sn]?|rising|spike\w*|beat\w*|upgrad\w*)\b", re.I)
DOWN_WORDS = re.compile(r"\b(fall\w*|fell|drop\w*|slump\w*|plung\w*|sink\w*|sank|tumbl\w*|slid\w*|slide\w*|miss\w*|downgrad\w*|crash\w*)\b", re.I)
SECTOR_WORDS = {
    "cybersecurity": re.compile(r"\b(cyber ?security|security) (stocks?|shares|names|sector)\b", re.IGNORECASE),
    "big tech": re.compile(r"\b((big|mega-?cap) tech|tech) (stocks?|shares|names|giants|sector)\b|"
                           r"\b(Nasdaq|Magnificent Seven|Mag 7)\b", re.IGNORECASE),
}


def _sector_of(company: str) -> str | None:
    return next((g for g, members in PEER_GROUPS.items() if company in members), None)


def _fmt(v: float) -> str:
    return f"{'+' if v >= 0 else '−'}{abs(v):.1f}%"


def explain_move(company: str, q: dict, all_quotes: dict) -> dict:
    """One plain-English line on why a stock moved today, with the evidence behind it.

    Compares the move with the company's peer group and the S&P 500, then looks for a
    recent headline that actually explains it. Says so when nothing does.
    """
    day = q["day"] or 0.0
    bench = all_quotes.get("__benchmark__")
    mkt = bench["day"] if bench else None
    sector = _sector_of(company)
    peers = [all_quotes[p]["day"] for p in PEER_GROUPS.get(sector, [])
             if p != company and p in all_quotes and all_quotes[p]["day"] is not None]
    peer_mid = median(peers) if peers else None

    # 1. What kind of move is it?
    if abs(day) < 1.0:
        pattern, kind = f"A quiet day: roughly flat" + (f", with the S&P 500 {_fmt(mkt)}." if mkt is not None else "."), "quiet"
    elif peer_mid is not None and peer_mid * day > 0 and abs(peer_mid) >= max(1.0, 0.5 * abs(day)):
        pattern, kind = f"Moving with the {sector} pack: its peers are {_fmt(peer_mid)} on average today.", "sector"
    elif mkt is not None and mkt * day > 0 and abs(mkt) >= 0.6 * abs(day):
        pattern, kind = f"Moving with the overall market (S&P 500 {_fmt(mkt)}).", "market"
    else:
        ctx = []
        if peer_mid is not None:
            ctx.append(f"peers {_fmt(peer_mid)}")
        if mkt is not None:
            ctx.append(f"S&P 500 {_fmt(mkt)}")
        pattern, kind = "Moving on its own" + (f" ({', '.join(ctx)})." if ctx else "."), "company"

    # 2. Is there a headline that explains it? (market news from the last ~2 days)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    def consistent(title: str) -> bool:
        """A headline about stocks rising can't explain a drop (and vice versa)."""
        return not (DOWN_WORDS.search(title) if day > 0 else UP_WORDS.search(title)) or \
            bool(UP_WORDS.search(title) if day > 0 else DOWN_WORDS.search(title))

    recent = [h for h in q.get("headlines", []) if h["published"] >= cutoff and consistent(h["title"])]
    names = re.compile(r"\b(" + "|".join(re.escape(a) for a in WATCHLIST.get(company, [company])) +
                       rf"|{re.escape(TICKERS[company])})\b", re.IGNORECASE)
    evidence = None
    if kind == "sector" and sector in SECTOR_WORDS:
        evidence = next((h for h in recent if SECTOR_WORDS[sector].search(h["title"])), None)
    if evidence is None and kind != "quiet":
        evidence = next((h for h in recent if names.search(h["title"]) and MOVE_WORDS.search(h["title"])), None)

    if kind == "quiet":
        why = None
    elif evidence:
        why = f"Headlines point to: “{evidence['title']}”"
    else:
        why = "We couldn't find a headline that explains it. Could be earnings, analyst notes, or news outside our sources."
    return {"kind": kind, "pattern": pattern, "why": why, "link": evidence["link"] if evidence else None}

_AUDIENCE_RX = {name: re.compile(a["keywords"], re.IGNORECASE) for name, a in AUDIENCES.items()}


def audiences_for(story: dict) -> list[str]:
    text = " ".join(f"{a['title']} {a['summary'] or ''}" for a in story["members"])
    out = []
    for name, a in AUDIENCES.items():
        if story["category"] in a["topics"] or _AUDIENCE_RX[name].search(text):
            out.append(name)
    return out


def by_audience(stories: list[dict], per_group: int = 3) -> list[dict]:
    """For each audience, the most important stories that matter to them.

    A story often matters to several audiences, but repeating it in every panel makes
    the page feel longer than it is, so each panel prefers stories not shown yet.
    """
    rank = lambda s: (s["importance"], s["relevance"], s["published"])
    shown: set[str] = set()
    groups = []
    for name, a in AUDIENCES.items():
        matching = sorted((s for s in stories if name in s["audiences"]), key=rank, reverse=True)
        fresh = [s for s in matching if s["link"] not in shown]
        picked = (fresh + [s for s in matching if s["link"] in shown])[:per_group]
        shown.update(s["link"] for s in picked)
        groups.append({"name": name, "icon": a["icon"], "why": a["why"],
                       "count": len(matching), "stories": picked})
    return groups


def market_watch(stories: list[dict]) -> tuple[list[dict], list[str]]:
    """One row per public company: price moves next to that company's news this week."""
    q = quotes()
    rows, private = [], []
    for company, ticker in TICKERS.items():
        news = [s for s in stories if company in s["companies"]]
        news.sort(key=lambda s: (s["importance"], s["relevance"]), reverse=True)
        if not ticker:
            if news:
                private.append(company)
            continue
        quote = q.get(company)
        rows.append({
            "company": company, "ticker": ticker, "quote": quote,
            "spark": sparkline(quote["points"]) if quote else None,
            "explain": explain_move(company, quote, q) if quote else None,
            "news_count": len(news),
            "must_know": sum(1 for s in news if s["importance"] >= 4),
            "top": news[:2],
        })
    # Biggest weekly movers first, so the interesting rows are on top.
    rows.sort(key=lambda r: abs((r["quote"] or {}).get("day") or 0), reverse=True)  # biggest movers today first
    return rows, private, q.get("__benchmark__")
