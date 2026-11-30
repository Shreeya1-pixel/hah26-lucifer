# GTM & outreach (secondary — not the pitch core)

Keep this out of the 3-minute demo. Core story is: consent → extract → approve → Slack follow-through.

## Target market (implementation)

| Segment | Why | Reach |
|---|---|---|
| **College / university / school clubs** | Meetings assign deck, site, outreach — owners forget | ACM chapters · robotics · E-Cell · fest committees · WhatsApp/Slack student groups |
| **Campus initiative teams** | Sustainability / green campus / event ops without a PM | Faculty advisor intros · student government · hackathon alumni |
| **Early startups (≈5–30 people)** | Standups create work; founders still chase status | Campus incubators · accelerator cohorts · founder Slack communities |

Beachhead order: **one student club pilot** → case study → **one startup pilot** → paid team seats.

## 90-day sketch

| Week | Build | Sell | Metric |
|---|---|---|---|
| 0–2 | AR owner harden; Slack OAuth polish | Demo to 2–3 campus clubs | Time-to-approve |
| 3–4 | Calendar deadlines | 1 club or startup signed (2-week pilot) | Nudge → accept |
| 5–8 | Weekly digest | Case study (consent) | % tasks done ≤7 days vs baseline |
| 9–12 | Dialect notes | Second pilot + paid conversion | Publish partner delta only |

## Outreach API (optional helper)

When a meeting task is “contact N vendors” (startup) or “message 50 sponsors” (fest club):

| Step | Endpoint |
|---|---|
| Load CSV | `sample_data/vendors.csv` |
| Draft | `POST /api/tasks/{id}/outreach/draft-sample` |
| Approve | `POST /api/tasks/{id}/outreach/approve` |
| Send / outbox | `POST /api/tasks/{id}/outreach/send` |
| Progress | `GET /api/tasks/{id}/outreach/progress` |

Code: `app/services/outreach.py`. Do **not** lead the judge demo with this path.
