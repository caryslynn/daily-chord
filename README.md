# Signal: Tech & Security TL;DR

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

- **Today**: the 10 stories worth knowing, for a daily check-in
- **This week**: stats, big themes, top 5, and top 3 per topic; built for the weekly presentation
- **Real-world impact**: stock moves next to each company's news, plus stories grouped by who they affect
- **All stories**: everything, with filters and sorting by newest / importance / relevance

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

## Sharing it: GitLab Pages (static website)

`python -m app.export` fetches the news and writes the whole site as plain HTML to `public/`.
`.gitlab-ci.yml` runs that in GitLab CI and publishes `public/` with GitLab Pages.

One-time setup in GitLab:
1. Create a **private** project and push this folder to it.
2. **Settings > General > Visibility > Pages**: "Only project members" (coworkers need project access to view).
3. **Build > Pipeline schedules**: add one with interval `0 * * * *` so the site refreshes hourly.
4. Find the site address under **Deploy > Pages**.

Notes:
- The CI runner needs internet access to reach the news feeds and Yahoo Finance.
- The news database is carried between runs with the CI cache. If the cache is cleared, the
  "This week" tab starts over and fills back up within a few days.
- Search, filters and sorting run in the browser, so they work on the static site.
