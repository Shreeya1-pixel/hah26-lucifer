"""PSI-lite drift detector on extraction confidence scores (local-first)."""

from __future__ import annotations

from collections import deque

_BASELINE = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]  # expected mid-high
_WINDOW: deque[float] = deque(maxlen=200)
_ALERTS = 0
_LAST_PSI = 0.0


def _hist(values: list[float], bins: int = 5) -> list[float]:
    if not values:
        return [1.0 / bins] * bins
    counts = [0] * bins
    for v in values:
        idx = min(bins - 1, max(0, int(float(v) * bins)))
        counts[idx] += 1
    total = float(sum(counts)) or 1.0
    return [c / total for c in counts]


def _psi(expected: list[float], actual: list[float], eps: float = 1e-3) -> float:
    score = 0.0
    for e, a in zip(expected, actual):
        e = max(e, eps)
        a = max(a, eps)
        score += (a - e) * __import__("math").log(a / e)
    return round(score, 4)


def observe_confidence(confidence: float) -> None:
    global _LAST_PSI, _ALERTS
    _WINDOW.append(float(confidence))
    if len(_WINDOW) < 20:
        return
    expected = _hist(_BASELINE * 20)
    actual = _hist(list(_WINDOW))
    _LAST_PSI = _psi(expected, actual)
    if _LAST_PSI > 0.25:
        _ALERTS += 1


def get_drift_status() -> dict:
    return {
        "samples": len(_WINDOW),
        "psi_score": _LAST_PSI,
        "drift_detected": _LAST_PSI > 0.25 and len(_WINDOW) >= 20,
        "alert_count": _ALERTS,
        "mean_confidence": round(sum(_WINDOW) / len(_WINDOW), 4) if _WINDOW else 0.0,
    }


def reset_drift() -> None:
    global _LAST_PSI, _ALERTS
    _WINDOW.clear()
    _LAST_PSI = 0.0
    _ALERTS = 0
