"""Heavy train/test coverage for tiny-LoRA commitment adapter + SHA seals."""

from __future__ import annotations

import pytest

from app.services.ml.lora_commitment import (
    _COMMIT_NEG,
    _COMMIT_POS,
    content_seal,
    commitment_score_lora,
    reset_lora_cache,
    sha256_corpus,
    should_invoke_adapter,
    train_lora_commitment,
    train_test_split_eval,
)


@pytest.fixture(scope="module")
def lora_model():
    reset_lora_cache()
    return train_lora_commitment(save=True, try_bert=False)


def test_corpus_size_at_least_eighty():
    assert len(_COMMIT_POS) >= 40
    assert len(_COMMIT_NEG) >= 40
    assert len(_COMMIT_POS) + len(_COMMIT_NEG) >= 80


def test_train_sha_stable(lora_model):
    texts = _COMMIT_POS + _COMMIT_NEG
    labels = [1] * len(_COMMIT_POS) + [0] * len(_COMMIT_NEG)
    assert lora_model.train_sha == sha256_corpus(texts, labels)
    assert len(lora_model.train_sha) == 64


def test_content_seal_deterministic():
    assert content_seal("abc") == content_seal("abc")
    assert content_seal("abc") != content_seal("abd")


@pytest.mark.parametrize(
    "score,expect_invoke",
    [
        (0.90, False),
        (0.10, False),
        (0.50, True),
        (0.40, True),
    ],
)
def test_gray_zone_gate(score, expect_invoke):
    invoke, reason = should_invoke_adapter(score, "I'll own the deck by Friday")
    assert invoke is expect_invoke
    assert reason


def test_positive_commitment_scores_high(lora_model):
    s = lora_model.score("Priya: I'll own the pitch deck by Friday")
    assert s["commitment_proba"] >= 0.55


def test_negative_chatter_scores_low(lora_model):
    s = lora_model.score("thanks for joining everyone, any other topics?")
    assert s["commitment_proba"] < 0.55


def test_train_test_split_eval_metrics():
    report = train_test_split_eval(seed=11)
    assert report["n_train"] >= 60
    assert report["n_test"] >= 15
    assert report["accuracy"] >= 0.70
    assert report["f1"] >= 0.65
    assert len(report["train_sha"]) == 64


@pytest.mark.parametrize("text", _COMMIT_POS[:25])
def test_pos_batch_above_chance(text, lora_model):
    assert lora_model.score(text)["commitment_proba"] >= 0.40


@pytest.mark.parametrize("text", _COMMIT_NEG[:25])
def test_neg_batch_not_maxed(text, lora_model):
    assert lora_model.score(text)["commitment_proba"] <= 0.85


def test_commitment_score_lora_api_keys():
    out = commitment_score_lora("Amit will ship the website by Monday")
    for key in ("commitment_proba", "base_proba", "lora_applied", "gate_reason", "train_sha"):
        assert key in out


def test_adapter_shapes(lora_model):
    assert lora_model.A.shape[0] == 8
    assert lora_model.B.shape == (1, 8)
