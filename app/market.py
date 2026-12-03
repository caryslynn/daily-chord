"""Stock prices for public watchlist companies.

Uses Yahoo Finance's public chart endpoint (no key needed). It's unofficial and could
change without notice, which is fine for an internal dashboard; swap in a paid
market-data API if this goes to production.
"""
import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from .config import MARKET_BENCHMARK, TICKERS
from .sources import RSSSource

log = logging.getLogger("market")
CACHE_SECONDS = 20 * 60
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range=1mo&interval=1d"
NEWS_URL = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"


def _headlines(ticker: str) -> list[dict]:
    """Market-focused headlines for one ticker (used only to explain price moves)."""
    try:
        return RSSSource(f"Yahoo Finance {ticker}", "market", NEWS_URL.format(ticker=ticker)).fetch()
    except Exception as e:
        log.warning("Headline fetch failed for %s: %s", ticker, e)
        return []

_cache: dict = {"at": 0.0, "data": {}}
_lock = threading.Lock()


def _fetch(ticker: str) -> dict | None:
    req = urllib.request.Request(URL.format(ticker=urllib.parse.quote(ticker)), headers={"User-Agent": "Mozilla/5.0 (daily-chord)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.load(resp)["chart"]["result"][0]
    except Exception as e:
        log.warning("Price fetch failed for %s: %s", ticker, e)
        return None
    closes = result["indicators"]["quote"][0]["close"]
    points = [(datetime.fromtimestamp(t, timezone.utc).date().isoformat(), round(c, 2))
              for t, c in zip(result["timestamp"], closes) if c is not None]
    if len(points) < 2:
        return None
    price = result["meta"].get("regularMarketPrice") or points[-1][1]

    def pct(old):
        return round((price - old) / old * 100, 2) if old else None

    return {
        "ticker": ticker,
        "price": round(price, 2),
        "day": pct(points[-2][1]),
        "week": pct(points[-6][1]) if len(points) >= 6 else None,
        "month": pct(points[0][1]),
        "points": points,
    }


def clear_cache() -> None:
    """Forget cached prices so the next quotes() call fetches fresh ones."""
    with _lock:
        _cache.update(at=0.0, data={})


def quotes() -> dict[str, dict]:
    """{company: quote} for public companies + the benchmark, cached for 20 minutes.

    Each quote also carries "headlines": recent market news for that ticker.
    """
    with _lock:
        if time.time() - _cache["at"] < CACHE_SECONDS and _cache["data"]:
            return _cache["data"]
        public = {c: t for c, t in TICKERS.items() if t}
        bench_name, bench_ticker = MARKET_BENCHMARK
        with ThreadPoolExecutor(max_workers=8) as pool:
            prices = dict(zip(public, pool.map(_fetch, public.values())))
            news = dict(zip(public, pool.map(_headlines, public.values())))
            bench = pool.submit(_fetch, bench_ticker).result()
        data = {}
        for company, q in prices.items():
            if q:
                q["headlines"] = news.get(company, [])
                data[company] = q
        if bench:
            data["__benchmark__"] = dict(bench, name=bench_name)
        if data:
            _cache.update(at=time.time(), data=data)
        return data


def sparkline(points: list[tuple[str, float]], width: int = 120, height: int = 34) -> dict:
    """SVG geometry for a small one-series line chart (with per-day hover targets)."""
    values = [v for _, v in points]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    pad = 3
    step = (width - 2 * pad) / max(1, len(values) - 1)
    coords = [(round(pad + i * step, 1), round(pad + (hi - v) / span * (height - 2 * pad), 1))
              for i, v in enumerate(values)]
    return {
        "width": width, "height": height,
        "path": " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(coords)),
        "last": coords[-1],
        "hover": [{"x": x, "y": y, "w": step, "label": f"{d}: ${v:,.2f}"} for (x, y), (d, v) in zip(coords, points)],
    }
