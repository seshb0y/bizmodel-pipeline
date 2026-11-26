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
