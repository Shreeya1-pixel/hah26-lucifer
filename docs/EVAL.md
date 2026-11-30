# FollowThrough extract evaluation

Generated: 2026-11-30 10:28 UTC

Engine: **local-ml** (TF-IDF commitment classifier + gazetteer/pattern NER + UNCLEAR rules).
Honesty: small hand-labelled fixtures — regression baseline, not a production claim.

| Lang | Precision (≈ hits/pred) | Recall | UNCLEAR acc | Owner acc | Inventions |
|---|---:|---:|---:|---:|---:|
| en | 40.0% | 100.0% | 100.0% | 33.3% | 0 |
| hi_en | 60.0% | 75.0% | 100.0% | 100.0% | 0 |
| ar | 40.0% | 100.0% | 100.0% | 100.0% | 0 |

## Known misses / limitations

- en: owner miss 'en_investor' want=Casey got='Jordan'
- en: owner miss 'en_security' want=Morgan got='Jordan'
- hi_en: miss task 'pitch deck'

- Dialectal Arabic / Arabizi beyond MSA sample — not claimed.
- Soft corrections without an explicit final-decision line may keep an earlier owner.
- Hosted LLM ideation is optional (`IDEATION_USE_LLM=1`) and **not** scored here.
- Slack DMs need real user IDs in `sample_data/members.json` (placeholders end with `_DEMO`).

Reproduce:

```bash
PYTHONPATH=. python scripts/evaluate.py
```
