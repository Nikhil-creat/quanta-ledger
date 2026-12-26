import os, sys, tempfile, uuid
from concurrent.futures import ThreadPoolExecutor
os.environ["LEDGER_KEY"] = "k"
sys.path.insert(0, os.getcwd())
os.chdir(tempfile.mkdtemp())
import main, api
from fastapi import HTTPException

def send(src, amount, key=None):
    try:
        return main.transfer(main.Transfer(src=src, dst="shop", amount=amount), key or str(uuid.uuid4()), "k")
    except HTTPException as e:
        return e.status_code

def test_no_double_spend():
    main.deposit("a", 1000, "k")
    with ThreadPoolExecutor(50) as ex:
        out = list(ex.map(lambda _: send("a", 100), range(50)))
    assert sum(isinstance(r, dict) for r in out) == 10

def test_idempotency():
    main.deposit("b", 500, "k")
    assert send("b", 100, "x") == send("b", 100, "x")
    assert send("b", 200, "x") == 422

def test_hold_and_reverse():
    main.deposit("c", 900_000, "k")
    held = send("c", 600_000)["held"]
    eid = api.approve(held, "k")["id"]
    api.reverse(eid, "k")
    assert api.reconcile("k")["healthy"]

def test_tamper():
    with main.tx() as db:
        db.execute("UPDATE entries SET amount=amount+1 WHERE id=1")
    assert not main.verify("k")["ok"]
