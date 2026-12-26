"""Signup, login and personal wallets."""
import hashlib, hmac, re, secrets, time
from fastapi import Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from ledger import app, db, lock, post, transfer, Transfer, USER_KEY, ADMIN_KEY

SECRET = hmac.new(ADMIN_KEY.encode(), b"session", "sha256").digest()
fails = {}
with db() as c:
    c.execute("SELECT pg_advisory_xact_lock(2); CREATE TABLE IF NOT EXISTS users(name text PRIMARY KEY, salt bytea, pw bytea)")

class Login(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_]{3,20}$")
    password: str = Field(min_length=8, max_length=100)

class Pay(BaseModel):
    to: str
    amount: int = Field(gt=0, le=10**12)

def scrypt(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)

def sign(data):
    return hmac.new(SECRET, data.encode(), "sha256").hexdigest()

def token(name):
    data = f"{name}.{int(time.time()) + 43200}"
    return {"token": f"{data}.{sign(data)}"}

def who(authorization):
    try:
        name, exp, sig = authorization.removeprefix("Bearer ").split(".")
        if hmac.compare_digest(sig.encode(), sign(f"{name}.{exp}").encode()) and int(exp) > time.time():
            return name
    except ValueError:
        pass
    raise HTTPException(401, "Please sign in again")

@app.post("/v1/auth/signup")
def signup(u: Login):
    salt = secrets.token_bytes(16)
    with db() as c:
        if c.execute("SELECT count(*) FROM users").fetchone()[0] >= 500:
            raise HTTPException(403, "Signups are full")
        if not c.execute("INSERT INTO users VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING name", (u.name, salt, scrypt(u.password, salt))).fetchone():
            raise HTTPException(409, "That username is taken")
        lock(c, "bank", f"user:{u.name}")
        post(c, "bank", f"user:{u.name}", 100_000)  # play money to start
    return token(u.name)

@app.post("/v1/auth/login")
def login(u: Login):
    n, since = fails.get(u.name, (0, time.time()))
    if time.time() - since > 300:
        n, since = 0, time.time()
    if n >= 5:
        raise HTTPException(429, "Too many attempts. Try again in 5 minutes.")
    with db() as c:
        row = c.execute("SELECT salt,pw FROM users WHERE name=%s", (u.name,)).fetchone()
    if not row or not hmac.compare_digest(scrypt(u.password, row[0]), row[1]):
        fails[u.name] = (n + 1, since)
        raise HTTPException(401, "Wrong username or password")
    fails.pop(u.name, None)
    return token(u.name)

@app.get("/v1/me")
def me(authorization: str = Header()):
    name = who(authorization)
    a = f"user:{name}"
    with db() as c:
        bal = c.execute("SELECT COALESCE(SUM(delta),0)::bigint FROM lines WHERE account=%s", (a,)).fetchone()[0]
        history = c.execute("SELECT id,src,dst,amount FROM entries WHERE src=%s OR dst=%s ORDER BY id DESC LIMIT 100", (a, a)).fetchall()
        held = c.execute("SELECT id,dst,amount FROM holds WHERE src=%s AND status='pending'", (a,)).fetchall()
    return {"name": name, "account": a, "balance": bal, "history": history, "held": held}

@app.post("/v1/me/transfers")
def pay(p: Pay, idempotency_key: str = Header(), authorization: str = Header()):
    name = who(authorization)
    with db() as c:
        if not c.execute("SELECT 1 FROM users WHERE name=%s", (p.to,)).fetchone():
            raise HTTPException(404, "No user with that name")
    return transfer(Transfer(src=f"user:{name}", dst=f"user:{p.to}", amount=p.amount), f"{name}:{idempotency_key}", USER_KEY)

@app.get("/app")
def portal():
    return FileResponse("portal.html")
