"""Post-run scoring only. Baseline labels never enter the generator."""

import json
from collections import Counter
from pathlib import Path

from quality_cases import development
from src.ai_newsletter.orchestration.evidence import evidence_sentences
from src.ai_newsletter.orchestration.ranking import tokens

ROOT = Path("docs")


def summarize(replays):
    docs, labels, old = [
        json.loads((ROOT / (f + ".json")).read_text())
        for f in ("collection", "provisional", "answers")
    ]
    paired = [(q, k) for q, ids in labels.items() for k in ids]
    passes = [
        (q, k)
        for q, k in paired
        if len(tokens(q) & tokens(docs[k][1])) > len(tokens(q)) / 2
    ]
    result = {
        "baseline_pairs": len(paired),
        "passing_pairs": len(passes),
        "passing_queries": len({q for q, _ in passes}),
    }
    packets = {"before": old, **replays}
    for name, rows in packets.items():
        corpus, targets = development() if name == "development" else (docs, labels)
        pages = {k: dict(title=t, content=b) for k, (t, b) in corpus.items()}
        sufficient = {q for q in targets if evidence_sentences(pages, list(pages), q)}
        assert set(rows) == set(targets)
        citations = [(q, k) for q, r in rows.items() for k in r["ids"]]
        result[name] = dict(
            outcomes=dict(Counter(r["outcome"] for r in rows.values())),
            generation_calls=sum(r.get("generated", False) for r in rows.values())
            if name != "before"
            else None,
            literal_eligible_anywhere=len(sufficient),
            topical_answered=sum(
                bool(targets[q]) and bool(r["ids"]) for q, r in rows.items()
            ),
            unsupported_answered=sum(
                not targets[q] and bool(r["ids"]) for q, r in rows.items()
            ),
            citations=len(citations),
            matching_targets=sum(k in targets[q] for q, k in citations),
            answered_with_matching_target=sum(
                bool(set(r["ids"]) & set(targets[q])) for q, r in rows.items()
            ),
        )
    (ROOT / "answer-quality.json").write_text(json.dumps(result, indent=2))
    print(result)


def stages(reports):
    """Trace target loss only after every candidate, claim and decision is stored."""
    targets = json.loads((ROOT / "provisional.json").read_text())
    rankings = json.loads((ROOT / "rankings.json").read_text())
    result = {}
    for name, rows in reports.items():
        labels = development()[1] if name == "development" else targets
        loss = Counter()
        for q, row in rows.items():
            relevant = set(labels[q])
            retrieved = (
                set(rankings[name.removeprefix("frozen_")][q]["ids"])
                if name != "development"
                else relevant
            )
            if not relevant:
                stage = "unsupported_answer" if row["ids"] else "unsupported_abstention"
            elif not relevant & retrieved:
                stage = "retrieval_miss"
            elif not relevant.intersection(row["admitted"]):
                stage = "evidence_miss"
            elif not row["proposed"]:
                stage = "adapter_no_proposal"
            elif row["outcome"] != "summary":
                stage = "verification_rejection"
            else:
                stage = "published_summary"
            loss[stage] += 1
        result[name] = dict(
            stages=loss,
            proposals=sum(r["proposed"] for r in rows.values()),
            generation_calls=sum(r["generated"] for r in rows.values()),
            outcomes=Counter(r["outcome"] for r in rows.values()),
            citations=sum(len(r["ids"]) for r in rows.values()),
            matching_targets=sum(
                len(set(labels[q]).intersection(r["ids"])) for q, r in rows.items()
            ),
            relevant_responses=sum(
                bool(set(labels[q]).intersection(r["ids"])) for q, r in rows.items()
            ),
        )
    (ROOT / "stages-v2.json").write_text(json.dumps(result, indent=2))
    print("Recorded stage attribution for", list(result))
