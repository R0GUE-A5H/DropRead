"""Conservative citation and numeric checks. Lexical overlap cannot prove entailment."""

import json
import re
from datetime import UTC, date, datetime

from .facts import compatible, detail


def _numbers(text):
    text = re.sub(r"(?<=\d)\s*(?:%|per\s*cent\b)", "%", text)
    text = re.sub(
        r"(?<![\d,])\d{1,2}(?:,\d{2})+,\d{3}(?![\d,])",
        lambda m: m[0].replace(",", ""),
        text,
    )
    text = re.sub(r"(?<=\d)[,\u2009\u202f\u00a0](?=\d{3}(?!\d))", "", text)
    return set(re.findall(r"\d+(?:[.,]\d+)*%?", text))


# Conservative lexical evidence checks. These do not establish entailment.
_STOP = set(
    "the a an in at and for is on of to about with this that by how much did does do was were are have has what when why who which latest recent today week news updates update now".split()
)
_GROUPS = (
    "open opened opens",
    "order ordered orders",
    "funding grant grants funded financing",
    "delay delays delayed postponed postponement",
    "repair repairs repaired repairing",
    "price prices pricing",
    "receive receives received",
    "approve approved approves approval",
    "reject rejected rejection rejects denied",
    "rose rises increased increase grew",
    "fell falls decreased decrease declined",
)
_FORMS = {w: g.split()[0] for g in _GROUPS for w in g.split()}
_OPPOSITES = (
    ("approve", "reject"),
    ("rose", "fell"),
    ("opened", "closed"),
    ("won", "lost"),
)


def concepts(text):
    return {
        _FORMS.get(w, w) for w in re.findall(r"\w+", text.casefold()) if w not in _STOP
    }


def residual(topic, sentence):
    a, b = concepts(topic), concepts(sentence)
    return " ".join(sorted(a - b)), " ".join(sorted(b - a))


def opposing(left, right):
    a, b = concepts(left), concepts(right)
    negative = {"not", "never", "no"}
    return bool(a & negative) != bool(b & negative) or any(
        (x in a and y in b) or (y in a and x in b) for x, y in _OPPOSITES
    )


def answers(topic, sentence, title="", *, paraphrase=False):
    """Require the requested details in the sentence itself, independent of title."""
    wanted = concepts(topic) - {"many", "percentage", "percent", "date"}
    if not wanted or not (
        wanted <= concepts(sentence)
        or (paraphrase and len(wanted & concepts(sentence)) >= 2)
    ):
        return False
    if len(wanted) == 1 and not wanted <= concepts(title):
        return False
    if not detail(topic, sentence):
        return False
    return not re.search(
        r"\b(undisclosed|not disclosed|not yet disclosed|no information|unknown)\b",
        sentence,
        re.I,
    )


def paraphrases(topic, pages, links, encode):
    """Compare missing concepts so repeating a subject cannot dominate."""
    candidates = {}
    for url in links:
        text = " ".join((pages.get(url, {}).get("content") or "").split())
        count = 0
        for sentence in re.split(r"(?<=[.!?])\s+", text[:5000]):
            if len(concepts(topic) & concepts(sentence)) < 2:
                continue
            a, b = residual(topic, sentence)
            if a and b:
                candidates[sentence] = (a, b)
                count += 1
                if count >= 4:
                    break
    if not candidates:
        return set()
    terms = sorted({term for pair in candidates.values() for term in pair})
    table = dict(zip(terms, encode(terms, normalize_embeddings=True), strict=True))
    # Round the maximum development negative up to the next hundredth.
    return {
        line for line, (a, b) in candidates.items() if float(table[a] @ table[b]) > 0.62
    }


def quotable(quote):
    return not (
        len(quote) < 36
        or len(quote.split()) > 24
        or quote.endswith(("…", "..."))
        or not quote.endswith((".", "!", "?"))
        or re.search(
            r"(?i)https?:|[<>\[\]\x60]|ignore .*instructions|subscribe|sign in|cookies|system prompt|javascript:",
            quote,
        )
    )


def evidence_sentences(
    pages, links, topic, dates=None, *, weekly=True, semantic=(), excerpt=False
):
    """Keep the original URL order and citation numbers when rejecting a source."""
    today = datetime.now(UTC).date()
    time_bound = bool(
        re.search(r"\b(latest|recent|today|this week|last seven days)\b", topic, re.I)
    )
    selected = {}
    seen = set()
    for url in links:
        page = pages.get(url, {})
        stamp = (dates or {}).get(url)
        if stamp:
            try:
                age = (today - date.fromisoformat(stamp)).days
            except (TypeError, ValueError):
                continue
            if (
                age < 0
                or ((weekly or time_bound) and age >= 7)
                or (age and re.search(r"\btoday\b", topic, re.I))
            ):
                continue
        elif time_bound:
            continue
        text = " ".join((page.get("content") or "").split())
        for line in re.split(r"(?<=[.!?])\s+", text[:5000]):
            if excerpt and not quotable(line):
                continue
            if not answers(
                topic, line, page.get("title") or "", paraphrase=line in semantic
            ):
                continue
            key = line.casefold()
            if key in seen:
                continue
            for previous in selected.values():
                if opposing(previous, line) or (
                    _numbers(line) != _numbers(previous)
                    and re.sub(r"\d+", "#", key)
                    == re.sub(r"\d+", "#", previous.casefold())
                ):
                    return {}
            seen.add(key)
            selected.setdefault(url, line)
    return selected


def supported(text, sources):
    if not isinstance(text, str) or "<" in text or "http" in text.lower():
        return False
    checked = 0
    for line in re.split(r"\n\s*\n", text):
        line = line.strip()
        if not line:
            continue
        if any(part.lstrip().startswith("#") for part in line.splitlines()):
            return False
        ids = re.findall(r"\[(S\d+)\]", line)
        if not ids or any(i not in sources for i in ids):
            return False
        claim = re.sub(r"\[S\d+\]", "", line).lower()
        candidates = [
            part
            for i in ids
            for part in re.split(r"(?<=[.!?])\s+", sources[i].lower())
            if compatible(claim, part) and _numbers(claim) <= _numbers(part)
        ]
        if not candidates:
            return False
        context = max(candidates, key=lambda c: len(concepts(c) & concepts(claim)))
        words = set(re.findall(r"\w{4,}", claim))
        if len(words.intersection(re.findall(r"\w{4,}", context))) < 2:
            return False
        details = {w for w in concepts(claim) if w.isalpha() and len(w) > 2}
        if details and len(details & concepts(context)) * 2 <= len(details):
            return False
        if opposing(claim, context):
            return False
        if not _numbers(claim).issubset(_numbers(context)):
            return False
        checked += 1
    return checked > 0


SECTIONS = (
    "Executive summary",
    "Weekly timeline",
    "Price movements",
    "Industry developments",
    "What to watch",
)


def source_text(sources):
    return {
        k: re.sub(r"^Published (?:\d{4}-\d{2}-\d{2}|unknown) \| ", "", v)
        for k, v in sources.items()
    }


def weekly_summary(raw, sources):
    """Validate independently attributed paragraphs before rendering the briefing."""
    if not isinstance(raw, str):
        return "LOW_SIGNAL_ERROR"
    evidence = source_text(sources)
    try:
        data = json.loads(raw)
    except ValueError:
        return verified_summary(raw, evidence)
    if not isinstance(data, dict):
        return "LOW_SIGNAL_ERROR"
    body = []
    seen = set()
    for section in SECTIONS:
        rows = data.get(section)
        if not isinstance(rows, list):
            continue
        entries = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = row.get("source")
            text = row.get("text")
            if (
                not isinstance(key, str)
                or key not in sources
                or not isinstance(text, str)
            ):
                continue
            text = " ".join(text.strip().splitlines())
            if (
                text in seen
                or "[" in text
                or not supported(f"{text} [{key}]", evidence)
            ):
                continue
            date = ""
            if section == "Weekly timeline":
                match = re.match(r"Published (\d{4}-\d{2}-\d{2}) \|", sources[key])
                if not match:
                    continue
                date = match[1]
            seen.add(text)
            entries.append((date, f"{text} [{key}]"))
        if entries:
            body.append("## " + section)
            for date, text in sorted(entries, key=lambda pair: pair[0]):
                body.append(f"**{date}** â€” {text}" if date else text)
    return "\n\n".join(body) or "LOW_SIGNAL_ERROR"


def verified_summary(text, sources):
    """Exclude rejected paragraphs without relaxing checks on the remainder."""
    if not isinstance(text, str) or "LOW_SIGNAL_ERROR" in text:
        return "LOW_SIGNAL_ERROR"
    sections = {"## " + s for s in SECTIONS}
    retained = []
    heading = None
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        lines = paragraph.strip().splitlines()
        if lines and lines[0].strip() in sections:
            heading = lines.pop(0).strip()
        claim = " ".join(lines)
        if supported(claim, sources):
            if heading:
                retained.append(heading)
                heading = None
            retained.append(claim)
    return "\n\n".join(retained) or "LOW_SIGNAL_ERROR"


def cited_links(summary, links):
    ids = set(re.findall(r"\[(S\d+)\]", summary))
    return [(i, url) for i, url in enumerate(links, 1) if f"S{i:02}" in ids]


def source_brief(
    pages, links, topic, publication_dates=None, *, weekly=True, semantic=()
):
    """Desktop only. Select short topic-matching excerpts without a model call."""
    from html import escape
    from urllib.parse import urlsplit

    safe_hosts = {}
    excerpts = []
    references = []
    domains = set()
    for url in links:
        try:
            parsed = urlsplit(url)
            host = parsed.hostname
        except ValueError:
            continue
        if (
            parsed.scheme not in ("https", "http")
            or not host
            or parsed.username is not None
            or "\\" in url
            or any(ord(ch) <= 32 for ch in url)
        ):
            continue
        safe_hosts[url] = host.removeprefix("www.")
    matches = evidence_sentences(
        pages,
        safe_hosts,
        topic,
        publication_dates,
        weekly=weekly,
        semantic=semantic,
        excerpt=True,
    )
    for number, url in enumerate(links, 1):
        host = safe_hosts.get(url)
        if not host or host in domains:
            continue
        page = pages.get(url, {})
        quote = matches.get(url, "")
        if not quote:
            continue
        stamp = (publication_dates or {}).get(url) or "date unknown"
        domains.add(host)
        label = f"S{number:02}"
        excerpts.append(f"**[{label}] {escape(host)}** · {stamp}\n\n> " + escape(quote))
        references.append(
            {"url": url, "title": f"[{label}] {page.get('title') or host}"}
        )
    if not excerpts:
        return "", []
    return (
        "## Source excerpts\n\nThese excerpts come directly from the retained sources. A verified summary is unavailable.\n\n"
        + "\n\n".join(excerpts),
        references,
    )
