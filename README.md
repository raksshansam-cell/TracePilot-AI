# TracePilot AI — LLM Observability, Evaluation & Performance Monitoring System

TracePilot AI is an independent, full-stack LLMOps platform that instruments AI applications and LangGraph workflows to provide end-to-end visibility into model calls, nested agent spans, token usage, estimated costs, deterministic evaluation scores, provider failures, and latency percentiles.

> **Independence & Attribution Notice**  
> TracePilot AI is an independent application built from scratch with its own backend, storage, evaluation lab, and React dashboard. It uses the official **Langfuse Python SDK** (`langfuse`) and Langfuse's supported public APIs for real trace ingestion, prompt management, and evaluation scoring, and does **not** copy Langfuse's frontend or enterprise source code.  
> The local self-hosted `docker-compose.yml` is adapted from the official Langfuse v4.106.0 Docker Compose configuration (Copyright (c) 2023-2026 ClickHouse, Inc., MIT Expat License).

---

## Problem Statement

Production LLM applications fail silently in ways traditional APM tools miss:
- Nested multi-step agent workflows (classification, retrieval, tool calls, generation, validation) lack parent-child span correlation across async boundaries.
- Provider rate limits (HTTP 429), timeouts, retries, and fallbacks obscure which model actually served the response and at what latency.
- Token accounting and cost estimation often double-count reasoning/cached tokens or fabricate missing values.
- Telemetry export can drop traces during collector outages unless backed by a durable local queue and explicit readback verification.

TracePilot AI solves these with real OpenTelemetry + Langfuse SDK instrumentation, a SQLite durable telemetry queue, bounded provider execution, deterministic evaluation benchmarks, and an interactive analytics dashboard.

---

## Architecture

```mermaid
flowchart LR
  UI["React + Vite Dashboard (127.0.0.1:5173)"] --> API["FastAPI Backend (127.0.0.1:8000)"]
  API --> WF["LangGraph Workflows (A, B, C)"]
  WF --> PROV["Provider Manager (Groq & Gemini)"]
  API --> EVAL["Evaluation Lab (20 Synthetic Tasks)"]
  API --> TRACE["Tracing Engine (Langfuse SDK + OTel)"]
  TRACE --> SQLITE["SQLite (Traces, Queue, Prompts, Evals, Alerts)"]
  TRACE -->|OTLP / HTTP + Readback Verify| LFWEB["Langfuse Web (127.0.0.1:3000)"]
  LFWEB --> PG["PostgreSQL 17"]
  LFWEB --> CH["ClickHouse 26.3"]
  LFWEB --> REDIS["Redis 7"]
  LFWEB --> MINIO["MinIO (127.0.0.1:9095)"]
  LFWORK["Langfuse Worker (127.0.0.1:3030)"] --> CH
  LFWORK --> PG
  LFWORK --> REDIS
  LFWORK --> MINIO
```

---

## Main Features

1. **Distributed Tracing Engine**: Official `langfuse` Python SDK + OpenTelemetry `contextvars` propagation across async LangGraph nodes (`chain`, `agent`, `retriever`, `tool`, `generation`, `evaluator`, `retry`, `fallback`).
2. **Telemetry Delivery & Reliability**: Bounded batching (`flush_at=20`, `flush_interval=2.0s`), SQLite durable telemetry queue with exponential backoff, idempotency keys, explicit shutdown flush, and real Langfuse API readback verification (`pending` -> `exported` -> `confirmed_in_langfuse` / `failed_delivery`).
3. **AI Provider Management**: Live Groq (`openai/gpt-oss-20b`) and Gemini (`gemini-3.5-flash-lite`) integrations with `Retry-After` support, exponential backoff with jitter, bounded retries, request timeouts, truncation detection, automatic fallback, and sanitized error responses.
4. **Token & Cost Monitoring**: Tracks input, output, total, reasoning, and cached tokens without double-counting; configurable pricing registry with explicit cost-estimate labeling and `unknown` handling when data is missing.
5. **Three Real LangGraph `StateGraph` Workflows**:
   - **Workflow A (`support_agent`)**: Ticket classification -> policy retrieval -> grounded generation -> evidence validation.
   - **Workflow B (`research_agent`)**: Question analysis -> KB retrieval -> cited generation -> coverage evaluation.
   - **Workflow C (`ops_analysis_agent`)**: Ops data retrieval -> deterministic calculator tool -> executive summary -> numerical validation.
6. **Performance Analytics**: Sample-size-aware P50/P95/P99 end-to-end latency, separate model-only latency, throughput, error/retry/fallback rates, and multi-dimensional filters.
7. **Prompt Management**: Create and version prompts via Langfuse Prompt APIs with explicit `langfuse_synced` vs `local_only` labeling and side-by-side version comparison.
8. **Evaluation Lab**: 20 original synthetic tasks across 5 categories with deterministic evaluators (classification accuracy, normalized/citation match, JSON schema validity, numerical tolerance, appropriate abstention), optional LLM-as-a-judge, Langfuse score ingestion, and Groq vs Gemini comparison.
9. **Alert Center**: Configurable rules for error rate, P95 latency, retry rate, token budget, cost budget, and telemetry delivery outages.
10. **9-View React Dashboard**: Overview, AI Workspace, Trace Explorer (hierarchical spans + waterfall), Performance Analytics, Token & Cost Analytics, Prompt Management, Evaluation Lab, Alert Center, and History & Settings.

---

## Observability Data Flow & Instrumentation Approach

1. Every workflow or evaluation request opens a root trace via `TelemetryManager.start_trace()`, generating a 32-hex Langfuse trace ID and binding `ContextVar` state for async-safe parent-child correlation.
2. Each LangGraph node opens a child observation (`start_observation()`), nesting `generation`, `retry`, and `fallback` observations under the active node.
3. Privacy policies are applied before export: metadata-only mode is enabled by default, API keys/Bearer tokens/auth headers are redacted, and payloads are bounded.
4. On completion, the SDK flushes spans and enqueues a verification record in SQLite `telemetry_queue`. The background worker (or manual `/api/traces/{id}/verify`) queries Langfuse's trace readback API (`client.api.trace.get(trace_id)`) before marking a trace `confirmed_in_langfuse`.

---

## Infrastructure Dependencies

- **Python 3.11+** with `uv`
- **Node.js 20+** with `npm`
- **Docker Desktop** with Docker Compose (for self-hosted Langfuse v4.106.0: `langfuse-web`, `langfuse-worker`, `postgres:17`, `clickhouse-server:26.3.62.3`, `redis:7`, `minio`)

All published ports are bound strictly to `127.0.0.1`:
- Frontend: `http://127.0.0.1:5173`
- Backend API: `http://127.0.0.1:8000`
- Langfuse Web UI & API: `http://127.0.0.1:3000`
- Langfuse Worker: `http://127.0.0.1:3030`
- MinIO API / Console: `127.0.0.1:9095` / `127.0.0.1:9096`

---

## Windows Git Bash Installation & Startup Commands

```bash
# 1. Navigate to workspace
cd /c/Users/ASUS/GitHub-Projects/TracePilot-AI

# 2. Install Python dependencies
uv sync

# 3. Generate local .env with random secrets (never committed)
uv run python scripts/generate_local_env.py

# 4. Start self-hosted Langfuse infrastructure
docker compose up -d

# 5. Install frontend dependencies
cd frontend && npm.cmd install && cd ..

# 6. Start FastAPI backend (Terminal 1)
uv run uvicorn backend.app:app --host 127.0.0.1 --port 8000 --reload

# 7. Start React frontend (Terminal 2)
cd frontend && npm.cmd run dev
```

### Configuration

- **Langfuse**: Local Docker Compose auto-initializes org `tracepilot-org`, project `TracePilot AI`, and keys matching `.env` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL=http://127.0.0.1:3000`). To connect to an existing Langfuse instance instead, set those three variables in `.env`.
- **AI Providers**: Add `GROQ_API_KEY` and/or `GEMINI_API_KEY` in `.env`, then enable **External AI Provider Consent** in the dashboard **History & Settings** tab (or set `TRACEPILOT_EXTERNAL_AI_CONSENT=true`).

---

## Security & Privacy

- Localhost-only binding (`127.0.0.1`) across backend, frontend, and Docker services.
- Backend-enforced `external_ai_consent` and `external_langfuse_consent` gates.
- Metadata-only tracing enabled by default (`TRACEPILOT_METADATA_ONLY_TRACING=true`).
- Automatic redaction of `Authorization: Bearer ...`, `sk-lf-*`, `pk-lf-*`, `gsk_*`, `AIza*`, and sensitive dictionary keys.
- Parameterized SQLite queries throughout `backend/storage.py`.
- Langfuse secret keys are never exposed to the React frontend.

---

## Known Limitations

- Live Groq/Gemini inference and provider comparison benchmarks require user-supplied `GROQ_API_KEY` and `GEMINI_API_KEY` and explicit external AI consent.
- Self-hosted Langfuse requires ~2-3 GB of available Docker RAM for ClickHouse, PostgreSQL, Redis, MinIO, Web, and Worker containers.
- Analytics percentiles (`P50`, `P95`, `P99`) are labeled directional when sample sizes are small (`n < 10`).
- Pricing estimates use verified public rates for `openai/gpt-oss-20b` (\$0.17/\$0.36 per 1M tokens) and `gemini-3.5-flash-lite` paid tier (\$0.30/\$2.50 per 1M tokens); custom models added without verification are marked as illustrative estimates.

---

## Measured Live Benchmark Results (20-Task Synthetic Suite)

| Metric | Groq (`openai/gpt-oss-20b`) | Gemini (`gemini-3.5-flash-lite`) |
| --- | --- | --- |
| Tasks Completed | 20 / 20 | 20 / 20 |
| Overall Pass Rate | 85.0% (17 / 20) | 100.0% (20 / 20) |
| Support Classification | 100.0% | 100.0% |
| Evidence-Grounded QA | 25.0% (`QA-01`, `QA-02`, `QA-04` failed) | 100.0% |
| Numerical Reasoning | 100.0% | 100.0% |
| Structured JSON Extraction | 100.0% | 100.0% |
| Missing-Evidence Abstention | 100.0% | 100.0% |
| Average Latency | 4,119.84 ms | 5,464.56 ms |
| Total Tokens | 5,036 | 1,529 |
| Estimated Cost (USD) | \$0.001312 | \$0.001084 |
