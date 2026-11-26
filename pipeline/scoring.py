"""Чистые функции оценки. Веса приходят из config.yaml."""
SOLID_METHODS = {"первоисточник", "расчёт"}


def to_score(value, default):
    """Мусор от модели → целое 1..5."""
    try:
        return max(1, min(5, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return default


def enforce_url(passport, allowed_urls):
    """URL не из выдачи поиска → утверждение считается суждением модели с низкой уверенностью."""
    if passport.get("status") == "противоречие":  # решение №2: противоречие решает человек
        passport = {**passport, "method": "нужен человек", "confidence": "низкая"}
    url = passport.get("source_url", "")
    if url and url in allowed_urls:
        return passport
    method = "нужен человек" if passport.get("method") == "нужен человек" else "суждение модели"
    return {**passport, "source_url": "", "url_rejected": url, "method": method, "confidence": "низкая"}


def risk_score(top_claims, verdicts):
    """Обратная шкала: 6 − средняя серьёзность неопровергнутых рисков, в пределах 1..5."""
    refuted = {v["claim_index"] for v in verdicts
               if v.get("status") == "опровергнуто" and isinstance(v.get("claim_index"), int)
               and v["claim_index"] in range(len(top_claims))}
    severities = [to_score(c.get("severity"), 5) for i, c in enumerate(top_claims) if i not in refuted]
    if not severities:
        return 5.0
    return round(max(1.0, min(5.0, 6 - sum(severities) / len(severities))), 2)


def confidence_score(passports):
    """1 + 4 × доля утверждений из первоисточника/расчёта с уверенностью не «низкая»."""
    if not passports:
        return 1.0
    solid = sum(1 for p in passports if p.get("method") in SOLID_METHODS and p.get("confidence") != "низкая")
    return round(1 + 4 * solid / len(passports), 2)


def total(scores, weights):
    return round(sum(weights[k] * scores[k] for k in weights) / sum(weights.values()), 2)
