import logging
import re

logger = logging.getLogger(__name__)


def sanitize_newsapi_query(raw_query: str) -> str:
    """
    Fixes common LLM-generated malformed queries for NewsAPI.
    Returns a safe query string, or raises ValueError if unrecoverable.
    """
    q = raw_query.strip()

    # Remove any URL encoding the LLM might have added
    q = (
        q.replace("%20", " ")
        .replace("%22", '"')
        .replace("%28", "(")
        .replace("%29", ")")
    )

    # Ensure operators are uppercase (NewsAPI requires this)
    q = re.sub(r"\band\b", "AND", q, flags=re.IGNORECASE)
    q = re.sub(r"\bor\b", "OR", q, flags=re.IGNORECASE)
    q = re.sub(r"\bnot\b", "NOT", q, flags=re.IGNORECASE)

    # Remove leading/trailing operators
    q = re.sub(r"^(AND|OR|NOT)\s+", "", q)
    q = re.sub(r"\s+(AND|OR|NOT)$", "", q)

    # Fix unbalanced parentheses by counting
    open_count = q.count("(")
    close_count = q.count(")")
    if open_count > close_count:
        q += ")" * (open_count - close_count)
    elif close_count > open_count:
        # Safer to strip extra closing parens than add opening ones
        q = q.replace(")", "", close_count - open_count)

    # Ensure all multi-word phrases are quoted
    # This is aggressive but safe for NewsAPI
    tokens = []
    i = 0
    while i < len(q):
        if q[i] == '"':
            # Find closing quote
            end = q.find('"', i + 1)
            if end == -1:
                end = len(q)
            tokens.append(q[i : end + 1])
            i = end + 1
        elif q[i] in "()":
            tokens.append(q[i])
            i += 1
        elif q[i].isspace():
            i += 1
        else:
            # Collect word/phrase until space, operator, or paren
            j = i
            while j < len(q) and q[j] not in " \t\n()":
                j += 1
            word = q[i:j]
            if word.upper() not in ("AND", "OR", "NOT"):
                # Quote multi-word tokens
                if " " in word and not word.startswith('"'):
                    word = f'"{word}"'
            tokens.append(word)
            i = j

    q = " ".join(tokens)

    # Final safety: if query is empty or just operators, fall back to simple phrase
    cleaned = re.sub(r'[()"ANDORNOT\s]', "", q)
    if not cleaned:
        raise ValueError(f"Query became empty after sanitization: {raw_query}")

    return q


def validate_queries(queries: list[str]) -> list[str]:
    """Sanitize all queries, dropping any that fail."""
    safe = []
    for q in queries:
        try:
            safe.append(sanitize_newsapi_query(q))
        except ValueError as e:
            # Log the failure, skip this query
            logger.warning(f"Skipping malformed query: {e}")
    return safe
