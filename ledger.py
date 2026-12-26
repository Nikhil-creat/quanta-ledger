"""PostgreSQL ledger: uvicorn ledger:app"""
import hashlib, hmac, io, json, os, threading, time, urllib.request
import psycopg
from psycopg.types.json import Json
from fastapi import FastAPI, Header, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from PIL import Image, ImageChops

DSN = os.environ["DATABASE_URL"]
USER_KEY, ADMIN_KEY = os.environ["LEDGER_KEY"], os.environ["ADMIN_KEY"]
LIMIT = 500_000  # paise
SCHEMA = """
SELECT pg_advisory_xact_lock(1);
CREATE TABLE IF NOT EXISTS accounts(name text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS head(id int PRIMARY KEY, seq bigint, hash text);
INSERT INTO head VALUES(1,0,'GENESIS') ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS entries(id bigint PRIMARY KEY, src text, dst text, amount bigint CHECK(amount>0), at bigint, prev text, hash text);
CREATE TABLE IF NOT EXISTS lines(entry bigint REFERENCES entries, account text REFERENCES accounts, delta bigint);
CREATE INDEX IF NOT EXISTS lines_account ON lines(account);
CREATE TABLE IF NOT EXISTS idem(key text PRIMARY KEY, req text, res jsonb);
CREATE TABLE IF NOT EXISTS holds(id bigserial PRIMARY KEY, src text, dst text, amount bigint, status text DEFAULT 'pending');
CREATE TABLE IF NOT EXISTS reversed(entry bigint PRIMARY KEY);
CREATE TABLE IF NOT EXISTS outbox(id bigserial PRIMARY KEY, event jsonb, sent boolean DEFAULT false, attempts int DEFAULT 0);
CREATE OR REPLACE FUNCTION deny() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'ledger is append-only'; END $$;
CREATE OR REPLACE FUNCTION balanced() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF (SELECT SUM(delta) FROM lines WHERE entry=NEW.entry)<>0 THEN RAISE EXCEPTION 'unbalanced entry'; END IF; RETURN NULL; END $$;
CREATE OR REPLACE TRIGGER frozen BEFORE UPDATE OR DELETE OR TRUNCATE ON entries EXECUTE FUNCTION deny();
CREATE OR REPLACE TRIGGER frozen BEFORE UPDATE OR DELETE OR TRUNCATE ON lines EXECUTE FUNCTION deny();
DROP TRIGGER IF EXISTS zero_sum ON lines;
CREATE CONSTRAINT TRIGGER zero_sum AFTER INSERT ON lines DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION balanced();
"""
def db():
    return psycopg.connect(DSN)  # commits on success, rolls back on error

with db() as c:
    c.execute(SCHEMA)
app = FastAPI(title="quanta ledger")

def sha(*p):
    return hashlib.sha256(json.dumps(p).encode()).hexdigest()

def need(key, *allowed):
    if not any(hmac.compare_digest(key.encode(), a.encode()) for a in allowed):
        raise HTTPException(403, "Not allowed")

def lock(c, *names):
    for n in sorted(names):
        c.execute("INSERT INTO accounts VALUES(%s) ON CONFLICT DO NOTHING", (n,))
    c.execute("SELECT name FROM accounts WHERE name=ANY(%s) ORDER BY name FOR UPDATE", (list(names),))

def funds(c, src, amount):
    if c.execute("SELECT COALESCE(SUM(delta),0) FROM lines WHERE account=%s", (src,)).fetchone()[0] < amount:
        raise HTTPException(409, "Insufficient funds")

def post(c, src, dst, amount):
    seq, prev = c.execute("SELECT seq,hash FROM head WHERE id=1 FOR UPDATE").fetchone()
    eid, at = seq + 1, time.time_ns() // 1000
    h = sha(prev, eid, src, dst, amount, at)
    c.execute("INSERT INTO entries VALUES(%s,%s,%s,%s,%s,%s,%s)", (eid, src, dst, amount, at, prev, h))
    c.execute("INSERT INTO lines VALUES(%s,%s,%s),(%s,%s,%s)", (eid, src, -amount, eid, dst, amount))
    c.execute("UPDATE head SET seq=%s, hash=%s", (eid, h))
    c.execute("INSERT INTO outbox(event) VALUES(%s)", (Json({"type": "transfer.completed", "id": eid}),))
    return {"id": eid, "hash": h}

from pydantic import BaseModel, Field
class Transfer(BaseModel):
    src: str
    dst: str
    amount: int = Field(gt=0, le=10**12)

@app.post("/v1/deposits")
def deposit(account: str, amount: int, x_api_key: str = Header()):
    need(x_api_key, ADMIN_KEY)
    if amount <= 0 or account == "bank":
        raise HTTPException(422, "Invalid deposit")
    with db() as c:
        lock(c, "bank", account)
        return post(c, "bank", account, amount)

@app.post("/v1/transfers")
def transfer(t: Transfer, idempotency_key: str = Header(), x_api_key: str = Header()):
    need(x_api_key, USER_KEY, ADMIN_KEY)
    if t.src == t.dst or "bank" in (t.src, t.dst):
        raise HTTPException(422, "Invalid accounts")
    req = sha(t.src, t.dst, t.amount)
    with db() as c:
        new = c.execute("INSERT INTO idem(key,req) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING key", (idempotency_key, req)).fetchone()
        if not new:
            old_req, res = c.execute("SELECT req,res FROM idem WHERE key=%s", (idempotency_key,)).fetchone()
            if old_req != req:
                raise HTTPException(422, "Key reused with a different request")
            return res
        lock(c, t.src, t.dst)
        funds(c, t.src, t.amount)
        if t.amount > LIMIT:
            res = {"held": c.execute("INSERT INTO holds(src,dst,amount) VALUES(%s,%s,%s) RETURNING id", (t.src, t.dst, t.amount)).fetchone()[0]}
        else:
            res = post(c, t.src, t.dst, t.amount)
        c.execute("UPDATE idem SET res=%s WHERE key=%s", (Json(res), idempotency_key))
        return res

@app.post("/v1/holds/{hid}/approve")
def approve(hid: int, x_api_key: str = Header()):
    need(x_api_key, ADMIN_KEY)
    with db() as c:
        h = c.execute("SELECT src,dst,amount FROM holds WHERE id=%s AND status='pending' FOR UPDATE", (hid,)).fetchone()
        if not h:
            raise HTTPException(404, "No pending hold")
        lock(c, h[0], h[1])
        funds(c, h[0], h[2])
        c.execute("UPDATE holds SET status='posted' WHERE id=%s", (hid,))
        return post(c, *h)

@app.post("/v1/entries/{eid}/reverse")
def reverse(eid: int, x_api_key: str = Header()):
    need(x_api_key, ADMIN_KEY)
    with db() as c:
        e = c.execute("SELECT src,dst,amount FROM entries WHERE id=%s", (eid,)).fetchone()
        if not e or e[0] == "bank" or not c.execute("INSERT INTO reversed VALUES(%s) ON CONFLICT DO NOTHING RETURNING entry", (eid,)).fetchone():
            raise HTTPException(409, "Cannot reverse")
        lock(c, e[0], e[1])
        funds(c, e[1], e[2])
        return post(c, e[1], e[0], e[2])

@app.get("/v1/reconcile")
def reconcile(x_api_key: str = Header()):
    need(x_api_key, ADMIN_KEY)
    prev, broken = "GENESIS", None
    with db() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        net = c.execute("SELECT COALESCE(SUM(delta),0) FROM lines").fetchone()[0]
        for eid, src, dst, amt, at, p, h in c.execute("SELECT * FROM entries ORDER BY id").fetchall():
            if p != prev or h != sha(prev, eid, src, dst, amt, at):
                broken = eid
                break
            prev = h
    return {"healthy": net == 0 and broken is None, "broken_at": broken}

@app.post("/v1/receipts/ela")
def ela(file: UploadFile, x_api_key: str = Header()):
    """Screening signal only, not proof of fraud."""
    need(x_api_key, USER_KEY, ADMIN_KEY)
    try:
        img = Image.open(file.file).convert("RGB")
    except Exception:
        raise HTTPException(422, "Not a readable image")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return {"max_error": ImageChops.difference(img, Image.open(buf)).convert("L").getextrema()[1]}

@app.get("/health")
def health():
    with db() as c:
        c.execute("SELECT 1")
    return {"ok": True}

@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    with db() as c:
        n, pending = c.execute("SELECT (SELECT count(*) FROM entries),(SELECT count(*) FROM outbox WHERE NOT sent)").fetchone()
    return f"ledger_entries_total {n}\nledger_outbox_pending {pending}\n"

def relay(url, secret):
    """At-least-once signed webhooks; stops retrying after 5 failures."""
    while True:
        try:
            with db() as c:
                for oid, event in c.execute("SELECT id,event FROM outbox WHERE NOT sent AND attempts<5 ORDER BY id LIMIT 10 FOR UPDATE SKIP LOCKED").fetchall():
                    body = json.dumps(event).encode()
                    sig = hmac.new(secret.encode(), body, "sha256").hexdigest()
                    try:
                        urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": "application/json", "X-Ledger-Signature": sig}), timeout=5)
                        c.execute("UPDATE outbox SET sent=true WHERE id=%s", (oid,))
                    except Exception:
                        c.execute("UPDATE outbox SET attempts=attempts+1 WHERE id=%s", (oid,))
        except Exception as e:
            print("relay error:", e)
        time.sleep(5)

if os.getenv("WEBHOOK_URL"):
    threading.Thread(target=relay, args=(os.environ["WEBHOOK_URL"], os.environ["WEBHOOK_SECRET"]), daemon=True).start()
