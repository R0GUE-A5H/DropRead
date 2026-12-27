"""Optional local news discovery and selection across dates and publishers."""

import asyncio
import json
import logging
import re
from collections import Counter
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from lxml import etree

logger = logging.getLogger(__name__)


def coverage(urls, dates, today):
    """Age in UTC calendar days. Unknown publication dates stay unknown."""
    from datetime import date

    hosts = set()
    known = []
    for url in dict.fromkeys(urls):
        hosts.add((urlsplit(url).hostname or "").removeprefix("www."))
        try:
            known.append((today - date.fromisoformat(dates[url])).days)
        except (KeyError, TypeError, ValueError):
            continue
    return dict(
        publishers=len(hosts - {""}),
        dated=len(known),
        publication_days=len(set(known)),
        unknown_dates=len(set(urls)) - len(known),
        oldest_age_days=max(known, default=None),
        future_dates=sum(a < 0 for a in known),
    )


LANGUAGE = "en"
FEEDS = {
    "bbc": "https://feeds.bbci.co.uk/news/technology/rss.xml",
    "business": "https://feeds.bbci.co.uk/news/business/rss.xml",
    "techcrunch": "https://techcrunch.com/feed/",
    "google": "https://news.google.com/rss/search",
    "gdelt": "https://api.gdeltproject.org/api/v2/doc/doc",
}


def words(value):
    return set(re.findall(r"\w+", value.casefold()))


def parse_feed(raw, topic):
    root = etree.fromstring(
        raw, etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    )
    if root.getroottree().docinfo.doctype:
        raise ValueError("DTD disabled")
    wanted = words(topic) - {"the", "and", "for", "in", "on", "of", "news", "latest"}
    results = []
    for item in root.iter("item"):
        title = item.findtext("title") or ""
        description = item.findtext("description") or ""
        if not wanted.intersection(words(title + " " + description)):
            continue
        try:
            date = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (ValueError, TypeError, OverflowError):
            continue
        results.append(
            dict(
                url=item.findtext("link"),
                title=title,
                publishedAt=date.isoformat(),
                description=description,
            )
        )
    return results


async def fetch_feed(client, name, topic):
    params = {}
    if name == "google":
        params = dict(q=topic + " when:7d", hl="en-US", gl="US", ceid="US:en")
    elif name == "gdelt":
        params = dict(
            query=topic, mode="artlist", format="json", timespan="7d", maxrecords=50
        )
    try:
        async with (
            asyncio.timeout(10),
            client.stream("GET", FEEDS[name], params=params) as response,
        ):
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                raw.extend(chunk)
                if len(raw) > 1500000:
                    return []
        if name != "gdelt":
            return parse_feed(bytes(raw), topic)
        result = []
        for item in json.loads(raw)["articles"]:
            # GDELT reports first observation, not necessarily publication.
            seen = datetime.strptime(item["seendate"], "%Y%m%dT%H%M%SZ").replace(
                tzinfo=UTC
            )
            result.append(
                dict(url=item["url"], title=item["title"], seenAt=seen.isoformat())
            )
        return result
    except (
        httpx.HTTPError,
        TimeoutError,
        ValueError,
        TypeError,
        KeyError,
        etree.XMLSyntaxError,
    ) as exc:
        logger.info("Skipping %s (%s)", name, type(exc).__name__)
        return []


async def supplements(topic):
    async with httpx.AsyncClient(timeout=8, trust_env=False) as client:
        groups = await asyncio.gather(
            *(fetch_feed(client, name, topic) for name in FEEDS)
        )
    return dict(zip(FEEDS, groups, strict=True))


def focus_terms(topic):
    return words(topic) - set(
        "latest market price prices news updates recent trends analysis forecast today and the for in of on new".split()
    )


def choose(urls, pages, dates, limit, *, topic=""):
    """Prioritize unseen dates then distinct outlets within the ranked pool."""
    pool = []
    seen = []
    for url in urls:
        title = words(pages[url].get("title") or "")
        if len(title) >= 5 and any(
            len(title & other) >= 0.8 * len(title | other) for other in seen
        ):
            continue
        if len(title) >= 5:
            seen.append(title)
        pool.append(url)
    hosts = {u: (urlsplit(u).hostname or "").removeprefix("www.") for u in pool}
    focus = focus_terms(topic)

    def unrelated(url):
        page = pages[url]
        terms = words((page.get("title") or "") + " " + (page.get("description") or ""))
        return bool(focus) and not any(t in terms or t + "s" in terms for t in focus)

    off_topic = {url: unrelated(url) for url in pool}
    used_days = Counter()
    used_hosts = Counter()
    chosen = []
    while pool and len(chosen) < limit:
        url = min(
            pool,
            key=lambda u: (
                off_topic[u],
                used_days[dates.get(u)],
                used_hosts[hosts[u]],
                pages[u].get("source_type") == "snippet",
            ),
        )
        pool.remove(url)
        chosen.append(url)
        used_days[dates.get(url)] += 1
        used_hosts[hosts[url]] += 1
    return chosen
