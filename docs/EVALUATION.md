# Frozen retrieval and answer baseline

These historical measurements describe da32a53. See [current evidence checks, component comparisons and the browser review](ANSWER-QUALITY.md).

The [collection](collection.json) is synthetic. Twenty subjects each have five reporting angles and two documents per angle. The 125 prompts include 100 with two provisional targets, 20 asking about an absent facet of a known subject, and five unrelated prompts. Related reports on the wrong facet are hard negatives. IDs are stable within this version. No independent judgments have been supplied.

## Reproduce

With the locked development environment, cache BAAI/bge-small-en-v1.5 and BAAI/bge-reranker-base in the local Hugging Face cache and ms-marco-TinyBERT-L-2-v2 in FlashRank's default /tmp directory. The evaluation runs offline with four Torch CPU threads. The current `dev retrieval` writes separate replay files. The current `dev answers` replays saved rankings in a disposable database. Neither command replaces this baseline. To inspect existing results without model downloads, use [rankings](rankings.json), [aggregate metrics](retrieval.json) and [answer outcomes](answers.json).

|Method|R@5|R@10|P@5|MRR@10|nDCG@10|Unsupported hits / 25|Answerable abstentions / 100|Median / p95 ms|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|BM25|.495|.835|.198|.434|.487|20|0|0.82 / 0.93|
|BGE cosine|.685|.860|.274|.708|.699|22|0|21.81 / 27.26|
|Reciprocal rank fusion|.690|.885|.276|.686|.667|22|0|23.28 / 27.40|
|Cross-encoder|.335|.335|.134|.460|.363|0|49|350.84 / 399.22|
|Desktop node|.575|.845|.230|.521|.552|25|0|2249.98 / 2402.49|

Relevance metrics are macro means on answerable prompts. Precision divides by five even for short lists. nDCG uses binary gain. Absence of candidates counts as abstention. Each method has a warmup followed by one timed pass, including unsupported queries. Some local integration tests overlapped the model run. Treat latency as indicative. The indexed strategies precompute document features. The desktop node embeds all 200 passages per query and applies FlashRank, fusion and weekly selection with no dates. It receives already validated pages. These timings exclude fetching, database status writes and generation.

Existing thresholds were frozen before running the collection. BGE retains cosine above 0.5. The cross-encoder filters the first five fused candidates at logit zero. FlashRank orders every input without an acceptance threshold. Fusion preserves that entire list, so a nonempty input can produce candidates even when no source answers the question. A candidate score cannot establish support.

## Answer replay

Using the saved desktop candidates, `answer_check.py` exercises the manual worker, synthesis node, verification, fallback and SQL publication. Synthetic gatekeeper and model adapters replace external calls. The adapter copies up to two passages matching a strict majority of query terms in body text. It never reads labels. The replay skips fetching, graph checkpointing and cache saves. Median time from worker entry through readback was 133 ms.

No prompt produced a verified generated summary. All 100 answerable prompts and 20 unsupported prompts displayed excerpts. Five unrelated prompts returned low signal, represented as a failed digest in the application. The excerpt fallback needs only one matching term. Only 130 of 889 cited excerpts matched provisional targets, although all matched their source text. The 20% unsupported abstention rate and weak topical precision are important limitations. This run gives no estimate of live model factuality. Keep this collection fixed and develop any future evidence rule on separate examples.

## Legacy relevance-only review

For new reviews use the [v2 browser instructions](ANSWER-QUALITY.md#review-locally). Keep the repository and all evaluation reports separate from the blind reader.

Copy [the blank packet](relevance-blank.csv) outside the checkout. Read the collection and fill the relevant column with space-separated document IDs or `none` for each prompt. Keep row order and query text unchanged. Run `python review.py --relevance completed.csv` with the development interpreter. It scores all five saved lists without loading [provisional labels](provisional.json). The scorer rejects missing rows, unknown IDs and changed queries. Preserve the corpus and ranking files alongside the completed packet.

## Earlier ten-document demo


Run `dev eval` for the lightweight comparison and `dev models` for cached BGE embeddings and cross-encoder on CPU. Both compare the same ten source fixtures and 50 provisional queries. See [models.json](models.json) for ranked IDs, latency, process RSS, CPU time, Recall@5/10, Precision@5, MRR@10 and nDCG@10. Ranking averages exclude ten abstention cases. With one target per answerable query the maximum Precision@5 is 0.2. RSS includes earlier model loading.

BM25 uses k1 1.2 and b 0.75. Hybrid adds reciprocal scores from BM25 and dense ranks with a zero-based offset of 60. The cross-encoder filters its five candidates at logit zero. BM25 hit all answerable targets but returned four unsupported matches. Majority coverage hit 95% and returned none on unsupported queries. Keep the conservative fixture baseline. Cache cosine 0.82 made 25 incorrect held-out reuses. Exact owner-scoped reuse remains the default.

For the legacy reader run `python review.py --open` using the project interpreter. Select all relevant IDs before judging each excerpt. Export the completed CSV before closing. Run `python review.py --score completed.csv` with the project interpreter. The original [worksheet](review.csv) is unchanged. Coverage checks valid retained IDs. Precision and unsupported rates require reviewer decisions. No human labels have been claimed. The real writer records unique publisher hosts, distinct publication dates, oldest age and missing dates. Fixture texts lack dates and cannot establish real-world freshness.
