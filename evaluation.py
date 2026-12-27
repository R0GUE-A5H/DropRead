"""Synthetic test collection. Labels are generated separately from retrieval."""

import asyncio
import csv
import json
import math
import os
import statistics
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.ai_newsletter.orchestration.ranking import bm25_index, fuse

SUBJECTS = """solar farms|photovoltaic panels|inverters
tidal power|underwater turbines|marine cables
offshore wind|rotor blades|floating foundations
district heating|heat pumps|insulated pipes
urban rail|electric trains|signalling equipment
cargo shipping|container terminals|loading cranes
electric buses|battery coaches|charging stations
cycle lanes|protected routes|traffic counters
ocean mapping|sonar surveys|research vessels
wildlife monitoring|camera traps|tracking collars
urban forestry|street trees|irrigation systems
coral recovery|reef nurseries|diving teams
school meals|lunch programs|kitchen equipment
public libraries|book lending|catalogue servers
museum archives|artifact storage|humidity sensors
music festivals|concert stages|sound systems
cloud computing|server clusters|network switches
chip fabrication|wafer processing|lithography machines
radio astronomy|telescope arrays|receiver dishes
lunar exploration|moon missions|surface rovers"""
FACETS = [
    (
        "budget",
        "approved funding for",
        "cost projections changed after the grant review",
        "accountants released revised spending estimates",
    ),
    (
        "maintenance",
        "What repairs affect",
        "technicians scheduled preventive inspections",
        "engineers replaced worn components during servicing",
    ),
    (
        "training",
        "staff courses on",
        "trainees completed practical workshops",
        "instructors added safety lessons for apprentices",
    ),
    (
        "delays",
        "What held up",
        "the launch date slipped due to supply shortages",
        "managers postponed the opening by several weeks",
    ),
    (
        "recycling",
        "reuse of waste from",
        "teams separated discarded materials for recovery",
        "suppliers collected old parts to reduce landfill",
    ),
]
ROOT = Path("docs")


def collection():
    docs = {}
    labels = {}
    for i, row in enumerate(SUBJECTS.splitlines()):
        subject, alias, part = row.split("|")
        for j, (facet, phrase, one, two) in enumerate(FACETS):
            query = phrase + " " + [subject, alias, part][(i + j) % 3]
            labels[query] = []
            for name, component, body in [(subject, alias, one), (alias, part, two)]:
                key = f"D{len(docs) + 1:03}"
                docs[key] = (
                    f"{name} {facet} report",
                    f"In the {subject} project involving {component}, {body}.",
                )
                labels[query].append(key)
        labels[f"{subject} insurance premiums"] = []
    for q in [
        "classical chess openings",
        "rainfall on Venus",
        "Italian pasta recipes",
        "medieval poetry",
        "baseball scores",
    ]:
        labels[q] = []
    return docs, labels


def metrics(rows, labels):
    values = []
    false_hits = unsupported = misses = 0
    times = []
    for q, expected in labels.items():
        row = rows[q]
        hits = row["ids"][:10]
        times.append(row["ms"])
        if not expected:
            unsupported += 1
            false_hits += bool(hits)
            continue
        misses += not hits
        ranks = [i for i, k in enumerate(hits, 1) if k in expected]
        five = sum(i <= 5 for i in ranks)
        ideal = sum(1 / math.log2(i + 1) for i in range(1, min(10, len(expected)) + 1))
        values.append(
            (
                five / len(expected),
                len(ranks) / len(expected),
                five / 5,
                1 / ranks[0] if ranks else 0,
                sum(1 / math.log2(i + 1) for i in ranks) / ideal,
            )
        )
    names = ["recall5", "recall10", "precision5", "mrr10", "ndcg10"]
    result = {
        k: statistics.mean(v[i] for v in values) if values else None
        for i, k in enumerate(names)
    }
    return dict(
        **result,
        unsupported=unsupported,
        false_hits=false_hits,
        answerable_abstentions=misses,
        abstention_recall=1 - false_hits / unsupported if unsupported else None,
        abstention_precision=(unsupported - false_hits)
        / (unsupported - false_hits + misses)
        if unsupported - false_hits + misses
        else None,
        median_ms=statistics.median(times),
        p95_ms=sorted(times)[math.ceil(0.95 * len(times)) - 1],
    )


def score_all(results, labels):
    return {k: metrics(v, labels) for k, v in results.items()}


async def evaluate():
    if (
        os.environ.get("HF_HUB_OFFLINE") != "1"
        or not Path("/tmp/ms-marco-TinyBERT-L-2-v2").is_dir()
    ):
        raise RuntimeError("Use dev retrieval with cached local models")
    os.environ["APP_ENV"] = "desktop"
    import torch
    from sentence_transformers import CrossEncoder

    from src.ai_newsletter.orchestration.nodes import rerank
    from src.ai_newsletter.services.cache import _get_embedder

    torch.set_num_threads(4)
    docs, labels = collection()
    keys = list(docs)
    pages = {
        f"https://{k}.invalid/story": dict(title=v[0], content=v[1])
        for k, v in docs.items()
    }
    lookup = dict(zip(pages, keys, strict=True))
    encoder = _get_embedder()
    index = encoder.encode(
        [" ".join(v) for v in docs.values()], normalize_embeddings=True
    )
    cross = CrossEncoder(
        "BAAI/bge-reranker-base",
        device="cpu",
        local_files_only=True,
        activation_fn=torch.nn.Identity(),
    )
    lexical = bm25_index(docs)

    def dense(q):
        scores = index @ encoder.encode(q, normalize_embeddings=True)
        return [keys[i] for i in (-scores).argsort() if scores[i] > 0.5]

    def hybrid(q):
        return fuse(dense(q), lexical(q))

    def reranked(q):
        ids = hybrid(q)[:5]
        if not ids:
            return []
        scores = cross.predict([(q, " ".join(docs[k])) for k in ids])
        return [ids[i] for i in (-scores).argsort() if scores[i] >= 0]

    async def desktop(q):
        state = await rerank.rerank_node(
            dict(topic=q, state_result_page=pages, final_search_links=list(pages))
        )
        return [lookup[u] for u in state["final_search_links"]]

    results = {}
    with patch.object(rerank, "update_status", AsyncMock()):
        for name, fn in [
            ("bm25", lexical),
            ("dense", dense),
            ("hybrid", hybrid),
            ("cross", reranked),
            ("desktop", desktop),
        ]:
            rows = {}
            for q in ["solar farms", *labels]:
                start = time.perf_counter()
                hits = await fn(q) if fn is desktop else fn(q)
                if q in labels:
                    rows[q] = dict(
                        ids=hits[:10], ms=(time.perf_counter() - start) * 1000
                    )
            results[name] = rows
            print(name, len(rows), flush=True)
    for filename, data in [
        ("collection", docs),
        ("provisional", labels),
        ("rankings", results),
        ("retrieval", score_all(results, labels)),
    ]:
        (ROOT / ("replay-" + filename + ".json")).write_text(json.dumps(data, indent=2))
    with (ROOT / "relevance-replay.csv").open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(["query", "relevant"])
        writer.writerows((q, "") for q in labels)


if __name__ == "__main__":
    asyncio.run(evaluate())
