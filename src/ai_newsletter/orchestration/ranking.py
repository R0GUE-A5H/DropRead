"""Shared retrieval primitives for the desktop graph and offline evaluation."""

import math
import re
import statistics as stats


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - set(
        "the a in with for is on of and to".split()
    )


def fuse(*rankings):
    scores = {}
    for ranking in rankings:
        for pos, key in enumerate(ranking):
            scores[key] = scores.get(key, 0) + 1 / (60 + pos)
    return sorted(scores, key=lambda key: -scores[key])


def bm25_index(corpus):
    from collections import Counter

    docs = {
        key: Counter(re.findall(r"\w+", " ".join(row).lower()))
        for key, row in corpus.items()
    }
    df = Counter(term for doc in docs.values() for term in doc)
    if not df:
        return lambda q: []
    avg = stats.mean(sum(d.values()) for d in docs.values())

    def bm25(q):
        scores = {}
        for key, doc in docs.items():
            norm = 1.2 * (0.25 + 0.75 * sum(doc.values()) / avg)
            scores[key] = sum(
                math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
                * doc[t]
                * 2.2
                / (doc[t] + norm)
                for t in tokens(q)
                if t in doc
            )
        return sorted((k for k in scores if scores[k]), key=lambda k: -scores[k])

    return bm25
