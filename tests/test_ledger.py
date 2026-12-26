import uuid
from concurrent.futures import ThreadPoolExecutor
import psycopg, pytest
from fastapi import HTTPException
import ledger as L

def acct(money):
    name = uuid.uuid4().hex
    L.deposit(name, money, "a")
    return name

def send(src, dst, amount, key=None):
    try:
        return L.transfer(L.Transfer(src=src, dst=dst, amount=amount), key or uuid.uuid4().hex, "u")
    except HTTPException as e:
        return e.status_code

def test_no_double_spend():
    a = acct(1000)
    with ThreadPoolExecutor(30) as ex:
        out = list(ex.map(lambda _: send(a, "shop", 100), range(30)))
    assert sum(isinstance(r, dict) for r in out) == 10

def test_opposite_transfers_do_not_deadlock():
    a, b = acct(5000), acct(5000)
    with ThreadPoolExecutor(20) as ex:
        out = list(ex.map(lambda i: send(a, b, 10) if i % 2 else send(b, a, 10), range(40)))
    assert all(isinstance(r, dict) for r in out)

def test_idempotency():
    a, k = acct(500), uuid.uuid4().hex
    assert send(a, "shop", 100, k) == send(a, "shop", 100, k)
    assert send(a, "shop", 200, k) == 422

def test_hold_and_reverse():
    a = acct(900_000)
    eid = L.approve(send(a, "shop", 600_000)["held"], "a")["id"]
    L.reverse(eid, "a")
    assert L.reconcile("a")["healthy"]

def test_history_is_frozen_and_tamper_detected():
    with pytest.raises(psycopg.errors.RaiseException):
        with L.db() as c:
            c.execute("UPDATE entries SET amount=amount+1")
    with L.db() as c:  # simulate a rogue database owner, then roll forward
        c.execute("ALTER TABLE entries DISABLE TRIGGER frozen")
        c.execute("UPDATE entries SET amount=amount+1 WHERE id=1")
        c.execute("ALTER TABLE entries ENABLE TRIGGER frozen")
    assert L.reconcile("a")["broken_at"] == 1
