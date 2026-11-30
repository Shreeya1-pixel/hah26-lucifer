"""local-first ML helpers adapted for commitment extraction.

Ported ideas (not security WAF code):
  - Dempster-Shafer Noisy-OR evidence fusion
  - Char n-gram cosine similarity to phrase banks
  - XAI breakdown (triggers + substrings)
  - Tiered intelligence + LLM-savings counters
  - Verifier meta-judge before task creation
  - PSI-lite drift on confidence scores
  - Human feedback → weight adaptation
"""

from app.services.ml.drift import get_drift_status, observe_confidence
from app.services.ml.feedback import get_feedback_stats, record_feedback
from app.services.ml.fusion import enrich_task, fuse_commitment
from app.services.ml.tier_stats import get_stats as get_tier_stats
from app.services.ml.tier_stats import record as record_tier
from app.services.ml.tier_stats import reset_stats as reset_tier_stats
from app.services.ml.verifier import verify_task
from app.services.ml.xai import build_commitment_xai

__all__ = [
    "enrich_task",
    "fuse_commitment",
    "build_commitment_xai",
    "verify_task",
    "record_tier",
    "get_tier_stats",
    "reset_tier_stats",
    "observe_confidence",
    "get_drift_status",
    "record_feedback",
    "get_feedback_stats",
]
