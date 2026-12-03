## Results (test split, 15 instances, `--llm none`)

| Strategy | file_acc@1 | file_acc@5 | file_mrr | fn_recall@5 | fn_recall@10 | fn_mrr | latency (ms) | LLM tokens | €/query |
|---|---|---|---|---|---|---|---|---|---|
| bm25 | 0.53 | 0.67 | 0.59 | 0.43 | 0.43 | 0.38 | 136 | 0 | 0.00 |
| vector | 0.47 | 0.80 | 0.64 | 0.36 | 0.57 | 0.28 | 195 | 0 | 0.00 |
| hybrid | 0.47 | 0.87 | 0.63 | 0.46 | 0.61 | 0.32 | 157 | 0 | 0.00 |
| hybrid_graph | 0.53 | 0.87 | 0.68 | 0.46 | 0.64 | 0.32 | 200 | 0 | 0.00 |

### By question type

| Strategy | type | n | file_acc@1 | file_acc@5 | file_mrr | fn_recall@10 |
|---|---|---|---|---|---|---|
| bm25 | explicit | 3 | 1.00 | 1.00 | 1.00 | 1.00 |
| bm25 | implicit | 12 | 0.42 | 0.58 | 0.49 | 0.27 |
| vector | explicit | 3 | 0.67 | 0.67 | 0.70 | 0.50 |
| vector | implicit | 12 | 0.42 | 0.83 | 0.62 | 0.59 |
| hybrid | explicit | 3 | 0.67 | 1.00 | 0.83 | 0.83 |
| hybrid | implicit | 12 | 0.42 | 0.83 | 0.58 | 0.55 |
| hybrid_graph | explicit | 3 | 0.67 | 1.00 | 0.83 | 1.00 |
| hybrid_graph | implicit | 12 | 0.50 | 0.83 | 0.64 | 0.55 |
