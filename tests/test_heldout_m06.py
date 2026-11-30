"""Held-out M06 generalization — written after model freeze."""

from __future__ import annotations

import json
from pathlib import Path

from app.services.corpus_train import eval_heldout_m06
from app.services.ml.local_extract import extract_local_ml

ROOT = Path(__file__).resolve().parents[1]
TIMELINE = ROOT / "sample_data" / "timeline"


def test_heldout_files_exist():
    assert (TIMELINE / "heldout_m06_en.txt").exists()
    assert (TIMELINE / "expected_heldout_m06.json").exists()


def test_heldout_owners_not_in_roster():
    members = json.loads((ROOT / "sample_data" / "members.json").read_text(encoding="utf-8"))
    names = {m["name"].lower() for m in members["members"]}
    for outsider in ("zara", "ken", "mira"):
        assert outsider not in names


def test_heldout_eval_report_shape():
    report = eval_heldout_m06()
    assert report["n_gold_tasks"] == 3
    assert "precision" in report and "recall" in report and "f1" in report
    assert report["owners_total"] == 3
    assert len(report["per_gold"]) == 3
    assert report["frozen_before_write"] is True
    assert "honesty" in report and "Zara" in report["honesty"]


def test_heldout_recall_recovers_core_tasks():
    report = eval_heldout_m06()
    # Honest bar: at least 2/3 gold tasks matched (generalization, not perfect)
    assert report["recall"] >= 2 / 3
    assert report["n_hits"] >= 2


def test_heldout_does_not_invent_roster_owners_for_gold():
    report = eval_heldout_m06()
    for row in report["per_gold"]:
        if row["owner_recovered"]:
            assert row["got_owner"].lower() == row["want_owner"].lower()


def test_heldout_extract_engine_is_lora():
    text = (TIMELINE / "heldout_m06_en.txt").read_text(encoding="utf-8")
    result = extract_local_ml(text)
    assert "lora" in result.engine
