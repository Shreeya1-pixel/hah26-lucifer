# GTM & outreach (secondary — not the pitch core)

Keep this out of the 3-minute demo. Core story is: consent → extract → approve → Slack follow-through.

## Beachhead

| Segment | Why | Reach |
|---|---|---|
| Dubai / GCC startups (10–80) on Slack | EN+AR standups; status chase | Founder communities · accelerator intros |
| CIS-facing / bilingual pods | RU+EN meetings | Same pilot pack; `meeting_ru_en.txt` |
| Campus / climate teams | Site + deck without a PM | Alumni · GreenLoop-style demo |

## 90-day sketch

| Week | Build | Sell | Metric |
|---|---|---|---|
| 0–2 | AR owner harden; Slack OAuth polish | 3 live demos | Time-to-approve |
| 3–4 | Calendar deadlines | 1 design partner pilot | Nudge → accept |
| 5–8 | Weekly digest | Case study (consent) | % tasks done ≤7 days vs baseline |
| 9–12 | Dialect notes | Paid conversion | Publish partner delta only |

## Outreach API (optional helper)

When a meeting task is “contact N vendors”:

| Step | Endpoint |
|---|---|
| Load CSV | `sample_data/vendors.csv` |
| Draft | `POST /api/tasks/{id}/outreach/draft-sample` |
| Approve | `POST /api/tasks/{id}/outreach/approve` |
| Send / outbox | `POST /api/tasks/{id}/outreach/send` |
| Progress | `GET /api/tasks/{id}/outreach/progress` |

Code: `app/services/outreach.py`. Do **not** lead the judge demo with this path.
