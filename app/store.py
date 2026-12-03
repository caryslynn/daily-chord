"""SQLite storage. One table, one row per article."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from .config import DB_PATH, MAX_AGE_DAYS, RESEARCH_MAX_AGE_DAYS, WATCHLIST

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    link        TEXT UNIQUE NOT NULL,
    title       TEXT NOT NULL,
    summary     TEXT,
    source      TEXT NOT NULL,
    kind        TEXT NOT NULL,
    published   TEXT NOT NULL,
    companies   TEXT DEFAULT '',      -- comma-separated watchlist names
    tldr        TEXT,
    category    TEXT,
    importance  INTEGER,
    why         TEXT,
    caution     TEXT,                 -- AI note on possible bias / unverified claims
    enriched_by TEXT                  -- NULL | 'rules' | 'claude'
);
CREATE INDEX IF NOT EXISTS idx_published ON articles(published);
"""

# Pre-compile one regex per company: whole-word match on any alias.
_COMPANY_RX = {
    name: re.compile(r"\b(" + "|".join(re.escape(a) for a in aliases) + r")\b",
                     re.IGNORECASE if name not in {"Meta", "Apple"} else 0)  # avoid "meta"/"apple" common words
    for name, aliases in WATCHLIST.items()
}


def match_companies(text: str) -> list[str]:
    return [name for name, rx in _COMPANY_RX.items() if rx.search(text)]


def connect():
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init():
    with connect() as conn:
        conn.executescript(SCHEMA)
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(articles)")}
        if "caution" not in cols:  # upgrade databases created before this column existed
            conn.execute("ALTER TABLE articles ADD COLUMN caution TEXT")


LAB = "lab"  # research-lab posts: shown on the Cyber research tab, kept out of the news tabs


def _cutoff(kind: str = "") -> str:
    days = RESEARCH_MAX_AGE_DAYS if kind == LAB else MAX_AGE_DAYS
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def add_articles(articles: list[dict]) -> int:
    rows = []
    for a in articles:
        if a["published"] < _cutoff(a["kind"]):
            continue
        a = dict(a, companies=",".join(match_companies(f"{a['title']} {a['summary']}")))
        rows.append(a)
    with connect() as conn:
        before = conn.total_changes
        conn.executemany(
            """INSERT OR IGNORE INTO articles (link, title, summary, source, kind, published, companies)
               VALUES (:link, :title, :summary, :source, :kind, :published, :companies)""",
            rows,
        )
        return conn.total_changes - before


def unenriched(limit: int = 10_000) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM articles WHERE enriched_by IS NULL ORDER BY published DESC LIMIT ?", (limit,)
        ).fetchall()


def not_ai_enriched(limit: int) -> list[sqlite3.Row]:
    """Newest articles Claude hasn't looked at yet (rules-only or untouched)."""
    with connect() as conn:
        return conn.execute(
            """SELECT * FROM articles WHERE enriched_by IS NOT 'claude'
               ORDER BY published DESC LIMIT ?""", (limit,)
        ).fetchall()


def save_enrichment(article_id: int, r: dict):
    with connect() as conn:
        conn.execute(
            "UPDATE articles SET tldr=?, category=?, importance=?, why=?, caution=?, enriched_by=? WHERE id=?",
            (r["tldr"], r["category"], r["importance"], r["why"], r.get("caution", ""), r["by"], article_id),
        )


def query(company=None, category=None, q=None, min_importance=1, limit=150, research=False) -> list[sqlite3.Row]:
    """News articles by default; research=True returns only research-lab posts."""
    sql = "SELECT * FROM articles WHERE importance >= ? AND kind " + ("= ?" if research else "!= ?")
    args: list = [min_importance, LAB]
    if company:
        sql += " AND (',' || companies || ',') LIKE ?"
        args.append(f"%,{company},%")
    if category:
        sql += " AND category = ?"
        args.append(category)
    if q:
        sql += " AND (title LIKE ? OR summary LIKE ? OR tldr LIKE ?)"
        args += [f"%{q}%"] * 3
    # Newest day first; within a day, most important first.
    sql += " ORDER BY substr(published, 1, 10) DESC, importance DESC, published DESC LIMIT ?"
    args.append(limit)
    with connect() as conn:
        return conn.execute(sql, args).fetchall()


def company_counts() -> dict[str, int]:
    counts = {name: 0 for name in WATCHLIST}
    with connect() as conn:
        for (companies,) in conn.execute("SELECT companies FROM articles WHERE companies != ''"):
            for c in companies.split(","):
                if c in counts:
                    counts[c] += 1
    return counts


def prune() -> int:
    with connect() as conn:
        return conn.execute("DELETE FROM articles WHERE (kind != ? AND published < ?) OR (kind = ? AND published < ?)",
                            (LAB, _cutoff(), LAB, _cutoff(LAB))).rowcount


def missing_summaries(limit: int = 25) -> list[sqlite3.Row]:
    """Research-lab posts whose feed gave no summary (we fetch it from the article page)."""
    with connect() as conn:
        return conn.execute("SELECT * FROM articles WHERE kind = ? AND (summary IS NULL OR summary = '') "
                            "ORDER BY published DESC LIMIT ?", (LAB, limit)).fetchall()


def set_summary(article_id: int, summary: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE articles SET summary = ?, enriched_by = NULL WHERE id = ?", (summary, article_id))
