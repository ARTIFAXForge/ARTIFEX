# Paper skill merge E2E

- Execution mode: `pipeline`
- Skill snapshot: `/Users/zyw/Desktop/ARTIFEX/ARTIFEX-merge-skill2/backend/evaluation/paper_skill_profiles.json`
- Active skills: `0`
- Pair count sent to paper retrieval: `0`
- ESCO candidate pairs: `0`
- EXACT pairs: `0`
- PostgreSQL merge groups: `0`

## GSM pre-filter

- Enabled: `True`
- Full skill pairs: `0`
- Retained pairs: `0`
- Reduction ratio: `0.0000`
- Pruning: `{'mode': 'topn', 'top_n': 20, 'threshold': 0.5}`
- Train gold matched: `99`

## LLM and persistence

- LLM stats: `{}`
- Embedding cache: ``

> GSM only reduces the pair set entering E5/ESCO retrieval. Final merge decisions still require the paper LLM classifier to return `EXACT`.
