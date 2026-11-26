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


def test_error_log_scrubs_api_keys(tmp_env):
    from tests.conftest import read_log

    def boom(prompt, schema):
        raise RuntimeError("403 https://x/v1?key=AIzaSyFAKEFAKEFAKEFAKEFAKE123 gsk_" + "a" * 25)

    llm.ask("p", {}, [("p1", boom)], [], "critic", "m1")
    err = [e for e in read_log(tmp_env) if e["event"] == "llm_error"][0]
    assert "AIza" not in err["error"] and "gsk_" not in err["error"] and "[скрыто]" in err["error"]
