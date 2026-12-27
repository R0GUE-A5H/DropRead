"""Replay retained rankings through desktop synthesis and durable publication."""

import asyncio
import html
import json
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from briefing.jobs import guard
from src.ai_newsletter.orchestration.evidence import answers


def extract(payload):
    """Quote self-contained evidence only. No retrieval IDs or labels are consulted."""
    topic = payload["canonical_title"]
    rows = [
        dict(source=key, text=body)
        for key, body in json.loads(payload["validated_contents"]).items()
        if answers(topic, body)
    ]
    return json.dumps({"Executive summary": rows[:2]})


async def run():
    guard(os.environ)
    if (
        os.environ["POSTGRES_DB"] != "dropread_test"
        or os.environ["POSTGRES_PORT"] != "55432"
    ):
        raise RuntimeError("Disposable target required")
    os.environ.update(APP_ENV="desktop", DROPREAD_REDIS="off")
    import torch

    torch.set_num_threads(4)
    from quality_cases import development
    from src.ai_newsletter.database.engine import async_session, engine
    from src.ai_newsletter.models.models import Digest, User
    from src.ai_newsletter.orchestration.nodes import synthesis
    from src.ai_newsletter.services import digest, manual

    root = Path("docs")
    frozen = json.loads((root / "collection.json").read_text())
    saved = json.loads((root / "rankings.json").read_text())
    owner = uuid4()
    async with async_session() as db:
        db.add(User(id=owner, name="Fixture", email="reader@example.invalid"))
        await db.commit()

    async def gate(state):
        return dict(
            topic=state["topic"],
            assessment=SimpleNamespace(is_valid=True, security_risk_level="safe"),
            final_cache_slug="offline",
            pipeline_mode="news_roundup",
            generated_query="",
            fallback_query="",
        )

    async def pipeline(**state):
        pages = {
            f"https://{k}.invalid/story": dict(title=docs[k][0], content=docs[k][1])
            for k in rankings[state["topic"]]["ids"]
        }
        state.update(state_result_page=pages, final_search_links=list(pages))
        state.update(await synthesis.synthesis_node(state))
        return state

    async def generate(payload):
        raw = extract(payload)
        generated[payload["canonical_title"]] = dict(
            sources=list(json.loads(payload["validated_contents"])),
            proposed=json.loads(raw)["Executive summary"],
        )
        return SimpleNamespace(content=raw)

    dev, dev_labels = development()
    reports = {}
    generated = {}
    with (
        patch.object(digest, "gatekeeper_check", gate),
        patch.object(digest, "run_pipeline", pipeline),
        patch.object(digest, "save_to_cache"),
        patch.object(synthesis, "generate_response", generate),
    ):
        for name, docs, rankings in [
            ("development", dev, {q: {"ids": list(dev)} for q in dev_labels}),
            ("frozen_desktop", frozen, saved["desktop"]),
            ("frozen_dense", frozen, saved["dense"]),
        ]:
            results = {}
            generated.clear()
            for query in rankings:
                job = uuid4()
                async with async_session() as db:
                    db.add(
                        Digest(
                            id=job,
                            user_id=owner,
                            title=query,
                            status="running",
                            content="",
                        )
                    )
                    await db.commit()
                start = time.perf_counter()
                await manual.resume_manual([job])
                async with async_session() as db:
                    row = await db.get(Digest, job)
                    assert row.status == "ready", row.current_step
                    kind = {
                        "Insufficient evidence": "abstain",
                        "Source excerpts only": "excerpt",
                    }.get(row.current_step, "summary")
                    ids = [
                        ref["url"].split("//")[1].split(".")[0]
                        for ref in row.extra_data or []
                    ]
                    assert all(k in rankings[query]["ids"] for k in ids)
                    if kind != "abstain":
                        assert ids and all(docs[k][1] in row.content for k in ids)
                    trace = generated.get(query, {"sources": [], "proposed": []})
                    candidates = rankings[query]["ids"]
                    admitted = [candidates[int(k[1:]) - 1] for k in trace["sources"]]
                    items = []
                    if kind == "excerpt":
                        quotes = re.findall(r"^> (.+)$", row.content, re.M)
                        items = [
                            dict(type="quote", source=k, text=html.unescape(quote))
                            for k, quote in zip(ids, quotes, strict=True)
                        ]
                    if kind == "summary":
                        for proposal in trace["proposed"]:
                            if (
                                f"{proposal['text']} [{proposal['source']}]"
                                in row.content
                            ):
                                items.append(
                                    dict(
                                        type="claim",
                                        source=candidates[
                                            int(proposal["source"][1:]) - 1
                                        ],
                                        text=proposal["text"],
                                    )
                                )
                    assert {item["source"] for item in items} == set(ids)
                    results[query] = dict(
                        items=items,
                        admitted=admitted,
                        proposed=len(trace["proposed"]),
                        outcome=kind,
                        ids=ids,
                        generated=query in generated,
                        ms=(time.perf_counter() - start) * 1000,
                    )
            reports[name] = results
    await engine.dispose()
    (root / "answers-v2.json").write_text(json.dumps(reports, indent=2))
    from quality_report import stages

    stages(reports)


if __name__ == "__main__":
    asyncio.run(run())
