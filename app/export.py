"""Build the static website: fetch news, then render every page to plain HTML files.

    python -m app.export            # writes ./public  (what GitLab Pages serves)
    python -m app.export --no-fetch # re-render from the existing database only

GitLab CI runs this every hour (see .gitlab-ci.yml).
"""
import shutil
import sys

from starlette.requests import Request

from . import main, store
from .config import BASE_DIR

OUT = BASE_DIR / "public"


def _request(path: str) -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "query_string": b"", "headers": []})


def build(fetch: bool = True) -> None:
    store.init()
    if fetch:
        main.refresh(everything=True)
    main.templates.env.globals["static"] = True  # links become week.html etc., hide the refresh button
    try:
        pages = {
            "index.html": main.start(_request("/")),
            "today.html": main.today(_request("/today")),
            "demand.html": main.demand_page(_request("/demand")),
            "research.html": main.research_page(_request("/research")),
            "week.html": main.week(_request("/week")),
            "impact.html": main.impact(_request("/impact")),
            "all.html": main.feed(_request("/all")),
        }
    finally:
        main.templates.env.globals["static"] = False
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(BASE_DIR / "static", OUT / "static")
    built = main.state["last_refresh"].isoformat() if main.state["last_refresh"] else ""
    (OUT / "version.json").write_text(f'{{"built": "{built}"}}')  # lets the Refresh button spot a new edition
    for name, response in pages.items():
        (OUT / name).write_bytes(response.body)
        print(f"  wrote public/{name} ({len(response.body) // 1024} KB)")
    print(f"Done: {main.state['last_summary']}")


if __name__ == "__main__":
    build(fetch="--no-fetch" not in sys.argv)
