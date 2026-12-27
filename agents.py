"""Task-specific agents. Rules gather the facts, the LLM only words them, none can move money."""
import json, re, time
from fastapi import Header, HTTPException
from pydantic import BaseModel, Field
from psycopg.types.json import Json
import ai, risk
from ledger import app, db, need, reconcile, ADMIN_KEY, LIMIT
from users import who, me

with db() as c:
    c.execute("SELECT pg_advisory_xact_lock(3); CREATE TABLE IF NOT EXISTS agent_runs(id bigserial PRIMARY KEY, at timestamptz DEFAULT now(), report jsonb)")
used = {}

class Ask(BaseModel):
    text: str = Field(min_length=3, max_length=200)

def throttle(name):
    now = int(time.time() // 60)
    minute, n = used.get(name, (now, 0))
    n = n + 1 if minute == now else 1
    used[name] = (now, n)
    if n > 10:
        raise HTTPException(429, "Please wait a minute")

def words(system, data):
    out = ai.complete(system, json.dumps(data))
    return out and out["answer"]

def draft(text):
    """Turn a sentence into a payment draft. Works without AI for 'send 200 to bob'."""
    m = re.search(r"(?:send|pay)\s+₹?(\d+(?:\.\d{1,2})?)\s+to\s+([a-z0-9_]{3,20})", text.lower())
    if m:
        rupees, to = m.groups()
    else:
        raw = words('Extract a payment request from the user text. Reply only with JSON {"to": username, "rupees": number}, or {} if it is not one.', text) or ""
        try:
            d = json.loads(re.search(r"\{.*\}", raw, re.S).group())
            rupees, to = d["rupees"], d["to"]
        except (AttributeError, ValueError, KeyError, TypeError):
            return None
    if not re.fullmatch(r"[a-z0-9_]{3,20}", str(to)) or not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", str(rupees)) or float(rupees) <= 0:
        return None
    return {"to": to, "rupees": float(rupees)}

@app.post("/v1/me/assistant")
def assistant(q: Ask, authorization: str = Header()):
    throttle(who(authorization))
    d = draft(q.text)
    return {"draft": d, "reply": "Check the details, then press Send." if d else "Try: send 200 to bob"}

@app.get("/v1/me/insights")
def insights(authorization: str = Header()):
    throttle(who(authorization))
    m = me(authorization)
    sent = [(d, v) for _, s, d, v in m["history"] if s == m["account"]]
    got = sum(v for _, s, d, v in m["history"] if d == m["account"])
    totals = {}
    for to, v in sent:
        totals[to] = totals.get(to, 0) + v
    facts = {"sent_rupees": sum(v for _, v in sent) / 100, "received_rupees": got / 100,
             "top_recipient": max(totals, key=totals.get).removeprefix("user:") if totals else None}
    return {"facts": facts, "summary": words("Summarise this wallet activity in two plain sentences. Use only these facts.", facts)}

@app.post("/v1/agents/run")
def run_agents(x_api_key: str = Header()):
    need(x_api_key, ADMIN_KEY)
    audit = reconcile(x_api_key)
    with db() as c:
        holds = c.execute("SELECT id,src,dst,amount FROM holds WHERE status='pending' LIMIT 20").fetchall()
        reviews = [{"hold": i, "signals": [x["cite"] for x in risk.signals(c, s, d, v, LIMIT)]} for i, s, d, v in holds]
        waiting, dead = c.execute("SELECT count(*) FILTER (WHERE attempts<5), count(*) FILTER (WHERE attempts>=5) FROM outbox WHERE NOT sent").fetchone()
    for r in reviews:
        r["advice"] = "review carefully" if set(r["signals"]) - {"LIMIT-1"} else "routine large payment"
    report = {"auditor": audit, "risk": reviews, "operations": {"events_waiting": waiting, "events_failed": dead}}
    report["summary"] = words("You are a supervisor. Summarise these agent reports in at most 4 sentences, most urgent first. LIMIT-1 is over limit, VEL-1 rapid transfers, LOOP-1 circular flow. Do not invent facts.", report)
    with db() as c:
        c.execute("INSERT INTO agent_runs(report) VALUES(%s)", (Json(report),))
    return report
