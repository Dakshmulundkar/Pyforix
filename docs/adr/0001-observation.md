# 0001 · Prove observation before storage

Use CPython sys.settrace for direct frame access and runpy inside a child. Keep synchronous JSONL temporary as allowed by §19. It avoids a writer thread and exposes each observation independently for tests, at the cost of callback latency, no recovery contract and no indexed replay. Replace the sink in Phase 2. Omit source text, exception messages, raw arguments and output from trace data. Source versioning belongs with durable storage. Defer monitoring until frame association and performance are measured.
