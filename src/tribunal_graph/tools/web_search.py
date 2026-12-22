import asyncio
import re
from urllib.parse import quote
from xml.etree import ElementTree

import httpx


async def _get(client, url, **params):
    response = await client.get(url, params=params)
    return response.raise_for_status()


async def _wiki(client, query, limit):
    lang = "zh" if re.search("[一-鿿]", query) else "en"
    host = f"https://{lang}.wikipedia.org"
    data = (await _get(client, host + "/w/api.php", action="opensearch",
                       search=query, limit=limit, format="json")).json()
    rows = [dict(title=t, url=u, snippet=s) for t, s, u in zip(*data[1:4])]

    async def summary(row):
        url = host + "/api/rest_v1/page/summary/" + quote(row["title"], safe="")
        row["snippet"] = (await _get(client, url)).json().get("extract", "")

    await asyncio.gather(*(summary(r) for r in rows), return_exceptions=True)
    return rows


async def _arxiv(client, query, limit):
    response = await _get(client, "https://export.arxiv.org/api/query",
                          search_query="all:" + query, max_results=limit)
    root = ElementTree.fromstring(response.content)
    return [dict(title=e.findtext("{*}title"), url=e.findtext("{*}id"),
                 snippet=e.findtext("{*}summary")) for e in root.findall("{*}entry")]


async def _ddg(client, query, limit):
    data = (await _get(client, "https://api.duckduckgo.com/", q=query,
                       format="json", no_html=1)).json()
    rows = [dict(title=data.get("Heading"), url=data.get("AbstractURL"),
                 snippet=data.get("AbstractText"))]
    rows.extend(dict(title=r["Text"][:80], url=r["FirstURL"], snippet=r["Text"])
                for r in data.get("RelatedTopics", []) if "FirstURL" in r)
    return rows


async def web_search(query: str, max_results: int = 4, timeout: float = 12.0,
                     tavily_api_key: str | None = None) -> dict:
    key = (tavily_api_key or "").strip()
    provider = "tavily" if key else "public"
    results, errors, seen = [], [], set()

    def collect(rows):
        for row in rows:
            url = (row.get("url") or "").split("#")[0].rstrip("/")
            if not url or url in seen or len(results) >= max_results:
                continue
            seen.add(url)
            snippet = row.get("snippet") or row.get("content") or ""
            results.append(dict(title=row.get("title") or url, url=row["url"],
                                snippet=" ".join(snippet.split())[:500]))

    try:
        if not query.strip() or max_results < 1:
            raise ValueError("invalid query or limit")
        async with asyncio.timeout(timeout), httpx.AsyncClient(
            timeout=timeout, headers={"User-Agent": "TribunalGraph/0.1 (course project)"}
        ) as client:
            if key:
                response = await client.post("https://api.tavily.com/search",
                                             headers={"Authorization": f"Bearer {key}"},
                                             json={"query": query, "max_results": max_results})
                collect(response.raise_for_status().json()["results"])
            else:
                semaphore = asyncio.Semaphore(2)

                async def fetch(fn):
                    async with semaphore:
                        rows = await fn(client, query, max_results)
                        collect(rows)

                for group in [(_wiki, _arxiv), (_ddg,)]:
                    outcomes = await asyncio.gather(*(fetch(fn) for fn in group),
                                                    return_exceptions=True)
                    errors.extend(f"{fn.__name__[1:]}: {type(err).__name__}"
                                  for fn, err in zip(group, outcomes) if isinstance(err, Exception))
                    if len(results) >= max_results:
                        break
    except Exception as exc:
        errors.append(type(exc).__name__)
    return dict(provider=provider, ok=bool(results), results=results,
                error=", ".join(errors) or (None if results else "No results"))
