from pipeline import common, evaluate, render

CFG = common.load_yaml(common.ROOT / "config.yaml")
SRC = [{"url": "https://real.com", "title": "t", "snippet": "s"}]
P = {"source_url": "https://real.com", "date": "2026", "method": "первоисточник", "confidence": "высокая"}


def model(i):
    return {"id": f"m{i}", "name": f"Модель{i}", "url": "u", "model": "м", "market": "США", "revenue": "подписка", "query": "q"}


def make_ask(good_score, fail_stage=None, reject=False):
    def ask(prompt, schema, stage, item):
        if stage == fail_stage:
            return None
        if stage == "filter":
            return {"passed": not reject, "failed_criterion": "no_balance" if reject else "", "reason": "r",
                    "analog": {"name": "A", "valuation": "$1B", **P}}
        if stage == "critic":
            return {"claims": [{"claim": f"риск {k}", "severity": 3, **P} for k in range(4)]}
        if stage == "verify":
            return {"results": [{"claim_index": 0, "status": "опровергнуто", "evidence": "e", "conflict_value": "", **P}]}
        return {"summary": "суть", "payment": "подписка", "test_plan": ["шаг"], "test_cost": "$500", "test_weeks": 6,
                "scores": {k: {"score": good_score, "rationale": "r", **P} for k in CFG["llm_criteria"]}}
    return ask


def run(m, ask):
    return evaluate.evaluate(m, CFG, ask, lambda qs, st, i: SRC)


def test_statuses_and_ranking(tmp_env):
    strong, weak = run(model(1), make_ask(5)), run(model(2), make_ask(2))
    rejected = run(model(3), make_ask(5, reject=True))
    unverified = run(model(4), make_ask(5, fail_stage="critic"))
    assert strong["status"] == weak["status"] == "scored" and strong["total"] > weak["total"]
    assert rejected["status"] == "rejected" and unverified["status"] == "unverified" and unverified["stage"] == "critic"
    assert strong["top"][0]["verdict"]["status"] == "опровергнуто" and strong["top"][1]["verdict"] is None


def test_verifier_failure_keeps_model_with_flag(tmp_env):
    r = run(model(5), make_ask(4, fail_stage="verify"))
    assert r["status"] == "scored" and r["verify_ok"] is False


def test_report_renders_all_sections(tmp_env):
    results = [run(model(1), make_ask(5)), run(model(2), make_ask(2)),
               run(model(3), make_ask(5, reject=True)), run(model(4), make_ask(5, fail_stage="score"))]
    html = render.render(results, CFG).read_text(encoding="utf-8")
    assert html.index("Модель1") < html.index("Модель2")
    for text in ("Модель3", "no_balance", "Модель4", "не проверена", "Скорость MVP", "https://real.com"):
        assert text in html


def test_report_escapes_llm_text(tmp_env):
    r = run(model(1), make_ask(5))
    r["score"]["summary"] = "<script>alert(1)</script>"
    html = render.render([r], CFG).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
