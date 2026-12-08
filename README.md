# DecisionMind AI

**An evidence-grounded Agentic Decision Intelligence Platform**

DecisionMind AI helps users work through questions and decisions. A user describes a task in normal language. The application understands the request, asks for important missing details, plans the work, uses available specialist capabilities, retrieves relevant evidence, checks claims where supported, and presents a result that can be saved and reviewed.

> **Project scope:** This repository documents **Main Phase 1** only. Main Phase 2 is a separate future development phase. This document does not claim that the complete long-term product is finished or certified for production use.

## Contents

1. [Project overview](#1-project-overview)
2. [Main Phase 1 scope and features](#2-main-phase-1-scope-and-features)
3. [Technology stack](#3-technology-stack)
4. [Architecture](#4-architecture)
5. [Project structure](#5-project-structure)
6. [Requirements and prerequisites](#6-requirements-and-prerequisites)
7. [Run the application on Windows](#7-run-the-application-on-windows)
8. [Application URLs](#8-application-urls)
9. [How to use the application](#9-how-to-use-the-application)
10. [API overview](#10-api-overview)
11. [Testing](#11-testing)
12. [Security and configuration](#12-security-and-configuration)
13. [Known limitations](#13-known-limitations)
14. [Main Phase 2](#14-main-phase-2)
15. [Project information](#15-project-information)

---

## 1. Project overview

Some questions need more than a short chatbot response. They may require research, documents, calculations, multiple areas of expertise, and checks before a conclusion can be trusted.

DecisionMind AI is designed to bring those steps into one application.

### How it works

1. **Understand the request:** identify intent, domain, and task complexity.
2. **Find missing details:** ask clarification questions when essential information is missing.
3. **Plan the work:** identify the capabilities needed for the task.
4. **Execute the workflow:** coordinate available specialist tasks in the required order.
5. **Retrieve information:** use relevant user-provided documents and configured public sources.
6. **Check the result:** review claims, evidence, and calculations where supported.
7. **Present an answer:** combine the available results into one response.
8. **Save the work:** retain tasks and results so users can return to them.

The workflow adapts to the request. A simple question receives a direct answer. A complex task may require specialist agents, evidence checks, and a structured result.

Sources, calculations, agent contributions, and verification statuses are shown only when supported by actual application data.

---

## 2. Main Phase 1 scope and features

Main Phase 1 establishes the core platform:

- Authentication and protected access.
- Natural-language intent, domain, and complexity analysis.
- Clarification and task planning.
- Meta-Agent planning and capability-aware routing.
- Agent Factory and Agent Capability Registry.
- Dependency-aware LangGraph workflow execution.
- Specialist, Verification, and Critic task handling.
- One bounded round of targeted re-analysis.
- PDF, DOCX, TXT, MD, CSV, and XLSX processing.
- PDF page-level provenance and citations.
- Public webpage ingestion and configured public research.
- Bounded GitHub repository import with commit and file provenance.
- BGE-M3 embeddings, Qdrant retrieval, and optional cross-encoder reranking.
- Deterministic CSV/XLSX calculations with row references.
- Unsupported and conflicting claim handling.
- PostgreSQL-backed tasks, workflow runs, events, evidence, and results.
- History, Knowledge Base, Settings, profile, and product tour.
- Three.js orbital visualization with reduced-motion and WebGL fallback support.

Feature availability may depend on local configuration, external services, and the input provided.

---

## 3. Technology stack

| Area | Technologies |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS |
| Frontend state and routing | React Router, TanStack Query, Zustand |
| UI and animation | Motion, Lucide React, Three.js |
| Backend | Python 3.12+, FastAPI, Pydantic v2 |
| Database layer | SQLAlchemy 2, Alembic, psycopg |
| Python dependency management | `uv` |
| Agent orchestration | LangGraph, Meta-Agent, Router Agent, Agent Factory, Agent Capability Registry |
| Local model runtime | Ollama |
| Vector database | Qdrant |
| Embeddings | BGE-M3 |
| Optional reranking | Local cross-encoder reranking |
| Relational database | PostgreSQL 17 |
| Infrastructure | Docker Compose |

The configured local chat model is `qwen3:4b`. The embedding model is `bge-m3`.

---

## 4. Architecture

[DecisionMindAI.pdf](https://github.com/user-attachments/files/36017710/DecisionMindAI.pdf)
<img width="2752" height="1536" alt="architecture" src="https://github.com/user-attachments/assets/87a1e4d6-26c2-45c0-b923-e205447a82c1" />


At a high level:

- **React frontend:** provides the user interface.
- **FastAPI backend:** handles API requests, authentication, task processing, and workflow execution.
- **Agent workflow layer:** plans and coordinates available specialist capabilities.
- **Retrieval layer:** searches relevant evidence using embeddings and Qdrant.
- **PostgreSQL:** stores application records and workflow information.
- **Local file storage:** retains uploaded files and processed artifacts.
- **Ollama:** provides local model inference where configured.

This is a high-level explanation. Add the final architecture diagram and detailed design when ready.

---

## 5. Project structure

```text
DecisionMindAI/
├── backend/
│   ├── app/
│   │   ├── api/v1/routes/     API route modules
│   │   ├── core/              Configuration and application exceptions
│   │   ├── db/                Database setup and sessions
│   │   ├── models/            Database models
│   │   ├── schemas/           API request and response schemas
│   │   ├── services/          Agents, RAG, documents, and workflows
│   │   └── storage/           File-storage implementation
│   ├── migrations/            Alembic database migrations
│   ├── tests/                 Backend tests
│   ├── pyproject.toml         Python dependencies and test settings
│   └── uv.lock                Locked Python dependencies
├── frontend/
│   ├── src/
│   │   ├── api/               Frontend API clients
│   │   ├── components/        UI and Three.js components
│   │   ├── features/          Feature logic and state
│   │   ├── layouts/           Application layouts
│   │   ├── pages/             Application pages
│   │   ├── routes/            Route guards and routing
│   │   └── test/              Frontend tests
│   ├── package.json           Frontend scripts and dependencies
│   └── package-lock.json      Locked frontend dependencies
├── docs/
│   ├── architecture/          Architecture documentation
│   ├── development/           Setup and development guides
│   └── reference/             Original project reference materials
├── compose.yaml               Docker Compose services
├── .env.example               Environment-variable template
└── README.md                  Project documentation
```

Individual files and subfolders may change as development continues.

---

## 6. Requirements and prerequisites

### Official project requirements

`[ADD OFFICIAL PROJECT REQUIREMENTS HERE]`

### Software for local development

| Software | Why it is needed |
|---|---|
| Windows 11 | Development operating system |
| Git | Clone and manage the repository |
| Visual Studio Code | Open and edit the project |
| Node.js 24 LTS and npm | Install and run the frontend |
| Python 3.12 | Run the backend |
| `uv` | Manage Python dependencies and commands |
| Docker Desktop with WSL2 | Run PostgreSQL and Qdrant containers |
| Ollama | Run local AI models |

Configured Ollama models:

- `qwen3:4b` — local chat generation.
- `bge-m3` — text embeddings.

---

## 7. Run the application on Windows

This guide uses **Windows 11, PowerShell, VS Code, Docker Desktop, and Ollama**.

The local development setup runs the frontend and backend in separate terminals. PostgreSQL and Qdrant run in Docker.

### Before starting

1. Install the software listed above.
2. Start Docker Desktop and wait until it is running.
3. Install Ollama.
4. Open the `DecisionMindAI` repository folder in VS Code.

The **project root** is the folder containing `compose.yaml`, `backend`, and `frontend`.

In the commands below, replace `<PROJECT_ROOT>` with the full path to that folder. For example: `C:\Projects\DecisionMindAI`.

### Step 1 — Create the local environment file

**Terminal:** PowerShell  
**Location:** Project root — the folder containing `.env.example`

```powershell
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
}
```

Open `.env` in VS Code. Review the settings and provide local values for required credentials, PostgreSQL, Qdrant, Ollama, and the JWT secret.

Do not share `.env` or commit it to Git. The checked-in `.env.example` should contain placeholders, not real credentials.

### Step 2 — Start PostgreSQL and Qdrant

**Terminal:** PowerShell  
**Location:** Project root

```powershell
docker compose config --quiet
docker compose up -d postgres qdrant
docker compose ps
```

The checked-in Compose configuration maps PostgreSQL to `127.0.0.1:5433` and Qdrant to `http://127.0.0.1:6333`.

Make sure the PostgreSQL credentials in `.env` match the Compose configuration.

### Step 3 — Check Ollama and install the models

**Terminal:** PowerShell  
**Location:** Any folder

```powershell
ollama --version
ollama list
ollama pull qwen3:4b
ollama pull bge-m3
```

Ollama may already be running in the background on Windows. If it is not running, start it with:

```powershell
ollama serve
```

Keep Ollama available while using features that depend on local model inference or embeddings.

### Step 4 — Install backend dependencies

**Terminal:** PowerShell — Backend  
**Location:** `<PROJECT_ROOT>\backend`

```powershell
Set-Location "<PROJECT_ROOT>\backend"
uv sync --python 3.12
```

### Step 5 — Apply database migrations

**Terminal:** PowerShell — Backend  
**Location:** `<PROJECT_ROOT>\backend`

```powershell
uv run alembic upgrade head
```

This applies the available database migrations. If it fails, check that PostgreSQL is running and the database connection settings are correct.

### Step 6 — Install frontend dependencies

**Terminal:** PowerShell — Frontend  
**Location:** `<PROJECT_ROOT>\frontend`

```powershell
Set-Location "<PROJECT_ROOT>\frontend"
npm ci
```

### Step 7 — Start the backend

**Terminal:** PowerShell — Backend  
**Location:** `<PROJECT_ROOT>\backend`

```powershell
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Keep this terminal open. The backend is available at `http://127.0.0.1:8000`.

### Step 8 — Start the frontend

**Terminal:** PowerShell — Frontend  
**Location:** `<PROJECT_ROOT>\frontend`

```powershell
npm run dev
```

Keep this terminal open. Vite is configured to use port `5173`.

### Step 9 — Open the application

Open a browser and visit:

**<http://localhost:5173>**

### Terminals and services that should remain running

| Service | Where it runs |
|---|---|
| PostgreSQL | Docker container |
| Qdrant | Docker container |
| Ollama | Local Ollama service |
| Backend | VS Code backend terminal |
| Frontend | VS Code frontend terminal |

Do not close the backend or frontend terminals while using the application.

### Optional — Run the application using Docker Compose

**Terminal:** PowerShell  
**Location:** Project root

```powershell
docker compose up --build -d postgres qdrant backend frontend
docker compose ps
```

Stop the Compose services with:

```powershell
docker compose down
```

This preserves named volumes. Do not use `docker compose down -v` unless you intentionally want to delete persistent Docker volume data.

Use either the local backend/frontend process setup or the Dockerized application setup. Do not start both versions on the same ports at the same time.

### Common setup problems

| Problem | What to check |
|---|---|
| A port is already in use | Check ports 5173, 8000, 5433, and 6333. Stop the process using the required port. |
| Wrong Python version | Use Python 3.12 and run `uv sync --python 3.12` from `backend`. |
| Frontend dependency issue | Use Node.js 24 LTS and run `npm ci` from `frontend`. |
| Database connection fails | Check Docker service status and PostgreSQL values in `.env`. |
| Ollama is unavailable | Check that Ollama is running and the required models are installed. |
| Qdrant is unavailable | Check the Qdrant container and configured local URL. |
| Frontend cannot reach backend | Check `VITE_API_BASE_URL`, expected to be `http://localhost:8000/api/v1`, and the configured CORS origins. |

---

## 8. Application URLs

| Service | Local address |
|---|---|
| Frontend | `http://localhost:5173` |
| Backend | `http://127.0.0.1:8000` |
| API health | `http://127.0.0.1:8000/api/v1/health` |
| Infrastructure health | `http://127.0.0.1:8000/api/v1/health/infrastructure` |
| Swagger API documentation | `http://127.0.0.1:8000/docs` |
| ReDoc | `http://127.0.0.1:8000/redoc` |
| PostgreSQL | `127.0.0.1:5433` |
| Qdrant API | `http://127.0.0.1:6333` |

If the frontend does not open, check its terminal. If the page opens but API requests fail, check the backend terminal and API configuration.

---

## 9. How to use the application

1. Open the frontend and register or log in.
2. Create a new task.
3. Describe your question or decision in normal language.
4. Attach relevant files or add a public source when needed.
5. Answer essential clarification questions.
6. Skip optional questions when that option is available.
7. Review the task understanding and confirm when asked.
8. Allow the workflow to execute.
9. Read the final answer.
10. Open Evidence Explorer to inspect available sources, passages, page references, and claim status.
11. Use History to reopen saved tasks and results.
12. Use Knowledge Base to manage uploaded documents.

The result format depends on the task. A simple question should not be forced into a long decision report.

---

## 10. API overview

The backend API uses the `/api/v1` prefix.

| API area | Main route group or purpose |
|---|---|
| Health | `/health`, `/health/infrastructure` |
| Authentication | `/auth/register`, `/auth/login`, `/auth/me`, `/auth/refresh`, `/auth/logout`, password reset routes |
| Tasks | `/intelligence/tasks` and related planning and clarification routes |
| Evidence and research | `/intelligence/retrieval`, `/intelligence/research`, document indexing, and dataset analysis |
| Workflows | `/workflows/runs` and related run, task, event, and resume routes |
| Agent Factory | `/agent-factory/capabilities` and related configuration and validation routes |
| Decisions | `/decisions` and related decision understanding and submission routes |
| Results | Decision result, evidence, and action-plan routes |
| Knowledge Base | `/knowledge-documents` and related processing, download, attachment, and deletion routes |

For exact request and response details, open Swagger at `http://127.0.0.1:8000/docs` while the backend is running.

Protected endpoints require authentication and apply ownership checks.

---

## 11. Testing

Run commands from the correct folder. Integration tests must use a separate disposable test database, not the normal development database.

### Backend tests

**Terminal:** PowerShell  
**Location:** `<PROJECT_ROOT>\backend`

```powershell
Set-Location "<PROJECT_ROOT>\backend"
uv run pytest
```

Previously recorded result: **257 passed, 6 skipped**.

### Frontend tests

**Terminal:** PowerShell  
**Location:** `<PROJECT_ROOT>\frontend`

```powershell
Set-Location "<PROJECT_ROOT>\frontend"
npm test
```

Previously recorded result: **69 tests passed across 16 test files**.

### Frontend production build

**Terminal:** PowerShell  
**Location:** `<PROJECT_ROOT>\frontend`

```powershell
npm run build
```

The previously recorded build passed with an existing Rollup large-chunk warning.

### PostgreSQL integration test

Use a disposable PostgreSQL database only.

**Terminal:** PowerShell  
**Location:** `<PROJECT_ROOT>\backend`

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://<user>:<password>@127.0.0.1:55432/<disposable_database>"
uv run pytest tests/test_workflow_postgres_integration.py -q
Remove-Item Env:TEST_DATABASE_URL
```

Previously recorded result: **1 passed**.

### Live RAG integration tests

Start Ollama, Qdrant, and the required local models first.

**Terminal:** PowerShell  
**Location:** `<PROJECT_ROOT>\backend`

```powershell
uv run pytest tests/test_intelligence_live.py -q
```

Previously recorded result: **2 passed**.

These are historical acceptance results. Run the commands on the current machine to verify the current code and environment. Browser acceptance is separate from automated tests.

---

## 12. Security and environment settings

- Keep credentials and secrets in the local `.env` file.
- Never commit `.env`, passwords, JWT secrets, private uploads, database files, or local storage.
- Use `.env.example` as a template only.
- Protected tasks and workflow resources apply ownership checks.
- Qdrant retrieval is filtered by owner and attached document IDs.
- Knowledge Base deletion is intended to remove matching database records and document vectors.
- Public research is separate from private Knowledge Base document contents.

Environment settings cover authentication, CORS and cookies, PostgreSQL, Qdrant, file storage, Ollama, reranking, and public research. Check `.env.example` for the variable names used by this repository.

---

## 13. Known limitations

- Public research depends on internet access and provider configuration.
- Verification quality depends on the quality and quantity of available evidence.
- Model interpretation is not the same as an independently verified fact.
- GitHub import is bounded and does not claim to analyse every file in every repository.
- Private or unavailable external sources cannot be treated as successfully ingested.
- Browser acceptance should be repeated after major application or infrastructure changes.
- This README is not a production-readiness certification.
- YouTube integration is outside the scope of this audit and is not documented as a verified capability.

---

## 14. Main Phase 2

**Main Phase 2 is a separate future development phase. It is not claimed as completed or implemented in this Main Phase 1 repository documentation.**

Add Phase 2 goals, requirements, architecture, and features here only after they are finalized and implemented. Planned work must not be presented as an existing feature.

---

## 15. Project information

**Project name:** DecisionMind AI  
**Documented scope:** Main Phase 1

### Author and academic details

`[ADD AUTHOR NAME(S), INSTITUTION, DEPARTMENT, SUPERVISOR, AND ACADEMIC YEAR HERE]`

### License

No software license is currently declared in the repository. Add a license only after the project owner has selected the appropriate terms.

---

**End of Main Phase 1 documentation.**
