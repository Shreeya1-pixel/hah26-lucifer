# FollowThrough

[![CI](https://github.com/Shreeya1-pixel/hah26-lucifer/actions/workflows/ci.yml/badge.svg)](https://github.com/Shreeya1-pixel/hah26-lucifer/actions/workflows/ci.yml)

**Hack After Hours 2026 · ACM-W · BITS Pilani Dubai** · [`hah26-lucifer`](https://github.com/Shreeya1-pixel/hah26-lucifer)  
**Track:** Future of Work / Productivity · **Tagline:** Meetings end. Work should not.

> Notes tools stop at the transcript. FollowThrough extracts owned tasks (local ML), keeps **UNCLEAR** when unsure, gets human approve, then Slack-nudges until work lands.

**Pitch:** [FollowThrough_Pitch.pdf](pitch/FollowThrough_Pitch.pdf) · [open on GitHub](https://github.com/Shreeya1-pixel/hah26-lucifer/blob/main/pitch/FollowThrough_Pitch.pdf)

**Originality:** Extract, hash-chain, and adapter code were **written during the event window**. Where a design idea existed earlier, it was **re-implemented from scratch here**.

---

## 1. Problem (with sourced numbers)

| Evidence | Number | Source |
|---|---|---|
| Leave meetings without clear next steps / owners | **54%** | [Atlassian Workplace Woes: Meetings (2024)](https://www.atlassian.com/blog/workplace-woes-meetings) |
| Meetings ineffective for goal clarity | **72%** | [Same study](https://www.atlassian.com/blog/workplace-woes-meetings) |
| Meeting overload blocks work | **78%** | [Same study](https://www.atlassian.com/blog/workplace-woes-meetings) |
| Meetings end by scheduling another | **77%** | [Team Anywhere Lab](https://www.atlassian.com/blog/teamwork/page-led-meetings) |

**User:** Early-stage **startups** and **college / university / school clubs** (EN · AR · HI+EN · RU+EN) with “we agreed” and no follow-through.

---

## 2. Solution & architecture

Consent → upload → local extract → UNCLEAR → human approve → Slack / outbox nudge → timeline scores.

```mermaid
flowchart TB
  subgraph Client["Client · static/"]
    U1[Upload + consent]
    U2[Admin approve / decline]
    U3[Timeline + dual audit]
  end

  subgraph API["FastAPI · SQLAlchemy"]
    H["/health · /api/ml/stats"]
    M["/api/meetings · extract · approve"]
    N["/api/slack/* · remind · respond"]
    T["/api/timeline · train · eval"]
  end

  subgraph Ingest["Ingest"]
    TXT[.txt / companion transcript]
    AUD[audio → optional Whisper]
    DEL[audio discarded after ingest]
    SEAL[content_seal SHA-256]
  end

  subgraph ML["Local extract · no OpenAI on critical path"]
    direction TB
    L1[char TF-IDF + LogisticRegression]
    L2[optional rank-8 residual · gray zone]
    L3[n-gram phrase banks EN/AR/HI/RU]
    L4[gazetteer + speaker spans]
    FUS[Dempster-Shafer Noisy-OR fusion]
    TH["threshold 0.75 · marker ≥0.55"]
    XAI[XAI breakdown + verifier]
    UNC{UNCLEAR?}
    L1 --> FUS
    L2 --> FUS
    L3 --> FUS
    L4 --> FUS
    FUS --> TH --> XAI --> UNC
  end

  subgraph HITL["Human-in-the-loop"]
    PRE[preview tasks]
    AP[approve / edit owner]
  end

  subgraph Notify["Delivery"]
    SL{Slack token?}
    BOT[Slack bot / webhook]
    OB[(local outbox fallback)]
  end

  subgraph Store["Persistence"]
    DB[(SQLite · meetings · tasks · audit)]
  end

  subgraph Audit["Tamper-evident audit"]
    CH[SHA-256 hash-chain append]
    MK[Merkle tip fold]
    LN[Slack lane + local lane]
  end

  subgraph Eval["Judge / CI"]
    JE[scripts/judge_eval.py]
    PT[pytest · GitHub Actions]
    HL[held-out bank h07–h14]
  end

  Client --> API
  API --> Ingest
  Ingest --> SEAL --> ML
  UNC -->|named owner| HITL
  UNC -->|vague / hedge| HITL
  HITL --> Notify
  SL -->|yes| BOT
  SL -->|no| OB
  API --> Store
  Ingest --> Audit
  HITL --> Audit
  Notify --> Audit
  ML -.metrics.-> Eval
  API --> H
```

| Component | Role |
|---|---|
| **UI** | `static/` — Upload, Admin, Timeline, dual Audit |
| **API** | FastAPI — meetings, approve, distribute, nudges · `GET /health` |
| **DB** | SQLite / SQLAlchemy |
| **Extract** | TF-IDF + optional rank-8 residual + DS fusion + spans + UNCLEAR |
| **Slack** | Bot/webhook **or** local outbox if token missing |
| **Audit** | SHA-256 hash-chain + Merkle tip |

### Quick demo (clean clone)

```bash
git clone https://github.com/Shreeya1-pixel/hah26-lucifer.git && cd hah26-lucifer
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && cp .env.example .env && ./run.sh
curl -s http://127.0.0.1:8765/health   # ok even with no Slack token
```

1. Timeline → M01–M05 · 2. Upload `sample_data/demo_audio/FollowThrough_Recording_LIVE_EN_AR.mp3` · 3. Admin → Approve → Slack/outbox · 4. `pytest -q`

**Error handling:** bad audio → 400 + “use .txt / demo companion / whisper”; empty transcript → 400; missing Slack token → **outbox fallback** (`/health` shows `outbox_fallback: true`).

<p align="center">
  <img src="pitch/img/ui_upload.png" alt="Upload UI" width="240" />
  <img src="pitch/img/ui_admin.png" alt="Admin UI" width="240" />
  <img src="pitch/img/ui_audit.png" alt="Audit UI" width="240" />
</p>

<p align="center">
  <img src="pitch/img/slack_task_priya.jpg" alt="Slack task DM" width="400" />
  <img src="pitch/img/slack_outreach.jpg" alt="Slack outreach" width="400" />
</p>

*UI screenshots: team-authored. Slack shots: team-captured; Slack UI © Slack Technologies — demo evidence only.*

---

## 3. AI / data (mandatory)

**Q&A — “Is this LoRA?”** *Optional low-rank residual on a frozen classical model — same math family as LoRA, CPU-first. Not a 7B LLM LoRA. On our GreenLoop corpus it is **not** an F1 win (see ablation).*

Shipped path: score lines → **threshold 0.75** (marker carve-out ≥0.55) → speaker/gazetteer spans → fusion → UNCLEAR → approve. Audio discarded after ingest.

```bash
PYTHONPATH=. python scripts/judge_eval.py   # sweep · baselines · ablation · held-out bank · trust
pytest -q
```

### Threshold sweep — *small-sample indicative*
Source: [`ml/reports/threshold_sweep.json`](ml/reports/threshold_sweep.json)

| Threshold | Precision | Recall | F1 |
|---:|---:|---:|---:|
| 0.35 | 0.47 | 0.96 | 0.65 |
| 0.45 | 0.49 | 0.96 | 0.67 |
| 0.55 | 0.54 | 0.96 | 0.71 |
| 0.65 | 0.54 | 0.96 | 0.71 |
| **0.75 (shipped)** | **0.58** | **0.96** | **0.74** |

**Operating point:** threshold **0.75** → precision **0.58**, recall **0.96** (prefer precision once recall stays ≥0.85). Live extract with status-line filters reaches macro-P **0.59** (table below).

### GreenLoop corpus (exact `ml/reports/extract_corpus_eval.json`) — *small-sample indicative*

| Meeting | Lang | P | R | F1 | Owner acc |
|---|---|---:|---:|---:|---:|
| M01 | en | 0.5000 | 1.0000 | 0.6667 | 0.7500 |
| M02 | hi_en | 0.8333 | 1.0000 | 0.9091 | 1.0000 |
| M03 | ar | 1.0000 | 1.0000 | 1.0000 | **1.0000** |
| M04 | en | 0.5714 | 0.8000 | 0.6667 | 1.0000 |
| M05 | en | 0.3000 | 1.0000 | 0.4615 | 1.0000 |
| **Agg** | — | **0.5946** | **0.9565** | **0.7408** | **0.9545** |

**M03 fix:** owner accuracy was 0.50 because `"review"∈"preview"` collapsed Sara’s review into Aisha’s social line. Word-boundary keys + ack filters → **owner acc 1.00** on M03 after re-run.

### Baselines — *small-sample indicative*
Source: [`ml/reports/baselines.json`](ml/reports/baselines.json)

| System | Precision | Recall | F1 | Notes |
|---|---:|---:|---:|---|
| **Ours (local ML)** | 0.59 | 0.96 | 0.74 | UNCLEAR + no silent invent |
| Regex / keyword | 0.79 | 1.00 | 0.88 | No UNCLEAR; freely names “Someone” |
| LLM (optional) | — | — | — | Skipped without `OPENAI_API_KEY` (privacy default) |

**Tradeoff we choose:** regex can look sharper on raw P/R but **does not** gate vague owners. We optimize for **trust** (UNCLEAR + human approve + offline). Vs LLM: we give up peak accuracy for **privacy / offline**.

### Ablation — *small-sample indicative*
Source: [`ml/reports/ablation.json`](ml/reports/ablation.json)

| Variant | Precision | F1 | Owner acc |
|---|---:|---:|---:|
| Full (adapter on) | 0.59 | 0.74 | 0.95 |
| **No adapter** | **0.63** | **0.76** | **1.00** |
| No UNCLEAR flags | 0.54 | 0.71 | 0.95 |

**Decision (honest):** on this corpus, **no adapter ≥ full**. We do **not** claim the residual improves extract F1. It stays **optional** (gray-zone logit tweak; can be off with no trust loss). The ablation that matters for judges is **UNCLEAR**: removing it drops precision **0.59 → 0.54** and lets more invented / vague owners through. Human approve stays mandatory either way.

### Held-out bank (8 meetings, mixed styles) — *small-sample indicative*
Source: [`ml/reports/heldout_bank_eval.json`](ml/reports/heldout_bank_eval.json) · files in `sample_data/timeline/heldout_bank/`  
Authors: team + **external-style** notes from Neelima / Jannat after freeze.

| n | Macro-P | Macro-R | Mean F1 | Mean owner |
|---:|---:|---:|---:|---:|
| **8** | **0.92** | **1.00** | **0.96** | **1.00** |

Plus original M06: P 0.60 · R 1.00 · F1 0.75 · 3/3 owners · 5 preds ([`heldout_m06_eval.json`](ml/reports/heldout_m06_eval.json)).

### “Does not invent” — trust metrics
Source: [`ml/reports/trust_metrics.json`](ml/reports/trust_metrics.json)

| Metric | Value |
|---|---|
| Invention rate (named owner on a predicted task that was **not** a gold task) | **0.28** |
| UNCLEAR-correctness (vague gold marked UNCLEAR / someone) | **1.00** (1/1 gold vague items in corpus set) |

**What 0.28 means:** on the fixed corpus, 28% of model predictions with a *named* owner were extras (not in gold). Mitigation: mark fuzzy lines **UNCLEAR**, and a human **approves every send** — we do not silently invent owners in the demo path.

### Multilingual fixtures
EN · HI+EN · AR · RU+EN under `sample_data/meeting_*.txt` · `pytest -q` → **165** tests.

### Limitations
Team-authored gold + TTS; corpus macro-P still **~0.59** (M05 status chatter); optional adapter does not win corpus F1 (see ablation); adapter unit split is 20 rows; held-out bank is still small; regex wins raw P/R without trust gates.

---

## 4. Datasets / libs / APIs (credit & licenses)

| Asset | Role | License / credit |
|---|---|---|
| Intent CSV, timeline/heldout gold, meeting fixtures | Train / eval | **Team-authored** |
| `demo_audio/*` | Judge demo | Team TTS + companion transcript |
| scikit-learn / NumPy / joblib | ML | BSD-3-Clause |
| FastAPI / SQLAlchemy / pytest | API / ORM / tests | MIT |
| Uvicorn | ASGI | BSD-3-Clause |
| Slack Web API | Delivery | [Slack API ToS](https://slack.com/terms-of-service/api); tokens only in `.env` |
| `pitch/img/ui_*.png` | UI shots | Team-authored |
| `pitch/img/slack_*.jpg` | Slack evidence | Team-captured; UI © Slack |

GTM notes: [`docs/GTM_AND_OUTREACH.md`](docs/GTM_AND_OUTREACH.md) (not the 3-min demo).

---

## 5. Team · feasibility

| Member | Role |
|---|---|
| Shreeya Gupta | Product / ML / pitch |
| Neelima Reddy | Backend · Slack |
| Jannat Chhabra | UI · Timeline · demo |

**Target market:** student clubs (school/college/university) · campus initiatives · early startups (~5–30).

**90-day plan (metric per step)**

| Step | Action | Metric |
|---|---|---|
| 1 | Demo 3 campus clubs | ≥2 schedule a pilot call |
| 2 | 2-week club pilot | Time-to-approve &lt; 3 min |
| 3 | Measure follow-through | **% tasks done ≤7 days** vs club baseline |
| 4 | One startup pilot | Same 7-day completion delta |
| 5 | Publish only measured delta | Case study + referral (no invented +25–40%) |

---

## Rules / compliance

- Event-window history · no secrets in git · CI on push  
- Pitch PDF: [`pitch/FollowThrough_Pitch.pdf`](pitch/FollowThrough_Pitch.pdf)  
- Add organizers as GitHub collaborators: https://github.com/Shreeya1-pixel/hah26-lucifer  
