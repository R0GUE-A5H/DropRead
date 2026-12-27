# Changelog

## Release candidate

The desktop evidence checks now distinguish amounts, percentages, counts and dates. They reject chronology alone as an explanation and check the direction of supported transactions. Some ambiguous or paraphrased statements will still be missed. The frozen replay produced excerpts and abstentions only.

Independent review v2 separates quotation fidelity from claim support. Its CSV includes sufficiency, completeness, numerical accuracy and abstention decisions. Reviewers can export batches of 10 or 25, the last shorter batch or the whole collection. Finish existing v1 reviews in their old reader. A v1 support judgment cannot be imported as a v2 judgment.

The local validation suite now records stage losses and exercises container restarts, duplicate submissions, stale owners and a populated migration round trip. No new schema revision, service or model is required. Restart desktop processes after updating. Keep the previous checkout and a verified database backup until readiness passes.

See the [verification and limitations](docs/FINAL-HANDOVER.md), [local runbook](docs/LOCAL.md) and [review guide](docs/ANSWER-QUALITY.md#review-locally).

## Previous validation

The [answer evaluation](docs/ANSWER-QUALITY.md) preserved the original retrieval fixtures, compared ranking strategies and measured the cost of stricter fallback rules. The [infrastructure release](docs/RELEASE.md) separately measured submissions through the FastAPI application.
