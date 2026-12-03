"""The Cyber research tab: what the research labs are publishing, and which products it points to.

Uses the same product areas as the AI demand tab (config.DEMAND_AREAS), so the two line up.
"Ahead of the news" = an area's share of research posts is well above its share of news stories,
meaning the labs are digging into something the headlines haven't caught up with yet.
"""
import re
from datetime import datetime, timedelta, timezone

from .config import DEMAND_AREAS, SOURCE_PROFILES

AHEAD_RATIO = 1.5    # research share >= 1.5x news share -> "ahead of the news"
BEHIND_RATIO = 0.67  # research share <= 0.67x news share -> "mostly in the news"

# What kind of research a post is (first match wins).
RESEARCH_TYPES = [
    ("Cryptography", r"\b(post-quantum|quantum|cryptograph\w*|PQC|ML-KEM|ML-DSA|lattice|encryption)\b"),
    ("AI security", r"\b(AI|prompt injection|jailbreak\w*|LLMs?|AI agents?|agentic|MCP|model (poisoning|theft)|AI[- ](powered|assisted|driven)|GenAI|machine learning)\b"),
    ("Vulnerability research", r"\b(CVE-\d{4}-\d+|zero-day|0-day|vulnerabilit\w*|exploit\w*|bug|fuzz\w*|memory corruption|RCE)\b"),
    ("Threat actor report", r"\b(APT\d*|nation[- ]state|threat actor|espionage|campaign|group|state-sponsored|cluster)\b"),
    ("Malware analysis", r"\b(malware|ransomware|RAT|loader|stealer|backdoor|botnet|trojan|implant)\b"),
    ("Cloud & identity", r"\b(cloud|AWS|Azure|GCP|Kubernetes|identity|OAuth|tokens?|Entra|Okta|SaaS)\b"),
    ("Defense & detection", r"\b(detect\w*|hunt\w*|defen[cs]\w*|harden\w*|mitigat\w*|best practices?)\b"),
]


# Each lab gets its own color (always shown next to its name, so color is a helper, not the only cue).
LAB_ORDER = [name for name, (kind, _, _) in SOURCE_PROFILES.items() if kind == "research"]


def lab_color(name: str) -> int:
    return LAB_ORDER.index(name) % 16 if name in LAB_ORDER else 15


def _areas_for(text: str) -> list[str]:
    return [name for name, (_, rx, _, _) in DEMAND_AREAS.items() if re.search(rx, text, re.IGNORECASE)]


def research_type(text: str) -> str:
    return next((t for t, rx in RESEARCH_TYPES if re.search(rx, text, re.IGNORECASE)), "Other research")


def analyze(posts: list[dict], news_stories: list[dict], days: int = 30) -> dict:
    """posts: research articles (dicts). news_stories: grouped news stories (for comparison)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    posts = sorted((p for p in posts if p["published"] >= cutoff), key=lambda p: p["published"], reverse=True)
    for p in posts:
        text = f"{p['title']} {p.get('summary') or ''}"
        p["areas"] = _areas_for(text)
        p["sells"] = SOURCE_PROFILES.get(p["source"], (None, None, ""))[1]
        # A headline that names the lab's own company is usually about its product, not research.
        promo = p["sells"] and re.search(rf"\b{re.escape(p['sells'])}\b", p["title"], re.IGNORECASE)
        p["rtype"] = "Vendor product post" if promo else research_type(text)

    news_cut = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    news = [s for s in news_stories if s["published"] >= news_cut]
    news_text = [" ".join(f"{a['title']} {a.get('summary') or ''}" for a in s["members"]) for s in news]

    # Compare how each side spreads its attention ACROSS the areas (shares of all area matches),
    # since research posts are all security content and much of the news isn't.
    counts = {}
    for name, (icon, rx, why, products) in DEMAND_AREAS.items():
        pattern = re.compile(rx, re.IGNORECASE)
        counts[name] = ([p for p in posts if name in p["areas"]], sum(bool(pattern.search(t)) for t in news_text))
    r_total = sum(len(h) for h, _ in counts.values()) or 1
    n_total = sum(n for _, n in counts.values()) or 1

    areas = []
    for name, (icon, rx, why, products) in DEMAND_AREAS.items():
        hits, n_news = counts[name]
        r_share, n_share = len(hits) / r_total, n_news / n_total
        ratio = r_share / n_share if n_share else (9 if hits else 0)
        labs: dict[str, int] = {}
        for p in hits:
            labs[p["source"]] = labs.get(p["source"], 0) + 1
        areas.append({
            "name": name, "icon": icon, "products": products, "count": len(hits), "news": n_news,
            "r_share": r_share, "n_share": n_share,
            "signal": "ahead" if hits and ratio >= AHEAD_RATIO else "news" if ratio <= BEHIND_RATIO else "both",
            "labs": sorted(labs, key=labs.get, reverse=True),
            "sellers": sorted({SOURCE_PROFILES.get(l, (None, None))[1] for l in labs} - {None}),
            "top": sorted(hits, key=lambda p: (p["rtype"] != "Vendor product post", p["importance"], p["published"]),
                          reverse=True)[:3],  # real research before product posts
        })
    areas.sort(key=lambda a: a["count"], reverse=True)
    types: dict[str, int] = {}
    for p in posts:
        types[p["rtype"]] = types.get(p["rtype"], 0) + 1
    lab_counts: dict[str, int] = {}
    for p in posts:
        lab_counts[p["source"]] = lab_counts.get(p["source"], 0) + 1
    return {"posts": posts, "areas": areas, "colors": {l: lab_color(l) for l in LAB_ORDER},
            "lab_counts": sorted(lab_counts.items(), key=lambda kv: -kv[1]), "types": sorted(types.items(), key=lambda kv: -kv[1]),
            "labs": sorted({p["source"] for p in posts}), "days": days}
