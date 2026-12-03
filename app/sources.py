"""Pluggable news sources.

Every source subclasses `Source` and returns a list of article dicts from fetch().
To add a new one (e.g. an X/Twitter source later), write a subclass and add an
instance to SOURCES at the bottom of this file. Nothing else needs to change.
"""
import html
import json
import re
import urllib.request
from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone

import feedparser

USER_AGENT = "daily-chord/1.0"


def http_get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def clean(text: str, max_len: int) -> str:
    """Strip HTML tags/entities and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len] + ("…" if len(text) > max_len else "")


def article(*, link, title, summary, published, source, kind) -> dict:
    return {
        "link": link,
        "title": clean(title, 220),
        "summary": clean(summary, 700),
        "published": published.astimezone(timezone.utc).isoformat(),
        "source": source,
        "kind": kind,  # news | vendor | advisory
    }


class Source(ABC):
    def __init__(self, name: str, kind: str):
        self.name, self.kind = name, kind

    @abstractmethod
    def fetch(self) -> list[dict]:
        ...


class RSSSource(Source):
    """Any RSS or Atom feed (feedparser handles both)."""

    def __init__(self, name: str, kind: str, url: str):
        super().__init__(name, kind)
        self.url = url

    def fetch(self) -> list[dict]:
        feed = feedparser.parse(http_get(self.url))
        out = []
        for e in feed.entries:
            link, title = e.get("link", ""), e.get("title", "")
            if not link.startswith("http") or not title:
                continue
            t = e.get("published_parsed") or e.get("updated_parsed")
            published = datetime(*t[:6], tzinfo=timezone.utc) if t else datetime.now(timezone.utc)
            out.append(article(link=link, title=title, summary=e.get("summary", ""),
                               published=published, source=self.name, kind=self.kind))
        return out


class CisaKevSource(Source):
    """CISA Known Exploited Vulnerabilities catalog (JSON, not RSS).

    Everything in KEV is being exploited in the wild, so these are high signal.
    """

    URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"

    def __init__(self, days: int = 14):
        super().__init__("CISA KEV", "advisory")
        self.days = days

    def fetch(self) -> list[dict]:
        data = json.loads(http_get(self.URL))
        cutoff = date.today() - timedelta(days=self.days)
        out = []
        for v in data.get("vulnerabilities", []):
            added = date.fromisoformat(v["dateAdded"])
            if added < cutoff:
                continue
            ransomware = " Known ransomware use." if v.get("knownRansomwareCampaignUse") == "Known" else ""
            out.append(article(
                link=f"https://nvd.nist.gov/vuln/detail/{v['cveID']}",
                title=f"{v['cveID']}: {v['vulnerabilityName']}",
                summary=(f"{v['vendorProject']} {v['product']}. {v['shortDescription']}"
                         f" Required action: {v['requiredAction']} Due {v['dueDate']}.{ransomware}"),
                published=datetime(added.year, added.month, added.day, tzinfo=timezone.utc),
                source=self.name, kind=self.kind,
            ))
        return out


_META_DESC = re.compile(r'<meta[^>]+(?:property|name)=["\'](?:og:description|description|twitter:description)["\'][^>]*>', re.I)
_CONTENT = re.compile(r'content=["\']([^"\']{40,})["\']', re.I)


def page_description(url: str) -> str:
    """The article's own one-paragraph description (from its page's meta tags), or ""."""
    try:
        page = http_get(url)
        text = page.decode("utf-8", "replace") if isinstance(page, bytes) else page
    except Exception:
        return ""
    for tag in _META_DESC.findall(text[:200_000]):
        if m := _CONTENT.search(tag):
            return clean(m.group(1), 600)
    return ""


class LabSource(RSSSource):
    """A research lab's blog. Skips the marketing posts mixed into most vendor feeds."""
    MARKETING = re.compile(r"\b(named a leader|magic quadrant|forrester wave|frost radar|award\w*|recogni[sz]ed|webinar|"
                           r"customer stor\w*|partner\w*|press release|announc\w*|now available|general availability|"
                           r"introducing|product update|release notes|join us|register|event|conference recap)\b", re.IGNORECASE)

    def __init__(self, name: str, url: str):
        super().__init__(name, "lab", url)

    def fetch(self) -> list[dict]:
        return [a for a in super().fetch() if not self.MARKETING.search(a["title"])]


SOURCES: list[Source] = [
    # General tech news
    RSSSource("Hacker News", "news", "https://news.ycombinator.com/rss"),
    RSSSource("Ars Technica", "news", "https://feeds.arstechnica.com/arstechnica/index"),
    RSSSource("The Verge", "news", "https://www.theverge.com/rss/index.xml"),
    RSSSource("TechCrunch", "news", "https://techcrunch.com/feed/"),
    RSSSource("CNBC Tech", "news", "https://www.cnbc.com/id/19854910/device/rss/rss.html"),
    # Security news
    RSSSource("BleepingComputer", "news", "https://www.bleepingcomputer.com/feed/"),
    RSSSource("The Hacker News", "news", "https://feeds.feedburner.com/TheHackersNews"),
    RSSSource("Krebs on Security", "news", "https://krebsonsecurity.com/feed/"),
    RSSSource("Dark Reading", "news", "https://www.darkreading.com/rss.xml"),
    RSSSource("The Register Security", "news", "https://www.theregister.com/security/headlines.atom"),
    RSSSource("SecurityWeek", "news", "https://www.securityweek.com/feed/"),
    # Mainstream news (technology sections), for the stories that break beyond the tech press
    RSSSource("CNN", "news", "http://rss.cnn.com/rss/cnn_tech.rss"),
    RSSSource("New York Times", "news", "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml"),
    RSSSource("Fox News", "news", "https://moxie.foxnews.com/google-publisher/tech.xml"),
    RSSSource("ABC News", "news", "https://abcnews.go.com/abcnews/technologyheadlines"),
    RSSSource("CBS News", "news", "https://www.cbsnews.com/latest/rss/technology"),
    RSSSource("NBC News", "news", "https://feeds.nbcnews.com/nbcnews/public/tech"),
    RSSSource("Washington Post", "news", "https://feeds.washingtonpost.com/rss/business/technology"),
    RSSSource("BBC News", "news", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    RSSSource("The Guardian", "news", "https://www.theguardian.com/technology/rss"),
    RSSSource("NPR", "news", "https://feeds.npr.org/1019/rss.xml"),
    RSSSource("Bloomberg", "news", "https://feeds.bloomberg.com/technology/news.rss"),
    # Government, defense and cyber-policy desks (NSA/CISA directives, national-security angles)
    RSSSource("Breaking Defense", "news", "https://breakingdefense.com/feed/"),
    RSSSource("CyberScoop", "news", "https://cyberscoop.com/feed/"),
    RSSSource("The Record", "news", "https://therecord.media/feed"),
    # Big players' own blogs
    RSSSource("Microsoft Security Blog", "vendor", "https://www.microsoft.com/en-us/security/blog/feed/"),
    RSSSource("Google Security Blog", "vendor", "https://security.googleblog.com/feeds/posts/default"),
    RSSSource("AWS Security Blog", "vendor", "https://aws.amazon.com/blogs/security/feed/"),
    RSSSource("OpenAI News", "vendor", "https://openai.com/news/rss.xml"),
    RSSSource("NVIDIA Blog", "vendor", "https://blogs.nvidia.com/feed/"),
    RSSSource("Unit 42 (Palo Alto)", "vendor", "https://unit42.paloaltonetworks.com/feed/"),
    RSSSource("Cisco Talos", "vendor", "https://blog.talosintelligence.com/rss/"),
    # Government advisories
    # Research labs: the Cyber research tab (kept out of the news tabs)
    LabSource("CrowdStrike Blog", "https://www.crowdstrike.com/en-us/blog/feed"),
    LabSource("Wiz Research", "https://www.wiz.io/feed/rss.xml"),
    LabSource("Google Threat Intelligence", "https://feeds.feedburner.com/threatintelligence/pvexyqv7v0v"),
    LabSource("Microsoft Threat Intelligence", "https://www.microsoft.com/en-us/security/blog/topic/threat-intelligence/feed/"),
    LabSource("Check Point Research", "https://research.checkpoint.com/feed/"),
    LabSource("SentinelLabs", "https://www.sentinelone.com/labs/feed/"),
    LabSource("Kaspersky Securelist", "https://securelist.com/feed/"),
    LabSource("ESET Research", "https://www.welivesecurity.com/en/rss/feed/"),
    LabSource("Huntress", "https://www.huntress.com/blog/rss.xml"),
    LabSource("Rapid7", "https://www.rapid7.com/blog/rss/"),
    LabSource("Trail of Bits", "https://blog.trailofbits.com/feed/"),
    LabSource("Google Project Zero", "https://googleprojectzero.blogspot.com/feeds/posts/default"),
    LabSource("Proofpoint", "https://www.proofpoint.com/us/rss.xml"),
    RSSSource("CISA Advisories", "advisory", "https://www.cisa.gov/cybersecurity-advisories/all.xml"),
    CisaKevSource(),
]
