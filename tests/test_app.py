import uuid
import pytest
from fastapi import HTTPException
import app as A
import ledger as L

def test_overview_lists_new_account():
    name = uuid.uuid4().hex
    L.deposit(name, 500, "a")
    assert [name, 500] in [list(r) for r in A.overview("a")["balances"]]

def test_ai_is_admin_only_and_optional(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    for key, status in (("u", 403), ("a", 503)):
        with pytest.raises(HTTPException) as e:
            A.ask(A.Question(text="anything odd?"), key)
        assert e.value.status_code == status

def test_loop_signal(monkeypatch):
    a, b = uuid.uuid4().hex, uuid.uuid4().hex
    L.deposit(a, 1000, "a")
    L.transfer(L.Transfer(src=a, dst=b, amount=100), uuid.uuid4().hex, "u")
    with L.db() as c:
        cites = [s["cite"] for s in A.risk.signals(c, b, a, 100, L.LIMIT)]
    assert "LOOP-1" in cites
