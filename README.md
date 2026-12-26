# quanta ledger
Double-entry payment ledger with idempotent transfers, SHA-256 hash chain, approval holds, reversals, reconciliation, policy retrieval and receipt error level analysis.

```mermaid
flowchart LR
  C[Client] --> A[FastAPI] --> L{Over limit?}
  L -- yes --> H[Hold] --> P
  L -- no --> P[(Ledger + outbox)]
```

Run: `LEDGER_KEY=secret docker compose up --build`, then open `/docs`.

Trade-offs: SQLite serialises writers, which is simple and safe but limits throughput. The hash chain has no external anchor, so someone who can rewrite every row can rebuild it.

Not built yet: PostgreSQL, Kafka relay, CNN model, vector database, LLM agents. The web demo is a browser simulation.
