"""Groups articles that cover the same story, and spots themes trending across sources.

No AI needed: articles are compared on the distinctive words they share. Rare words
("ReLeak", "Fortinet", "water") count for a lot; common words ("new", "attack") count
for little. This weighting is called IDF (inverse document frequency).
"""
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from .config import WATCHLIST

# Tuned on real feed data. Two articles are the "same story" when they:
#   - share a CVE id, OR
#   - share >= 1 distinctive HEADLINE word (body boilerplate alone caused false matches), AND
#     >= 2 distinctive words overall, AND enough weighted overlap (either measure below).
MIN_SHARED_RARE = 2
JACCARD_THRESHOLD = 0.30      # shared weight / combined weight
OVERLAP_THRESHOLD = 0.50      # shared weight / weight of the shorter article
WINDOW_HOURS = 72             # only group articles published within 3 days of each other
# Big breaking stories make their own key words common ("NSA", "quantum" in 20+ headlines),
# which would hide them from the rare-word test. So a word also counts as distinctive when
# it's "bursty": most of its uses land within a short span, the signature of one big story.
BURST_MAX_SHARE = 0.10        # ...as long as it's in at most 10% of articles
BURST_HOURS = 36              # ...and at least BURST_CONCENTRATION of uses fall within +/- this
BURST_CONCENTRATION = 0.75

STOPWORDS = set("""
a an the and or but if of to in on at by for with from into onto about over under after before
amid as is are was were be been being has have had do does did will would can could may might
must shall should not no yes it its this that these those they them their there here we our you
your i me my he she his her who whom whose what which when where why how all any both each few
more most other some such only own same so than too very just also now new news says said say
via up out off down get gets got make makes made use uses used using one two three first last
year years day days week weeks month today report reports update updates latest still back
than while because like over amid against across within without per vs inc co ltd
""".split())

CVE_RX = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)
WORD_RX = re.compile(r"[a-z0-9][a-z0-9\-]+")
_COMPANY_WORDS = {w.lower() for aliases in WATCHLIST.values() for a in aliases for w in a.split()}


def _stem(w: str) -> str:
    """Very light stemming so 'targeting'/'targets'/'target' all match."""
    if w.endswith("'s"):
        w = w[:-2]
    for suffix in ("ing", "ed", "ian"):
        if len(w) > len(suffix) + 3 and w.endswith(suffix):
            return w[: -len(suffix)]
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return w


def tokens(title: str, summary: str) -> set[str]:
    summary = (summary or "").split("Required action:")[0]  # drop CISA KEV boilerplate
    lead = " ".join(summary.split()[:40])
    text = f"{title} {lead}"
    toks = {c.upper() for c in CVE_RX.findall(text)}
    for word in WORD_RX.findall(text.lower()):
        # "iran-linked" -> also "iran" and "linked", so it matches "pro-iran"
        for w in {word.strip("-"), *word.split("-")}:
            w = _stem(w)
            if len(w) >= 3 and w not in STOPWORDS and not w.isdigit():
                toks.add(w)
    return toks


class _UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        self.parent[self.find(a)] = self.find(b)


def group_stories(rows) -> list[dict]:
    """rows: article dicts/Rows. Returns story dicts, each with a lead article + all members."""
    arts = [dict(r) for r in rows]
    n = len(arts)
    if not n:
        return []
    toks = [tokens(a["title"], a["summary"]) for a in arts]
    title_toks = [tokens(a["title"], "") for a in arts]
    times = [datetime.fromisoformat(a["published"]) for a in arts]

    df = Counter(t for ts in toks for t in ts)
    idf = {t: math.log(n / c) for t, c in df.items()}
    rare_cutoff = math.log(n / max(3, n * 0.02))  # word appears in <2% of articles

    # Bursty words get promoted to "rare" (see BURST_* above).
    when = defaultdict(list)
    for i, ts in enumerate(toks):
        for t in ts:
            when[t].append(times[i])
    for t, ts_ in when.items():
        if idf[t] >= rare_cutoff or len(ts_) > n * BURST_MAX_SHARE or t in THEME_GENERIC:
            continue
        mid = sorted(ts_)[len(ts_) // 2]
        near = sum(abs(x - mid) <= timedelta(hours=BURST_HOURS) for x in ts_)
        if near / len(ts_) >= BURST_CONCENTRATION:
            idf[t] = max(idf[t], rare_cutoff)

    # Inverted index -> only compare articles sharing at least one rare word.
    index = defaultdict(list)
    for i, ts in enumerate(toks):
        for t in ts:
            if idf[t] >= rare_cutoff:
                index[t].append(i)

    uf = _UnionFind(n)
    window = timedelta(hours=WINDOW_HOURS)
    checked = set()
    for members in index.values():
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                i, j = members[x], members[y]
                if (i, j) in checked:
                    continue
                checked.add((i, j))
                if abs(times[i] - times[j]) > window:
                    continue
                shared = toks[i] & toks[j]
                if any(t.startswith("CVE-") for t in shared):
                    uf.union(i, j)
                    continue
                rare_shared = [t for t in shared if idf[t] >= rare_cutoff and t not in _COMPANY_WORDS]
                if len(rare_shared) < MIN_SHARED_RARE:
                    continue
                if not any(t in title_toks[i] and t in title_toks[j] for t in rare_shared):
                    continue
                w_shared = sum(idf[t] for t in shared)
                w_union = sum(idf[t] for t in toks[i] | toks[j])
                w_min = min(sum(idf[t] for t in toks[i]), sum(idf[t] for t in toks[j]))
                if w_shared / w_union >= JACCARD_THRESHOLD or w_shared / w_min >= OVERLAP_THRESHOLD:
                    uf.union(i, j)

    groups = defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)
    stories = []
    for idxs in groups.values():
        # Lead = the most "central" article (shares the most distinctive words with the
        # others), so a roundup like "CISA adds 3 KEVs" leads rather than one of its CVEs.
        centrality = {i: sum(sum(idf[t] for t in toks[i] & toks[j]) for j in idxs if j != i) for i in idxs}
        ordered = sorted(idxs, key=lambda i: (centrality[i], arts[i]["enriched_by"] == "claude",
                                              len(arts[i]["summary"] or "")), reverse=True)
        stories.append(_build_story([arts[i] for i in ordered]))
    return stories


def _build_story(members: list[dict]) -> dict:
    """members[0] is the lead article."""
    lead = members[0]
    sources = list(dict.fromkeys(a["source"] for a in members))
    companies = list(dict.fromkeys(c for a in members for c in (a["companies"] or "").split(",") if c))
    importance = max(a["importance"] or 1 for a in members)
    if len(sources) >= 3:
        importance = min(5, importance + 1)  # widely covered = probably matters
    return {
        **lead,
        "importance": importance,
        "companies": companies,
        "sources": sources,
        "members": sorted(members, key=lambda a: a["published"]),
        "published": max(a["published"] for a in members),  # freshest coverage
        "categories": list(dict.fromkeys(a["category"] for a in members)),
    }


THEME_GENERIC = set("""
security cyber cybersecurity attack attacker hack hacker hacking system software platform tool data user
company vulnerability vulnerabilitie flaw bug exploit exploited patch patche critical threat research
researcher warn warning found discover target targeting campaign service network server app device
technology tech customer free open business people world big launch release help support need risk
build human firm steal way thing time look high top best good back come take show work know
""".split())


# Single words only count as a theme if they're a recognizable topic (or an acronym like
# NSA / CISA). Two-word phrases ("attack chain") qualify on their own.
THEME_TOPICS = set("""
agent agentic ransomware phishing malware spyware botnet deepfake jailbreak encryption quantum post-quantum
cryptography zero-day supply-chain outage breach leak espionage sanction tariff antitrust regulation privacy
chip semiconductor china iran russia ukraine israel election bitcoin crypto layoff satellite drone robotic
robotaxi datacenter energy nuclear identity password passkey vpn firewall browser extension wiper rootkit
""".split())
SPIKE_SHARE = 0.6   # at least 60% of a term's mentions must fall inside the trending window


def trending_themes(stories: list[dict], hours: int = 48, min_sources: int = 3, top: int = 8) -> list[tuple[str, int]]:
    """Words/phrases spiking in headlines from several different sources recently.

    "Spiking" means most of the term's mentions are recent; words that show up all the
    time ("public", "cost", "test") never qualify, however common they are this week.
    """
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    sources_by_term: dict[str, set] = defaultdict(set)
    recent_count: Counter = Counter()
    total_count: Counter = Counter()
    acronyms: set[str] = set()
    for s in stories:
        for a in s["members"]:
            acronyms.update(w.lower() for w in re.findall(r"\b[A-Z]{2,5}\b", a["title"]))
            words = [_stem(w.strip("-")) for w in WORD_RX.findall(a["title"].lower())]
            words = [w for w in words if len(w) >= 3 and w not in STOPWORDS and not w.isdigit()]
            words_t = [w for w in words if w not in THEME_GENERIC]
            terms = set(words_t) | {f"{x} {y}" for x, y in zip(words, words[1:])
                                    if not (x in THEME_GENERIC and y in THEME_GENERIC)}
            # Companies and executives already have their own filters, so keep them out of themes.
            terms = {t for t in terms if not set(t.split()) & _COMPANY_WORDS}
            total_count.update(terms)
            if a["published"] < cutoff:
                continue
            recent_count.update(terms)
            for t in terms:
                sources_by_term[t].add(a["source"])
    # Phrases get a boost: "prompt injection" says more than "prompt".
    spiking = {t for t in sources_by_term if recent_count[t] / total_count[t] >= SPIKE_SHARE
               and (" " in t or t in THEME_TOPICS or t in acronyms)}
    ranked = sorted(((t, len(s)) for t, s in sources_by_term.items() if len(s) >= min_sources and t in spiking),
                    key=lambda x: (-x[1] * (1.5 if " " in x[0] else 1), -len(x[0])))
    # Drop single words already covered by a chosen phrase ("prompt" when "prompt injection" is in).
    picked: list[tuple[str, int]] = []
    for term, count in ranked:
        if any(term in p.lower() or p.lower() in term for p, _ in picked):
            continue
        picked.append((term.upper() if term in acronyms else term, count))
        if len(picked) == top:
            break
    return picked
