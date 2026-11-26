"""Веб-поиск кодом через ddgs (DuckDuckGo, без ключа). LLM сама не ищет — URL проверяемы."""
from . import common

BLOCKED = ("bing.com/aclick", "duckduckgo.com/y.js")


def _ddgs_text(query, n):
    from ddgs import DDGS

    return DDGS().text(query, max_results=n)


def search(queries, n, stage, item_id, text_fn=_ddgs_text):
    seen, out = set(), []
    for q in queries:
        try:
            rows = text_fn(q, n) or []
        except Exception as e:  # noqa: BLE001 — поиск не должен ронять конвейер
            common.log("search_error", stage=stage, item=item_id, query=q, error=str(e)[:200])
            rows = []
        for r in rows:
            url = r.get("href", "")
            if not url or url in seen or any(b in url for b in BLOCKED):
                continue
            seen.add(url)
            out.append({"url": url, "title": r.get("title", ""), "snippet": r.get("body", "")[:300]})
    common.log("search", stage=stage, item=item_id, queries=queries, urls=[s["url"] for s in out])
    return out


def format_sources(sources):
    lines = [f"[{i + 1}] {s['url']} | {s['title']} | {s['snippet']}" for i, s in enumerate(sources)]
    return "\n".join(lines) or "(источников нет)"
