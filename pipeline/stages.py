"""Этапы конвейера. Каждый — отдельный вызов LLM без общей истории; результат кэшируется."""
from .common import cached, log
from .scoring import enforce_url, to_score
from .search import format_sources

METHODS = ["первоисточник", "расчёт", "суждение модели", "нужен человек"]
CONFIDENCE = ["высокая", "средняя", "низкая"]
STATUSES = ["подтверждено", "опровергнуто", "противоречие", "нет источника"]


def _s(kind, **kw):
    return {"type": kind, **kw}


PASSPORT = {"source_url": _s("string"), "date": _s("string"),
            "method": _s("string", enum=METHODS), "confidence": _s("string", enum=CONFIDENCE)}
PASSPORT_REQ = ["source_url", "method", "confidence"]

FILTER_SCHEMA = _s("object", properties={
    "passed": _s("boolean"), "failed_criterion": _s("string"), "reason": _s("string"),
    "analog": _s("object", properties={"name": _s("string"), "valuation": _s("string"), **PASSPORT},
                 required=["name", "valuation", *PASSPORT_REQ]),
}, required=["passed", "failed_criterion", "reason", "analog"])

CRITIC_SCHEMA = _s("object", properties={"claims": _s("array", items=_s("object", properties={
    "claim": _s("string"), "severity": _s("integer"), **PASSPORT}, required=["claim", "severity", *PASSPORT_REQ]))},
    required=["claims"])

VERIFY_SCHEMA = _s("object", properties={"results": _s("array", items=_s("object", properties={
    "claim_index": _s("integer"), "status": _s("string", enum=STATUSES), "evidence": _s("string"),
    "conflict_value": _s("string"), **PASSPORT}, required=["claim_index", "status", "evidence", *PASSPORT_REQ]))},
    required=["results"])

QUERIES_SCHEMA = _s("object", properties={"queries": _s("array", items=_s("string"))}, required=["queries"])

SOURCES_RULE = ("Источники (ссылайся ТОЛЬКО на URL из этого списка; если утверждение не из источника — "
                "source_url пустой и method «суждение модели»):\n")


def score_schema(keys):
    crit = _s("object", properties={"score": _s("integer"), "rationale": _s("string"), **PASSPORT},
              required=["score", "rationale", *PASSPORT_REQ])
    return _s("object", properties={
        "summary": _s("string"), "payment": _s("string"),
        "scores": _s("object", properties={k: crit for k in keys}, required=list(keys)),
        "test_plan": _s("array", items=_s("string")), "test_cost": _s("string"), "test_weeks": _s("integer"),
    }, required=["summary", "payment", "scores", "test_plan", "test_cost", "test_weeks"])


def model_brief(m):
    return (f"Бизнес-модель: {m['model']}\nПример компании: {m['name']}\n"
            f"Рынок: {m['market']}\nКак платят: {m['revenue']}")


def _urls(sources):
    return {s["url"] for s in sources}


def run_filter(m, cfg, ask_fn, search_fn):
    def go():
        sources = search_fn([q.format(**m) for q in cfg["search"]["filter_queries"]], "filter", m["id"])
        crit = "\n".join(f"- {c['id']}: {c['text']}" for c in cfg["filter_criteria"])
        prompt = (f"Ты аналитик холдинга. Проверь бизнес-модель по критериям отбора; она проходит, только если верны ВСЕ.\n"
                  f"{crit}\n\n{model_brief(m)}\n\n{SOURCES_RULE}{format_sources(sources)}\n\n"
                  "Если не проходит: failed_criterion — id первого нарушенного критерия, reason — одно предложение по-русски. "
                  "Если проходит: failed_criterion — пустая строка. analog — компания с такой моделью и оценкой порядка "
                  "$300 млн+ (раунд, оценка в прессе) с паспортом источника.")
        r = ask_fn(prompt, FILTER_SCHEMA, "filter", m["id"])
        if r:
            r["analog"] = enforce_url(r["analog"], _urls(sources))
        return r

    r = cached("filter", m["id"], go)
    if r and not r["passed"]:
        log("rejected", item=m["id"], criterion=r["failed_criterion"], reason=r["reason"])
    return r


def run_critic(m, cfg, ask_fn, search_fn):
    """Критик видит только описание модели — ни фильтр, ни оценку."""
    def go():
        sources = search_fn([q.format(**m) for q in cfg["search"]["critic_queries"]], "critic", m["id"])
        prompt = ("Ты скептик-инвестор. Найди 5–7 причин, почему эта модель НЕ принесёт первую оплату за 3 месяца "
                  f"при запуске с нуля вне СНГ.\n\n{model_brief(m)}\n\n{SOURCES_RULE}{format_sources(sources)}\n\n"
                  "claim — одно предложение по-русски; severity 1–5 (5 — убивает модель); date — дата источника или пусто.")
        r = ask_fn(prompt, CRITIC_SCHEMA, "critic", m["id"])
        if r:
            r["claims"] = [enforce_url(c, _urls(sources)) for c in r["claims"]]
        return r

    return cached("critic", m["id"], go)


def verifier_input(critic, top_k):
    """Изоляция агентов: дальше уходят только текст утверждения и его ссылка."""
    top = sorted(critic["claims"], key=lambda c: -to_score(c.get("severity"), 5))[:top_k]
    return [{"claim": c["claim"], "source_url": c.get("source_url", "")} for c in top]


def run_verifier(item_id, claims, cfg, ask_fn, search_fn):
    def go():
        numbered = "\n".join(f"{i + 1}. {c['claim']}" for i, c in enumerate(claims))
        prompt_q = ("Для каждого утверждения ниже придумай один короткий поисковый запрос на английском (3–8 слов), "
                    "чтобы найти факты для его проверки. Верни queries в том же порядке.\n\n" + numbered)
        q = ask_fn(prompt_q, QUERIES_SCHEMA, "verify_queries", item_id)
        queries = [s[:100] for s in q["queries"][:len(claims)]] if q and q["queries"] else []
        queries = queries or [c["claim"][:100] for c in claims]
        sources = search_fn(queries, "verify", item_id)
        listing = "\n".join(f"{i}. {c['claim']} (заявленный источник: {c['source_url'] or 'нет'})"
                            for i, c in enumerate(claims))
        prompt = ("Ты фактчекер. Проверь каждое утверждение по источникам.\n\n"
                  f"Утверждения:\n{listing}\n\n{SOURCES_RULE}{format_sources(sources)}\n\n"
                  "status: подтверждено / опровергнуто / нет источника / противоречие (источники расходятся: одно значение "
                  "в evidence, другое в conflict_value, method «нужен человек»). claim_index — номер утверждения. "
                  "evidence — одно предложение по-русски.")
        r = ask_fn(prompt, VERIFY_SCHEMA, "verify", item_id)
        if r:
            allowed = _urls(sources) | {c["source_url"] for c in claims if c["source_url"]}
            r["results"] = [enforce_url(v, allowed) for v in r["results"]]
            r["input"] = claims
        return r

    return cached("verify", item_id, go)


def run_score(m, cfg, ask_fn, search_fn):
    def go():
        sources = search_fn([q.format(**m) for q in cfg["search"]["score_queries"]], "score", m["id"])
        crit = "\n".join(f"- {k}: {v}" for k, v in cfg["llm_criteria"].items())
        prompt = ("Оцени, насколько вероятно, что команда холдинга за 3 месяца запустит тест этой модели, проверит спрос "
                  f"и получит первую оплату. Рынок — вне СНГ.\n\n{model_brief(m)}\n\n"
                  f"Критерии (score 1–5, 5 — лучше для первой оплаты; rationale — одно предложение):\n{crit}\n\n"
                  f"{SOURCES_RULE}{format_sources(sources)}\n\n"
                  "summary — суть модели одной строкой; payment — как платят; test_plan — 2–3 действия на первые 2 недели; "
                  "test_cost — стоимость теста в $ диапазоном; test_weeks — недель до первой оплаты. Всё по-русски.")
        r = ask_fn(prompt, score_schema(cfg["llm_criteria"].keys()), "score", m["id"])
        if r:
            r["scores"] = {k: enforce_url(v, _urls(sources)) for k, v in r["scores"].items()}
        return r

    return cached("score", m["id"], go)
