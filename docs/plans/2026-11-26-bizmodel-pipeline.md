# Конвейер проверки бизнес-моделей — план реализации

> **For Claude:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development — задача за задачей.

**Цель:** CLI `python run.py` прогоняет 15 моделей из `data/models.yaml` через фильтр → критик → проверяльщик → оценку и пишет `out/report.html` + `logs/run.jsonl`.

**Архитектура:** линейный скрипт; этапы — функции в `pipeline/stages.py`, каждая кэширует результат в `out/<этап>/<id>.json`. LLM — цепочка провайдеров из `config.yaml` (Gemini → Gemini lite → Groq), поиск — `ddgs` кодом. Агенты изолированы: verifier получает только `claim` + `source_url`.

**Стек:** Python 3.13, google-genai, groq, ddgs, PyYAML, Jinja2, python-dotenv, pytest.

**Спека:** `docs/design.md` (обязательно прочитать разделы «Провайдеры и поиск» и «Приёмка»).

**Правила для всех задач:**
- Тексты промптов, комментарии, сообщения — на русском. Коммиты — conventional, на русском.
- Веса, критерии, имена моделей — только в `config.yaml`. В `.py` их нет.
- Тесты без сети: провайдеры, поиск и `ask` подменяются фейками.
- Запуск тестов: `python -m pytest -q` из корня репозитория.
- Не трогать `.env`, не печатать ключи.

---

### Task 1: Скелет, конфиг, данные, общие утилиты

**Files:**
- Create: `requirements.txt`, `config.yaml`, `data/models.yaml`, `pipeline/__init__.py` (пустой), `pipeline/common.py`, `tests/__init__.py` (пустой), `tests/conftest.py`, `tests/test_common.py`

**Step 1: `requirements.txt`**
```
google-genai>=3.6
groq>=1.7
ddgs>=9.0
PyYAML>=6.0
Jinja2>=3.1
python-dotenv>=1.0
pytest>=8.0
```

**Step 2: `config.yaml`**
```yaml
# Все веса и критерии — здесь. Код их не содержит.
providers:            # порядок = цепочка отказоустойчивости
  - {type: gemini, model: gemini-3.5-flash}
  - {type: gemini, model: gemini-3.1-flash-lite}
  - {type: groq,   model: openai/gpt-oss-120b}
retry_delays: [2, 8, 30]   # секунды между попытками у одного провайдера

search:
  results: 5               # результатов на запрос
  filter_queries: ["{name} valuation funding round"]
  critic_queries:
    - "{query} market competition risks"
    - "{query} customer acquisition cost churn"
    - "{name} competitors alternatives"
  score_queries:
    - "{query} startup how to get first customers"
    - "{query} market size niche"

verifier:
  top_k: 3                 # сколько сильнейших утверждений критика проверять

filter_criteria:           # проходит, если верно ВСЁ
  - {id: online_legal, text: "Законно и полностью онлайн, без собственной лицензии до первого клиента"}
  - {id: recurring,    text: "Деньги повторяются: подписка или комиссия с регулярных операций"}
  - {id: no_balance,   text: "Не берём на себя кредит, страховку или хранение чужих денег (платежи через провайдера вроде Stripe Connect — допустимо)"}
  - {id: no_trading,   text: "Не трейдинг и не государственный сервис"}
  - {id: big_analog,   text: "Есть компания с такой моделью порядка $300 млн+ (раунд, аналог, оценка в прессе — важен порядок)"}

llm_criteria:              # оценивает LLM, 1–5, 5 — лучше для первой оплаты за 3 месяца
  mvp_speed:   "Скорость MVP: можно ли за ≤4 недели собрать тест силами 1–2 человек"
  channel:     "Канал первых клиентов: понятно, где и как найти первых 20 платящих"
  sales_cycle: "Короткий цикл продажи: self-serve / SMB / B2C, а не долгие enterprise-сделки"
  niche:       "Незанятая ниша или география рядом с крупным игроком, куда можно встать"

weights:                   # сумма не обязана быть 100 — нормируется
  mvp_speed: 25
  channel: 20
  sales_cycle: 20
  niche: 15
  risk: 10                 # считается кодом из критика и проверяльщика (обратная шкала)
  data_confidence: 10      # считается кодом: доля утверждений из первоисточника/расчёта

labels:
  mvp_speed: "Скорость MVP"
  channel: "Канал первых клиентов"
  sales_cycle: "Короткий цикл продажи"
  niche: "Незанятая ниша"
  risk: "Риски (обратная шкала)"
  data_confidence: "Уверенность данных"
```

**Step 3: `data/models.yaml`** — 15 моделей из каталога YC (https://www.ycombinator.com/companies). Последние 5 — ожидаемые отказы (кредит, трейдинг, хранение денег, офлайн, платёжная лицензия).
```yaml
- {id: zapier,    name: Zapier,    url: "https://www.ycombinator.com/companies/zapier",    model: "No-code интеграции и автоматизации между SaaS-сервисами для малого бизнеса", market: "Глобально, SMB", revenue: "Подписка по числу задач", query: "no-code workflow automation SaaS"}
- {id: retool,    name: Retool,    url: "https://www.ycombinator.com/companies/retool",    model: "Конструктор внутренних инструментов (админок, панелей) поверх БД и API", market: "Глобально, команды разработки", revenue: "Подписка за пользователя", query: "internal tools builder low-code"}
- {id: pagerduty, name: PagerDuty, url: "https://www.ycombinator.com/companies/pagerduty", model: "Оповещения и дежурства при инцидентах в IT-системах", market: "Глобально, IT-команды", revenue: "Подписка за пользователя", query: "incident alerting on-call SaaS"}
- {id: algolia,   name: Algolia,   url: "https://www.ycombinator.com/companies/algolia",   model: "Поиск по сайту и каталогу как API-сервис", market: "Глобально, e-commerce и SaaS", revenue: "Подписка по числу запросов", query: "site search API SaaS"}
- {id: gitlab,    name: GitLab,    url: "https://www.ycombinator.com/companies/gitlab",    model: "Платформа для хранения кода, CI/CD и совместной разработки", market: "Глобально, разработчики", revenue: "Подписка за пользователя", query: "devops platform CI/CD SaaS"}
- {id: vanta,     name: Vanta,     url: "https://www.ycombinator.com/companies/vanta",     model: "Автоматизация подготовки к сертификации безопасности (SOC 2, ISO 27001)", market: "США и ЕС, B2B SaaS-стартапы", revenue: "Годовая подписка", query: "SOC 2 compliance automation"}
- {id: webflow,   name: Webflow,   url: "https://www.ycombinator.com/companies/webflow",   model: "Визуальный конструктор сайтов с хостингом для дизайнеров и маркетологов", market: "Глобально, фрилансеры и SMB", revenue: "Подписка за сайт/рабочее место", query: "visual website builder SaaS"}
- {id: faire,     name: Faire,     url: "https://www.ycombinator.com/companies/faire",     model: "Онлайн-маркетплейс оптовых закупок для независимых магазинов", market: "США, ЕС, независимый ритейл", revenue: "Комиссия с регулярных заказов, платежи через провайдера", query: "wholesale marketplace independent retailers"}
- {id: segment,   name: Segment,   url: "https://www.ycombinator.com/companies/segment",   model: "Сбор и маршрутизация данных о клиентах между аналитикой и маркетингом (CDP)", market: "Глобально, продуктовые команды", revenue: "Подписка по объёму пользователей", query: "customer data platform SaaS"}
- {id: posthog,   name: PostHog,   url: "https://www.ycombinator.com/companies/posthog",   model: "Продуктовая аналитика, A/B-тесты и записи сессий в одном инструменте", market: "Глобально, стартапы", revenue: "Подписка по объёму событий", query: "product analytics SaaS"}
- {id: brex,      name: Brex,      url: "https://www.ycombinator.com/companies/brex",      model: "Корпоративные кредитные карты для стартапов", market: "США", revenue: "Интерчейндж и проценты", query: "corporate credit cards startups"}
- {id: coinbase,  name: Coinbase,  url: "https://www.ycombinator.com/companies/coinbase",  model: "Биржа для покупки и продажи криптовалют", market: "Глобально", revenue: "Комиссия с торговых операций", query: "crypto exchange"}
- {id: gusto,     name: Gusto,     url: "https://www.ycombinator.com/companies/gusto",     model: "Расчёт и выплата зарплат сотрудникам малого бизнеса", market: "США", revenue: "Подписка + проводка зарплатных денег клиентов через свои счета", query: "payroll software small business"}
- {id: instacart, name: Instacart, url: "https://www.ycombinator.com/companies/instacart", model: "Доставка продуктов из магазинов курьерами", market: "США, Канада", revenue: "Комиссия и плата за доставку", query: "grocery delivery"}
- {id: stripe,    name: Stripe,    url: "https://www.ycombinator.com/companies/stripe",    model: "Приём онлайн-платежей для бизнеса как платёжный провайдер", market: "Глобально", revenue: "Комиссия с каждой транзакции, деньги проходят через свои счета", query: "online payment processing"}
```

**Step 4: `pipeline/common.py`**
```python
"""Общие утилиты: пути, YAML, лог событий, кэш этапов."""
import json
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
LOG_PATH = ROOT / "logs" / "run.jsonl"


def load_yaml(path):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def log(event, **fields):
    """Одна строка JSON на событие — это и есть след для проверяющего."""
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **fields}
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def cached(stage, item_id, fn):
    """Если результат этапа уже на диске — вернуть его без вызова fn. None не кэшируется."""
    path = OUT / stage / f"{item_id}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    result = fn()
    if result is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result
```

**Step 5: `tests/conftest.py`**
```python
import json

import pytest

from pipeline import common


@pytest.fixture
def tmp_env(tmp_path, monkeypatch):
    """Перенаправляет out/ и лог во временную папку."""
    monkeypatch.setattr(common, "OUT", tmp_path / "out")
    monkeypatch.setattr(common, "LOG_PATH", tmp_path / "logs" / "run.jsonl")
    return tmp_path


def read_log(tmp_path):
    path = tmp_path / "logs" / "run.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
```

**Step 6: тест `tests/test_common.py`**
```python
from pipeline import common


def test_cached_calls_fn_once_and_reuses_disk(tmp_env):
    calls = []

    def fn():
        calls.append(1)
        return {"a": 1}

    assert common.cached("st", "m1", fn) == {"a": 1}
    assert common.cached("st", "m1", fn) == {"a": 1}
    assert calls == [1]


def test_cached_does_not_store_none(tmp_env):
    assert common.cached("st", "m1", lambda: None) is None
    assert not (tmp_env / "out" / "st" / "m1.json").exists()


def test_config_and_models_load():
    cfg = common.load_yaml(common.ROOT / "config.yaml")
    models = common.load_yaml(common.ROOT / "data" / "models.yaml")
    assert set(cfg["weights"]) == set(cfg["llm_criteria"]) | {"risk", "data_confidence"}
    assert len(models) == 15 and len({m["id"] for m in models}) == 15
    for m in models:
        assert {"id", "name", "url", "model", "market", "revenue", "query"} <= set(m)
```

**Step 7:** `python -m pytest -q` → 3 passed.

**Step 8: Commit** — `git add requirements.txt config.yaml data pipeline tests && git commit -m "feat: скелет конвейера, конфиг весов и 15 моделей YC"`

---

### Task 2: LLM-цепочка с повторами и логом входов

**Files:** Create `pipeline/llm.py`, `tests/test_llm.py`

**Step 1: тест `tests/test_llm.py`**
```python
from pipeline import llm
from tests.conftest import read_log

NO_SLEEP = lambda s: None


def test_falls_back_to_next_provider_after_retries(tmp_env):
    calls = []

    def bad(p, s):
        calls.append("bad")
        raise RuntimeError("503")

    def good(p, s):
        calls.append("good")
        return '{"x": 1}'

    r = llm.ask("промпт", {"required": ["x"]}, [("a", bad), ("b", good)], [1, 1], "critic", "m1", sleep=NO_SLEEP)
    assert r["x"] == 1 and r["_provider"] == "b"
    assert calls == ["bad", "bad", "bad", "good"]


def test_all_providers_fail_returns_none_and_logs_failure(tmp_env):
    def bad(p, s):
        raise RuntimeError("429")

    assert llm.ask("p", {}, [("a", bad), ("b", bad)], [1], "critic", "m1", sleep=NO_SLEEP) is None
    events = [e["event"] for e in read_log(tmp_env)]
    assert events[-1] == "llm_failed" and events.count("llm_error") == 4


def test_invalid_json_and_missing_fields_are_retried(tmp_env):
    answers = iter(["не json", '{"y": 2}', '{"x": 3}'])
    r = llm.ask("p", {"required": ["x"]}, [("a", lambda p, s: next(answers))], [1, 1], "st", "m1", sleep=NO_SLEEP)
    assert r["x"] == 3


def test_full_input_and_sha_logged(tmp_env):
    llm.ask("вход агента", {}, [("a", lambda p, s: "{}")], [], "verify", "m1", sleep=NO_SLEEP)
    first = read_log(tmp_env)[0]
    assert first["event"] == "llm_input" and first["prompt"] == "вход агента" and len(first["sha256"]) == 64
```

**Step 2:** `python -m pytest tests/test_llm.py -q` → FAIL (нет модуля).

**Step 3: `pipeline/llm.py`**
```python
"""Цепочка LLM-провайдеров: повтор с паузой → следующий провайдер → None («не проверена»)."""
import hashlib
import json
import os
import time

from . import common


def _gemini(model):
    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        # встроенные повторы SDK выключены — повторяем сами, иначе 429 висит минутами
        http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1), timeout=90_000),
    )

    def call(prompt, schema):
        r = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json", response_schema=schema, temperature=0.2
            ),
        )
        return r.text

    return call


def _groq(model):
    from groq import Groq

    client = Groq(api_key=os.environ["GROQ_API_KEY"], max_retries=0, timeout=90)

    def call(prompt, schema):
        r = client.chat.completions.create(
            model=model,
            temperature=0.2,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt + "\n\nОтветь ТОЛЬКО JSON по схеме:\n"
                       + json.dumps(schema, ensure_ascii=False)}],
        )
        return r.choices[0].message.content

    return call


FACTORIES = {"gemini": _gemini, "groq": _groq}


def make_providers(cfg):
    return [(f"{p['type']}:{p['model']}", FACTORIES[p["type"]](p["model"])) for p in cfg["providers"]]


def ask(prompt, schema, providers, delays, stage, item_id, sleep=time.sleep):
    """Вернуть dict от первого ответившего провайдера или None. Полный вход и sha256 — в лог."""
    sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    common.log("llm_input", stage=stage, item=item_id, sha256=sha, prompt=prompt)
    for name, call in providers:
        for attempt, delay in enumerate([0, *delays]):
            if delay:
                sleep(delay)
            try:
                data = json.loads(call(prompt, schema))
                missing = [k for k in schema.get("required", []) if k not in data]
                if missing:
                    raise ValueError(f"нет полей {missing}")
                common.log("llm_ok", stage=stage, item=item_id, sha256=sha, provider=name, attempt=attempt)
                data["_provider"] = name
                return data
            except Exception as e:  # noqa: BLE001 — любая ошибка провайдера = повод для повтора
                common.log("llm_error", stage=stage, item=item_id, sha256=sha, provider=name,
                           attempt=attempt, error=str(e)[:300])
    common.log("llm_failed", stage=stage, item=item_id, sha256=sha)
    return None
```

**Step 4:** `python -m pytest -q` → все PASS.

**Step 5: Commit** — `feat: цепочка LLM-провайдеров с повторами и логом входов`

---

### Task 3: Поиск и подсчёт баллов

**Files:** Create `pipeline/search.py`, `pipeline/scoring.py`, `tests/test_search.py`, `tests/test_scoring.py`

**Step 1: тест `tests/test_search.py`**
```python
from pipeline import search


def test_filters_ads_dedupes_and_survives_errors(tmp_env):
    def fake(q, n):
        if q == "boom":
            raise RuntimeError("ddg down")
        return [
            {"href": "https://a.com/x", "title": "A", "body": "текст"},
            {"href": "https://www.bing.com/aclick?ld=1", "title": "ad", "body": ""},
            {"href": "https://a.com/x", "title": "A", "body": "дубль"},
        ]

    out = search.search(["q1", "boom", "q2"], 5, "critic", "m1", text_fn=fake)
    assert [s["url"] for s in out] == ["https://a.com/x"]


def test_format_sources_empty():
    assert search.format_sources([]) == "(источников нет)"
```

**Step 2: тест `tests/test_scoring.py`**
```python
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
```

**Step 3:** `python -m pytest -q` → FAIL (нет модулей).

**Step 4: `pipeline/search.py`**
```python
"""Веб-поиск кодом через ddgs (DuckDuckGo, без ключа). LLM сама не ищет — URL проверяемы."""
from . import common

BLOCKED = ("bing.com/aclick", "duckduckgo.com/y.js")


def _ddgs_text(query, n):
    from ddgs import DDGS

    return DDGS().text(query, max_results=n)


def search(queries, n, stage, item_id, text_fn=_ddgs_text):
    seen, out = set(), []
    for q in queries:
        try:
            rows = text_fn(q, n) or []
        except Exception as e:  # noqa: BLE001 — поиск не должен ронять конвейер
            common.log("search_error", stage=stage, item=item_id, query=q, error=str(e)[:200])
            rows = []
        for r in rows:
            url = r.get("href", "")
            if not url or url in seen or any(b in url for b in BLOCKED):
                continue
            seen.add(url)
            out.append({"url": url, "title": r.get("title", ""), "snippet": r.get("body", "")[:300]})
    common.log("search", stage=stage, item=item_id, queries=queries, urls=[s["url"] for s in out])
    return out


def format_sources(sources):
    lines = [f"[{i + 1}] {s['url']} | {s['title']} | {s['snippet']}" for i, s in enumerate(sources)]
    return "\n".join(lines) or "(источников нет)"
```

**Step 5: `pipeline/scoring.py`**
```python
"""Чистые функции оценки. Веса приходят из config.yaml."""
SOLID_METHODS = {"первоисточник", "расчёт"}


def enforce_url(passport, allowed_urls):
    """URL не из выдачи поиска → утверждение считается суждением модели с низкой уверенностью."""
    url = passport.get("source_url", "")
    if url and url in allowed_urls:
        return passport
    method = "нужен человек" if passport.get("method") == "нужен человек" else "суждение модели"
    return {**passport, "source_url": "", "url_rejected": url, "method": method, "confidence": "низкая"}


def risk_score(top_claims, verdicts):
    """Обратная шкала: 6 − средняя серьёзность неопровергнутых рисков, в пределах 1..5."""
    refuted = {v["claim_index"] for v in verdicts if v.get("status") == "опровергнуто"}
    severities = [c["severity"] for i, c in enumerate(top_claims) if i not in refuted]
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
```

**Step 6:** `python -m pytest -q` → все PASS.

**Step 7: Commit** — `feat: поиск через ddgs и функции подсчёта балла`

---

### Task 4: Этапы — фильтр, критик, проверяльщик, оценка

**Files:** Create `pipeline/stages.py`, `tests/test_stages.py`

**Step 1: тест `tests/test_stages.py`**
```python
from pipeline import common, stages
from tests.conftest import read_log

CFG = common.load_yaml(common.ROOT / "config.yaml")
M = {"id": "m1", "name": "Acme", "url": "u", "model": "модель", "market": "США", "revenue": "подписка", "query": "acme"}
SRC = [{"url": "https://real.com", "title": "t", "snippet": "s"}]
fake_search = lambda qs, st, i: SRC


def test_rejection_logged_with_criterion(tmp_env):
    answer = {"passed": False, "failed_criterion": "no_balance", "reason": "выдаёт кредиты",
              "analog": {"name": "X", "valuation": "$1B", "source_url": "https://real.com", "date": "", "method": "первоисточник", "confidence": "высокая"}}
    r = stages.run_filter(M, CFG, lambda *a: dict(answer), fake_search)
    assert r["passed"] is False
    rej = [e for e in read_log(tmp_env) if e["event"] == "rejected"]
    assert len(rej) == 1 and rej[0]["criterion"] == "no_balance" and rej[0]["reason"] == "выдаёт кредиты"


def test_critic_cached_and_url_enforced(tmp_env):
    calls = []

    def fake_ask(prompt, schema, stage, item):
        calls.append(stage)
        return {"claims": [{"claim": "c", "severity": 4, "source_url": "https://fake.com", "date": "", "method": "первоисточник", "confidence": "высокая"}]}

    r1 = stages.run_critic(M, CFG, fake_ask, fake_search)
    r2 = stages.run_critic(M, CFG, fake_ask, fake_search)
    assert calls == ["critic"] and r1 == r2
    assert r1["claims"][0]["method"] == "суждение модели"


def test_verifier_sees_only_claim_and_source_url(tmp_env):
    critic = {"claims": [
        {"claim": f"утверждение {i}", "severity": i, "source_url": "https://real.com", "date": "2020",
         "method": "СЕКРЕТ_МЕТОД", "confidence": "СЕКРЕТ_УВЕРЕННОСТЬ", "_provider": "СЕКРЕТ_ПРОВАЙДЕР"}
        for i in range(1, 6)]}
    claims = stages.verifier_input(critic, 3)
    assert all(set(c) == {"claim", "source_url"} for c in claims)
    assert [c["claim"] for c in claims] == ["утверждение 5", "утверждение 4", "утверждение 3"]

    seen = {}

    def fake_ask(prompt, schema, stage, item):
        seen["prompt"] = prompt
        return {"results": [{"claim_index": 0, "status": "подтверждено", "evidence": "e", "conflict_value": "",
                             "source_url": "https://real.com", "date": "", "method": "первоисточник", "confidence": "высокая"}]}

    stages.run_verifier("m1", claims, CFG, fake_ask, fake_search)
    assert "утверждение 5" in seen["prompt"]
    for secret in ("СЕКРЕТ", "severity", "2020", "утверждение 1"):
        assert secret not in seen["prompt"]


def test_score_schema_built_from_config_keys():
    schema = stages.score_schema(CFG["llm_criteria"].keys())
    assert set(schema["properties"]["scores"]["properties"]) == set(CFG["llm_criteria"])


def test_criteria_texts_not_hardcoded_in_code():
    code = "".join(p.read_text(encoding="utf-8") for p in (common.ROOT / "pipeline").glob("*.py"))
    for text in [*CFG["llm_criteria"].values(), *(c["text"] for c in CFG["filter_criteria"])]:
        assert text not in code
```

**Step 2:** `python -m pytest tests/test_stages.py -q` → FAIL.

**Step 3: `pipeline/stages.py`**
```python
"""Этапы конвейера. Каждый — отдельный вызов LLM без общей истории; результат кэшируется."""
from .common import cached, log
from .scoring import enforce_url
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
    top = sorted(critic["claims"], key=lambda c: -c["severity"])[:top_k]
    return [{"claim": c["claim"], "source_url": c.get("source_url", "")} for c in top]


def run_verifier(item_id, claims, cfg, ask_fn, search_fn):
    def go():
        sources = search_fn([c["claim"][:150] for c in claims], "verify", item_id)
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
```

**Step 4:** `python -m pytest -q` → все PASS.

**Step 5: Commit** — `feat: этапы фильтра, критика, проверяльщика и оценки с изоляцией агентов`

---

### Task 5: Сборка результата, отчёт HTML, точка входа

**Files:** Create `pipeline/evaluate.py`, `pipeline/render.py`, `pipeline/templates/report.html.j2`, `run.py`, `tests/test_evaluate.py`

**Step 1: тест `tests/test_evaluate.py`**
```python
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
```

**Step 2:** `python -m pytest tests/test_evaluate.py -q` → FAIL.

**Step 3: `pipeline/evaluate.py`**
```python
"""Прогон одной модели через все этапы. Статусы: scored / rejected / unverified."""
from . import stages
from .scoring import confidence_score, risk_score, total


def evaluate(m, cfg, ask_fn, search_fn):
    f = stages.run_filter(m, cfg, ask_fn, search_fn)
    if f is None:
        return {"model": m, "status": "unverified", "stage": "filter"}
    if not f["passed"]:
        return {"model": m, "status": "rejected", "filter": f}

    critic = stages.run_critic(m, cfg, ask_fn, search_fn)
    if critic is None:
        return {"model": m, "status": "unverified", "stage": "critic"}
    k = cfg["verifier"]["top_k"]
    verify = stages.run_verifier(m["id"], stages.verifier_input(critic, k), cfg, ask_fn, search_fn)
    score = stages.run_score(m, cfg, ask_fn, search_fn)
    if score is None:
        return {"model": m, "status": "unverified", "stage": "score"}

    verdicts = verify["results"] if verify else []
    by_index = {v["claim_index"]: v for v in verdicts}
    top = sorted(critic["claims"], key=lambda c: -c["severity"])[:k]
    scores = {key: max(1, min(5, score["scores"][key]["score"])) for key in cfg["llm_criteria"]}
    scores["risk"] = risk_score(top, verdicts)
    scores["data_confidence"] = confidence_score([f["analog"], *critic["claims"], *verdicts, *score["scores"].values()])
    return {
        "model": m, "status": "scored", "filter": f, "critic": critic, "score": score,
        "top": [{**c, "verdict": by_index.get(i)} for i, c in enumerate(top)],
        "verify_ok": verify is not None, "scores": scores, "total": total(scores, cfg["weights"]),
    }
```

**Step 4: `pipeline/render.py`**
```python
"""Один HTML-файл: рейтинг + сравнение карточек колонками + отсев."""
import time

from jinja2 import Environment, FileSystemLoader

from . import common


def render(results, cfg):
    # autoescape=True явно: тексты от LLM и поиска — недоверенный ввод; select_autoescape() не экранирует .j2
    env = Environment(loader=FileSystemLoader(common.ROOT / "pipeline" / "templates"), autoescape=True)
    scored = sorted((r for r in results if r["status"] == "scored"), key=lambda r: -r["total"])
    html = env.get_template("report.html.j2").render(
        scored=scored,
        rejected=[r for r in results if r["status"] == "rejected"],
        unverified=[r for r in results if r["status"] == "unverified"],
        total_count=len(results), cfg=cfg, generated=time.strftime("%d.%m.%Y %H:%M"),
    )
    path = common.OUT / "report.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path
```

**Step 5: `pipeline/templates/report.html.j2`** — карточки как столбцы одной таблицы: строки = разделы карточки, поэтому сравнение по горизонтали всегда выровнено. Чекбоксы в рейтинге показывают/скрывают столбцы, по умолчанию отмечены топ-3.
```html
<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Рейтинг бизнес-моделей</title>
<style>
:root{--bg:#f7f7f5;--card:#fff;--ink:#1c1c1c;--muted:#6b6b6b;--line:#e4e4e0;--accent:#2457d6;
--src:#1e8a4a;--calc:#2457d6;--model:#7a7a7a;--human:#d9731a}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink)}
main{max-width:1400px;margin:0 auto;padding:24px 16px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 12px}.muted{color:var(--muted)}
table{border-collapse:collapse;width:100%;background:var(--card)}
th,td{border:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
th{background:#fafaf8;font-weight:600}
.stats{display:flex;gap:12px;flex-wrap:wrap;margin:16px 0}
.stat{background:var(--card);border:1px solid var(--line);padding:10px 16px;border-radius:8px}
.stat b{font-size:22px;display:block}
.big{font-size:28px;font-weight:700}
.bar{height:8px;background:var(--line);border-radius:4px;margin:4px 0}.bar i{display:block;height:100%;background:var(--accent);border-radius:4px}
.badge{display:inline-block;font-size:11px;padding:1px 6px;border-radius:10px;color:#fff;white-space:nowrap}
.m-первоисточник{background:var(--src)}.m-расчёт{background:var(--calc)}.m-суждение{background:var(--model)}.m-нужен{background:var(--human)}
.compare-wrap{overflow-x:auto}.compare th.row{width:170px;background:#fafaf8}
.compare td{min-width:260px}
ul{margin:4px 0;padding-left:18px}a{color:var(--accent)}
details{font-size:13px}
.hidden{display:none}
</style>
</head>
<body><main>
{% macro badge(p) %}{% if p %}<span class="badge m-{{ p.method.split(' ')[0] }}">{{ p.method }}</span>
<span class="muted" style="font-size:12px">· {{ p.confidence }}{% if p.date %} · {{ p.date }}{% endif %}</span>
{% if p.source_url %} <a href="{{ p.source_url }}" target="_blank" rel="noopener">источник</a>{% endif %}{% endif %}{% endmacro %}
{% set icons = {"подтверждено": "✅", "опровергнуто": "❌", "противоречие": "⚠️", "нет источника": "❓"} %}

<h1>Рейтинг бизнес-моделей</h1>
<p class="muted">Критерий: вероятность запустить тест, проверить спрос и получить первую оплату за 3 месяца. Сформировано {{ generated }}.</p>
<div class="stats">
  <div class="stat"><b>{{ total_count }}</b>моделей на входе</div>
  <div class="stat"><b>{{ scored|length }}</b>прошли и оценены</div>
  <div class="stat"><b>{{ rejected|length }}</b>отсеяны</div>
  <div class="stat"><b>{{ unverified|length }}</b>не проверены</div>
</div>

<h2>Рейтинг — от сильной к слабой</h2>
<table>
<tr><th>Сравнить</th><th>#</th><th>Модель</th><th>Балл /5</th><th>Суть</th><th>Срок до оплаты</th></tr>
{% for r in scored %}
<tr><td><input type="checkbox" class="pick" value="{{ r.model.id }}" {% if loop.index <= 3 %}checked{% endif %}></td>
<td>{{ loop.index }}</td><td><b>{{ r.model.name }}</b></td><td class="big">{{ r.total }}</td>
<td>{{ r.score.summary }}</td><td>{{ r.score.test_weeks }} нед.</td></tr>
{% endfor %}
</table>

<h2>Карточки рядом</h2>
<p class="muted">Отметьте модели в рейтинге — их карточки встанут колонками. Цвет метки — откуда утверждение:
<span class="badge m-первоисточник">первоисточник</span> <span class="badge m-расчёт">расчёт</span>
<span class="badge m-суждение">суждение модели</span> <span class="badge m-нужен">нужен человек</span></p>
<div class="compare-wrap"><table class="compare">
<tr><th class="row"></th>{% for r in scored %}<th data-m="{{ r.model.id }}">{{ r.model.name }} <a href="{{ r.model.url }}" target="_blank" rel="noopener">YC</a></th>{% endfor %}</tr>
<tr><th class="row">Суть</th>{% for r in scored %}<td data-m="{{ r.model.id }}">{{ r.score.summary }}<br><span class="muted">{{ r.model.market }} · {{ r.score.payment }}</span></td>{% endfor %}</tr>
<tr><th class="row">Итоговый балл</th>{% for r in scored %}<td data-m="{{ r.model.id }}"><span class="big">{{ r.total }}</span> / 5</td>{% endfor %}</tr>
{% for key, weight in cfg.weights.items() %}
<tr><th class="row">{{ cfg.labels[key] }} <span class="muted">· вес {{ weight }}</span></th>
{% for r in scored %}<td data-m="{{ r.model.id }}"><b>{{ r.scores[key] }}</b>
<div class="bar"><i style="width:{{ (r.scores[key] / 5 * 100)|round }}%"></i></div>
{% if key in r.score.scores %}<span style="font-size:13px">{{ r.score.scores[key].rationale }}</span><br>{{ badge(r.score.scores[key]) }}
{% elif key == "risk" %}<span class="muted" style="font-size:13px">из рисков критика{% if not r.verify_ok %} (проверка не выполнена){% endif %}</span>
{% else %}<span class="muted" style="font-size:13px">доля утверждений из первоисточника/расчёта</span>{% endif %}</td>{% endfor %}</tr>
{% endfor %}
<tr><th class="row">Аналог $300 млн+</th>{% for r in scored %}<td data-m="{{ r.model.id }}">{{ r.filter.analog.name }} — {{ r.filter.analog.valuation }}<br>{{ badge(r.filter.analog) }}</td>{% endfor %}</tr>
<tr><th class="row">3 главных риска</th>{% for r in scored %}<td data-m="{{ r.model.id }}"><ul>
{% for c in r.top %}<li>{{ c.claim }} <span class="muted">(сила {{ c.severity }})</span><br>
{% if c.verdict %}{{ icons.get(c.verdict.status, "❓") }} {{ c.verdict.status }}: {{ c.verdict.evidence }}{% if c.verdict.conflict_value %} / другое значение: {{ c.verdict.conflict_value }}{% endif %} {{ badge(c.verdict) }}
{% else %}❓ не проверено{% endif %}</li>{% endfor %}</ul></td>{% endfor %}</tr>
<tr><th class="row">Что проверить за 2 недели</th>{% for r in scored %}<td data-m="{{ r.model.id }}"><ul>{% for s in r.score.test_plan %}<li>{{ s }}</li>{% endfor %}</ul></td>{% endfor %}</tr>
<tr><th class="row">Стоимость и срок теста</th>{% for r in scored %}<td data-m="{{ r.model.id }}">{{ r.score.test_cost }} · {{ r.score.test_weeks }} нед. <span class="badge m-суждение">суждение модели</span></td>{% endfor %}</tr>
<tr><th class="row">Все утверждения критика</th>{% for r in scored %}<td data-m="{{ r.model.id }}"><details><summary>{{ r.critic.claims|length }} шт.</summary><ul>
{% for c in r.critic.claims %}<li>{{ c.claim }} {{ badge(c) }}</li>{% endfor %}</ul></details></td>{% endfor %}</tr>
</table></div>

<h2>Отсеяны на фильтре</h2>
<table><tr><th>Модель</th><th>Сработавший критерий</th><th>Причина</th></tr>
{% for r in rejected %}<tr><td>{{ r.model.name }}</td><td><code>{{ r.filter.failed_criterion }}</code></td><td>{{ r.filter.reason }}</td></tr>{% endfor %}
</table>

{% if unverified %}<h2>Не проверены (сбой всех LLM-провайдеров)</h2>
<table><tr><th>Модель</th><th>Этап сбоя</th></tr>
{% for r in unverified %}<tr><td>{{ r.model.name }}</td><td>не проверена на этапе «{{ r.stage }}»</td></tr>{% endfor %}
</table>{% endif %}
</main>
<script>
function sync(){const on=new Set([...document.querySelectorAll('.pick:checked')].map(c=>c.value));
document.querySelectorAll('[data-m]').forEach(el=>el.classList.toggle('hidden',!on.has(el.dataset.m)));}
document.querySelectorAll('.pick').forEach(c=>c.addEventListener('change',sync));sync();
</script>
</body></html>
```

**Step 6: `run.py`**
```python
"""Точка входа: python run.py"""
import os
import sys

from dotenv import load_dotenv

from pipeline import common
from pipeline.evaluate import evaluate
from pipeline.llm import ask, make_providers
from pipeline.render import render
from pipeline.search import search


def main():
    load_dotenv(common.ROOT / ".env")
    missing = [k for k in ("GEMINI_API_KEY", "GROQ_API_KEY") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Нет ключей в .env: {', '.join(missing)}. Скопируйте .env.example в .env и заполните.")
    cfg = common.load_yaml(common.ROOT / "config.yaml")
    models = common.load_yaml(common.ROOT / "data" / "models.yaml")
    providers = make_providers(cfg)

    def ask_fn(prompt, schema, stage, item_id):
        return ask(prompt, schema, providers, cfg["retry_delays"], stage, item_id)

    def search_fn(queries, stage, item_id):
        return search(queries, cfg["search"]["results"], stage, item_id)

    common.log("run_start", models=len(models), providers=[p["model"] for p in cfg["providers"]])
    results = []
    for i, m in enumerate(models, 1):
        print(f"[{i}/{len(models)}] {m['name']}...", flush=True)
        results.append(evaluate(m, cfg, ask_fn, search_fn))
    path = render(results, cfg)
    counts = {s: sum(r["status"] == s for r in results) for s in ("scored", "rejected", "unverified")}
    common.log("run_end", **counts)
    print(f"Всего {len(models)}: оценено {counts['scored']}, отсеяно {counts['rejected']}, "
          f"не проверено {counts['unverified']}. Отчёт: {path}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
```

**Step 7:** добавь в `tests/test_evaluate.py` тест экранирования:
```python
def test_report_escapes_llm_text(tmp_env):
    r = run(model(1), make_ask(5))
    r["score"]["summary"] = "<script>alert(1)</script>"
    html = render.render([r], CFG).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
```
Затем `python -m pytest -q` → все PASS. Полный прогон `python run.py` НЕ запускать — это Task 6 (контроллер).

**Step 8: Commit** — `feat: сборка оценки, HTML-отчёт с карточками рядом и точка входа`

---

### Task 6 (контроллер, не субагент): реальный прогон и документы

1. `python run.py` → проверить вывод, открыть `out/report.html`, при сбоях — правки и повтор (кэш сохранит готовые этапы).
2. `out/` и `logs/` коммитятся (готовый отчёт для проверяющего без ключа).
3. `README.md` (3 команды), `DECISIONS.md` (из Decision Log спеки), `KNOWN_ISSUES.md` (по факту прогона).
4. Приёмка из спеки: `git grep -nE "AIza|gsk_"` пусто; `git check-ignore .env`.
