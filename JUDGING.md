# Judging evidence — aim for 100/100

**Hack After Hours · Future of Work / Productivity**  
Maps every criterion to a live demo step, file, or one-command check.

| Criterion | Weight | How we earn it |
|---|---:|---|
| Innovation & problem fit | 25 | Notes tools stop at transcripts; we assign named owners, chat-assign, nudge, escalate, multilingual Dubai fit |
| AI / data component | 25 | Commitment extractor + UNCLEAR + fixed benchmark with reported limitations |
| Technical execution | 20 | One-command run, Slack path, chat + outreach, pytest + extract benchmark |
| Impact & feasibility | 15 | Startup seat pricing, upload-only privacy / SHA-256 story, MENA languages |
| Pitch & demo | 15 | Live `/demo` → Chat assignments → Outreach Gmail/LI/IG · deck in `/pitch` |
| **Total** | **100** | |

---

## 1. Innovation & problem fit (25)

**Claim:** Meetings create decisions; work still dies without a named owner and follow-through.

**Show judges**
1. Home → **Run demo**
2. **Chat** — “Meeting ended…” then `Task assigned to Priya — Pitch`, `Amit — Outreach`, `Sara — Tech`
3. Text one person individually
4. **Outreach** — Gmail / LinkedIn / Instagram mass drafts

**Evidence**
- Problem + research in `README.md` §1 and pitch problem slides
- Chat: `app/services/chat.py`, UI Chat tab
- Vs notes tools: pitch compare slide / README solution

---

## 2. AI / data component (25) — mandatory

**What:** Commitment extractor with FollowThrough stack: Dempster-Shafer fusion, n-gram phrase banks, XAI, verifier, tiered LLM (skip when confident), hash-chain audit, feedback weights.

**Why:** Central path from raw meeting text → actionable owned tasks (not cosmetic) — novelty is ensemble + explainability + cost control.

**How tested (fixed set + reported misses/limits)**

```bash
PYTHONPATH=. python scripts/extract_benchmark.py
PYTHONPATH=. pytest -q
curl -s http://127.0.0.1:8765/api/ml/stats   # tier savings · drift · feedback
```

| Metric (deterministic engine) | Score on fixed set |
|---|---|
| Gold tasks hit | **10/10 (100%)** |
| Owner match when gold names owner | **7/7 (100%)** |
| UNCLEAR correct | **3/3 (100%)** |
| False owner inventions | **0** |
| Naive regex “will/I'll” lines | **14** (no UNCLEAR / no final-decision) |
| Fusion + XAI on every task | yes (`evidence`, `xai`) |
| LLM skipped when tier-1 confident | yes (`llm_savings_pct`) |

**Fixed set**
| Lang | Transcript | Gold |
|---|---|---|
| EN | `sample_data/meeting_en.txt` | `expected_tasks_en.json` |
| HI+EN | `sample_data/meeting_hi_en.txt` | `expected_tasks_hi_en.json` |
| AR (MSA) | `sample_data/meeting_ar.txt` | `expected_tasks_ar.json` |

**Known misses / limitations (always reported)**
- Dialectal Arabic / Arabizi beyond the MSA sample — **not claimed**
- Soft corrections without an explicit “final decision” line may keep an earlier owner
- Optional OpenAI path is **not** scored in the benchmark (deterministic only)
- Naive regex over-counts lines and cannot mark UNCLEAR

> These are small hand-built sets — a **regression baseline, not a production accuracy claim** (honest fixed-set baseline).

**Pitch line (~1 min):** “We extract commitments with quotes and UNCLEAR flags. Fixed EN/HI-EN/AR set: 10/10 gold hits, 0 invented owners. We also publish what we don’t claim yet.”

---

## 3. Technical execution (20)

```bash
./run.sh          # http://127.0.0.1:8765
PYTHONPATH=. pytest -q
PYTHONPATH=. python scripts/extract_benchmark.py
```

| Piece | Where |
|---|---|
| FastAPI + SQLite | `app/` |
| Extract / UNCLEAR | `app/services/extract.py` |
| Chat assign + DM | `app/services/chat.py` |
| Mass outreach channels | `app/services/outreach.py` + `sample_data/vendors.csv` |
| Slack webhook/bot | `app/services/slack_client.py` |
| Demo path | `POST /api/demo/run` |

Secrets: never commit `.env` — use `.env.example`.

---

## 4. Impact & feasibility (15)

- **Who:** Startup / ops teams (5–30) in multilingual workplaces (Dubai / MENA)
- **Revenue:** Starter → Team ~$8–12/seat → Growth (pitch)
- **Trust:** Upload-first (no silent call bot); SHA-256 / hash-chain story; consent gate
- **Next:** Pilot metric = % tasks done on time

---

## 5. Pitch & demo (15)

| Segment | ~Time | Do this |
|---|---|---|
| Problem | 1 min | Forgotten owners; research numbers; Arabic/Hindi meetings |
| Demo | 2 min | Run demo → Chat assigns → text Priya → Outreach channels |
| AI / data | 1 min | Extractor + benchmark table + known limitations |
| Impact | 1 min | Startups, privacy, next pilots |

**Deck:** `/pitch/FollowThrough_Pitch.pptx` (also Desktop). Export PDF into `/pitch` before submit.

**Repo name reminder:** `hah26-teamname` · pitch PDF in `/pitch` · README covers all 5 brief sections.

---

## Falsifiability checklist (for GitHub-only reviewers)

- [ ] `./run.sh` opens UI
- [ ] `PYTHONPATH=. python scripts/extract_benchmark.py` prints metrics + limitations
- [ ] `PYTHONPATH=. pytest -q` passes
- [ ] Demo assigns named people in Chat
- [ ] Outreach CSV on Desktop / `sample_data/vendors.csv` drafts 3 channels
- [ ] README § AI explains what / why / how tested
