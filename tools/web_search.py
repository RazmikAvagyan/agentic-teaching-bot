"""Web search with DuckDuckGo (ddgs) plus a check that each URL really loads."""

import sys
from urllib.parse import urlparse

import httpx
from ddgs import DDGS

# Backends that return real result URLs ("brave" returns relative /go/v1/ redirect links).
BACKENDS = "bing, google, yahoo"
BLOCKED_DOMAINS =("pinterest.", "facebook.com", "tiktok.com", "instagram.com")
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


def _blocked(url):
    """True if the URL's domain is on the blocklist."""
    host = urlparse(url).netloc.lower()
    return any(d in host for d in BLOCKED_DOMAINS)


def search_web(query, max_results=5):
    """Search the web via ddgs (one retry, engines are flaky). Returns (results, error); never raises."""
    for attempt in range(2):
        try:
            raw = DDGS().text(query, max_results=max_results, backend=BACKENDS) or []
            break
        except Exception as e:
            if attempt == 1:
                return [], f"Search failed for '{query}': {type(e).__name__}: {e}"[:200]

    results = [
        {"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
        for r in raw
        if r.get("href", "").startswith("http") and not _blocked(r["href"])
    ]
    return results, None


def verify_url(url):
    """True if the URL answers a GET with status < 400."""
    try:
        resp = httpx.get(url, follow_redirects=True, timeout=8,
                         headers={"User-Agent": USER_AGENT})
        return resp.status_code < 400
    except Exception:
        return False


def search_and_verify(queries, per_query=5, max_total=8):
    """Run several queries, dedupe by URL, keep only URLs that load. Returns (results, errors)."""
    results, errors, seen = [], [], set()
    for query in queries:
        found, err = search_web(query, per_query)
        if err:
            errors.append(err)
        for r in found:
            key = r["url"].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            if verify_url(r["url"]):
                results.append(r)
            if len(results) >= max_total:
                return results, errors
    return results, errors


if __name__ == "__main__":
    query = sys.argv[1] if len(sys.argv) > 1 else "retrieval augmented generation tutorial"
    results, errors = search_and_verify([query])
    print(f"{len(results)} verified results for '{query}':\n")
    for r in results:
        print(f"- {r['title']}\n  {r['url']}\n  {r['snippet'][:100]}\n")
    for e in errors:
        print("Error:", e)
