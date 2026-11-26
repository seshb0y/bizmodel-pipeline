import pytest

from pipeline import scoring

W = {"a": 25, "b": 10}


def test_total_is_weighted_mean_and_weights_change_order():
    x, y = {"a": 5, "b": 1}, {"a": 2, "b": 5}
    assert scoring.total(x, W) > scoring.total(y, W)
    flipped = {"a": 1, "b": 25}
    assert scoring.total(x, flipped) < scoring.total(y, flipped)
    assert scoring.total({"a": 4, "b": 4}, W) == 4.0


def test_risk_score_ignores_refuted_claims():
    top = [{"severity": 5}, {"severity": 5}, {"severity": 1}]
    assert scoring.risk_score(top, []) == round(6 - 11 / 3, 2)
    refuted = [{"claim_index": 0, "status": "опровергнуто"}, {"claim_index": 1, "status": "опровергнуто"}]
    assert scoring.risk_score(top, refuted) == 5.0
    assert scoring.risk_score([], []) == 5.0


def test_confidence_score_counts_primary_not_low():
    ps = [{"method": "первоисточник", "confidence": "высокая"},
          {"method": "суждение модели", "confidence": "средняя"},
          {"method": "расчёт", "confidence": "низкая"},
          {"method": "расчёт", "confidence": "средняя"}]
    assert scoring.confidence_score(ps) == 3.0
    assert scoring.confidence_score([]) == 1.0


def test_enforce_url_downgrades_unknown_url():
    p = {"source_url": "https://fake.com", "method": "первоисточник", "confidence": "высокая"}
    r = scoring.enforce_url(p, {"https://real.com"})
    assert r["method"] == "суждение модели" and r["confidence"] == "низкая" and r["url_rejected"] == "https://fake.com"
    assert r["source_url"] == ""
    assert scoring.enforce_url({**p, "source_url": "https://real.com"}, {"https://real.com"})["method"] == "первоисточник"
    human = scoring.enforce_url({**p, "method": "нужен человек"}, set())
    assert human["method"] == "нужен человек" and human["confidence"] == "низкая"


def test_to_score_coerces_garbage():
    assert scoring.to_score("4", 1) == 4 and scoring.to_score("abc", 1) == 1
    assert scoring.to_score(9, 1) == 5 and scoring.to_score(None, 5) == 5
    with pytest.raises(TypeError):
        scoring.to_score("4")


def test_risk_score_tolerates_garbage_model_output():
    top = [{"severity": "4"}, {"severity": "abc"}]
    assert scoring.risk_score(top, []) == round(6 - 4.5, 2)  # мусорная severity = 5
    verdicts = [{"claim_index": 99, "status": "опровергнуто"}, {"claim_index": "x", "status": "опровергнуто"}]
    assert scoring.risk_score(top, verdicts) == round(6 - 4.5, 2)


def test_contradiction_always_needs_human():
    v = {"status": "противоречие", "source_url": "https://a.com", "method": "суждение модели", "confidence": "средняя"}
    r = scoring.enforce_url(v, {"https://a.com"})
    assert r["method"] == "нужен человек" and r["confidence"] == "низкая" and r["source_url"] == "https://a.com"
