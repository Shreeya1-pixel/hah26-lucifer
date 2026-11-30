# FollowThrough

**Hack After Hours 2026 · ACM-W · BITS Pilani Dubai** · [`hah26-lucifer`](https://github.com/Shreeya1-pixel/hah26-lucifer)  
**Track:** Future of Work / Productivity · **Tagline:** Meetings end. Work should not.

> Notes tools stop at the transcript. FollowThrough extracts owned tasks (local ML), keeps **UNCLEAR** when unsure, gets human approve, then Slack-nudges until work lands.

Pitch PDF: [`pitch/FollowThrough_Pitch.pdf`](pitch/FollowThrough_Pitch.pdf)

**Originality:** All extract, hash-chain, and adapter code in this repo was **written during the event window**. Where a design idea existed earlier, it was **re-implemented from scratch here** — not copied from a pre-built project.

---

## 1. Problem (with sourced numbers)

| Evidence | Number | Source |
|---|---|---|
| Leave meetings without clear next steps / owners | **54%** | [Atlassian Workplace Woes: Meetings (2024)](https://www.atlassian.com/blog/workplace-woes-meetings) |
| Meetings ineffective for goal clarity | **72%** | [Same study](https://www.atlassian.com/blog/workplace-woes-meetings) |
| Meeting overload blocks work | **78%** | [Same study](https://www.atlassian.com/blog/workplace-woes-meetings) |
| Meetings end by scheduling another | **77%** | [Team Anywhere Lab](https://www.atlassian.com/blog/teamwork/page-led-meetings) |

We do **not** invent “$130M” or global “&lt;50% completion” stats. We measure **7-day task completion** in-product vs a partner baseline.

**User:** Early-stage **startups** and **college / university / school clubs** that run meetings on Slack (or Discord-adjacent workflows) in EN · AR · HI+EN · RU+EN — lots of “we agreed,” little follow-through.

**Wedge:** consent-first upload · UNCLEAR/no invent · local CPU extract · multilingual fixtures · fits a student club or 5–30 person startup without a PM.

---

## Quick demo (judge path)

```bash
git clone https://github.com/Shreeya1-pixel/hah26-lucifer.git
cd hah26-lucifer
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env && ./run.sh
# → http://127.0.0.1:8765
```

1. **Timeline** → GreenLoop M01–M05  
2. **Upload** `sample_data/demo_audio/FollowThrough_Recording_LIVE_EN_AR.mp3`  
3. **Admin** → edit UNCLEAR → **Approve** → **Send to Slack** (or outbox if no token)  
4. Optional: `pytest -q` · Timeline **Train & score**

**Product UI**

<p align="center">
  <img src="pitch/img/ui_upload.png" alt="Upload UI" width="260" />
  <img src="pitch/img/ui_admin.png" alt="Admin UI" width="260" />
  <img src="pitch/img/ui_audit.png" alt="Audit UI" width="260" />
</p>

**Live Slack** (task DM + optional outreach drafts — outreach is secondary; don’t lead the demo with it)

<p align="center">
  <img src="pitch/img/slack_task_priya.jpg" alt="Slack task to Priya with Accept/Done" width="420" />
  <img src="pitch/img/slack_outreach.jpg" alt="Slack outreach drafts in channel" width="420" />
</p>

```mermaid
flowchart LR
  A[Consent] --> B[Upload] --> C[Local extract] --> D{UNCLEAR?}
  D -->|yes| E[Edit] --> F[Approve]
  D -->|no| F --> G[Slack] --> H[Nudge/scores]
```

---

## 3. AI / data (mandatory)

**Stack (event-written):** TF-IDF + LR commitment score → **rank-8 residual adapter** on ambiguous lines → gazetteer/pattern spans → Dempster-Shafer fusion → UNCLEAR → human approve. SHA-256 hash-chain + Merkle tip on ingest→extract→approve. Audio files are **deleted after ingest** (`discard_audio`). Roster is **`sample_data/members.json`** (single demo workspace file — not multi-tenant SaaS yet).

**Q&A — “Is this LoRA?”**  
*A low-rank adapter on a frozen classical model — same math family as LoRA, CPU-first. Not a 7B LLM LoRA.*

Reproduce:

```bash
PYTHONPATH=. python -c "from app.services.corpus_train import train_and_evaluate; print(train_and_evaluate()['heldout'])"
pytest -q
```

### Adapter train/test — *small-sample indicative*  
Source: [`ml/reports/lora_commitment_eval.json`](ml/reports/lora_commitment_eval.json)

| n_train / n_test | Accuracy | F1 |
|---:|---:|---:|
| 80 / **20** | 0.95 | 0.96 |

### GreenLoop extract — *small-sample indicative*  
Source: [`ml/reports/extract_corpus_eval.json`](ml/reports/extract_corpus_eval.json) (exact live run)

| Meeting | Lang | Precision | Recall | F1 | Owner accuracy |
|---|---|---:|---:|---:|---:|
| M01 | en | 0.4444 | 1.0000 | 0.6154 | 0.5000 |
| M02 | hi_en | 0.6250 | 1.0000 | 0.7692 | 1.0000 |
| M03 | ar | 1.0000 | 1.0000 | 1.0000 | 0.5000 |
| M04 | en | 0.5000 | 0.8000 | 0.6154 | 1.0000 |
| M05 | en | 0.2308 | 1.0000 | 0.3750 | 1.0000 |
| **Aggregate** | — | **0.5000** macro-P | **0.9565** macro-R | **0.6750** mean F1 | **0.7727** mean owner |

**Why numbers moved vs earlier README drafts:** later event commits switched the live path to the residual adapter + span tweaks; M03 task hit-rate rose (1.00/1.00) while **owner accuracy stayed 0.50** — we still mis-attach some Arabic owners and prefer UNCLEAR over inventing. Tables above match the JSON on `main` exactly.

### Held-out M06 (after freeze) — *small-sample indicative* (~5 preds)  
Source: [`ml/reports/heldout_m06_eval.json`](ml/reports/heldout_m06_eval.json)

| Precision | Recall | F1 | Owners recovered | n_pred |
|---:|---:|---:|---:|---:|
| 0.6000 | 1.0000 | 0.7500 | 3/3 (Zara·Ken·Mira) | 5 |

Honest: 3/3 gold matched; **2 extra** chatter preds (precision pressure). Names not in roster — recovered via speaker / `Name will` + scores. Deadlines often UNCLEAR.

### Multilingual fixtures (tested)

| Lang | Transcript | Gold |
|---|---|---|
| EN | `sample_data/meeting_en.txt` | `expected_tasks_en.json` |
| HI+EN | `meeting_hi_en.txt` | `expected_tasks_hi_en.json` |
| AR | `meeting_ar.txt` | `expected_tasks_ar.json` |
| RU+EN | `meeting_ru_en.txt` | `expected_tasks_ru_en.json` |

`pytest -q` → **161** tests.

### Limitations
Team-authored gold + TTS audio; precision &lt; recall; AR owner acc 0.50 on M03; adapter eval is **20** test rows; held-out is **one** meeting. Intent CSV (acc 0.93) is a **secondary** helper router only.

---

## 4. Datasets / libs / APIs

| Asset | Role |
|---|---|
| `ml/data/intent_*.csv`, `ml/models/*`, `ml/reports/*` | Train artifacts + live metrics |
| `sample_data/timeline/*`, `demo_audio/*`, `members.json`, `vendors.csv` | Corpus, demo audio, roster, outreach CSV |
| scikit-learn · numpy · FastAPI · Slack API | Runtime (tokens only in `.env`, never committed) |

Secondary notes (GTM / outreach APIs): [`docs/GTM_AND_OUTREACH.md`](docs/GTM_AND_OUTREACH.md) — not the 3-minute demo.

---

## 5. Team · feasibility

| Member | Role |
|---|---|
| Shreeya Gupta | Product / ML extract & timeline / pitch |
| Neelima Reddy | Backend · Slack · delivery |
| Jannat Chhabra | UI / Admin · Timeline · demo |

**Target market (implementation focus)**

| Segment | Why they buy | First design partners |
|---|---|---|
| **Student clubs** (college / university / school) | Hackathons, events, deck+site owners vanish after the meeting | ACM / robotics / sustainability / entrepreneurship clubs |
| **Campus initiative teams** | Green campus, fest ops, chapter boards — no full-time PM | Faculty advisors + student leads on Slack |
| **Early startups (≈5–30)** | Standups create tasks; founders still chase status | Accelerator / incubator cohorts, campus spinouts |

**90 days:** one club **or** one startup pilot → measure **% tasks done ≤7 days** vs their baseline (publish only that delta).

---

## Rules / compliance

- Single fresh commit history on event day · no `.env` / tokens in git  
- Pitch PDF in [`pitch/`](pitch/)  
- Share repo with organizers (add as GitHub collaborators): https://github.com/Shreeya1-pixel/hah26-lucifer  
