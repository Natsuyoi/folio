# Folio · AI knowledge workspace

Folio combines document management, retrieval with inspectable sources, and streaming answers. The UI is primarily Chinese. [中文](README.md) · [Architecture and evaluation](docs/architecture.md) · [Deployment](docs/deploy.md) · [Changelog](CHANGELOG.md)

**V1.5 describes the current working tree, not a verified release or deployed service.** Advanced retrieval is off by default. Any online demo may run a different revision; do not enter sensitive information.

## Scope and limitations

- PDF with a text layer (no OCR), Markdown and TXT ingestion, indexing, citations, history and cancellation. Libraries and tools are scoped to the authenticated owner.
- The default path combines BM25 and vector retrieval with RRF and lightweight lexical/cosine reranking. Local hash vectors need no GPU but are not semantic embeddings.
- Ordinary chat retains the earlier single-planner path. Optional Agent task mode uses a bounded action/observation state machine and seven read-only tools: search, inventory, statistics, extractive summary, field extraction, comparison and report. A failed planner falls back to rules. Extraction is not semantic understanding; citations are not fact checking.
- Follow-up rewriting uses explicit heuristics for some references and numeric conditions, not general conversational understanding. Monitoring events are owner-scoped and omit prompt, completion, document text and keys; conversations and tool traces are separate and can contain those data. Missing token usage is unknown, not zero.

## Advanced retrieval and experiment

`ADVANCED_RAG=false` is the default in the template and Compose. Opt in only after evaluating your own data: rule-based rewriting, clause queries, lexical reranking, adjacent chunk windows, extractive compression, deduplication and coverage filtering are heuristics, not a neural reranker. Adjacent chunks are appended as separate, individually citable source fragments (up to K extra), without displacing the original ranked hits; this does not prove semantic citation correctness. Each `RAG_*` feature has a switch. `RAG_STRUCTURE_SPLIT=false` is also the default; changing it affects new parsing or explicit rebuilds, not existing chunks automatically.

The [V1.5 evaluation](docs/v1.5-evaluation.md) reports one offline local run on synthetic dev and test sets, each with 14 documents, 28 chunks and 60 questions (48 answerable, 12 unanswerable), using `local-hash-v1` and K=4. On test, legacy vs advanced Hit@4 was 1.000/1.000, Recall@4 1.000/0.976, MRR@4 0.990/0.979, NDCG@4 0.988/0.967, and unanswerable empty results 4/12 vs 6/12. Advanced retrieval missed some evidence; this is not proof of overall improvement. Empty retrieval is only a refusal proxy; exact-substring provenance is not semantic citation accuracy. This offline evaluation did not run a generation model; the report separately documents a single local-model HTTP SSE sample. Labels require independent review and one local latency run is not a production benchmark.

```sh
python -m pip install -r backend/requirements.txt
python scripts/benchmark_v15.py --output /tmp/folio-v15-results.json
python -m unittest discover -s backend/tests -v
```

The benchmark creates an isolated temporary SQLite database, not a production database. The older [identifier experiment](docs/retrieval.md) is a different benchmark.

## Run and protect data

Requires Docker Compose v2. Copy `.env.example` to `.env`, generate a unique strong `JWT_SECRET` with `python -c "import secrets; print(secrets.token_urlsafe(48))"`, and keep credentials out of Git. The template uses local hash embeddings; without a chat key it falls back to extracts.

```sh
docker compose up -d --build --wait
docker compose ps
```

Visit [localhost](http://127.0.0.1:8080) or [API docs](http://127.0.0.1:8080/api/docs). For public deployment use a fresh volume, TLS reverse proxy, external rate limits, restricted credentials and a provider-side spending cap; see [deployment](docs/deploy.md). An ephemeral Render demo can lose data and counters on restart or sleep. Back up SQLite consistently including WAL state; never reuse a private volume for a public demo.

Agent task defaults are at most 8 steps, 90 seconds and 3 planner calls, plus potentially one answer generation; settings are bounded by code. Other paths and optional comparison assistance have their own calls, and embeddings are separate. Per-turn quotas are not token or billing limits. Remote generation may receive questions, excerpts, tool results and necessary history; remote embeddings receive chunks and queries, including old material if re-embedding after a model change. Only process and send authorized data; isolate or disable parsing for untrusted uploads.

## Follow-up and résumé example

Ask “员工满三年享有多少天带薪年假？” then “那五年呢？” and check the cited source; the rule does not solve all follow-ups. Adapt this wording to your actual contribution:

> Built parts of a FastAPI/SQLite/Next.js document QA workspace, including bounded Agent tool orchestration, optional heuristic retrieval and source tracing; designed a synthetic offline retrieval benchmark and ablations. Observed evidence-recall regressions and left advanced retrieval opt-in rather than presenting retrieval hits as answer accuracy.

Do not claim deployment, production impact or test results you did not personally verify.
