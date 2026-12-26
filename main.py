"""Core ledger. Run: LEDGER_KEY=secret uvicorn main:app --reload  (docs at /docs)"""
import hashlib, json, os, sqlite3, time
from contextlib import contextmanager
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

KEY = os.environ["LEDGER_KEY"]
app = FastAPI(title="quanta ledger")
LIMIT = 500_000  # paise

@contextmanager
def tx():
    db = sqlite3.connect("ledger.db", timeout=10, isolation_level=None)
    try:
        db.execute("BEGIN IMMEDIATE")  # one writer at a time: no double spend
        yield db
        db.execute("COMMIT")
    finally:
        db.close()  # an uncommitted transaction rolls back

with tx() as db:
    for sql in (
        "CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, src TEXT, dst TEXT, amount INTEGER CHECK(amount>0), at REAL, prev TEXT, hash TEXT)",
        "CREATE TABLE IF NOT EXISTS lines(entry INTEGER, account TEXT, delta INTEGER)",
        "CREATE TABLE IF NOT EXISTS idem(key TEXT PRIMARY KEY, req TEXT, res TEXT)",
        "CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, event TEXT, sent INTEGER DEFAULT 0)",
        "CREATE TABLE IF NOT EXISTS holds(id INTEGER PRIMARY KEY, src TEXT, dst TEXT, amount INTEGER, status TEXT DEFAULT 'pending')",
        "CREATE TABLE IF NOT EXISTS reversed(entry INTEGER PRIMARY KEY)",
    ):
        db.execute(sql)

def sha(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

def auth(key):
    if key != KEY:
        raise HTTPException(401, "Invalid API key")

def post(db, src, dst, amount):
    last = db.execute("SELECT id, hash FROM entries ORDER BY id DESC LIMIT 1").fetchone() or (0, "GENESIS")
    eid, at = last[0] + 1, time.time()
    h = sha(last[1], eid, src, dst, amount, at)
    db.execute("INSERT INTO entries VALUES(?,?,?,?,?,?,?)", (eid, src, dst, amount, at, last[1], h))
    db.executemany("INSERT INTO lines VALUES(?,?,?)", [(eid, src, -amount), (eid, dst, amount)])
    db.execute("INSERT INTO outbox(event) VALUES(?)", (json.dumps({"type": "transfer.completed", "id": eid}),))
    return {"id": eid, "hash": h}

def balance(db, account):
    return db.execute("SELECT COALESCE(SUM(delta),0) FROM lines WHERE account=?", (account,)).fetchone()[0]

class Transfer(BaseModel):
    src: str
    dst: str
    amount: int = Field(gt=0, description="paise")

@app.post("/v1/deposits")
def deposit(account: str, amount: int, x_api_key: str = Header()):
    auth(x_api_key)
    if amount <= 0 or account == "bank":
        raise HTTPException(422, "Invalid deposit")
    with tx() as db:
        return post(db, "bank", account, amount)

@app.post("/v1/transfers")
def transfer(t: Transfer, idempotency_key: str = Header(), x_api_key: str = Header()):
    auth(x_api_key)
    if t.src == t.dst or t.src == "bank":
        raise HTTPException(422, "Invalid accounts")
    req = sha(t.src, t.dst, t.amount)
    with tx() as db:
        old = db.execute("SELECT req, res FROM idem WHERE key=?", (idempotency_key,)).fetchone()
        if old:
            if old[0] != req:
                raise HTTPException(422, "Key reused with a different request")
            return json.loads(old[1])
        if balance(db, t.src) < t.amount:
            raise HTTPException(409, "Insufficient funds")
        if t.amount > LIMIT:  # human approval needed
            hid = db.execute("INSERT INTO holds(src,dst,amount) VALUES(?,?,?)", (t.src, t.dst, t.amount)).lastrowid
            res = {"held": hid}
        else:
            res = post(db, t.src, t.dst, t.amount)
        db.execute("INSERT INTO idem VALUES(?,?,?)", (idempotency_key, req, json.dumps(res)))
        return res

@app.get("/v1/verify-chain")
def verify(x_api_key: str = Header()):
    auth(x_api_key)
    prev = "GENESIS"
    with tx() as db:
        for eid, src, dst, amount, at, p, h in db.execute("SELECT * FROM entries ORDER BY id"):
            lines = db.execute("SELECT account, delta FROM lines WHERE entry=? ORDER BY delta", (eid,)).fetchall()
            if p != prev or h != sha(prev, eid, src, dst, amount, at) or lines != [(src, -amount), (dst, amount)]:
                return {"ok": False, "broken_at": eid}
            prev = h
    return {"ok": True}
