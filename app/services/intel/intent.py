"""Local ML task-intent classifier (TF-IDF word+char n-grams → Logistic Regression).

Trained by ``scripts/train_intent.py`` on ``ml/data/intent_train.csv`` and evaluated
on the held-out ``ml/data/intent_test.csv``. The saved model lives at
``ml/models/intent_clf.joblib``. If the file is missing or was pickled by an
incompatible scikit-learn version, the model is retrained from the dataset in-process
(same code path as the training script) so a fresh clone always works.
"""

from __future__ import annotations

import csv
import hashlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import ML_DIR, settings

LABELS = [
    "CREATE_PRESENTATION",
    "CREATE_WEBSITE",
    "CREATE_DOCUMENT",
    "DRAFT_EMAIL",
    "CREATE_SPREADSHEET",
    "BRAINSTORM",
    "SUMMARIZE",
    "REVISE_DELIVERABLE",
    "HUMAN_TASK",
    "GENERAL_DISCUSSION",
]
DELIVERABLE_LABELS = {
    "CREATE_PRESENTATION",
    "CREATE_WEBSITE",
    "CREATE_DOCUMENT",
    "DRAFT_EMAIL",
    "CREATE_SPREADSHEET",
}
TRAIN_PATH = ML_DIR / "data" / "intent_train.csv"
TEST_PATH = ML_DIR / "data" / "intent_test.csv"
MODEL_PATH = ML_DIR / "models" / "intent_clf.joblib"

_lock = threading.Lock()
_model_cache: dict[str, Any] = {}


@dataclass
class IntentPrediction:
    label: str
    confidence: float
    top: list[tuple[str, float]] = field(default_factory=list)
    uncertain: bool = False
    source: str = "local-ml"  # local-ml | llm-fallback | clarification

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "confidence": round(self.confidence, 4),
            "top": [{"label": lbl, "p": round(p, 4)} for lbl, p in self.top],
            "uncertain": self.uncertain,
            "source": self.source,
        }


def load_dataset(path: Path) -> tuple[list[str], list[str], list[str]]:
    texts, labels, langs = [], [], []
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            t = (row.get("text") or "").strip()
            lbl = (row.get("label") or "").strip()
            if not t or lbl not in LABELS:
                continue
            texts.append(t)
            labels.append(lbl)
            langs.append((row.get("lang") or "en").strip())
    return texts, labels, langs


def build_pipeline(C: float = 8.0):
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import FeatureUnion, Pipeline

    features = FeatureUnion(
        [
            ("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1, lowercase=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=1)),
        ]
    )
    return Pipeline(
        [
            ("features", features),
            ("clf", LogisticRegression(C=C, max_iter=3000, class_weight="balanced")),
        ]
    )


def dataset_fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.exists() else ""


def train_model(C: float = 8.0, save: bool = True, threshold: float = 0.25) -> dict[str, Any]:
    """Fit on the training split only and (optionally) persist with metadata."""
    import joblib
    import sklearn

    X, y, _ = load_dataset(TRAIN_PATH)
    pipe = build_pipeline(C=C)
    pipe.fit(X, y)
    bundle = {
        "pipeline": pipe,
        "meta": {
            "C": C,
            "threshold": threshold,
            "n_train": len(X),
            "labels": sorted(set(y)),
            "sklearn_version": sklearn.__version__,
            "train_sha": dataset_fingerprint(TRAIN_PATH),
            "algorithm": "TF-IDF(word 1-2g + char_wb 2-5g) → LogisticRegression(balanced)",
        },
    }
    if save:
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, MODEL_PATH)
    return bundle


def _load_bundle() -> dict[str, Any]:
    with _lock:
        if "bundle" in _model_cache:
            return _model_cache["bundle"]
        bundle = None
        try:
            import warnings

            import joblib
            import sklearn

            if MODEL_PATH.exists():
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    loaded = joblib.load(MODEL_PATH)
                if loaded.get("meta", {}).get("sklearn_version") == sklearn.__version__:
                    bundle = loaded
        except Exception:  # noqa: BLE001 — corrupt/incompatible pickle → retrain
            bundle = None
        if bundle is None:
            thr = 0.25
            rep = ML_DIR / "reports" / "intent_eval.json"
            if rep.exists():
                thr = json.loads(rep.read_text(encoding="utf-8")).get("confidence_threshold", thr)
            bundle = train_model(save=True, threshold=thr)
            bundle["meta"]["retrained_on_load"] = True
        _model_cache["bundle"] = bundle
        return bundle


def reset_model_cache() -> None:
    with _lock:
        _model_cache.clear()


def model_info() -> dict[str, Any]:
    b = _load_bundle()
    report_path = ML_DIR / "reports" / "intent_eval.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else None
    return {"meta": b["meta"], "model_path": str(MODEL_PATH.relative_to(ML_DIR.parent)), "evaluation": report}


def predict(text: str, *, threshold: float | None = None) -> IntentPrediction:
    """Classify one utterance. ``uncertain`` when top probability < threshold."""
    if threshold is None:
        # settings value > 0 overrides; 0 = use the threshold calibrated at training time
        threshold = settings.intent_confidence_threshold or _load_bundle()["meta"].get("threshold", 0.25)
    text = (text or "").strip()
    if not text:
        return IntentPrediction("GENERAL_DISCUSSION", 0.0, [], True)
    pipe = _load_bundle()["pipeline"]
    proba = pipe.predict_proba([text])[0]
    classes = [str(c) for c in pipe.classes_]
    ranked = sorted(zip(classes, proba), key=lambda x: -x[1])
    top_label, top_p = ranked[0]
    return IntentPrediction(
        label=top_label,
        confidence=float(top_p),
        top=[(lbl, float(p)) for lbl, p in ranked[:3]],
        uncertain=float(top_p) < threshold,
    )


def predict_many(texts: list[str]) -> list[IntentPrediction]:
    return [predict(t) for t in texts]
