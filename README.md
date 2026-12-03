# Daily Chord 🎵

Tech & security news, in harmony: a daily brief, a weekly mix, and the real-world impact.

A card feed of tech and security news about the big players, scored for an AI-focused security team.

## Run

```bash
cd ~/tech-news
.venv/bin/uvicorn app.main:app --reload      # http://localhost:8000
```

First-time setup (already done on this machine):
```bash
/opt/homebrew/bin/python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## Layout

| File | What it does |
|---|---|
| `app/config.py` | Watchlist companies, categories, refresh interval, AI settings |
| `app/sources.py` | Pluggable sources (`RSSSource`, `CisaKevSource`); add new ones here |
| `app/store.py` | SQLite storage, company matching, queries |
| `app/enrich.py` | Rules engine (always on) + Claude summarizer (when credentials exist) |
| `app/cluster.py` | Groups articles about the same story; finds trending themes |
| `app/trust.py` | Relevance score + the plain-English accuracy & bias check |
| `app/impact.py` | Who each story matters to; joins news with market data |
| `app/market.py` | Stock prices (Yahoo Finance public chart endpoint; unofficial, may change) |
| `app/main.py` | FastAPI routes: `/` Today, `/week`, `/impact`, `/all`, JSON at `/api/stories` |
| `templates/` | `base.html` layout + ranking key, `_card.html` card, one file per tab |
| `static/style.css` | All styling (colors are CSS variables at the top) |

## Tabs

- **Start here** (landing page): why every source has an angle, how to check things yourself, research resources
- **Today**: the 10 stories worth knowing, plus the "Now playing" live feed
- **This week**: stats, big themes, top 5, and top 3 per topic; built for the weekly presentation
- **Real-world impact**: stock moves next to each company's news, plus stories grouped by who they affect
- **AI demand**: which cyber product areas this week's news suggests big AI companies need (`app/demand.py`, areas in `config.DEMAND_AREAS`)
- **Cyber research**: posts from 15 research labs (kept out of the news tabs, 30-day window), mapped to product areas, with a research-vs-news comparison (`app/research.py`)
- **All stories**: everything, with search, filters, and Newest / Top stories sorting

Breaking news: a story first reported in the last 6 hours by 3+ independent outlets and rated must-know gets a banner on every page and leads Today.

The ↻ Refresh button re-fetches everything (live app) or loads the newest edition (website); pages also auto-refresh every 20 minutes.

## Turning on Claude summaries

The app auto-detects credentials. Any one of these works, then restart the server:

- `export ANTHROPIC_API_KEY=...` (key from console.anthropic.com or your team)
- `ant auth login` (Anthropic CLI profile)
- Company gateway: ask your platform team; Bedrock/Vertex need a small client change in `enrich.py`

Settings: `TECHNEWS_AI=off` disables it; `TECHNEWS_AI_MAX` caps articles summarized per refresh (default 40);
`TECHNEWS_MODEL` picks the model (default `claude-opus-5-5`).

## Adding a source (e.g. X/Twitter later)

```python
class XSource(Source):
    def fetch(self) -> list[dict]:
        # call the official X API, then return [article(link=..., title=..., summary=...,
        #     published=..., source=self.name, kind="social"), ...]
```
Then add `XSource("X: @someaccount", "social")` to `SOURCES`.

## Sharing it: GitHub Pages (static website)

`python -m app.export` fetches the news and writes the whole site as plain HTML to `public/`.
`.github/workflows/pages.yml` runs that every 20 minutes on GitHub Actions and publishes it with GitHub Pages.

- The site is public but unlisted: search engines are asked not to index it.
- The news database is carried between runs with the Actions cache. If it's ever evicted,
  "This week" starts over and fills back up within a few days.
- GitHub pauses scheduled workflows in repos with no activity for 60 days; re-enable under the Actions tab.
- Search, filters and sorting run in the browser, so they work on the static site.
- Stock prices come from Yahoo Finance's free, unofficial endpoint; its terms don't really cover
  republishing. Fine for a small unlisted site; use a licensed data API for anything bigger.
