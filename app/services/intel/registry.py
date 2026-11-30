"""Template registry + selection.

Selection score per candidate template in the requested category:
    0.55 × TF-IDF cosine(request + context keywords, template name + keywords)
  + 0.35 × required-field coverage
  + 0.10 × optional-field coverage
  + 1.00 bonus when the NLP-detected website type matches the template
A user override (valid template id of the same category) always wins.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from app.config import TEMPLATE_DIR

KIND_BY_CATEGORY = {
    "CREATE_PRESENTATION": "presentation",
    "CREATE_WEBSITE": "website",
    "CREATE_DOCUMENT": "document",
    "SUMMARIZE": "document",
    "DRAFT_EMAIL": "email",
    "CREATE_SPREADSHEET": "spreadsheet",
    "BRAINSTORM": "ideas",
}
WEBTYPE_TO_TEMPLATE = {
    "startup_landing": "web_startup_landing",
    "product_site": "web_product",
    "business_site": "web_business",
    "portfolio_site": "web_portfolio",
    "event_site": "web_event",
}


@lru_cache(maxsize=1)
def _registry() -> dict[str, dict[str, Any]]:
    data = json.loads((TEMPLATE_DIR / "registry.json").read_text(encoding="utf-8"))
    return {t["id"]: t for t in data["templates"]}


def all_templates() -> list[dict[str, Any]]:
    return list(_registry().values())


def get(template_id: str) -> dict[str, Any] | None:
    return _registry().get(template_id)


def for_category(category: str) -> list[dict[str, Any]]:
    kind = KIND_BY_CATEGORY.get(category)
    return [t for t in all_templates() if t["category"] == category or (kind and t["kind"] == kind and category != "SUMMARIZE")]


def load_spec(template: dict[str, Any]) -> dict[str, Any]:
    path = TEMPLATE_DIR / template["file"]
    if template["file"].startswith("builtin:") or not path.exists() or path.suffix != ".json":
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _present(fields: dict[str, Any], key: str) -> bool:
    v = fields.get(key)
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return bool(str(v or "").strip())


def missing_required(template: dict[str, Any], fields: dict[str, Any]) -> list[str]:
    return [f for f in template.get("required_fields", []) if not _present(fields, f)]


def select_template(
    category: str,
    *,
    request_text: str = "",
    fields: dict[str, Any] | None = None,
    website_type: str | None = None,
    override: str | None = None,
) -> dict[str, Any]:
    fields = fields or {}
    candidates = for_category(category)
    if not candidates:
        return {"template": None, "score": 0.0, "ranking": [], "reason": f"no templates for {category}"}
    if override:
        t = get(override)
        if t and t in candidates:
            return {"template": t, "score": 1.0, "ranking": [{"id": t["id"], "score": 1.0}], "reason": "user override"}

    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    ctx_words = " ".join(
        str(fields.get(k) or "") if not isinstance(fields.get(k), list) else " ".join(map(str, fields.get(k)))
        for k in ("keywords", "audience", "solution", "topic")
    )
    query = f"{request_text} {ctx_words}".strip() or category.lower()
    docs = [f"{t['name']} {t.get('keywords', '')}" for t in candidates]
    vec = TfidfVectorizer(stop_words="english").fit(docs + [query])
    sims = cosine_similarity(vec.transform([query]), vec.transform(docs))[0]

    ranking = []
    for t, sim in zip(candidates, sims):
        req = t.get("required_fields", [])
        opt = t.get("optional_fields", [])
        req_cov = (sum(_present(fields, f) for f in req) / len(req)) if req else 1.0
        opt_cov = (sum(_present(fields, f) for f in opt) / len(opt)) if opt else 0.0
        bonus = 1.0 if website_type and WEBTYPE_TO_TEMPLATE.get(website_type) == t["id"] else 0.0
        score = 0.55 * float(sim) + 0.35 * req_cov + 0.10 * opt_cov + bonus
        ranking.append({
            "id": t["id"],
            "name": t["name"],
            "score": round(score, 4),
            "similarity": round(float(sim), 4),
            "required_coverage": round(req_cov, 3),
            "missing_required": missing_required(t, fields),
        })
    ranking.sort(key=lambda r: -r["score"])
    best = get(ranking[0]["id"])
    return {"template": best, "score": ranking[0]["score"], "ranking": ranking, "reason": "similarity+coverage"}
