"""LLM gateway — the ONLY path to a hosted generative model.

Modes (AppSetting ``llm_mode`` overrides env ``LLM_MODE``):
  LOCAL_ONLY   no external calls; callers fall back to clarification / local logic
  HYBRID       (default) local first; one structured call only for ambiguity or
               missing content, within a conservative per-task + daily budget
  AI_ENHANCED  optional enrichment (e.g. tone polish) allowed when explicitly chosen

Every request outcome is written to ``llm_usage``:
  called | cache_hit | budget_blocked | no_credentials | skipped_local_only |
  skipped_mode | error
Only ``called`` rows consumed tokens. Costs are estimates from configurable
per-1K-token rates and the provider-reported token counts.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AppSetting, LLMCache, LLMUsage

MODES = ("LOCAL_ONLY", "HYBRID", "AI_ENHANCED")
# purposes allowed per mode
MODE_PURPOSES = {
    "LOCAL_ONLY": set(),
    "HYBRID": {"intent_fallback", "content_enrichment", "brainstorm", "revision_parse"},
    "AI_ENHANCED": {"intent_fallback", "content_enrichment", "brainstorm", "revision_parse", "tone_enhance"},
}

# provider(system, user, max_tokens, model) -> (text, prompt_tokens, completion_tokens)
Provider = Callable[[str, str, int, str], tuple[str, int, int]]
_provider_override: Provider | None = None


def set_provider(fn: Provider | None) -> None:
    """Inject a provider (tests / alternative backends). None restores OpenAI."""
    global _provider_override
    _provider_override = fn


def _openai_provider(system: str, user: str, max_tokens: int, model: str) -> tuple[str, int, int]:
    from openai import OpenAI

    client = OpenAI(api_key=settings.openai_api_key, timeout=30)
    resp = client.chat.completions.create(
        model=model,
        temperature=0.2,
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    usage = resp.usage
    return (
        resp.choices[0].message.content or "{}",
        int(getattr(usage, "prompt_tokens", 0) or 0),
        int(getattr(usage, "completion_tokens", 0) or 0),
    )


@dataclass
class GatewayResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    outcome: str = ""
    reason: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def used_llm(self) -> bool:
        return self.outcome == "called"


def get_mode(db: Session | None) -> str:
    if db is not None:
        row = db.query(AppSetting).filter(AppSetting.key == "llm_mode").one_or_none()
        if row and row.value in MODES:
            return row.value
    m = (settings.llm_mode or "HYBRID").upper()
    return m if m in MODES else "HYBRID"


def set_mode(db: Session, mode: str) -> str:
    mode = mode.upper()
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    row = db.query(AppSetting).filter(AppSetting.key == "llm_mode").one_or_none()
    if row is None:
        db.add(AppSetting(key="llm_mode", value=mode))
    else:
        row.value = mode
    db.commit()
    return mode


def credentials_available() -> bool:
    return _provider_override is not None or bool(settings.openai_api_key)


def _normalize(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def cache_key(workspace_id: str, purpose: str, model: str, system: str, user: str, context_version: str) -> str:
    raw = "\x1f".join([workspace_id, purpose, model, _normalize(system), _normalize(user), context_version])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def estimate_cost(prompt_tokens: int, completion_tokens: int) -> float:
    return round(
        prompt_tokens / 1000 * settings.llm_cost_input_per_1k
        + completion_tokens / 1000 * settings.llm_cost_output_per_1k,
        6,
    )


class LLMGateway:
    def __init__(self, db: Session, *, workspace_id: str = "", task_id: int | None = None, is_demo: bool = False):
        self.db = db
        self.workspace_id = workspace_id or settings.default_workspace
        self.task_id = task_id
        self.is_demo = is_demo

    # -- bookkeeping ---------------------------------------------------------
    def _log(self, purpose: str, outcome: str, *, pt: int = 0, ct: int = 0, detail: str = "", mode: str = "") -> None:
        self.db.add(
            LLMUsage(
                workspace_id=self.workspace_id,
                task_id=self.task_id,
                purpose=purpose,
                mode=mode or get_mode(self.db),
                model=settings.openai_model if outcome in {"called", "cache_hit", "error"} else "",
                outcome=outcome,
                prompt_tokens=pt,
                completion_tokens=ct,
                est_cost_usd=estimate_cost(pt, ct) if outcome == "called" else 0.0,
                detail=detail[:500],
                is_demo=self.is_demo,
            )
        )
        self.db.flush()

    def calls_for_task(self) -> int:
        if self.task_id is None:
            return 0
        return (
            self.db.query(func.count(LLMUsage.id))
            .filter(LLMUsage.task_id == self.task_id, LLMUsage.outcome == "called")
            .scalar()
            or 0
        )

    def tokens_today(self) -> int:
        start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        row = (
            self.db.query(func.coalesce(func.sum(LLMUsage.prompt_tokens + LLMUsage.completion_tokens), 0))
            .filter(
                LLMUsage.workspace_id == self.workspace_id,
                LLMUsage.outcome == "called",
                LLMUsage.created_at >= start,
            )
            .scalar()
        )
        return int(row or 0)

    # -- main entry ----------------------------------------------------------
    def complete_json(
        self,
        purpose: str,
        *,
        system: str,
        user: str,
        context_version: str = "",
        max_tokens: int | None = None,
        explicit: bool = False,
    ) -> GatewayResult:
        """One structured JSON completion, subject to mode, cache and budgets.

        ``explicit`` = the user explicitly asked for AI help on this item (e.g.
        "Enhance tone" button); it allows AI_ENHANCED-only purposes in HYBRID.
        """
        mode = get_mode(self.db)
        allowed = MODE_PURPOSES[mode] | ({"tone_enhance"} if explicit and mode != "LOCAL_ONLY" else set())
        if mode == "LOCAL_ONLY":
            self._log(purpose, "skipped_local_only", mode=mode)
            return GatewayResult(False, outcome="skipped_local_only", reason="LOCAL_ONLY mode: no external AI calls")
        if purpose not in allowed:
            self._log(purpose, "skipped_mode", mode=mode)
            return GatewayResult(False, outcome="skipped_mode", reason=f"{purpose} not enabled in {mode}")

        model = settings.openai_model
        user = user[: settings.llm_max_input_chars]
        key = cache_key(self.workspace_id, purpose, model, system, user, context_version)
        cached = self.db.get(LLMCache, key)
        if cached is not None and cached.workspace_id == self.workspace_id:
            self._log(purpose, "cache_hit", mode=mode)
            try:
                return GatewayResult(True, json.loads(cached.response), outcome="cache_hit")
            except json.JSONDecodeError:
                pass

        per_task = settings.llm_max_calls_per_task * (2 if mode == "AI_ENHANCED" else 1)
        if self.task_id is not None and self.calls_for_task() >= per_task:
            self._log(purpose, "budget_blocked", detail=f"task budget {per_task} reached", mode=mode)
            return GatewayResult(False, outcome="budget_blocked", reason=f"per-task budget of {per_task} call(s) reached")
        if self.tokens_today() >= settings.llm_daily_token_budget:
            self._log(purpose, "budget_blocked", detail="daily token budget reached", mode=mode)
            return GatewayResult(False, outcome="budget_blocked", reason="daily token budget reached")

        if not credentials_available():
            self._log(purpose, "no_credentials", mode=mode)
            return GatewayResult(False, outcome="no_credentials", reason="no LLM credentials configured")

        provider = _provider_override or _openai_provider
        try:
            text, pt, ct = provider(system, user, max_tokens or settings.llm_max_output_tokens, model)
        except Exception as exc:  # noqa: BLE001
            self._log(purpose, "error", detail=str(exc), mode=mode)
            return GatewayResult(False, outcome="error", reason=str(exc)[:200])
        try:
            data = json.loads(text or "{}")
            if not isinstance(data, dict):
                raise ValueError("expected JSON object")
        except (json.JSONDecodeError, ValueError) as exc:
            # tokens were spent, so this counts as a real call (response discarded)
            self._log(purpose, "called", pt=pt, ct=ct, detail=f"response discarded (invalid JSON: {exc})", mode=mode)
            return GatewayResult(False, outcome="error", reason="invalid JSON from model", prompt_tokens=pt, completion_tokens=ct)
        self._log(purpose, "called", pt=pt, ct=ct, mode=mode)
        row = self.db.get(LLMCache, key)
        if row is None:
            self.db.add(LLMCache(key=key, workspace_id=self.workspace_id, purpose=purpose, response=json.dumps(data)))
        self.db.flush()
        return GatewayResult(True, data, outcome="called", prompt_tokens=pt, completion_tokens=ct)


def usage_summary(db: Session, *, workspace_id: str | None = None, demo_only: bool | None = None) -> dict[str, Any]:
    q = db.query(LLMUsage)
    if workspace_id:
        q = q.filter(LLMUsage.workspace_id == workspace_id)
    if demo_only is not None:
        q = q.filter(LLMUsage.is_demo == demo_only)
    rows = q.all()
    by_outcome: dict[str, int] = {}
    by_purpose: dict[str, dict[str, int]] = {}
    pt = ct = 0
    cost = 0.0
    for r in rows:
        by_outcome[r.outcome] = by_outcome.get(r.outcome, 0) + 1
        bp = by_purpose.setdefault(r.purpose, {})
        bp[r.outcome] = bp.get(r.outcome, 0) + 1
        if r.outcome == "called":
            pt += r.prompt_tokens
            ct += r.completion_tokens
            cost += r.est_cost_usd
    return {
        "mode": get_mode(db),
        "credentials_available": credentials_available(),
        "api_calls": by_outcome.get("called", 0),
        "cache_hits": by_outcome.get("cache_hit", 0),
        "not_called": {k: v for k, v in by_outcome.items() if k not in {"called", "cache_hit"}},
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": pt + ct,
        "estimated_cost_usd": round(cost, 6),
        "by_purpose": by_purpose,
        "budgets": {
            "max_calls_per_task": settings.llm_max_calls_per_task,
            "daily_token_budget": settings.llm_daily_token_budget,
            "max_output_tokens": settings.llm_max_output_tokens,
            "max_input_chars": settings.llm_max_input_chars,
        },
        "rates": {
            "input_per_1k_usd": settings.llm_cost_input_per_1k,
            "output_per_1k_usd": settings.llm_cost_output_per_1k,
            "note": "Estimated from provider-reported tokens × configured rates; not a bill.",
        },
        "recent": [
            {
                "id": r.id,
                "purpose": r.purpose,
                "outcome": r.outcome,
                "mode": r.mode,
                "task_id": r.task_id,
                "tokens": r.prompt_tokens + r.completion_tokens,
                "cost": r.est_cost_usd,
                "detail": r.detail,
                "at": r.created_at.isoformat() if r.created_at else "",
            }
            for r in sorted(rows, key=lambda x: -x.id)[:40]
        ],
    }
