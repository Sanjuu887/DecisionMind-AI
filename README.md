# DecisionMind AI
<<<<<<< HEAD

DecisionMind AI is a decision-support application. The monorepo contains a React frontend, FastAPI API, PostgreSQL and Qdrant development services, a local persistent file-storage foundation, and the original project reference documents. The current product scope includes authentication, owner-scoped decisions, deterministic problem understanding, the Documents & Knowledge Base foundation, a validated Agent Factory, and a bounded LangGraph orchestration foundation.

## Prerequisites

- Windows 11 and VS Code
- Git
- Node.js 24 LTS and npm
- Python 3.12
- uv
- Docker Desktop with WSL2 (for PostgreSQL, Qdrant, and `docker compose`)

See [docs/development/environment-setup.md](docs/development/environment-setup.md) for installation and troubleshooting details.

## Repository structure

```text
frontend/                 React + TypeScript + Vite application
backend/                  FastAPI application and tests
docs/reference/           Original project reference documents
docs/architecture/        Architecture documentation
docs/development/         Setup and development guides
docs/decisions/           Architecture decision records
scripts/                  Developer utility scripts
.github/                  GitHub and Copilot configuration
compose.yaml              Optional local Docker Compose services
```

## Configure and start infrastructure

Create a local environment file only if one does not already exist. Replace the sample PostgreSQL password with a strong local development password:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

`.env` is ignored by Git. Never commit it or put real credentials in `.env.example`.

Start the backend, PostgreSQL, and Qdrant:

```powershell
docker compose up --build -d postgres qdrant backend
docker compose ps
```

PostgreSQL and Qdrant data persist in named Docker volumes. Database/vector ports are bound to loopback only.

Apply the current Alembic migrations from the running backend container:

```powershell
docker compose exec backend uv run alembic upgrade head
```

See [docs/development/database-setup.md](docs/development/database-setup.md) for migrations, connectivity checks, and troubleshooting. Decision records and API behavior are documented in [docs/architecture/decision-management.md](docs/architecture/decision-management.md).

To stop the services without deleting persistent data:

```powershell
docker compose down
```

## Frontend

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open <http://localhost:5173>. To verify a production build:

```powershell
npm run build
```

## Backend

From the repository root:

```powershell
Set-Location backend
uv sync --python 3.12
uv run uvicorn app.main:app --reload
```

The API listens at <http://localhost:8000>. PostgreSQL is published at `127.0.0.1:5433` for locally run backend processes. Test the health endpoint at <http://localhost:8000/api/v1/health>:

```powershell
Invoke-RestMethod http://localhost:8000/api/v1/health
```

Expected JSON:

```json
{
  "status": "healthy",
  "service": "DecisionMind AI API"
}
```

Run backend tests with:

```powershell
uv run pytest
```

The infrastructure health endpoint at <http://localhost:8000/api/v1/health/infrastructure> reports the API, PostgreSQL, and Qdrant statuses. It returns HTTP 503 if either dependency is unavailable. Authenticated decision endpoints are under `/api/v1/decisions`; the frontend provides new-decision, decision-history, and decision-detail pages.

## Documents and Knowledge Base

The protected Knowledge Base route (`/knowledge-base`) accepts PDF, DOCX, TXT, MD, CSV, and XLSX files. Document text is extracted into bounded provenance-aware chunks; datasets receive bounded metadata summaries. Files and processed artifacts persist in the existing `backend_storage` volume, while document metadata and draft decision associations are stored in PostgreSQL. Use the existing `.env` setting `MAX_UPLOAD_FILE_SIZE_BYTES` to configure the upload bound. Apply the additive migration with `docker compose exec -T backend uv run alembic upgrade head`. See [docs/development/knowledge-base.md](docs/development/knowledge-base.md) for API, limits, and testing details.

Supported text documents can be indexed with local BGE-M3 embeddings in Qdrant. Retrieval filters by owner and decision attachments, then applies the configured local cross-encoder when available. CSV/XLSX data uses deterministic Python analysis. If Ollama, Qdrant, or the reranker is unavailable, the application reports the limitation instead of fabricating results.

New tasks can also import public webpage URLs, YouTube transcripts when the video exposes captions, and a bounded selection of text files from public GitHub repositories. YouTube transcript timestamps and GitHub file paths are retained as source provenance. GitHub imports are always identified as selected-file snapshots, not complete repository copies, and any omitted eligible files are reported. Private repositories, videos without available transcripts, and repositories whose tree exceeds the safe response limit cannot be imported. Source fetching validates public destinations and redirects. Public research is enabled by default with OpenAlex; broader Tavily search is optional.

## Persistent storage

Local backend runs use `FILE_STORAGE_ROOT` (default `./data`) with separate `original_uploads/` and `processed_artifacts/` directories. Compose uses a named `backend_storage` volume. See [docs/architecture/storage-architecture.md](docs/architecture/storage-architecture.md).

## Project scope

Sub-phases 1.1–1.6.1 establish the repository, storage, authentication, and owner-scoped decision management. Sub-phase 1.7 adds deterministic problem understanding, information-gap discovery, adaptive follow-up questions, review, and explicit readiness confirmation. Sub-phase 1.8 adds bounded file processing and owner-scoped document associations. See [docs/development/problem-understanding.md](docs/development/problem-understanding.md) and [docs/development/knowledge-base.md](docs/development/knowledge-base.md) for their scope and APIs.

Problem understanding uses transparent rules and user-provided data; it does not call an LLM or fabricate semantic analysis. The Agent Factory validates problem-specific specialist definitions and capability requests. LangGraph coordinates owner-scoped workflow tasks and capability handlers. The intelligence batch adds local inference, owner-scoped evidence retrieval and deterministic analysis. The final synthesis layer creates a versioned, evidence-grounded result and editable action plan without claiming action execution or guaranteed correctness.

## Local intelligence batch

Sub-phases 1.12–1.14 add an Ollama provider abstraction, a Qdrant evidence
retrieval service, an owner-scoped research provider interface, deterministic
CSV/XLSX analysis, dynamic capability handlers, criticism and verification
contracts. Ollama is optional; unavailable models produce clear
`NOT_CONFIGURED` or 503 states and never trigger paid inference or fabricated
success.

Configure local Ollama and zero-cost optional research in
[llm-inference.md](docs/development/llm-inference.md),
[rag-and-research.md](docs/development/rag-and-research.md), and
[analysis-and-verification.md](docs/development/analysis-and-verification.md).

## Dynamic Agent Factory

Authenticated configuration endpoints under `/api/v1/agent-factory` list and inspect registered capabilities and validate team specifications. The Meta-Agent can propose a decision-specific team using only enabled capabilities with implemented handlers; the server independently validates capability contracts, permissions, dependencies, and team limits. Professional roles are generated for the problem rather than selected from a hardcoded role catalogue. If local inference is unavailable, automatic planning returns an explicit unavailable response rather than a preset team. See [docs/development/agent-factory.md](docs/development/agent-factory.md) for request shapes, safety limits, permissions, and examples.

## LangGraph orchestration and Decision Workspace

Authenticated workflow APIs under `/api/v1/workflows` persist owner-scoped runs, per-agent tasks, and status events for draft decisions whose understanding is current and explicitly confirmed. LangGraph `Send` dispatches dependency-ready tasks with bounded concurrency; capability execution is restricted to server-registered handlers and validated contracts. The normal workflow action plans and starts a team automatically; manual JSON configuration and detailed capability metadata remain under advanced details. Workflow creation returns the persisted pending state while execution continues as a response background task. A WebSocket subscription streams persisted PostgreSQL events and resynchronizes state after reconnecting.

Professional roles remain decision-specific rather than selected from a fixed catalogue. Evidence-grounded synthesis persists versioned results and editable action plans; a recommendation is withheld unless there are approved source references and an independent verification output that confirms references, objective, constraints, and consistency. Insufficient results remain `PARTIAL` or `BLOCKED`. Trust is shown as qualitative evidence/data/reasoning/consistency labels, not a confidence percentage. Decision owners can review/approve results and record reported outcomes; these controls do not execute actions or guarantee correctness. See [docs/development/langgraph-orchestration.md](docs/development/langgraph-orchestration.md), [docs/development/intelligence-workspace.md](docs/development/intelligence-workspace.md), and [docs/architecture/phase1-architecture.md](docs/architecture/phase1-architecture.md).

General tasks use a conversation-first workspace with task-scoped follow-up questions, persisted user clarifications, previous-result preservation on continuation, and actual workflow activity. The question lifecycle and API revision contract are documented in [docs/development/general-task-conversations.md](docs/development/general-task-conversations.md).

## Backend conventions

The FastAPI foundation, Agent Factory, and LangGraph orchestration are documented in [docs/development/backend-architecture.md](docs/development/backend-architecture.md), [docs/development/agent-factory.md](docs/development/agent-factory.md), and [docs/development/langgraph-orchestration.md](docs/development/langgraph-orchestration.md). Backend setup and testing details are in [docs/development/database-setup.md](docs/development/database-setup.md).

Authentication is documented in [docs/architecture/authentication-architecture.md](docs/architecture/authentication-architecture.md) and [docs/development/authentication-setup.md](docs/development/authentication-setup.md). The frontend structure is documented in [docs/architecture/frontend-architecture.md](docs/architecture/frontend-architecture.md).
=======
### Multi-Agent Decision Intelligence Platform

**Status:** In Development

DecisionMind AI is an AI-powered decision-support platform designed to help users analyze complex problems, evaluate possible outcomes, and make informed decisions using multiple AI agents, Large Language Models (LLMs), Retrieval-Augmented Generation (RAG), Machine Learning, and simulation.

## Problem Statement

Complex decisions often require information retrieval, data analysis, prediction, comparison of alternatives, and verification. Performing these tasks manually can be time-consuming and may lead to incomplete or poorly supported decisions.

## Proposed Solution

DecisionMind AI aims to coordinate specialized AI agents that work together to understand a problem, retrieve relevant evidence, perform data analysis and predictions, evaluate possible scenarios, and generate recommendations supported by evidence and reasoning.

## Key Capabilities

- **Dynamic Multi-Agent Architecture:** Route tasks to appropriate agents using LangGraph, with an Agent Capability Registry and Meta-Agent.
- **Retrieval-Augmented Generation:** Retrieve relevant information using Qdrant, BGE-M3 embeddings, and cross-encoder reranking.
- **Prediction and Simulation:** Use XGBoost, PyTorch, What-if analysis, and Monte Carlo simulation to evaluate potential outcomes.
- **Verification and Trust:** Use Critic and Verification Agents, NLI-based entailment checking, and risk assessment to evaluate recommendations.
- **Decision Memory:** Maintain relevant decision history to support future analysis and recommendation recalibration.

## Proposed Workflow

1. User submits a problem and relevant data.
2. Router Agent analyzes the request and identifies the required capabilities.
3. Specialized agents perform relevant retrieval, analysis, prediction, or simulation tasks.
4. Verification components evaluate evidence and the consistency of the results.
5. The system synthesizes the findings into a recommendation with supporting reasoning.

## Technology Stack

| Component | Technology |
|---|---|
| Multi-agent orchestration | LangGraph |
| Language model | To be finalized |
| Retrieval and vector database | RAG, Qdrant |
| Embeddings and reranking | BGE-M3, cross-encoder |
| Machine Learning | XGBoost |
| Deep Learning | PyTorch |
| Simulation | Python, What-if analysis, Monte Carlo simulation |
| Verification | NLI-based entailment checking |

## Development Status

This project is under active development. The architecture, core capabilities, and implementation are being developed iteratively. Features will be documented as they are implemented and tested.

## Planned Development Roadmap

- [ ] Establish the core application architecture.
- [ ] Implement multi-agent routing and workflow orchestration.
- [ ] Integrate document retrieval and RAG.
- [ ] Add prediction and simulation capabilities.
- [ ] Implement verification and risk assessment.
- [ ] Integrate decision memory.
- [ ] Test the complete workflow and document evaluation results.

## Project Goal

To develop a structured, evidence-oriented AI decision-support system that combines retrieval, prediction, simulation, and verification rather than relying solely on a single LLM response.

---

**Note:** This repository represents an ongoing academic major project. Implementation status and evaluation results will be updated as development progresses.
>>>>>>> 383df3c91f1e1935abb6c571a9eff49f25bef502
