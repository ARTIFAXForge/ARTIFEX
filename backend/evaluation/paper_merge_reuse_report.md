# Paper skill merge E2E

- Execution mode: `skill_snapshot_reuse`
- Skill snapshot: `/Users/zyw/Desktop/ARTIFEX/ARTIFEX-merge-skill2/backend/evaluation/paper_skill_profiles.json`
- Active skills: `368`
- Pair count sent to paper retrieval: `6935`
- ESCO candidate pairs: `3478`
- EXACT pairs: `3`
- PostgreSQL merge groups: `0`

## GSM pre-filter

- Enabled: `True`
- Full skill pairs: `67528`
- Retained pairs: `6935`
- Reduction ratio: `0.8973`
- Pruning: `{'mode': 'topn', 'top_n': 20, 'threshold': 0.5}`
- Train gold matched: `99`

## LLM and persistence

- LLM stats: `{'eligible': 3478, 'success': 2528, 'failed': 950, 'requests': 5680, 'batch_count': 218, 'batch_size': 16}`
- Embedding cache: `/Users/zyw/Desktop/ARTIFEX/ARTIFEX-merge-skill2/backend/evaluation/esco_e5_passages.npz`

> GSM only reduces the pair set entering E5/ESCO retrieval. Final merge decisions still require the paper LLM classifier to return `EXACT`.
