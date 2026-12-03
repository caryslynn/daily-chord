"""Tech News Tracker - pulls headlines from RSS/Atom feeds and serves them locally.

Run:  python3 app.py        then open http://localhost:8000
Only uses the Python standard library.
"""
import html
import re
import sqlite3
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# ---------------------------------------------------------------- config
FEEDS = {
    "Hacker News": "https://news.ycombinator.com/rss",
    "Ars Technica": "https://feeds.arstechnica.com/arstechnica/index",
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "TechCrunch": "https://techcrunch.com/feed/",
}
DB_PATH = Path(__file__).with_name("news.db")
REFRESH_SECONDS = 15 * 60
PORT = 8000
ATOM = "{http://www.w3.org/2005/Atom}"


# ---------------------------------------------------------------- storage
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS articles (
                link      TEXT PRIMARY KEY,
                title     TEXT NOT NULL,
                source    TEXT NOT NULL,
                summary   TEXT,
                published TEXT
            )"""
        )


def save_articles(articles):
    with db() as conn:
        cur = conn.executemany(
            "INSERT OR IGNORE INTO articles VALUES (:link, :title, :source, :summary, :published)",
            articles,
        )
        return cur.rowcount


def get_articles(source=None, query=None, limit=100):
    sql, args = "SELECT * FROM articles WHERE 1=1", []
    if source:
        sql += " AND source = ?"
        args.append(source)
    if query:
        sql += " AND (title LIKE ? OR summary LIKE ?)"
        args += [f"%{query}%"] * 2
    sql += " ORDER BY published DESC LIMIT ?"
    args.append(limit)
    with db() as conn:
        return conn.execute(sql, args).fetchall()


# ---------------------------------------------------------------- fetching
def clean(text, max_len=280):
    text = re.sub(r"<[^>]+>", " ", html.unescape(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len] + ("…" if len(text) > max_len else "")


def to_iso(date_str):
    if not date_str:
        return datetime.now(timezone.utc).isoformat()
    try:
        dt = parsedate_to_datetime(date_str)  # RSS style
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))  # Atom style
        except ValueError:
            return datetime.now(timezone.utc).isoformat()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def parse_feed(xml_bytes, source):
    root = ET.fromstring(xml_bytes)
    articles = []
    for item in root.iter("item"):  # RSS 2.0
        articles.append({
            "title": clean(item.findtext("title"), 200),
            "link": (item.findtext("link") or "").strip(),
            "summary": clean(item.findtext("description")),
            "published": to_iso(item.findtext("pubDate")),
            "source": source,
        })
    for entry in root.iter(f"{ATOM}entry"):  # Atom
        link_el = entry.find(f"{ATOM}link[@rel='alternate']")
        if link_el is None:  # note: Elements with no children are falsy, so avoid `or`
            link_el = entry.find(f"{ATOM}link")
        articles.append({
            "title": clean(entry.findtext(f"{ATOM}title"), 200),
            "link": link_el.get("href", "") if link_el is not None else "",
            "summary": clean(entry.findtext(f"{ATOM}summary") or entry.findtext(f"{ATOM}content")),
            "published": to_iso(entry.findtext(f"{ATOM}published") or entry.findtext(f"{ATOM}updated")),
            "source": source,
        })
    return [a for a in articles if a["link"].startswith("http") and a["title"]]


def fetch_all():
    total = 0
    for source, url in FEEDS.items():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "tech-news-reader/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                added = save_articles(parse_feed(resp.read(), source))
            print(f"  {source}: {added} new")
            total += added
        except Exception as e:  # one bad feed shouldn't stop the rest
            print(f"  {source}: failed ({e})")
    return total


def refresh_loop():
    while True:
        print(f"[{datetime.now():%H:%M}] Refreshing feeds…")
        fetch_all()
        time.sleep(REFRESH_SECONDS)


# ---------------------------------------------------------------- web page
PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Tech News</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; max-width: 820px; margin: 2rem auto; padding: 0 1rem; color: #222; }}
  h1 {{ margin-bottom: .25rem; }}
  form {{ display: flex; gap: .5rem; margin: 1rem 0 1.5rem; flex-wrap: wrap; }}
  input, select, button {{ padding: .45rem .6rem; font-size: 1rem; }}
  input {{ flex: 1; min-width: 200px; }}
  article {{ padding: .9rem 0; border-bottom: 1px solid #eee; }}
  article a {{ font-size: 1.1rem; font-weight: 600; color: #0b57d0; text-decoration: none; }}
  article a:hover {{ text-decoration: underline; }}
  .meta {{ font-size: .85rem; color: #777; margin: .2rem 0; }}
  .tag {{ background: #eef3fd; color: #0b57d0; padding: 1px 7px; border-radius: 10px; }}
  p {{ margin: .3rem 0 0; color: #444; }}
</style></head><body>
<h1>Tech News</h1>
<div class="meta">{count} articles · auto-refreshes every {mins} min</div>
<form>
  <input name="q" placeholder="Search headlines…" value="{q}">
  <select name="source"><option value="">All sources</option>{options}</select>
  <button>Filter</button>
  <button formaction="/refresh" formmethod="post">Refresh now</button>
</form>
{items}
</body></html>"""


def render(source, query):
    rows = get_articles(source, query)
    options = "".join(
        f'<option{" selected" if s == source else ""}>{html.escape(s)}</option>' for s in FEEDS
    )
    items = "".join(
        f"""<article>
  <a href="{html.escape(r['link'])}" target="_blank" rel="noopener">{html.escape(r['title'])}</a>
  <div class="meta"><span class="tag">{html.escape(r['source'])}</span> · {r['published'][:16].replace('T', ' ')} UTC</div>
  {f"<p>{html.escape(r['summary'])}</p>" if r['summary'] else ""}
</article>"""
        for r in rows
    ) or "<p>No articles yet. Try “Refresh now”.</p>"
    return PAGE.format(count=len(rows), mins=REFRESH_SECONDS // 60, q=html.escape(query or ""),
                       options=options, items=items)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        if url.path != "/":
            return self.send_error(404)
        params = parse_qs(url.query)
        body = render(params.get("source", [""])[0], params.get("q", [""])[0].strip()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path.startswith("/refresh"):
            fetch_all()
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def log_message(self, *args):
        pass  # keep the console quiet


if __name__ == "__main__":
    init_db()
    threading.Thread(target=refresh_loop, daemon=True).start()
    print(f"Serving on http://localhost:{PORT}  (Ctrl+C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
