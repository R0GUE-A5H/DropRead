# Two independent reviews

## Coordinator

1. Run `.\dev.cmd review` after setup. Save the generated standalone HTML file itself from its file location. Give A and B identical copies and the instructions below. Withhold this repository, evaluation reports, development examples and each other's results until both CSVs are locked. Use separate browser profiles or devices so local storage cannot leak progress.
2. Assign the same range, for example questions 1–10. Fix the range before opening responses. The final review is all questions. Do not extrapolate a convenient first batch to the full set.
3. Keep original CSVs outside the repository, named A.csv and B.csv. Record packet version, range and completion date separately. Keep any developer assessments in a different folder. Never count practice data, generated labels or automated checks as reviewer decisions.

## Instructions to give each reviewer

Work alone, offline. Pick 10, 25 or All. Look beyond the first document and clear search filters before deciding. Mark every relevant article, including partial evidence about the requested aspect. A shared subject alone is insufficient. Use unsupported when no article qualifies. Separately decide whether the collection supplies enough information to answer.

Reveal the response after deciding. Compare a quotation with its actual source for fidelity. Judge a summary claim only when one is present. Check whether the passage supports the direction, certainty, quantities and timing. Grade completeness against the whole request. For numerical accuracy choose na when there are no applicable numbers, units or dates. If the system withheld an answer, judge whether it should have done so. Use uncertain for genuine ambiguity.

Save a JSON backup before closing or moving the file. Restore it only into the same packet. Export a completed range as CSV. To combine your ranges in one file, finish them in the same saved session and export All. Return the unedited CSV to the coordinator. Do not discuss ratings until both reviews are submitted.

## Scoring after both exports are locked

Run from the checkout in PowerShell. The example assumes both files are in Downloads.

```powershell
$python = Join-Path $env:LOCALAPPDATA 'DropRead\venv\Scripts\python.exe'
& $python review.py --relevance "$HOME\Downloads\A.csv"
& $python review.py --relevance "$HOME\Downloads\B.csv"
& $python review.py --relevance "$HOME\Downloads\A.csv" --compare "$HOME\Downloads\B.csv"
```

The [scorer](../review.py) evaluates each set of labels against all five archived strategies. Report both sets of metrics. Comparison requires matching question sets and packet versions, ignores row order and gives raw matches and denominators. Exact document-set agreement includes mutually unsupported topics. Mean Jaccard averages intersection size divided by union size, excluding empty unions. Unsupported agreement compares empty versus nonempty selections. Sufficiency, completeness, numerical accuracy and abstention are counted per question. Fidelity and support are counted per item. Matching uncertain grades count as agreement, two na grades are skipped and one na counts as disagreement. Null means no applicable observations.

Agreement is descriptive and can reflect shared biases. Record disagreements before discussion and retain any adjudication separately. No human grades have been supplied. The frozen packet contains no generated claims, so it cannot estimate generated-claim support.
