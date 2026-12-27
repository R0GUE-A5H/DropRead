# Answer quality and release checklist

The release separates five decisions. Retrieval supplies candidates. The evidence check asks whether the text covers the question. Synthesis proposes cited statements. Verification checks those statements against retained passages. If neither a summary nor a safe quotation is available, the desktop reader displays **Insufficient evidence**. This outcome is readable and can be requested again. It is excluded from cache publication. Provider and database errors retain their separate failure paths.

## Frozen baseline

The [200 documents](collection.json), [original rankings](rankings.json), [125 provisional queries](provisional.json), [answers](answers.json) and [blank review sheet](relevance-blank.csv) are retained from da32a53. The old adapter required more than half the distinct query terms in a single body. **Zero of 200 designated pairs qualified.** Of these pairs, 79 shared two of five terms and 53 shared exactly two of four. The rest shared one or zero. The template changes phrases between question, title and body, and one member of a pair may omit the requested alias. A topical label does not establish that an article supplies the requested information.

## Ranking diagnosis

[Component results and logits](ranking-study.json) reproduce all 125 saved lists for the two-way hybrid, thresholded cross-encoder and historical desktop variants. FlashRank sorts its input in place. The old desktop node embedded the sorted passages but assigned scores using the original URL order. Joining by document identity resolved this error. Weekly selection made no additional difference on these undated, distinct-host fixtures.

|Strategy|Recall@5|Recall@10|MRR@10|Unsupported queries with candidates|
|---|---:|---:|---:|---:|
|BM25|49.5%|83.5%|.434|20|
|BGE dense|68.5%|86.0%|.708|22|
|Dense and BM25|69.0%|88.5%|.686|22|
|Historical desktop|57.5%|84.5%|.521|25|
|Corrected three-way fusion|71.5%|90.5%|.788|25|
|FlashRank alone|75.0%|90.5%|.848|25|
|Cross-encoder ordering of five candidates|69.0%|69.0%|.822|22|
|Same ordering with zero-logit cutoff|33.5%|33.5%|.460|0|

The cross-encoder could never recover results outside the first five. All five candidates scored below zero for 49 answerable prompts. Removing the cutoff restored candidates for those prompts and also returned candidates for 22 unsupported questions. A raw logit is not a calibrated answerability probability.

The [separate development run](development-ranking.json) selected dense ranking by Recall@5 then MRR@10 among the four prespecified application options. Dense scored 1.0 on both measures. FlashRank alone also tied on these measures. The desktop app reuses the existing embedding model and falls back to BM25 on model failure. It retains small validated pools of at most ten in score order. Larger pools use the pre-existing 0.5 cosine floor and weekly diversity selection. The frozen comparison favored FlashRank for ranking alone. No deployment choice or threshold was optimized on that result.

## Evidence and answer replay

The filter checks subject and requested detail in the same sentence. Explicit amount, reason and time questions require additional signals. After at least two shared concepts, the local encoder can compare the remaining query and sentence concepts. [Calibration](calibration.json) used 348 development pairs including same-subject distractors. The largest negative cosine was 0.61866, rounded up to a strict 0.62 cutoff. This is a small development heuristic. It may miss synonyms or admit weak evidence. It is not a confidence estimate.

Weekly evidence excludes dates outside the current seven UTC calendar days. Undated sources cannot satisfy explicit recency requests. Undated fallback quotes disclose the missing date. The checks suppress duplicate quotes, opposite outcomes and conflicting quantities in otherwise matching statements. They cannot adjudicate every contradiction or prove entailment.

[Replay details](answer-replay.json) and [counts](answer-quality.json) use synthetic generation with the original synthesis node and disposable PostgreSQL publication. Saved rankings isolate answer policy from search variability. The dense row uses saved dense candidates as a proxy for the revised ranker. It excludes live discovery and model generation.

|Inputs|Summaries|Excerpts|Abstentions|Unsupported responses / 25|Citations matching provisional targets|
|---|---:|---:|---:|---:|---:|
|Original desktop and original policy|0|120|5|20|130 / 889 (14.6%)|
|Same candidates with revised policy|0|51|74|0|63 / 77 (81.8%)|
|Saved dense candidates with revised policy|0|52|73|0|65 / 74 (87.8%)|

On the same candidates the revised policy answered 51 of 100 provisionally answerable prompts, down from 100. Fifty responses included at least one target. The literal adapter still produced **no verified summaries on the frozen collection**. Semantically related passages could qualify as excerpts. The saved dense replay abstained on 48 provisionally answerable prompts. Higher citation match rates come with lower coverage. A matching target is a retrieval judgment. Copy fidelity is separately checked against the source body.

[Development examples](../quality_cases.py) contain 36 direct questions with self-contained answers and 12 unsupported questions. With all development documents supplied, 36 summaries passed verification with the designated citations and 12 requests abstained. These are positive and negative controls, not independent evaluation. No human ratings are included.

## Review locally

Use the [independent reviewer protocol](REVIEW.md) for paired evaluation.

Give reviewers only the standalone v2 HTML generated by `.\dev.cmd review` after setup. It contains 125 questions and 200 synthetic documents. Withhold the repository and reports until scoring is finished. Reviewers choose 10, 25 or All. Each batch starts at a fixed multiple of its size. Use the question menu to switch ranges. Select all relevant documents or mark unsupported, then judge whether the available evidence answers the request. Reveal the response only after both decisions.

For excerpts compare the actual quotation with its cited passage. For summaries evaluate whether each claim follows from the passage. A faithful quote can still be irrelevant. Judge completeness and numerical correctness separately. Choose na if there are no numbers, units or dates. For abstentions, judge whether withholding an answer was appropriate. No generated claims exist in the frozen replay. The optional separate controls show real output from the extractive test adapter. Verbatim claims there test the workflow only.

Progress saves in local browser storage. Save a JSON backup before moving the file. Restore it in the same packet version. Changing relevance clears the response grades. Export the current range once complete, or choose All after finishing the collection. Keep personal files outside the repository. Rename the exported file to review.csv in Downloads for the example below.

```powershell
uv run --offline --locked python review.py --relevance "$HOME\Downloads\review.csv"
uv run --offline --locked python review.py --large --controls
```

For a control CSV add `--controls` to the scoring command. The scorer validates the material hash, questions, IDs and required grades. It reports judgment counts and scores all five archived rankings on the submitted questions for the main packet. Partial exports are exploratory. Do not average overlapping batches. Controls have no ranking scores. V1 CSV scoring remains for historical comparison only. Its support field cannot establish claim support.

## Release checklist

- [x] Preserve the frozen files and keep labels out of ranking and generation.
- [x] Reproduce the original ranking error and compare simpler alternatives.
- [x] Test successful summaries, unsupported claims, absent evidence, dates, duplicates and contradictions.
- [x] Exercise browser progress, backup, restore, CSV and scoring on a disposable test packet.
- [ ] Independent reviewer completes the 125-question packet.
- [ ] Validate live answer quality before making real-news accuracy claims.

Use the [runbook](LOCAL.md) for setup and model requirements in [evaluation](EVALUATION.md). Run commands sequentially. The offline answer replay requires cached BGE weights. The comparison and calibration also use cached FlashRank. No external account is needed.

```powershell
.\dev.cmd check
.\dev.cmd integration
.\dev.cmd calibrate
.\dev.cmd rank-study
.\dev.cmd answers
.\dev.cmd review
```
