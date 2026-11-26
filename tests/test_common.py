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


def test_cached_rejects_path_traversal_keys(tmp_env):
    import pytest
    calls = []
    with pytest.raises(ValueError):
        common.cached("st", "../evil", lambda: calls.append(1))
    with pytest.raises(ValueError):
        common.cached("../st", "m1", lambda: calls.append(1))
    assert calls == []
