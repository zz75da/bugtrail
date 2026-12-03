# BugTrail retrieval results: v2 (superseded by the Phase 5b fresh result in `results.md`)

SWE-bench Lite subset (psf/requests + pytest-dev/pytest), test split, 0 € (`--llm none`).
Config tuned on the dev split only: `data/eval_config.json`. This is **v2**: one indexing bug
(full-text index built from truncated code) was fixed after the v1 test run's error analysis,
then re-tuned on dev and re-run once (decision D15). The pre-registered v1 numbers are in
`docs/results_v1.md`; read v2 knowing it was produced after looking at test failures.
With n = 15, one instance moves a metric by 0.067: differences below ~0.1 are noise.
Vector latency is low because query embeddings were cached by earlier runs.

![results](img/results_test.png)

## Results (test split, 15 instances, `--llm none`)

| Strategy | file_acc@1 | file_acc@5 | file_mrr | fn_recall@5 | fn_recall@10 | fn_mrr | latency (ms) | LLM tokens | €/query |
|---|---|---|---|---|---|---|---|---|---|
| bm25 | 0.47 | 0.67 | 0.56 | 0.43 | 0.43 | 0.38 | 108 | 0 | 0.00 |
| vector | 0.47 | 0.80 | 0.64 | 0.36 | 0.57 | 0.28 | 6 | 0 | 0.00 |
| hybrid | 0.47 | 0.87 | 0.63 | 0.39 | 0.68 | 0.32 | 109 | 0 | 0.00 |
| hybrid_graph | 0.47 | 0.87 | 0.65 | 0.46 | 0.61 | 0.37 | 166 | 0 | 0.00 |

### By question type

| Strategy | type | n | file_acc@1 | file_acc@5 | file_mrr | fn_recall@10 |
|---|---|---|---|---|---|---|
| bm25 | explicit | 3 | 1.00 | 1.00 | 1.00 | 1.00 |
| bm25 | implicit | 12 | 0.33 | 0.58 | 0.45 | 0.27 |
| vector | explicit | 3 | 0.67 | 0.67 | 0.70 | 0.50 |
| vector | implicit | 12 | 0.42 | 0.83 | 0.62 | 0.59 |
| hybrid | explicit | 3 | 0.67 | 1.00 | 0.83 | 0.83 |
| hybrid | implicit | 12 | 0.42 | 0.83 | 0.58 | 0.64 |
| hybrid_graph | explicit | 3 | 0.67 | 1.00 | 0.83 | 1.00 |
| hybrid_graph | implicit | 12 | 0.42 | 0.83 | 0.60 | 0.50 |
