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
