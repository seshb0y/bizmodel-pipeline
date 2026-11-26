"""Цепочка LLM-провайдеров: повтор с паузой → следующий провайдер → None («не проверена»)."""
import hashlib
import json
import os
import re
import time

from . import common


_SECRET = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z]{20,}|key=[^&\s]+")


_AUTH = re.compile(r"(authorization|bearer|api[-_]?key)\s*[:=]\s*(?:bearer\s+)?\S+", re.IGNORECASE)
_MIN_SECRET_LEN = 8


def _scrub(text):
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        value = os.environ.get(name, "")
        if len(value) >= _MIN_SECRET_LEN:
            text = text.replace(value, "[скрыто]")
    return _AUTH.sub("[скрыто]", _SECRET.sub("[скрыто]", text))


_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def validate(data, schema, path="$"):
    """Рекурсивная проверка по нашим схемам. Возвращает список ошибок (пусто = ок)."""
    kind = schema.get("type")
    if kind == "integer":
        ok = isinstance(data, int) and not isinstance(data, bool)
    elif kind in _TYPES:
        ok = isinstance(data, _TYPES[kind])
    else:
        ok = True
    if not ok:
        return [f"{path}: ожидался {kind}"]
    if "enum" in schema and data not in schema["enum"]:
        return [f"{path}: значение вне enum"]
    errors = []
    if isinstance(data, dict):
        errors += [f"{path}.{k}: нет поля" for k in schema.get("required", []) if k not in data]
        for k, sub in schema.get("properties", {}).items():
            if k in data:
                errors += validate(data[k], sub, f"{path}.{k}")
    elif isinstance(data, list) and "items" in schema:
        for i, item in enumerate(data):
            errors += validate(item, schema["items"], f"{path}[{i}]")
    return errors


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
                errors = validate(data, schema)
                if errors:
                    raise ValueError(f"схема: {errors[:5]}")
                common.log("llm_ok", stage=stage, item=item_id, sha256=sha, provider=name, attempt=attempt)
                data["_provider"] = name
                return data
            except Exception as e:  # noqa: BLE001 — любая ошибка провайдера = повод для повтора
                common.log("llm_error", stage=stage, item=item_id, sha256=sha, provider=name,
                           attempt=attempt, error=_scrub(str(e))[:300])
    common.log("llm_failed", stage=stage, item=item_id, sha256=sha)
    return None
