# Changelog

## V1.5 — working tree / unreleased

- Added an opt-in bounded Agent task path with action/observation steps, seven owner-scoped read-only tools, validated arguments, time/step/planner-call limits and rule-based fallback. Ordinary chat keeps its prior path.
- Added optional heuristic Advanced RAG and structural splitting; both are **off by default**. Existing chunks are not silently rebuilt. These mechanisms are not neural reranking or guaranteed semantic validation.
- Added owner-scoped, content-free monitoring events and a monitoring UI. Usage remains unknown when not provided/collected; conversation and tool history may still contain document excerpts.
- Added synthetic dev/test retrieval fixtures, ablations and an offline benchmark. In one recorded local test-set run, legacy vs advanced Recall@4 was 1.000 vs 0.976, while unanswerable empty results were 4/12 vs 6/12. This does not measure answer accuracy or establish a general improvement; no generation TTFT was measured. See [evaluation](docs/v1.5-evaluation.md).
- Documentation describes model-call limits, data handling and deployment boundaries. This entry does not assert a release, deployment or fresh test pass.

## 1.3.0

- Public landing page and responsive workspace, temporary guest accounts and server-side quotas.
- Independent embedding endpoint and credentials, single-step function calling, retrieval reranking and duplicate suppression.
- CI, TLS gateway example, deployment guide and end-to-end browser coverage.

## 1.2.0

Document management, batch ingestion, previews, deduplication, retry and retrieval lab.

## 1.1.0

Ollama, hybrid retrieval, source inspection, stop and regenerate.
