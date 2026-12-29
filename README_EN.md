# Folio · Knowledge workspace

Run `python scripts/benchmark.py retrieval.json` for a five-way offline retrieval comparison. The identifier filter improves top-1 hits from 19 to 26 on 28 synthetic queries. The improvement is specific to codes, not general semantic QA. [Experiment details](docs/retrieval.md)

**[Try the live demo ↗](https://folio-knowledge-demo.onrender.com)** · No sign-up required. Click **免登录体验** and try “员工满三年享有多少天带薪年假？” to inspect the cited source. The free instance may take a moment to wake up. Do not enter sensitive information.

[中文](README.md) · [MIT](LICENSE)

Chat with a personal document collection and follow numbered citations back to the source. The UI is in Chinese. Click **免登录体验** for an isolated guest library with nine synthetic documents. Try “Folio 如何检索文档？” and open a source. Guest tokens expire after eight hours.

![Folio](docs/home.png)

[Deploy a guest-only copy on Render](https://render.com/deploy?repo=https://github.com/Natsuyoi/folio). The single-container demo uses local hashing, read-only examples and ephemeral sessions. Set a restricted API key with a provider spending cap. Sleep and restarts reset both data and quotas. Use Compose below for persistence and uploads.

## Run

Copy `.env.example` to `.env`. Generate a unique JWT_SECRET with `python -c "import secrets;print(secrets.token_urlsafe(48))"`. Keep all credentials out of version control. Set OPENAI_BASE_URL (including /v1), OPENAI_CHAT_MODEL and OPENAI_API_KEY on the server for real generation. The template runs with local hashing and an extractive fallback without API credentials.

```sh
docker compose up -d --build --wait
docker compose ps
```

Visit http://127.0.0.1:8080 or /api/docs. Next.js and FastAPI share a single Nginx origin. SQLite FTS5 and sqlite-vec candidates are fused using reciprocal rank, reranked by lexical coverage and cosine, then deduplicated. A constrained tool selector can retrieve passages, list files or read counts. SSE streams output and tool events; citations and traces survive reloads.

Keep the default loopback binding behind a TLS reverse proxy. Use a fresh volume, an API spending limit and a restricted provider key for public demos. Remote inference sends questions, extracts and recent context to the configured provider. Never use private documents in a public demo. Use a single API worker. Do not remove the named data volume during upgrades.

Run `python -m unittest discover -s backend/tests -v` after installing backend/requirements.txt. See [deployment](docs/deploy.md) and [architecture](docs/architecture.md) for details.
