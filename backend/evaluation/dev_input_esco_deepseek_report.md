# Skill-field merge evaluation

Input: JSONL term pairs with gold labels.

- Model: `e5-large-v2_cpu`
- Candidate top-k: `40`

| Metric | Value |
|---|---:|
| count | 100 |
| positive | 50 |
| negative | 50 |
| tp | 44 |
| fp | 0 |
| fn | 6 |
| tn | 50 |
| accuracy | 0.9400 |
| precision | 1.0000 |
| recall | 0.8800 |
| f1 | 0.9362 |
| false_merge_rate | 0.0000 |
| missed_merge_rate | 0.1200 |

## Metrics by difficulty

| Difficulty | Count | Accuracy | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|
| easy | 40 | 0.9250 | 1.0000 | 0.8500 | 0.9189 |
| hard | 20 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |
| medium | 40 | 0.9250 | 1.0000 | 0.8500 | 0.9189 |

Results: `evaluation\dev_input_esco_deepseek_results.json`

