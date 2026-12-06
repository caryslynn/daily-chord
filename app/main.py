"""FastAPI app: background refresher + TL;DR card feed + JSON API.

Run:  .venv/bin/uvicorn app.main:app --reload     then open http://localhost:8000
"""
import asyncio
import hashlib
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from . import market, store
from .cluster import group_stories, trending_themes
from .demand import demand
from .research import analyze
from .impact import audiences_for, by_audience, market_watch
from .trust import assess, independent_sources, relevance
from . import config
from .config import AI_MAX_PER_REFRESH, BASE_DIR, CATEGORIES, REFRESH_MINUTES
from .enrich import BASE_SCORE
from .enrich import ClaudeEnricher, rules_enrich
from .sources import SOURCES, page_description

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("technews")

claude = ClaudeEnricher()
state = {"last_refresh": None, "last_summary": "Starting up…", "running": False}
_refresh_lock = threading.Lock()


def _fetch(source):
    try:
        return source.name, source.fetch(), None
    except Exception as e:  # one broken feed shouldn't stop the rest
        return source.name, [], e


def refresh(everything: bool = False):
    """Fetch every source, store new articles, then enrich them.
    everything=True (the refresh button) also re-pulls stock prices right away."""
    if not _refresh_lock.acquire(blocking=False):
        return  # a refresh is already running
    state["running"] = True
    try:
        if everything:
            market.clear_cache()
        added, failed = 0, []
        with ThreadPoolExecutor(max_workers=8) as pool:
            for name, articles, err in pool.map(_fetch, SOURCES):
                if err:
                    failed.append(name)
                    log.warning("%s failed: %s", name, err)
                else:
                    added += store.add_articles(articles)

        # Some lab feeds (e.g. CrowdStrike) have no summaries; read the article page's own description.
        missing = store.missing_summaries()
        with ThreadPoolExecutor(max_workers=8) as pool:
            for a, desc in zip(missing, pool.map(lambda a: page_description(a["link"]), missing)):
                store.set_summary(a["id"], desc or " ")  # " " = tried, nothing found; don't retry

        for a in store.unenriched():  # instant, free cards for everything new
            store.save_enrichment(a["id"], rules_enrich(a))

        upgraded = 0
        if claude.enabled:
            for aid, r in claude.enrich(store.not_ai_enriched(AI_MAX_PER_REFRESH)).items():
                store.save_enrichment(aid, r)
                upgraded += 1

        pruned = store.prune()
        if everything:
            market.quotes()  # warm the price cache so the reloaded page is instant
        state["last_refresh"] = datetime.now(timezone.utc)
        state["last_summary"] = (f"{added} new · {upgraded} AI-summarized · {pruned} pruned"
                                 + (f" · failed: {', '.join(failed)}" if failed else ""))
        log.info("Refresh done: %s", state["last_summary"])
    finally:
        state["running"] = False
        _refresh_lock.release()


async def _scheduler():
    while True:
        await asyncio.to_thread(refresh)
        await asyncio.sleep(REFRESH_MINUTES * 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init()
    task = asyncio.create_task(_scheduler())
    yield
    task.cancel()


app = FastAPI(title="Tech News Tracker", lifespan=lifespan)
templates = Jinja2Templates(directory=BASE_DIR / "templates")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


def time_ago(iso: str) -> str:
    secs = (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{int(secs // size)}{unit} ago"
    return "just now"


def ago_markup(iso: str) -> Markup:
    """A <time> tag the browser keeps up to date (see tickAgo in base.html)."""
    return Markup('<time class="ago" datetime="{}">{}</time>').format(iso, time_ago(iso))


# Page URLs differ between the live app ("/week") and the static site ("week.html").
PAGES = {"start": ("/", "index.html"), "today": ("/today", "today.html"), "week": ("/week", "week.html"),
         "impact": ("/impact", "impact.html"), "demand": ("/demand", "demand.html"),
         "research": ("/research", "research.html"), "all": ("/all", "all.html"),
         "css": ("/static/style.css", "static/style.css")}


def url(name: str) -> str:
    link = PAGES[name][1 if templates.env.globals.get("static") else 0]
    if name == "css":
        # Version stamp from the stylesheet's contents: when it changes, browsers fetch the new one
        # instead of reusing a cached copy (GitHub Pages tells browsers to cache files for 10 minutes).
        css = (BASE_DIR / "static" / "style.css").read_bytes()
        link += "?v=" + hashlib.sha1(css).hexdigest()[:10]
    return link


templates.env.filters["ago"] = ago_markup
templates.env.globals.update(url=url, static=False)


_WORD = re.compile(r"[a-z0-9]+")


def summary_line(s: dict) -> str:
    """The one-line summary under the headline, or "" if it would just repeat the headline."""
    line = (s.get("tldr") or "").strip()
    head, body = set(_WORD.findall(s["title"].lower())), set(_WORD.findall(line.lower()))
    if not line or not body or len(head & body) / len(body) > 0.7:
        return ""
    return line


SORTS = {
    "newest": ("Newest", lambda s: (s["published"][:10], s["importance"], s["relevance"], s["published"])),
    "top": ("Top stories", lambda s: (s["importance"], s["relevance"], s["published"])),
}


def get_stories(company="", category="", q="", min_importance=1, sort="newest") -> tuple[list[dict], list]:
    """Group ALL recent articles into stories first, then filter, so a story isn't
    split just because only some of its articles mention the selected company."""
    stories = group_stories(store.query(limit=5000))
    themes = trending_themes(stories)
    q_rx = re.compile(r"\b" + re.escape(q.strip()), re.IGNORECASE) if q.strip() else None

    def keep(s):
        if s["importance"] < min_importance:
            return False
        if company and company not in s["companies"]:
            return False
        if category and category not in s["categories"]:
            return False
        if q_rx and not any(q_rx.search(f"{a['title']} {a['summary']} {a['tldr']}") for a in s["members"]):
            return False
        return True

    stories = [s for s in stories if keep(s)]
    for s in stories:
        s["relevance"] = relevance(s, q.strip())
        s["trust"] = assess(s)
        s["audiences"] = audiences_for(s)
        s["summary_line"] = summary_line(s)
    stories.sort(key=SORTS.get(sort, SORTS["newest"])[1], reverse=True)
    return stories, themes


BREAKING_HOURS = 6        # first reported within the last 6 hours...
BREAKING_MIN_OUTLETS = 3  # ...by at least 3 independent outlets...
BREAKING_MIN_IMPORTANCE = 4  # ...and must-know or louder


def find_breaking(stories: list[dict]) -> list[dict]:
    """Stories blowing up right now: fresh, important, and picked up fast by several outlets."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=BREAKING_HOURS)).isoformat()
    hits = [s for s in stories
            if min(a["published"] for a in s["members"]) >= cutoff
            and s["importance"] >= BREAKING_MIN_IMPORTANCE
            and len(independent_sources(s["sources"])) >= BREAKING_MIN_OUTLETS]
    for s in hits:
        s["first_seen"] = min(a["published"] for a in s["members"])
    return sorted(hits, key=lambda s: (len(s["sources"]), s["importance"]), reverse=True)[:2]


BRIEF_SIZE = 10
BRIEF_MAX_PER_TOPIC = 3      # keep the brief varied
BRIEF_MAX_ADVISORIES = 2     # CISA alerts would otherwise crowd everything out


def pick_brief(stories: list[dict]) -> list[dict]:
    """The ~10 stories worth reading today: recent, important, widely covered, varied."""
    now = datetime.now(timezone.utc)
    pool: list[dict] = []
    for hours in (36, 72, 168):  # widen the window on slow news days
        cutoff = (now - timedelta(hours=hours)).isoformat()
        pool = [s for s in stories if s["published"] >= cutoff and s["importance"] >= 3]
        if len(pool) >= BRIEF_SIZE:
            break
    # Political stories rank a notch lower, so factual tech news leads and politics never tops the brief.
    pool.sort(key=lambda s: (s["importance"] - is_political(s), s["relevance"], s["published"]), reverse=True)
    breaking = find_breaking(stories)
    pool = breaking + [s for s in pool if s not in breaking]  # breaking news always leads
    pool = cap_political(pool)  # a couple of political stories at most
    picked, per_topic, advisories = [], Counter(), 0
    for s in pool:
        if per_topic[s["category"]] >= BRIEF_MAX_PER_TOPIC:
            continue
        if s["kind"] == "advisory":
            if advisories >= BRIEF_MAX_ADVISORIES:
                continue
            advisories += 1
        per_topic[s["category"]] += 1
        picked.append(s)
        if len(picked) == BRIEF_SIZE:
            break
    return picked


# Everything the "How ranking works" panel shows comes straight from the settings
# the code actually uses, so the explanation can never drift from the behavior.
RANKING_KEY = {
    "importance": config.IMPORTANCE_SCALE,
    "dynamics": {n: d.split(" · ")[0] for n, d in config.DYNAMICS.items()},
    "rules_base": BASE_SCORE,
    "relevance_focus": {k: v[0] for k, v in config.RELEVANCE_FOCUS.items()},
    "relevance_both": config.RELEVANCE_BOTH_BONUS,
    "relevance_company": config.RELEVANCE_COMPANY_POINTS,
    "relevance_sources": config.RELEVANCE_SOURCE_POINTS,
    "relevance_coverage": config.RELEVANCE_COVERAGE_POINTS,
    "relevance_search": config.RELEVANCE_SEARCH_POINTS,
    "profiles": config.SOURCE_PROFILES,
}


NO_FILTERS = {"company": "", "category": "", "q": "", "hot": False, "sort": "newest"}


def _render(request, template, mode, **ctx):
    ctx.setdefault("f", NO_FILTERS)
    if "breaking" not in ctx:
        ctx["breaking"] = find_breaking(get_stories()[0])
    return templates.TemplateResponse(request, template, {
        "mode": mode, "companies": store.company_counts(), "categories": CATEGORIES,
        "ai_status": claude.status, "ai_on": claude.enabled, "state": state, "n_sources": len(SOURCES),
        "sorts": {k: v[0] for k, v in SORTS.items()}, "relay": config.REFRESH_RELAY_URL, "key": RANKING_KEY, "audience_info": config.AUDIENCES,
        **ctx,
    })


def last_days(stories: list[dict], days: int) -> list[dict]:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return [s for s in stories if s["published"] >= cutoff]


WIRE_SIZE = 30

# Now playing stays on tech. A story must look like tech (a tech/security/AI topic, a tech word,
# or a watchlist company) AND not be one of the off-topic formats mainstream "tech" sections carry.
TECH_TOPICS = {"AI Security", "Vulnerability", "Breach / Attack", "Outage", "AI & Models"}
TECH_RX = re.compile(
    r"\b(AI|A\.I\.|software|apps?|cyber\w*|hack\w*|data|chips?|chipmakers?|semiconductor\w*|cloud|internet|online|"
    r"encrypt\w*|cryptograph\w*|startups?|smartphones?|iPhone|iOS|Android|Windows|Linux|macOS|robot\w*|quantum|GPUs?|"
    r"data cent\w*|privacy|algorithm\w*|platforms?|browsers?|computing|computers?|tech\w*|devices?|networks?|5G|"
    r"satellites?|code|coding|developers?|open[- ]source|vulnerab\w*|malware|ransomware|breach\w*|outages?|LLMs?|"
    r"AI models?|chatbots?|AI agents?|agentic|silicon|digital|social media|deepfakes?|passwords?|scams?|phishing|spyware)\b", re.I)
OFFTOPIC_RX = re.compile(
    r"(\bgame awards\b|\btrailers?\b|\bfilms?\b|\bmovies?\b|\bactors?\b|\bactress\b|\bcelebrit\w*|\bbox office\b|"
    r"\balbum\b|\bconcert\b|\belection\b|\bdonations?\b|\bFEC\b|\bcampaign finance\b|"
    r"\bmissiles?\b|\bICBMs?\b|\bwarships?\b|\bfighter jets?\b|\brocket report\b|\bsubmarines?\b(?! cables?)|\bhelicopters?\b|\bMH-\d+|"
    r"\baircraft carriers?\b|\bartillery\b|\bmunitions?\b|\bsound off\b|\bop-ed\b|"
    r"\d+\s?(%|percent) off\b|\bdeals?\b|\bdiscount\w*|\bon sale\b|\bsale\b|\bbuy two\b|\bgift guide\b|\bblack friday\b|"
    r"\bcyber monday\b|\brecipes?\b|\bhoroscopes?\b|\bwordle\b|\bcrossword\b)", re.I)


# Politics: tech stories often have a political angle. Keep the feed factual by allowing only the
# few most important political stories (they can matter), not a stream of them.
POLITICAL_RX = re.compile(
    r"(\bSen\.|\bRep\.|\bsenators?\b)|\b(Trump|Biden|Harris|Vance|White House|Congress\w*|Senat\w*|lawmakers?|bipartisan|partisan|GOP|"
    r"Republicans?|Democrats?|Capitol Hill|hearing|testimony|testif\w*|subpoena\w*|election|campaign|"
    r"administration|governor|Hassett|Lutnick|Musk's politic\w*|culture war)\b", re.I)
MAX_POLITICAL = 2


def is_political(s: dict) -> bool:
    return bool(POLITICAL_RX.search(" ".join(a["title"] for a in s["members"])))


def cap_political(stories: list[dict], limit: int = MAX_POLITICAL) -> list[dict]:
    """Keep order, but only the `limit` most important political stories."""
    political = [s for s in stories if is_political(s)]
    keep = {id(s) for s in sorted(political, key=lambda s: (s["importance"], len(s["sources"]), s["published"]),
                                  reverse=True)[:limit]}
    return [s for s in stories if not is_political(s) or id(s) in keep]


SPORTS_RX = re.compile(
    r"\b(sports?|baseball|football|soccer|basketball|hockey|tennis|golf|cricket|rugby|boxing|UFC|wrestling|"
    r"Olympic\w*|World Cup|Super Bowl|MLB|NFL|NBA|NHL|WNBA|MLS|FIFA|NCAA|ESPN|athletes?|league|playoffs?|"
    r"championship|tournament|quarterback|pitcher|coach\w*|stadium|transfer window|Formula 1|F1|NASCAR|"
    r"the (Yankees|Dodgers|Lakers|Warriors|Cowboys|Chiefs|Celtics|Red Sox))\b", re.I)
SECURITY_TOPICS = {"AI Security", "Vulnerability", "Breach / Attack", "Outage"}


def is_tech(s: dict) -> bool:
    if OFFTOPIC_RX.search(s["title"]):
        return False
    # Sports stay out unless it's a security or outage story ("Hackers breach NFL ticketing")
    if SPORTS_RX.search(s["title"]) and s["category"] not in SECURITY_TOPICS:
        return False
    text = " ".join(f"{a['title']} {(a.get('summary') or '')[:300]}" for a in s["members"])
    return s["category"] in TECH_TOPICS or bool(s["companies"]) or bool(TECH_RX.search(text))


def pick_wire(stories: list[dict]) -> list[dict]:
    """The running feed: newest tech stories first, minus low-signal chatter and off-topic items."""
    fresh = [s for s in stories if s["importance"] >= 2 and is_tech(s)]
    recent = sorted(fresh, key=lambda s: s["published"], reverse=True)
    window = recent[:WIRE_SIZE]  # pick the political stories worth keeping from what's current
    keep = {id(s) for s in cap_political(window) if is_political(s)}
    return [s for s in recent if not is_political(s) or id(s) in keep][:WIRE_SIZE]


@app.get("/")
def start(request: Request):
    """Landing page: what this is, why every source has an angle, and how to check things yourself."""
    stories, _ = get_stories()
    kinds: dict[str, list] = {}
    for src in SOURCES:
        kind, _, note = config.SOURCE_PROFILES.get(src.name, ("newsroom", None, ""))
        kinds.setdefault(kind, []).append((src.name, note))
    return _render(request, "start.html", "start", top=pick_brief(stories)[:3], kinds=kinds)


@app.get("/today")
def today(request: Request):
    stories, themes = get_stories()
    return _render(request, "feed.html", "today", stories=pick_brief(stories), themes=themes[:4],
                   total=len(stories), wire=pick_wire(stories))


WEEK_SECTIONS = [
    ("Outages", ["Outage"]),
    ("AI security", ["AI Security"]),
    ("Vulnerabilities to patch", ["Vulnerability"]),
    ("Breaches & attacks", ["Breach / Attack"]),
    ("AI industry", ["AI & Models"]),
    ("Corporate & leadership", ["Corporate & Leadership"]),
    ("Policy & business", ["Policy & Legal", "Business"]),
    ("Product news", ["Product"]),
]


@app.get("/week")
def week(request: Request):
    stories, _ = get_stories()
    week_stories = last_days(stories, 7)
    rank = lambda s: (s["importance"], s["relevance"], len(s["sources"]), s["published"])
    ranked = sorted(week_stories, key=rank, reverse=True)
    sections = []
    for title, cats in WEEK_SECTIONS:
        items = [s for s in ranked if s["category"] in cats]
        if items:
            sections.append({"title": title, "count": len(items), "stories": items[:3]})
    now = datetime.now(timezone.utc)
    return _render(request, "week.html", "week",
                   top=ranked[:5], sections=sections,
                   themes=trending_themes(stories, hours=168, min_sources=3, top=6),
                   stats={"stories": len(week_stories),
                          "must_know": sum(1 for s in week_stories if s["importance"] >= 4),
                          "confirmed": sum(1 for s in week_stories if s["trust"]["level"] == "strong")},
                   week_label=f"{(now - timedelta(days=6)):%b %-d} – {now:%b %-d, %Y}")


@app.get("/impact")
def impact(request: Request):
    stories, _ = get_stories()
    week_stories = last_days(stories, 7)
    rows, private, bench = market_watch(week_stories)
    return _render(request, "impact.html", "impact",
                   market=rows, private=private, bench=bench, groups=by_audience(week_stories))


@app.get("/demand")
def demand_page(request: Request):
    stories, _ = get_stories()
    areas, has_trend = demand(stories, find_breaking(stories))
    return _render(request, "demand.html", "demand", areas=areas, has_trend=has_trend,
                   leaders=config.AI_LEADERS)


@app.get("/research")
def research_page(request: Request):
    stories, _ = get_stories()
    posts = [dict(r) for r in store.query(research=True, limit=3000)]
    # Unit 42 and Talos also appear in the news tabs, but they're research labs too.
    posts += [dict(r) for r in store.query(limit=5000)
              if config.SOURCE_PROFILES.get(r["source"], ("",))[0] == "research"]
    for p in posts:  # research posts always show their one-sentence summary when there is one
        tl = (p.get("tldr") or "").strip()
        p["summary_line"] = tl if tl and tl != p["title"].strip() else ""
    return _render(request, "research.html", "research", r=analyze(posts, stories, config.RESEARCH_MAX_AGE_DAYS))


@app.get("/all")
def feed(request: Request):
    """Every story; search, filters and sorting run in the browser (see feed.html)."""
    stories, themes = get_stories()
    return _render(request, "feed.html", "all", stories=stories[:400], themes=themes, total=len(stories))


@app.get("/api/status")
def api_status():
    last = state["last_refresh"]
    return {"running": state["running"], "last_refresh": last.isoformat() if last else None,
            "summary": state["last_summary"]}


@app.post("/refresh")
def manual_refresh(request: Request, background: BackgroundTasks):
    background.add_task(refresh, True)
    back = request.headers.get("referer", "/")
    return RedirectResponse(back if back.startswith(str(request.base_url)) else "/", status_code=303)


@app.get("/api/stories")
def api_stories(company: str = "", category: str = "", q: str = "", min_importance: int = 1,
                sort: str = "newest", limit: int = 50):
    stories, themes = get_stories(company, category, q, min_importance, sort)
    slim = [{k: v for k, v in s.items() if k != "members"} | {
        "coverage": [{"source": a["source"], "title": a["title"], "link": a["link"]} for a in s["members"]]
    } for s in stories[:min(limit, 150)]]
    return {"themes": themes, "stories": slim}


@app.get("/api/articles")
def api_articles(company: str = "", category: str = "", q: str = "", min_importance: int = 1, limit: int = 50):
    rows = store.query(company or None, category or None, q or None, min_importance, min(limit, 500))
    return [dict(r) for r in rows]
