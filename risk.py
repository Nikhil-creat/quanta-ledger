"""Deterministic risk signals with policy citations. AI only explains them."""
def signals(c, src, dst, amount, limit):
    out = []
    if amount > limit:
        out.append({"cite": "LIMIT-1", "detail": "Amount is above the approval limit"})
    since = "(extract(epoch from now())*1000000)::bigint - %s"
    n = c.execute(f"SELECT count(*) FROM entries WHERE src=%s AND at > {since}", (src, 3_600_000_000)).fetchone()[0]
    if n >= 5:
        out.append({"cite": "VEL-1", "detail": f"{n} outgoing transfers in the last hour"})
    loop = c.execute(f"""WITH RECURSIVE reach(a, depth) AS (
        SELECT %s::text, 0
        UNION SELECT e.dst, r.depth+1 FROM reach r JOIN entries e ON e.src=r.a
        WHERE r.depth < 4 AND e.at > {since})
        SELECT 1 FROM reach WHERE a=%s LIMIT 1""", (dst, 86_400_000_000, src)).fetchone()
    if loop:
        out.append({"cite": "LOOP-1", "detail": "Money can flow from the receiver back to the sender"})
    return out
