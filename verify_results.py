"""Read-only arithmetic audit of the local release reports. No model or database."""

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median


def load(name):
    return json.loads(
        (Path(__file__).parent / "docs" / (name + ".json")).read_text(encoding="utf8")
    )


def p95(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def audit():
    from evaluation import score_all

    if not __debug__:
        raise RuntimeError("Run without -O so audit assertions execute")
    batches = defaultdict(list)
    statuses = Counter()
    app = load("application-bench")
    for row in app:
        samples = row["samples"]
        assert len(samples) == row["concurrency"]
        good = [s for s in samples if s.get("job") and 200 <= s["status"] < 300]
        assert row["errors"] == len(samples) - len(good) and row["successes"] == len(
            good
        )
        assert len({s["job"] for s in good}) == row["completed_jobs"] == row["jobs"]
        assert not row["timeouts"] and not row["failed_jobs"]
        assert p95([s["ms"] for s in good]) == row["p95_ms"]
        statuses.update(s["status"] for s in samples)
        key = tuple(row[k] for k in ("case", "redis", "pool", "slots", "concurrency"))
        batches[key].append(row)
    assert (
        statuses == {200: 222, 429: 6} and sum(r["completed_jobs"] for r in app) == 186
    )
    assert (
        sum(r["jobs"] for r in app if r["case"] == "warm" and not r["generated"]) == 48
    )
    print(
        "ASGI",
        len(app),
        statuses,
        "submit p95, batch, max acquisition, max slot wait (ms)",
    )
    for key, rows in batches.items():
        assert len(rows) == 3
        print(
            key,
            *(
                round(
                    median(max(r[k]) if isinstance(r[k], list) else r[k] for r in rows),
                    2,
                )
                for k in ("p95_ms", "batch_ms", "acquisition_ms", "slot_wait_ms")
            ),
        )
    arms = load("pool-replay")
    for arm in [load(n) for n in ("bench", "before", "after")] + arms:
        for r in arm["rows"]:
            assert not r["errors"] and len(r["samples_ms"]) == r["concurrency"]
            assert math.isclose(p95(r["samples_ms"]), r["p95_ms"])
        print(
            arm["commit"],
            arm.get("pool"),
            [
                (
                    n,
                    *(
                        round(
                            median(r[k] for r in arm["rows"] if r["concurrency"] == n),
                            2,
                        )
                        for k in ("p50_ms", "p95_ms", "requests_sec", "completion_ms")
                    ),
                )
                for n in (1, 10, 50)
            ],
        )
    assert sum(r["concurrency"] for arm in arms for r in arm["rows"]) == 732
    for size in (12, 4):
        print(
            size,
            "slots",
            median(
                r["p95_ms"]
                for arm in arms
                if arm["pool"] == size
                for r in arm["rows"]
                if r["concurrency"] == 50
            ),
        )
    d = load("release-drill")
    assert (
        d["requests"] == 4 * len(d["samples"]) == 240
        and d["ready"] == 60
        and not d["errors"]
    )
    assert d["peak_depth"] == max(s["depth"] for s in d["samples"])
    print(
        "paced submissions/s",
        d["requests"] / d["seconds"],
        "RSS MiB",
        max(s["worker_rss"] for s in d["samples"]) / 2**20,
        "CPU s",
        sum(d["process_tree_cpu_seconds"]),
    )
    for name, r in load("rc-coverage-suites").items():
        print(
            name,
            round(100 * r["covered_lines"] / r["num_statements"], 2),
            round(100 * r["covered_branches"] / r["num_branches"], 2),
        )
    targets = {q: set(ids) for q, ids in load("provisional").items()}
    old = load("answers")
    assert len(load("collection")) == 200
    assert Counter(map(len, targets.values())) == {2: 100, 0: 25}
    assert sum(bool(r["ids"]) and not bool(targets[q]) for q, r in old.items()) == 20
    assert sum(len(r["ids"]) for r in old.values()) == 889
    assert sum(len(targets[q].intersection(r["ids"])) for q, r in old.items()) == 130
    ranks = load("rankings")
    assert score_all(ranks, targets) == load("retrieval")
    for name, rows in load("answers-v2").items():
        report = load("stages-v2")[name]
        assert Counter(r["outcome"] for r in rows.values()) == report["outcomes"]
        assert sum(r["proposed"] for r in rows.values()) == report["proposals"]
        if name != "development":
            assert len(rows) == len(targets) == 125
            saved = ranks[name.removeprefix("frozen_")]
            stages = Counter()
            for q, relevant in targets.items():
                if not relevant:
                    stages["unsupported_abstention"] += 1
                elif not relevant.intersection(saved[q]["ids"]):
                    stages["retrieval_miss"] += 1
                elif not relevant.intersection(rows[q]["admitted"]):
                    stages["evidence_miss"] += 1
                else:
                    assert rows[q]["proposed"] == 0
                    stages["adapter_no_proposal"] += 1
            assert stages == report["stages"]
            assert not any(r["ids"] for q, r in rows.items() if not targets[q])
            assert sum(len(r["ids"]) for r in rows.values()) == report["citations"]
            assert (
                sum(len(targets[q].intersection(r["ids"])) for q, r in rows.items())
                == report["matching_targets"]
            )
        print(name, report["outcomes"])


if __name__ == "__main__":
    audit()
