import ai

def test_falls_back_to_next_provider(monkeypatch):
    def broken(*a):
        raise OSError("down")
    monkeypatch.setattr(ai, "PROVIDERS", {"GROQ": broken, "GEMINI": lambda *a: "ok"})
    for n in ("GROQ", "GEMINI"):
        monkeypatch.setenv(f"{n}_API_KEY", "k")
        monkeypatch.setenv(f"{n}_MODEL", "m")
    assert ai.complete("s", "u") == {"answer": "ok", "provider": "gemini"}
