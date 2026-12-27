import app
import ai, agents

def test_draft_without_ai(monkeypatch):
    monkeypatch.setattr(ai, "complete", lambda *a: None)
    assert agents.draft("please send 200 to bob") == {"to": "bob", "rupees": 200.0}
    assert agents.draft("what is my balance") is None

def test_bad_ai_output_is_ignored(monkeypatch):
    monkeypatch.setattr(ai, "complete", lambda *a: {"answer": '{"to": "bob", "rupees": -5}'})
    assert agents.draft("give bob some money") is None

def test_supervisor_reports_all_agents(monkeypatch):
    monkeypatch.setattr(ai, "complete", lambda *a: None)
    assert {"auditor", "risk", "operations"} <= set(agents.run_agents("a"))
