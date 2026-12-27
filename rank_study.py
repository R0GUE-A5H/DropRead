"""Offline component comparisons. Development is scored before frozen evaluation."""

import json
import os
from pathlib import Path

from evaluation import ROOT, score_all
from quality_cases import development
from src.ai_newsletter.orchestration.ranking import bm25_index, fuse
from src.ai_newsletter.orchestration.weekly import choose


def compare(docs, queries, encoder, cross, flash):
    from flashrank import RerankRequest

    keys = list(docs)
    passages = [dict(id=k, text="\n".join(docs[k])) for k in keys]
    pages = {k: {"title": t, "content": b} for k, (t, b) in docs.items()}
    vectors = encoder.encode([p["text"] for p in passages], normalize_embeddings=True)
    index = bm25_index(docs)
    runs = {}
    logits = {}
    for q in queries:
        lexical = index(q)
        scores = vectors @ encoder.encode(q, normalize_embeddings=True)
        dense = [keys[i] for i in (-scores).argsort() if scores[i] > 0.5]
        hybrid = fuse(dense, lexical)
        flash_ids = [
            p["id"]
            for p in flash.rerank(
                RerankRequest(query=q, passages=[p.copy() for p in passages])
            )
        ]
        # Reconstruct the historical positional join after FlashRank sorted its input.
        permuted = bm25_index({k: docs[k] for k in flash_ids})(q)
        positions = dict(zip(flash_ids, keys, strict=True))
        misjoined = fuse(flash_ids, permuted, [positions[k] for k in dense])
        legacy = choose(misjoined, pages, {}, 10)
        fixed = choose(fuse(flash_ids, permuted, dense), pages, {}, 10)
        three = fuse(flash_ids, lexical, dense)
        selected = choose(three, pages, {}, 10)
        top = hybrid[:5]
        raw = cross.predict([(q, " ".join(docs[k])) for k in top]) if top else []
        logits[q] = {k: float(s) for k, s in zip(top, raw, strict=True)}
        ordered = sorted(top, key=lambda k: -logits[q][k])
        for name, ids in dict(
            bm25=lexical,
            dense=dense,
            hybrid=hybrid,
            flash=flash_ids,
            legacy=legacy,
            fixed=fixed,
            three=three,
            selected=selected,
            cross_order=ordered,
            cross_zero=[k for k in ordered if logits[q][k] >= 0],
        ).items():
            runs.setdefault(name, {})[q] = dict(ids=ids[:10], ms=0)
    return runs, logits


def report(runs, labels):
    scores = score_all(runs, labels)
    for row in scores.values():
        row.pop("median_ms")
        row.pop("p95_ms")
    return scores


def study():
    if (
        os.getenv("HF_HUB_OFFLINE") != "1"
        or not Path("/tmp/ms-marco-TinyBERT-L-2-v2").is_dir()
    ):
        raise RuntimeError("Use dev rank-study with cached models")
    import torch
    from flashrank import Ranker
    from sentence_transformers import CrossEncoder, SentenceTransformer

    torch.set_num_threads(4)
    models = (
        SentenceTransformer(
            "BAAI/bge-small-en-v1.5", device="cpu", local_files_only=True
        ),
        CrossEncoder(
            "BAAI/bge-reranker-base",
            device="cpu",
            local_files_only=True,
            activation_fn=torch.nn.Identity(),
        ),
        Ranker(max_length=512),
    )
    docs, labels = development()
    dev, _ = compare(docs, list(labels), *models)
    scores = report(dev, labels)
    # Compare first-page quality on development only. Keep simpler ties.
    choice = max(
        ["bm25", "dense", "hybrid", "selected"],
        key=lambda k: (scores[k]["recall5"], scores[k]["mrr10"]),
    )
    (ROOT / "development-ranking.json").write_text(
        json.dumps(dict(scores=scores, choice=choice), indent=2)
    )
    print("Development selection", choice, flush=True)
    docs = json.loads((ROOT / "collection.json").read_text())
    baseline = json.loads((ROOT / "rankings.json").read_text())
    runs, logits = compare(docs, list(baseline["desktop"]), *models)
    labels = json.loads((ROOT / "provisional.json").read_text())
    differences = {
        a: sum(baseline[a][q]["ids"] != runs[b][q]["ids"] for q in labels)
        for a, b in [
            ("desktop", "legacy"),
            ("cross", "cross_zero"),
            ("hybrid", "hybrid"),
        ]
    }
    (ROOT / "ranking-study.json").write_text(
        json.dumps(
            dict(scores=report(runs, labels), changed_lists=differences, logits=logits),
            indent=2,
        )
    )


if __name__ == "__main__":
    study()
