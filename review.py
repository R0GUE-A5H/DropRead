"""Local fixture relevance and citation review. Never loads provider data."""

import argparse
import csv
import json
from pathlib import Path
from statistics import mean

from briefing.sources import CORPUS, qualified, render


def packet(queries):
    rows = []
    for query in queries:
        answer = render(query)
        for block in answer.split("\n\n"):
            head, _, excerpt = block.partition("\n")
            key = head[1:4] if head.startswith("[") else ""
            rows.append(
                dict(
                    query=query,
                    citation=key,
                    excerpt=excerpt,
                    relevant="",
                    supported="",
                )
            )
    return rows


def score(rows, queries):
    expected = packet(queries)
    if len(rows) != len(expected):
        raise ValueError("Missing or extra review rows")
    targets = {}
    claims = valid = unsupported = abstentions = 0
    for row, original in zip(rows, expected, strict=True):
        if set(row) != set(original) or any(
            row[k] != original[k] for k in ("query", "citation", "excerpt")
        ):
            raise ValueError("Review is stale or altered")
        query = row["query"]
        labels = row["relevant"]
        if not labels:
            raise ValueError("Incomplete review")
        relevant = set() if labels == "none" else set(labels.split())
        if not relevant <= CORPUS.keys() or (not relevant and labels != "none"):
            raise ValueError("Unknown relevance label")
        if targets.setdefault(query, relevant) != relevant:
            raise ValueError("Conflicting relevance labels")
        key = row["citation"]
        if not key:
            if row["supported"] != "na":
                raise ValueError("Abstentions require na")
            abstentions += 1
            continue
        if row["supported"] not in ("yes", "no"):
            raise ValueError("Cited excerpts require yes or no")
        claims += 1
        valid += key in CORPUS and key in qualified(query)[:3]
        unsupported += row["supported"] == "no"
    recalls = []
    reciprocal = []
    false_hits = 0
    for query, labels in targets.items():
        results = qualified(query)
        if labels:
            recalls.append(len(labels.intersection(results[:3])) / len(labels))
            reciprocal.append(
                next((1 / i for i, k in enumerate(results, 1) if k in labels), 0)
            )
        else:
            false_hits += bool(results)
    return dict(
        queries=len(targets),
        claims=claims,
        valid_citations=valid,
        citation_precision=(claims - unsupported) / claims if claims else None,
        citation_coverage=valid / claims if claims else None,
        unsupported_claims=unsupported,
        unsupported_rate=unsupported / claims if claims else None,
        abstentions=abstentions,
        unsupported_query_hits=false_hits,
        recall3=mean(recalls) if recalls else None,
        mrr=mean(reciprocal) if reciprocal else None,
    )


def reviewed_scores(rows, corpus, rankings):
    from evaluation import score_all

    queries = list(next(iter(rankings.values())))
    if len(rows) != len(queries) or any(
        list(series) != queries for series in rankings.values()
    ):
        raise ValueError("Incomplete or inconsistent ranking set")
    labels = {}
    for row, q in zip(rows, queries, strict=True):
        if (
            set(row) != {"query", "relevant"}
            or row["query"] != q
            or not row["relevant"]
        ):
            raise ValueError("Incomplete or stale review")
        raw = row["relevant"].strip()
        ids = set() if raw == "none" else set(raw.split())
        if not ids <= corpus.keys() or (not ids and raw != "none"):
            raise ValueError("Unknown document ID")
        labels[q] = ids
    return score_all(rankings, labels)


def large_packet():
    """Expose corpus and actual extractive citations only, never labels or ranks."""
    import hashlib

    corpus = json.loads(Path("docs/collection.json").read_text())
    archived = json.loads(Path("docs/answers.json").read_text())
    replay = json.loads(Path("docs/answer-replay.json").read_text())
    citations = {
        q: sorted(
            set(row["ids"])
            | set(replay["frozen_dense"][q]["ids"])
            | set(replay["frozen_desktop"][q]["ids"])
        )
        for q, row in archived.items()
    }
    data = dict(corpus=corpus, citations=citations)
    version = hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]
    return dict(**data, version=version)


def reader_html(data):
    raw = json.dumps(data).replace("<", "\\u003c")
    return (
        Path("frontend/judgments.html")
        .read_text(encoding="utf8")
        .replace("DATA_HERE", raw)
    )


def score_packet(rows, data, rankings):
    from collections import Counter

    relevance = []
    support = Counter()
    sufficiency = Counter()
    for row in rows:
        if (
            set(row) != {"version", "query", "relevant", "sufficient", "support"}
            or row["version"] != data["version"]
        ):
            raise ValueError("Incomplete or stale packet")
        q = row["query"]
        if q not in data["citations"] or row["sufficient"] not in (
            "yes",
            "no",
            "uncertain",
        ):
            raise ValueError("Missing evidence judgment")
        grades = json.loads(row["support"])
        if (
            not isinstance(grades, dict)
            or sorted(grades) != data["citations"][q]
            or any(g not in ("yes", "no", "uncertain") for g in grades.values())
        ):
            raise ValueError("Missing or invalid citation judgment")
        relevance.append(dict(query=q, relevant=row["relevant"]))
        support.update(grades.values())
        sufficiency.update([row["sufficient"]])
    return dict(
        retrieval=reviewed_scores(relevance, data["corpus"], rankings),
        citation_support=support,
        evidence_sufficient=sufficiency,
    )


def review_packet(controls=False):
    """Serialize visible material only. Timings and retrieval order are private."""
    import hashlib

    from quality_cases import development

    corpus = (
        development()[0]
        if controls
        else json.loads(Path("docs/collection.json").read_text())
    )
    replay = json.loads(Path("docs/answers-v2.json").read_text())
    rows = replay["development" if controls else "frozen_dense"]
    data = dict(
        corpus=corpus,
        answers={
            q: dict(outcome=r["outcome"], items=r["items"]) for q, r in rows.items()
        },
    )
    digest = hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]
    return dict(**data, version="v2-" + digest)


def score_v2(rows, data, rankings):
    from collections import Counter

    categories = (
        "sufficient",
        "complete",
        "numeric",
        "abstention",
        "support",
        "fidelity",
    )
    counts = {name: Counter() for name in categories}
    valid = {"yes", "no", "uncertain"}
    relevance = []
    if not rows:
        raise ValueError("Empty batch")
    for row in rows:
        if (
            set(row) != {"version", "query", "relevant", *categories}
            or row["version"] != data["version"]
        ):
            raise ValueError("Stale or malformed review")
        q = row["query"]
        if q not in data["answers"] or any(x["query"] == q for x in relevance):
            raise ValueError("Unknown or repeated question")
        raw = row["relevant"]
        if raw != "none" and (
            not raw or not raw.split() or not set(raw.split()) <= data["corpus"].keys()
        ):
            raise ValueError("Invalid relevance")
        relevance.append(dict(query=q, relevant=raw))
        answer = data["answers"][q]
        abstain = answer["outcome"] == "abstain"
        for name, options in dict(
            sufficient=valid,
            complete={"na"} if abstain else valid,
            numeric={"na"} if abstain else valid | {"na"},
            abstention=valid if abstain else {"na"},
        ).items():
            if row[name] not in options:
                raise ValueError("Invalid " + name)
            counts[name].update([row[name]])
        for name, kind in (("support", "claim"), ("fidelity", "quote")):
            keys = {
                str(i) for i, item in enumerate(answer["items"]) if item["type"] == kind
            }
            grades = json.loads(row[name])
            if (
                not isinstance(grades, dict)
                or keys != grades.keys()
                or not all(v in valid for v in grades.values())
            ):
                raise ValueError("Invalid " + name)
            counts[name].update(grades.values())
    subset = {
        k: {r["query"]: s[r["query"]] for r in relevance} for k, s in rankings.items()
    }
    return dict(
        questions=len(rows),
        version=data["version"],
        judgments=counts,
        retrieval=reviewed_scores(relevance, data["corpus"], subset)
        if subset
        else None,
    )


def agreement(left, right, data):
    """Compare independent v2 batches. No reference labels or rankings."""
    for rows in (left, right):
        score_v2(rows, data, {})
    peers = {r["query"]: r for r in right}
    if {r["query"] for r in left} != peers.keys():
        raise ValueError("Choose the same question range from each reviewer")
    fields = ("sufficient", "complete", "numeric", "abstention")
    votes = {
        key: []
        for key in ("document_set", "unsupported", *fields, "support", "fidelity")
    }
    overlaps = []
    for a in left:
        b = peers[a["query"]]
        x, y = (set(r["relevant"].split()) - {"none"} for r in (a, b))
        votes["document_set"].append(x == y)
        votes["unsupported"].append(bool(x) == bool(y))
        if x or y:
            overlaps.append(len(x & y) / len(x | y))
        for key in fields:
            if a[key] != "na" or b[key] != "na":
                votes[key].append(a[key] == b[key])
        for key in ("support", "fidelity"):
            other = json.loads(b[key])
            votes[key].extend(
                value == other[i] for i, value in json.loads(a[key]).items()
            )
    return dict(
        version=data["version"],
        questions=len(left),
        mean_nonempty_jaccard=mean(overlaps) if overlaps else None,
        **{
            k: dict(matches=sum(v), compared=len(v), rate=mean(v) if v else None)
            for k, v in votes.items()
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--score", type=Path)
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--large", action="store_true")
    parser.add_argument("--relevance", type=Path)
    parser.add_argument("--controls", action="store_true")
    parser.add_argument(
        "--compare", type=Path, help="Second independent v2 CSV for the same questions"
    )
    args = parser.parse_args()
    if args.compare:
        if not args.relevance or args.controls or args.compare.samefile(args.relevance):
            parser.error(
                "Use --relevance A.csv --compare B.csv with separate main v2 exports"
            )
        with (
            args.relevance.open(encoding="utf-8-sig", newline="") as first,
            args.compare.open(encoding="utf-8-sig", newline="") as second,
        ):
            print(
                json.dumps(
                    agreement(
                        list(csv.DictReader(first)),
                        list(csv.DictReader(second)),
                        review_packet(),
                    ),
                    indent=2,
                )
            )
        raise SystemExit(0)
    if args.large:
        import os
        import sys

        target = Path(sys.prefix).parent / (
            "review-controls-v2.html" if args.controls else "review-v2.html"
        )
        target.write_text(reader_html(review_packet(args.controls)), encoding="utf8")
        os.startfile(target)
        raise SystemExit(0)
    if args.relevance:
        with args.relevance.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if rows and rows[0].get("version", "").startswith("v2-"):
            ranks = (
                {}
                if args.controls
                else json.loads(Path("docs/rankings.json").read_text())
            )
            print(
                json.dumps(
                    score_v2(rows, review_packet(args.controls), ranks), indent=2
                )
            )
            raise SystemExit(0)
        if rows and "version" in rows[0]:
            print(
                json.dumps(
                    score_packet(
                        rows,
                        large_packet(),
                        json.loads(Path("docs/rankings.json").read_text()),
                    ),
                    indent=2,
                )
            )
            raise SystemExit(0)
        print(
            json.dumps(
                reviewed_scores(
                    rows,
                    json.loads(Path("docs/collection.json").read_text()),
                    json.loads(Path("docs/rankings.json").read_text()),
                ),
                indent=2,
            )
        )
        raise SystemExit(0)
    fixtures = json.loads(Path("docs/eval.json").read_text(encoding="utf8"))
    queries = [q for q, _ in fixtures["queries"]]
    if args.open:
        import os
        import sys

        target = Path(sys.prefix).parent / "review.html"
        template = Path("frontend/review.html").read_text(encoding="utf8")
        data = json.dumps(dict(rows=packet(queries), corpus=CORPUS)).replace(
            "<", "\\u003c"
        )
        target.write_text(template.replace("DATA_HERE", data), encoding="utf8")
        os.startfile(target)
    elif args.score:
        with args.score.open(encoding="utf-8-sig", newline="") as stream:
            print(json.dumps(score(list(csv.DictReader(stream)), queries), indent=2))
    else:
        rows = packet(queries)
        with Path("docs/review.csv").open("x", encoding="utf8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(len(queries), "queries,", len(rows), "rows")
