# quanta ledger
Double-entry payment ledger on PostgreSQL.

- Ordered row locks prevent double spending and deadlocks
- Database triggers keep history append-only and every entry balanced
- Idempotent transfers, SHA-256 hash chain, approval holds, reversals
- Transactional outbox with HMAC-signed webhooks
- User and admin API keys, health and Prometheus-format metrics
- Receipt error level analysis (screening only)

```mermaid
flowchart LR
  C[Client] --> A[FastAPI] --> P[(PostgreSQL ledger + outbox)] --> R[Relay] --> W[Webhook]
```

Run: put `DB_PASSWORD`, `LEDGER_KEY`, `ADMIN_KEY` in `.env` (use hex values), then `docker compose up -d --build`.

Trade-offs: a single chain head serialises appends, which keeps history linear but caps throughput. The chain has no external anchor.

The GitHub Pages demo is a browser simulation and does not call this API.

AI: Groq, Gemini and Claude fallback (read-only) and hold triage.

AI: Groq, Gemini and Claude fallback (read-only) and hold triage.
