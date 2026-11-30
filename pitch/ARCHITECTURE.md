# FollowThrough — technical architecture (pitch)

Use this when judges ask “how does it work under the hood?”  
Speak the left→right story; the diagram is the proof.

## One sentence
**Consented upload → local multi-signal ML → UNCLEAR when fuzzy → human approve → Slack or outbox → SHA-256 / Merkle audit.**

## System (technically dense)

```mermaid
flowchart TB
  subgraph Client["Client · static/"]
    U1[Upload + consent]
    U2[Admin approve / decline]
    U3[Timeline + dual audit]
  end

  subgraph API["FastAPI · SQLAlchemy"]
    H["/health · outbox_fallback"]
    M["/api/meetings · extract · approve"]
    N["/api/slack/* · remind · respond"]
    T["/api/timeline · train · eval"]
    S["/api/ml/stats · feedback"]
  end

  subgraph Ingest["Ingest path"]
    TXT[.txt / companion transcript]
    AUD[audio → optional Whisper]
    DEL[audio discarded after ingest]
    SEAL[content_seal SHA-256]
  end

  subgraph ML["Local extract pipeline · offline critical path"]
    direction TB
    L1[char_wb TF-IDF + LogisticRegression]
    L2[optional rank-8 residual · gray-zone · not an F1 claim]
    L3[char n-gram phrase banks · EN AR HI+EN RU+EN]
    L4[gazetteer NER + speaker attribution spans]
    FUS["Dempster-Shafer Noisy-OR · Σ belief layers"]
    TH["operating point θ=0.75 · marker carve-out ≥0.55"]
    XAI[XAI feature breakdown]
    VER[verifier meta-judge]
    UNC{owner / deadline clear?}
    L1 --> FUS
    L2 --> FUS
    L3 --> FUS
    L4 --> FUS
    FUS --> TH --> XAI --> VER --> UNC
  end

  subgraph HITL["Human-in-the-loop gate"]
    PRE[preview extracted tasks]
    AP[approve · edit owner · decline]
  end

  subgraph Notify["Async delivery"]
    SL{Slack configured?}
    BOT[Slack bot / webhook DM]
    OB[(SQLite outbox · local lane)]
    NDG[nudge / escalate / respond tokens]
  end

  subgraph Store["Persistence"]
    DB[(SQLite)]
    TB1[meetings · tasks · members]
    TB2[audit_events · outbox]
  end

  subgraph Audit["Tamper-evident receipts"]
    CH[append SHA-256 prev→curr chain]
    MK[pairwise Merkle tip fold]
    LN[Slack lane ‖ local lane]
    VR[verify_chain offline]
  end

  subgraph Eval["Evidence / CI"]
    JE[judge_eval · corpus + held-out bank]
    BL[baselines · ablation · invention rate]
    PT[pytest ~165 · GitHub Actions]
  end

  Client --> API
  API --> Ingest
  TXT --> SEAL
  AUD --> DEL --> SEAL
  SEAL --> ML
  UNC -->|named| PRE
  UNC -->|UNCLEAR / someone| PRE
  PRE --> AP --> Notify
  SL -->|yes| BOT --> NDG
  SL -->|no| OB --> NDG
  API --> Store
  DB --- TB1
  DB --- TB2
  SEAL --> CH
  AP --> CH
  NDG --> CH
  CH --> MK --> LN --> VR
  ML -.metrics.-> Eval
  API --> H
  API --> S
```

## Extract detail (what “local AI” means)

```mermaid
flowchart LR
  A[Transcript lines] --> B[Commitment score]
  B --> C{≥ 0.75?}
  C -->|yes| D[Span owner + deadline]
  C -->|marker ≥0.55| D
  C -->|no| Z[drop line]
  D --> E[DS fusion beliefs]
  E --> F{Vague owner / hedge?}
  F -->|yes| G[flag UNCLEAR]
  F -->|no| H[named task]
  G --> I[Human approve]
  H --> I
  I --> J[Notify + hash-chain]
```

## What to say in 20 seconds
1. UI talks only to FastAPI.  
2. Extract is **local** — TF-IDF, n-grams, gazetteer, Dempster-Shafer; optional rank-8 residual (corpus ablation: no win on F1).  
3. Fuzzy → **UNCLEAR**, never invent a name.  
4. You approve → Slack **or** outbox.  
5. Every step appends a **SHA-256** link; Merkle tip is one checkable receipt.
