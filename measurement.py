"""Provisional fixture evaluation and local HTTP load test."""

import json
import math
import platform
import statistics as stats
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request

from briefing.sources import CORPUS, qualified, rank, render, tokens
from src.ai_newsletter.orchestration.ranking import bm25_index, fuse


def citation_checks(queries):
    cited = exact = relevant = unsupported = 0
    for q, target in queries:
        for block in render(q).split("\n\n"):
            if not block.startswith("["):
                continue
            key = block[1:].partition("]")[0]
            cited += 1
            exact += key in CORPUS and block.partition("\n")[2] == CORPUS[key][1]
            relevant += key == target
            unsupported += target is None
    return dict(
        cited=cited,
        exact_excerpts=exact,
        matching_target=relevant,
        citations_on_unsupported_queries=unsupported,
    )


def evaluate(pretrained=False):
    import psutil
    from sklearn.feature_extraction.text import TfidfVectorizer

    labels = [
        "semaphore|asyncio|simultaneous downloads|limit Python downloads",
        "testing|deterministic fixtures|network clients|Python suite",
        "postgresql|cosine index|vector search|database indexing",
        "solar|batteries|midday output|school energy",
        "stereo cameras|space|rover|crater map",
        "assistant|abstains|source set|AI safety",
        "climate|coastal temperature|field team|morning samples",
        "urban transport|bicycle|rail stations|city route",
        "ocean|whale calls|microphones|underwater survey",
        "robotics|warehouse|blocked sensor|prototype stops",
    ]
    ids = list(CORPUS)
    queries = [(q, ids[i]) for i, row in enumerate(labels) for q in row.split("|")]
    queries.extend(
        (q, None)
        for q in [
            "volcano",
            "jazz",
            "French cuisine",
            "currency",
            "basketball",
            "poetry",
            "Python snakes",
            "solar eclipse",
            "space law",
            "rail fares",
        ]
    )
    model = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5))
    docs = model.fit_transform([" ".join(row) for row in CORPUS.values()]).toarray()

    if pretrained:
        import torch
        from flashrank import Ranker, RerankRequest
        from sentence_transformers import CrossEncoder, SentenceTransformer

        torch.set_num_threads(4)
        if not Path("/tmp/ms-marco-TinyBERT-L-2-v2").is_dir():
            raise FileNotFoundError("Desktop FlashRank cache missing")
        flash = Ranker(max_length=512)
        encoder = SentenceTransformer(
            "BAAI/bge-small-en-v1.5", device="cpu", local_files_only=True
        )
        reranker = CrossEncoder(
            "BAAI/bge-reranker-base",
            device="cpu",
            local_files_only=True,
            activation_fn=torch.nn.Identity(),
        )
        docs = encoder.encode(
            [" ".join(row) for row in CORPUS.values()], normalize_embeddings=True
        )
        reranker.predict([("warmup", "warmup")])

    def dense(q):
        if pretrained:
            scores = docs @ encoder.encode(q, normalize_embeddings=True)
            return [ids[i] for i in (-scores).argsort() if scores[i] > 0.5]
        scores = docs @ model.transform([q]).toarray()[0]
        return [ids[i] for i in (-scores).argsort() if scores[i] > 0.12]

    bm25 = bm25_index(CORPUS)

    def hybrid(q):
        return fuse(dense(q), bm25(q))

    def desktop_hybrid(q):
        passages = [{"id": k, "text": "\n".join(row)} for k, row in CORPUS.items()]
        ranked = flash.rerank(RerankRequest(query=q, passages=passages))
        return fuse([r["id"] for r in ranked], bm25(q), dense(q))

    def rerank(q):
        if pretrained:
            retained = hybrid(q)[:5]
            if not retained:
                return []
            scores = reranker.predict([(q, " ".join(CORPUS[key])) for key in retained])
            return [retained[i] for i in (-scores).argsort() if scores[i] >= 0]
        return sorted(hybrid(q), key=lambda k: -len(tokens(q) & tokens(CORPUS[k][0])))

    report = {
        "label": "provisional synthetic; BAAI/bge-small-en-v1.5 cosine >0.5 and bge-reranker-base logit >=0, 4 CPU threads"
        if pretrained
        else "synthetic provisional; dense character TF-IDF, no pretrained model",
        "queries": queries,
        "fixture_citations": citation_checks(queries),
        "retrieval": {},
    }
    proc = psutil.Process()
    methods = [rank, qualified, bm25, dense, hybrid, rerank]
    if pretrained:
        methods.append(desktop_hybrid)
    for method in methods:
        times = []
        samples = []
        cpu = time.process_time()
        positions = []
        wrong = 0
        for q, target in queries:
            t = time.perf_counter()
            result = method(q)
            times.append((time.perf_counter() - t) * 1000)
            samples.append(dict(query=q, ids=result[:10], ms=times[-1]))
            if target:
                positions.append(result.index(target) + 1 if target in result else 0)
            else:
                wrong += bool(result)
        report["retrieval"][method.__name__] = dict(
            recall3=sum(0 < p <= 3 for p in positions) / len(positions),
            recall5=stats.mean(0 < p <= 5 for p in positions),
            recall10=stats.mean(0 < p <= 10 for p in positions),
            precision5=stats.mean((0 < p <= 5) / 5 for p in positions),
            mrr10=stats.mean(1 / p if 0 < p <= 10 else 0 for p in positions),
            ndcg10=stats.mean(
                1 / math.log2(p + 1) if 0 < p <= 10 else 0 for p in positions
            ),
            p95_ms=sorted(times)[math.ceil(0.95 * len(times)) - 1],
            cpu_seconds=time.process_time() - cpu,
            process_rss=proc.memory_info().rss,
            samples=samples,
            mrr=stats.mean(1 / p if p else 0 for p in positions),
            unsupported_hits=wrong,
            median_ms=stats.median(times),
        )
    pairs = []
    for title, _ in CORPUS.values():
        base = title + " news 2026"
        for suffix in [
            "",
            " ",
            " news",
            " latest",
            " update",
            " tutorial",
            " 2025",
            " history",
            " opinions",
            " forecast",
        ]:
            pairs.append(
                (
                    base,
                    base + suffix,
                    suffix in ("", " ", " news", " latest", " update"),
                )
            )
    report["pairs"] = pairs
    if pretrained:
        texts = sorted({s for a, b, _ in pairs for s in [a, b]})
        vectors = dict(
            zip(texts, encoder.encode(texts, normalize_embeddings=True), strict=True)
        )
    report["cache"] = {}
    for split, data in [("development", pairs[:50]), ("held_out", pairs[50:])]:
        out = {}
        for cutoff in (0.7, 0.82, 0.9, 1.0):
            wrong = miss = 0
            for left, right, label in data:
                a, b = tokens(left), tokens(right)
                hit = len(a & b) / math.sqrt(len(a) * len(b)) >= cutoff
                if pretrained:
                    hit = float(vectors[left] @ vectors[right]) >= cutoff
                wrong += hit and not label
                miss += not hit and label
            out[cutoff] = dict(wrong=wrong, miss=miss)
        report["cache"][split] = out
    return report


def summarize(samples):
    from collections import Counter

    times = sorted(
        r["ms"] for r in samples if r.get("job") and 200 <= r["status"] < 300
    )
    return dict(
        errors=len(samples) - len(times),
        successes=len(times),
        timeouts=sum(bool(r.get("timeout")) for r in samples),
        status_codes=dict(Counter(str(r["status"]) for r in samples)),
        p50_ms=stats.median(times) if times else None,
        p95_ms=times[math.ceil(0.95 * len(times)) - 1] if times else None,
        samples_ms=times,
    )


def bench(port=8000):
    import subprocess

    import psutil

    from desktop import http, ready, url

    if not ready():
        raise SystemExit("Start dev up first")
    api_pid = next(
        c.pid
        for c in psutil.net_connections(kind="tcp4")
        if c.status == "LISTEN" and c.laddr == ("127.0.0.1", port)
    )
    api = psutil.Process(api_pid)
    start_cpu = api.cpu_times()
    client = psutil.Process()
    rows = []
    for batch, n in enumerate([1] + [1, 10, 50] * 3):
        key = str(uuid.uuid4())

        def submit(_, key=key):
            start = time.perf_counter()
            req = Request(
                url + "/jobs",
                json.dumps(dict(topic="Python asyncio", key=key)).encode(),
                {
                    "Content-Type": "application/json",
                    "Origin": url,
                    "X-DropRead": "demo",
                },
            )
            from urllib.error import URLError

            result = {"status": 0}
            try:
                with http.open(req, timeout=15) as response:
                    result["status"] = response.status
                    result["job"] = json.load(response)["id"]
            except (OSError, ValueError, KeyError, URLError) as exc:
                result.update(
                    status=getattr(exc, "code", result["status"]),
                    timeout=isinstance(getattr(exc, "reason", exc), TimeoutError),
                )
            result["ms"] = (time.perf_counter() - start) * 1000
            return result

        with ThreadPoolExecutor(n) as pool:
            start = time.perf_counter()
            results = list(pool.map(submit, range(n)))
            elapsed = time.perf_counter() - start
        ids = {r["job"] for r in results if r.get("job")}
        states = {}
        deadline = time.perf_counter() + 10
        while ids and time.perf_counter() < deadline:
            for job in ids:
                try:
                    with http.open(url + "/jobs/" + job, timeout=3) as response:
                        states[job] = json.load(response)
                except (OSError, ValueError):
                    break
            if all(states.get(k, {}).get("state") in ("ready", "failed") for k in ids):
                break
            time.sleep(0.1)
        if batch == 0:
            continue
        rows.append(
            dict(
                concurrency=n,
                **summarize(results),
                samples=results,
                requests_sec=n / elapsed,
                jobs=len(ids),
                completed_jobs=sum(s.get("state") == "ready" for s in states.values()),
                attempts=sum(s.get("tries", 0) for s in states.values()),
                api_rss_bytes=api.memory_info().rss,
                client_rss_bytes=client.memory_info().rss,
                completion_ms=(time.perf_counter() - start) * 1000,
            )
        )
    end_cpu = api.cpu_times()
    cpu = end_cpu.user + end_cpu.system - start_cpu.user - start_cpu.system
    return dict(
        label="loopback submission, one key per batch, fixture worker",
        api_cpu_seconds=cpu if cpu > 0 else None,
        warmup=1,
        commit=subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"], text=True
        ).strip()
        if Path(".git").exists()
        else "source-archive",
        api_lifetime_peak_bytes=api.memory_info().peak_wset,
        client_lifetime_peak_bytes=client.memory_info().peak_wset,
        rows=rows,
    )


if __name__ == "__main__":
    import sys

    name = sys.argv[1]
    result = evaluate(name == "models") if name in ("eval", "models") else bench()
    result.update(
        python=platform.python_version(), machine=platform.machine() or "x86_64"
    )
    output = json.dumps(result, indent=2)
    Path("docs", name + ".json").write_text(output)
    print(output)
