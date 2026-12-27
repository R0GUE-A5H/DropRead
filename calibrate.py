"""Calibrate body relevance on development data only."""

import json
from pathlib import Path

from quality_cases import PARAPHRASES, development


def calibrate(ranker, encoder):
    from flashrank import RerankRequest

    from src.ai_newsletter.orchestration.evidence import concepts

    docs, labels = development()
    cases = [
        (
            q,
            [
                (body, k in ids)
                for k, (_, body) in docs.items()
                if len(concepts(q) & concepts(body)) >= 2
            ],
        )
        for q, ids in labels.items()
    ]
    cases.extend((q, [(yes, True), (no, False)]) for q, yes, no in PARAPHRASES)
    rows = []
    for q, pairs in cases:
        if not pairs:
            continue
        passages = [{"text": body, "id": i} for i, (body, _) in enumerate(pairs)]
        for r in ranker.rerank(RerankRequest(query=q, passages=passages)):
            rows.append(
                dict(
                    query=q,
                    body=r["text"],
                    match=pairs[r["id"]][1],
                    score=float(r["score"]),
                )
            )
    from src.ai_newsletter.orchestration.evidence import residual

    pairs = [residual(r["query"], r["body"]) for r in rows]
    texts = sorted(set(t for pair in pairs for t in pair))
    table = dict(
        zip(texts, encoder.encode(texts, normalize_embeddings=True), strict=True)
    )
    for r, (q, d) in zip(rows, pairs, strict=True):
        r["residual"] = float(table[q] @ table[d]) if q and d else 0
    residual_min = max(r["residual"] for r in rows if not r["match"])
    print("residual", residual_min, sum(r["residual"] > residual_min for r in rows))
    cutoff = max(r["score"] for r in rows if not r["match"])
    print(
        len(rows),
        cutoff,
        sum(r["score"] > cutoff for r in rows),
        sum(r["match"] for r in rows),
    )
    Path("docs/calibration.json").write_text(
        json.dumps(
            dict(residual_min=residual_min, exclusive_min=cutoff, rows=rows), indent=2
        )
    )


if __name__ == "__main__":
    from flashrank import Ranker

    if not Path("/tmp/ms-marco-TinyBERT-L-2-v2").is_dir():
        raise RuntimeError("Cache the local FlashRank model first")
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(4)
    calibrate(
        Ranker(max_length=512),
        SentenceTransformer(
            "BAAI/bge-small-en-v1.5", device="cpu", local_files_only=True
        ),
    )
