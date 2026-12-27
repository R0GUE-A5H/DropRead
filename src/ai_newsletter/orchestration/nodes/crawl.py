import asyncio
import logging
import re
import uuid
from collections import defaultdict
from urllib.parse import urlparse

import trafilatura
from sqlalchemy import select

from src.ai_newsletter.database.engine import async_session
from src.ai_newsletter.models.models import Digest
from src.ai_newsletter.orchestration.states import GraphState
from src.ai_newsletter.utils.shared import update_status
from src.ai_newsletter.utils.ssrf import fetch_html, is_safe_url

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

MAX_CONCURRENCY = 3
SNIPPET_ONLY_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "twitter.com",
    "x.com",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
}

_domain_stats: dict[str, dict] = defaultdict(lambda: {"attempts": 0, "failures": 0})


def record_domain_result(domain: str, failed: bool) -> None:
    _domain_stats[domain]["attempts"] += 1
    if failed:
        _domain_stats[domain]["failures"] += 1


def should_skip_fast_fetch(domain: str) -> bool:
    """Auto-learned: skip fast fetch if domain has 100% failure rate after 2+ attempts."""
    stats = _domain_stats.get(domain)
    if not stats or stats["attempts"] < 2:
        return False
    return (stats["failures"] / stats["attempts"]) >= 1.0


def should_degrade_to_snippet(url: str) -> bool:
    domain = urlparse(url).netloc.lower()
    return any(d in domain for d in SNIPPET_ONLY_DOMAINS) or url.lower().endswith(
        (".pdf", ".doc", ".docx")
    )


def is_waf_challenge(html: str) -> bool:
    """Strict WAF detection. Only matches real challenge pages, not article content."""
    if not html:
        return False
    title_match = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.DOTALL)
    title = title_match.group(1).strip().lower() if title_match else ""
    waf_titles = [
        "just a moment",
        "access denied",
        "verify you are human",
        "captcha",
        "cloudflare",
        "security check",
        "ddos protection",
    ]
    if any(w in title for w in waf_titles):
        return True

    head_match = re.search(r"<head[^>]*>(.*?)</head>", html, re.I | re.DOTALL)
    head = head_match.group(1) if head_match else ""
    waf_head = [
        r"challenge-platform",
        r"cf-chl",
        r"turnstile",
        r"hcaptcha",
        r"ray id",
        r"cf-ray",
        r"imperva",
        r"perimeterx",
        r"datadome",
    ]
    if any(re.search(p, head, re.I) for p in waf_head):
        return True

    body_match = re.search(r"<body[^>]*>(.*?)</body>", html, re.I | re.DOTALL)
    body = body_match.group(1) if body_match else ""
    waf_body = [
        r'<div[^>]*id=["\']cf-challenge',
        r'<form[^>]*action=["\'].*challenge.*["\']',
        r'data-sitekey=["\']',
        r"cf-challenge-form",
        r"turnstile-container",
    ]
    return any(re.search(p, body, re.I) for p in waf_body)


def is_valid_extraction(result: dict) -> tuple[bool, str]:
    if "error" in result:
        return False, result["error"]

    content = result.get("content", "")
    html = result.get("raw_html", "")

    if not content or len(content.strip()) < 150:
        return False, "extracted_content_too_short"
    if len(content.split()) < 30:
        return False, "word_count_below_threshold"
    if is_waf_challenge(html[:50000]):
        return False, "waf_challenge_detected"

    return True, "ok"


async def fast_fetch(url: str, timeout: float = 25.0) -> dict:
    try:
        html = (await asyncio.to_thread(fetch_html, url, timeout)).decode(
            "utf-8", "replace"
        )
    except Exception:
        return {"url": url, "error": "fetch_failed", "raw_html": ""}
    try:
        extracted = await asyncio.to_thread(
            trafilatura.bare_extraction,
            html,
            include_comments=False,
            include_tables=True,
            with_metadata=True,
            as_dict=True,
        )
    except Exception as e:
        return {
            "url": url,
            "error": f"trafilatura_error: {str(e)[:100]}",
            "raw_html": html,
        }
    content = extracted.get("text", "") if extracted else ""
    return {
        "url": url,
        "title": extracted.get("title") if extracted else None,
        "content": content,
        "raw_html": html,
    }


async def crawl_one(url: str, snippet: str = "") -> dict:
    if should_degrade_to_snippet(url):
        if snippet and len(snippet.strip()) > 40:
            return {
                "url": url,
                "title": None,
                "content": snippet,
                "source_type": "snippet",
            }
        return {"url": url, "error": "skipped_non_article"}

    domain = urlparse(url).netloc.lower()

    if not should_skip_fast_fetch(domain):
        result = await fast_fetch(url)
        valid, reason = is_valid_extraction(result)
        record_domain_result(domain, failed=not valid)

        if valid:
            result.pop("raw_html", None)
            return result

        logger.info("Fast path failed")
    else:
        logger.info("Skipping fast fetch after repeated failures")

    if snippet and len(snippet.strip()) > 40:
        logger.info("Using snippet fallback")
        return {"url": url, "title": None, "content": snippet, "source_type": "snippet"}

    return {"url": url, "error": "all_paths_failed"}


async def web_crawl(
    urls: list[str], snippets: dict[str, str] | None = None, *, deadline: float = 100
) -> list[dict]:
    snippets = snippets or {}
    safe_urls = await asyncio.to_thread(lambda: [u for u in urls if is_safe_url(u)])
    if len(safe_urls) < len(urls):
        logger.warning(f"Blocked {len(urls) - len(safe_urls)} unsafe URLs")
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

    async def bounded_crawl(u: str):
        async with semaphore:
            try:
                return await asyncio.wait_for(
                    crawl_one(u, snippets.get(u, "")), timeout=10.0
                )
            except TimeoutError:
                logger.warning("Crawler slot timed out")
                if snippets.get(u):
                    return {
                        "url": u,
                        "title": None,
                        "content": snippets[u],
                        "source_type": "snippet",
                    }
                return {"url": u, "error": "task_execution_timeout"}

    tasks = [asyncio.create_task(bounded_crawl(url)) for url in safe_urls]
    if not tasks:
        return []
    try:
        await asyncio.wait(tasks, timeout=deadline)
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        results = await asyncio.gather(*tasks, return_exceptions=True)
    return [r for r in results if isinstance(r, dict)]


def run_crawler_in_thread(
    urls: list[str], snippets: dict[str, str] | None = None
) -> list[dict]:
    return asyncio.run(web_crawl(urls, snippets))


async def node_web_crawl(state: GraphState) -> dict:
    async with async_session() as db:
        digest_exists = await db.execute(
            select(Digest.id).where(Digest.id == uuid.UUID(state["digest_id"]))
        )
        if not digest_exists.scalar_one_or_none():
            logger.warning(
                f"Kill switch: Digest {state['digest_id']} deleted. Halting crawl."
            )
            raise RuntimeError("Digest was deleted by user. Pipeline halted.")

    urls = list(dict.fromkeys(state.get("search_links", [])))
    snippets = state.get("search_snippets", {})
    logger.info(f"Starting crawl for {len(urls)} URLs")

    if not urls:
        await update_status(state, "running", "No URLs to crawl")
        return {"state_result_page": {}}

    await update_status(state, "running", "Crawling Internet...")
    try:
        result_pages = await asyncio.wait_for(web_crawl(urls, snippets), timeout=110.0)
    except TimeoutError:
        logger.warning("Global crawl timeout boundary breached.")
        result_pages = []

    new_pages = {}
    logger.info(f"Crawl results: {len(result_pages)} raw results")

    for page in result_pages:
        if isinstance(page, Exception) or "error" in page:
            if isinstance(page, Exception):
                logger.warning("Crawl exception")
            else:
                logger.debug("Skipped invalid result")
            continue
        content = page.get("content", "").strip()
        if len(content) > 50:
            new_pages[page["url"]] = {
                "title": page.get("title"),
                "content": content,
                "source_type": page.get("source_type", "full"),
            }

    logger.info(f"Crawl complete: {len(new_pages)} valid pages")
    return {"state_result_page": new_pages}
