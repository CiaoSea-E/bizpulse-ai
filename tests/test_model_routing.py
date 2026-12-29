"""Unit tests for repair_sql -> Gemini model routing in call_llm()."""

from backend.app.agents import nodes
from backend.app.core import llm


def test_prefer_gemini_uses_gemini_first(monkeypatch):
    calls = []

    def fake_gemini(_prepared, _temp, _json_mode):
        calls.append("gemini")
        return ('{"sql": "SELECT 1"}', "gemini:gemini-3.5-flash-lite", None)

    class _FailGroq:
        def __init__(self, **_kwargs):
            raise AssertionError("Groq should not be called when preferred Gemini succeeds")

    monkeypatch.setattr(llm, "GEMINI_API_KEY", "valid-gemini-key")
    monkeypatch.setattr(llm, "GROQ_API_KEY", "valid-groq-key")
    monkeypatch.setattr(llm, "_try_gemini", fake_gemini)
    monkeypatch.setattr(llm, "Groq", _FailGroq)

    content, provider = llm.call_llm(
        [{"role": "user", "content": "fix sql"}],
        json_mode=True,
        prefer_gemini=True,
    )
    assert calls == ["gemini"]
    assert provider == "gemini:gemini-3.5-flash-lite"
    assert "SELECT 1" in content


def test_prefer_gemini_falls_back_to_groq_on_failure(monkeypatch):
    calls = []

    def fake_gemini(_prepared, _temp, _json_mode):
        calls.append("gemini")
        return (None, None, RuntimeError("gemini quota exceeded"))

    class _Msg:
        content = '{"sql": "SELECT 2"}'

    class _Choice:
        message = _Msg()

    class _Resp:
        choices = [_Choice()]

    class _FakeCompletions:
        def create(self, **_kwargs):
            calls.append("groq")
            return _Resp()

    class _FakeChat:
        completions = _FakeCompletions()

    class _FakeGroq:
        def __init__(self, **_kwargs):
            self.chat = _FakeChat()

    monkeypatch.setattr(llm, "GEMINI_API_KEY", "valid-gemini-key")
    monkeypatch.setattr(llm, "GROQ_API_KEY", "valid-groq-key")
    monkeypatch.setattr(llm, "_try_gemini", fake_gemini)
    monkeypatch.setattr(llm, "Groq", _FakeGroq)
    monkeypatch.setattr(llm, "get_available_groq_models", lambda _c: ["openai/gpt-oss-120b"])

    content, provider = llm.call_llm(
        [{"role": "user", "content": "fix sql"}],
        json_mode=True,
        prefer_gemini=True,
    )
    assert calls == ["gemini", "groq"]
    assert provider == "groq:openai/gpt-oss-120b"
    assert "SELECT 2" in content


def test_repair_sql_node_passes_prefer_gemini(monkeypatch):
    captured = {}

    def fake_call_llm(messages, temperature=0.0, json_mode=False, prefer_gemini=False):
        captured["prefer_gemini"] = prefer_gemini
        return ('{"sql": "SELECT 1", "explanation_vi": "ok"}', "gemini:gemini-3.5-flash-lite")

    monkeypatch.setattr(nodes, "call_llm", fake_call_llm)
    out = nodes.repair_sql_node(
        {
            "question": "q",
            "sql": "SELECT bad",
            "error_msg": "syntax error",
            "schemas": [],
            "retry_count": 0,
            "t_sql_ms": 0,
        }
    )
    assert captured["prefer_gemini"] is True
    assert out["provider_used"] == "gemini:gemini-3.5-flash-lite"
    assert out["retry_count"] == 1
