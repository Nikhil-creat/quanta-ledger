"""Full API: uvicorn api:app"""
import io, math, re
from collections import Counter
from fastapi import Header, HTTPException, UploadFile
from PIL import Image, ImageChops
from main import app, tx, post, auth, balance, verify

POLICIES = {
    "LIMIT-1": "large transfer amount above limit needs human approval",
    "VEL-1": "many rapid transfers from one account need review",
    "LOOP-1": "circular transfer back to sender may indicate laundering",
}

@app.post("/v1/holds/{hid}/approve")
def approve(hid: int, x_api_key: str = Header()):
    auth(x_api_key)
    with tx() as db:
        h = db.execute("SELECT src,dst,amount FROM holds WHERE id=? AND status='pending'", (hid,)).fetchone()
        if not h:
            raise HTTPException(404, "No pending hold")
        if balance(db, h[0]) < h[2]:
            raise HTTPException(409, "Insufficient funds")
        db.execute("UPDATE holds SET status='posted' WHERE id=?", (hid,))
        return post(db, *h)

@app.post("/v1/entries/{eid}/reverse")
def reverse(eid: int, x_api_key: str = Header()):
    auth(x_api_key)
    with tx() as db:
        e = db.execute("SELECT src,dst,amount FROM entries WHERE id=?", (eid,)).fetchone()
        if not e or e[0] == "bank" or db.execute("SELECT 1 FROM reversed WHERE entry=?", (eid,)).fetchone():
            raise HTTPException(409, "Cannot reverse")
        if balance(db, e[1]) < e[2]:
            raise HTTPException(409, "Insufficient funds")
        db.execute("INSERT INTO reversed VALUES(?)", (eid,))
        return post(db, e[1], e[0], e[2])

@app.get("/v1/reconcile")
def reconcile(x_api_key: str = Header()):
    auth(x_api_key)
    with tx() as db:
        net = db.execute("SELECT COALESCE(SUM(delta),0) FROM lines").fetchone()[0]
    chain = verify(x_api_key)
    return {"balanced": net == 0, "chain": chain, "healthy": net == 0 and chain["ok"]}

@app.get("/v1/policies/search")
def search(q: str):
    """TF-IDF style retrieval with citations (the R in RAG)."""
    docs = {k: Counter(re.findall(r"\w+", v)) for k, v in POLICIES.items()}
    def score(d):
        return sum(d[w] * math.log(1 + len(docs) / sum(w in x for x in docs.values()))
                   for w in re.findall(r"\w+", q.lower()) if d[w])
    hits = sorted(((score(d), k) for k, d in docs.items()), reverse=True)
    return [{"cite": k, "text": POLICIES[k]} for s, k in hits if s > 0]

@app.post("/v1/receipts/ela")
def ela(file: UploadFile, x_api_key: str = Header()):
    """Error level analysis: a screening signal, not proof of fraud."""
    auth(x_api_key)
    try:
        img = Image.open(file.file).convert("RGB")
    except Exception:
        raise HTTPException(422, "Not a readable image")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    diff = ImageChops.difference(img, Image.open(buf)).convert("L")
    hist = diff.histogram()
    mean = sum(i * n for i, n in enumerate(hist)) / sum(hist)
    return {"mean_error": round(mean, 2), "max_error": diff.getextrema()[1]}
