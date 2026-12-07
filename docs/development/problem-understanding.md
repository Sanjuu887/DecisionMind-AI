# Problem Understanding and Information Discovery

## Scope and boundary

This module prepares a saved **draft** for later analysis. It clarifies the decision, records supplied context and provenance, identifies actionable information gaps, collects answers, and allows explicit user confirmation. It does not start an agent workflow or generate predictions, recommendations, research, or evidence.

Deterministic readiness checks remain authoritative. When local Ollama is
available, a semantic review also considers the actual problem and saved
context, suggests up to three material follow-up questions, and assesses
whether optional files would help. Semantic questions are optional, can be
skipped, are deduplicated against question history, and do not by themselves
block confirmation. If the local model is unavailable, the page reports that
only deterministic checks were available.

## Existing decision fields

The existing decision record remains the source of truth for problem statement, objective, context, and alternatives. Revision `0004_problem_understanding` adds optional constraints, resources, assumptions, assumption acknowledgement, known evidence, and a user-defined domain override to that record. All but the acknowledgement and override are JSON arrays of strings. Existing records receive empty arrays and remain intact.

System-detected field suggestions are shown as unaccepted proposals and are not
stored as decision facts until the user reviews and saves them. User-entered
assumptions are marked `USER_PROVIDED` until explicitly acknowledged, after
which their provenance is `USER_ACKNOWLEDGED_ASSUMPTION`. Every structured
field carries provenance and a short source description.

## Persistence

- `decision_understandings` stores the current derived representation, readiness, confirmation timestamp, and optimistic version for one decision.
- `understanding_revisions` stores a full context/gap/question snapshot for each change.
- `information_gaps` stores stable gap keys, impact, explanation, recommended resolution, and open/resolved/deferred state.
- `follow_up_questions` stores one question per gap key, its response type, priority, required state, and answer status.
- `follow_up_answers` stores the current answer for a question. Revision snapshots preserve the answer history.

All child records cascade from their owning decision. Every API lookup starts from a decision scoped to the authenticated user. State-changing requests include `expected_version`; stale versions return 409 rather than silently overwriting newer context. Repeated submission of the same answer is idempotent.

## Gap and question rules

Rules only create a gap when the available text makes it relevant:

| Condition | Severity | Blocks readiness |
| --- | --- | --- |
| Objective absent | HIGH | Yes |
| No explicit decision and fewer than two saved alternatives | CRITICAL | Yes |
| Comparison language with fewer than two alternatives | HIGH | Yes |
| Limits mentioned but no constraints recorded | HIGH | Yes |
| Resource/capacity language but no resources recorded | MEDIUM | No |
| No context supplied | MEDIUM | No |
| Healthcare/finance domain with no supplied evidence | MEDIUM | No |
| A vague phrase from the small configured phrase list | MEDIUM | No |
| A positive and negative constraint share material terms | CRITICAL | Yes |
| Assumptions supplied without acknowledgement | MEDIUM | No |

The detector is intentionally explainable and limited; it does not prove that the input is complete or that a detected contradiction is genuine. Questions are generated from detected gaps, sorted by severity, and capped at three pending questions. One stable question key per gap prevents duplicate questions. Optional questions can be skipped and remain documented as deferred. Required questions cannot be skipped.

Supported answer types are `SHORT_TEXT`, `LONG_TEXT`, `NUMBER`, `DATE`, `SINGLE_CHOICE`, `MULTIPLE_CHOICE`, and `BOOLEAN`. The API validates the answer against the question’s declared type and options. After an answer or context edit, the decision is reassessed and a new revision is recorded.

## Readiness

- `BLOCKED`: at least one unresolved critical gap exists.
- `NEEDS_INFORMATION`: a high-impact blocking gap remains.
- `READY_FOR_REVIEW`: no critical or blocking high-impact gaps remain.
- `CONFIRMED`: an authenticated user explicitly confirmed a ready review.

Medium/low gaps can remain as documented uncertainties. Confirmation is rejected unless readiness is `READY_FOR_REVIEW`; readiness does not mean a recommendation is correct. Any subsequent context change clears confirmation and requires a new review. No confidence percentage is generated.

## API

All routes require authentication and are nested under `/api/v1/decisions/{decision_id}/understanding`:

- `POST ""` — initialize once, or return the existing understanding.
- `GET ""` — retrieve structured fields, gaps, questions, and readiness.
- `GET /gaps` — list unresolved/deferred gaps.
- `GET /questions` — list currently pending questions.
- `GET /readiness` — retrieve readiness and blocking gap keys.
- `PATCH /context` — edit decision context with `expected_version`.
- `POST /reassess` — rerun deterministic rules with `expected_version`.
- `POST /questions/{question_id}/answer` — validate and save an answer.
- `POST /questions/{question_id}/skip` — defer an optional question.
- `POST /confirm` — explicitly confirm a ready review.

Pydantic v2 schemas validate all request and response data. OpenAPI is generated from the versioned FastAPI routes. User/owner IDs are never accepted as ownership inputs.

## Frontend

Open an existing draft and choose **Understand this decision**. The protected review page displays the problem, derived decision, objective, domain detection/override, context, constraints, resources, alternatives, assumptions, evidence, gaps, semantic questions, and attachment guidance. Users can edit context, review and save system-detected suggestions, answer or skip optional questions, continue without optional files, reassess, and explicitly confirm. Loading, retry, mutation errors, and blocked readiness are shown; no fake analysis progress or sample data is used.

## Migration and verification

The additive migration is `0004_problem_understanding`, after `0003_decisions`. Apply it with:

```powershell
docker compose exec backend uv run alembic upgrade head
```

Run backend and frontend tests from their respective directories:

```powershell
uv run pytest
npm test
npm run build
```

Live PostgreSQL coverage is marked `integration`. Set `TEST_DATABASE_URL` only in the test process and point it at a disposable/local test database; integration tests create uniquely named accounts and clean them up.

## Sub-phase 1.7.1 live acceptance evidence

Verified on 2026-12-04 against the existing Docker Compose PostgreSQL database:

- Docker Engine available; Compose configuration validated.
- PostgreSQL, Qdrant, backend, and frontend services running. PostgreSQL and Qdrant reported healthy.
- Existing named volumes `decisionmindai_postgres_data`, `decisionmindai_qdrant_data`, and `decisionmindai_backend_storage` remained present; no volume reset or prune was performed.
- Alembic revision was `0004_problem_understanding (head)`.
- `GET /api/v1/health` and `GET /api/v1/health/infrastructure` returned healthy, including PostgreSQL and Qdrant.
- Live integration command selected both PostgreSQL suites with `TEST_DATABASE_URL` configured in the Python test process and did not print the connection URL:

  ```powershell
  uv run python -c "import os, pytest; from app.core.config import Settings; settings=Settings(); os.environ['TEST_DATABASE_URL']=settings.sqlalchemy_database_url.render_as_string(hide_password=False); raise SystemExit(pytest.main(['-q','tests/test_understanding_postgres_integration.py','tests/test_decisions_postgres_integration.py','--tb=short']))"
  ```

- Live PostgreSQL result: **2 passed**. Tests verified saved structured fields and provenance after a fresh session, gaps/questions/answers, context update and revision history, reassessment, readiness, explicit confirmation after reload, and User B denial for understanding, gaps, questions, answers, context updates, reassessment, and confirmation. Existing decision CRUD integration also passed.
- Browser flow completed against the running frontend: register a temporary user, create a draft, log out and back in, open the saved draft from history, answer a required question, skip an optional question, edit context, reassess, review, confirm, and reload. The objective, context, and confirmed state persisted; there were no failed normal requests or console errors.
- Temporary browser and integration users were removed and verified absent. Their decision and understanding rows were removed through owner cascades. Existing database counts remained at one user and zero decisions.
- Full backend suite: `uv run pytest -q` — **41 passed, 4 skipped**. The four skips are the isolated PostgreSQL connectivity test and the two PostgreSQL integration suites plus Qdrant connectivity integration, each skipped because the full-suite command does not set `TEST_DATABASE_URL` or `TEST_QDRANT_URL`; the targeted PostgreSQL suites were run separately as above. One existing Starlette/httpx deprecation warning remains.
- Frontend suite: `npm test` — **16 passed**. Production build: `npm run build` — **passed**.

This evidence verifies the configured local PostgreSQL database and current Compose services; it is not a production-environment certification. The deterministic extraction and gap rules remain deliberately limited as described above.

## Future workflow boundary

Only a confirmed, ready understanding is suitable as input to a later orchestration phase. This module exposes no orchestration, agent, LLM, document-ingestion, RAG, research, or recommendation endpoint. A future local inference provider can be added behind a separate interface without changing these deterministic rules or provenance.
