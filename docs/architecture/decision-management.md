# Decision Management

## Scope

Decision management supports manual creation and maintenance of user-owned decision records. It does not perform research, recommend an option, invoke agents or language models, or execute a workflow.

## Data model

`decisions` belongs to one `users` row through a cascading UUID foreign key. Its fields are:

- `title` and required `problem_statement`
- Optional `desired_outcome` and `context`
- `alternatives`, a JSON array of user-provided strings
- Optional `constraints`, `resources`, `assumptions`, and `known_evidence` arrays
- Optional free-text `domain_override`; assumptions require explicit acknowledgement
- `status`: `DRAFT` or `SUBMITTED` in this phase
- UTC `created_at`, `updated_at`, and optional `submitted_at`

An index on owner, status, and update time supports filtered history and summary reads. Additional statuses can be introduced with a later additive migration when their behavior is defined.

## API

All routes require a valid authenticated user:

- `POST /api/v1/decisions` creates a draft.
- `GET /api/v1/decisions` lists only the caller's records with text search, status filtering, stable sorting, and bounded pagination.
- `GET /api/v1/decisions/summary` returns persisted total/draft/submitted counts and up to five recent records for the dashboard.
- `GET /api/v1/decisions/{id}` returns an owned record.
- `PATCH /api/v1/decisions/{id}` edits a draft.
- `POST /api/v1/decisions/{id}/submit` submits a draft and records its submission time.
- `DELETE /api/v1/decisions/{id}` deletes a draft.

Owner IDs and status transitions are not accepted from create/update payloads. An inaccessible or nonexistent record returns the same 404 response. Submitted decisions are immutable and cannot be deleted. Invalid state changes return 409.

## Frontend

The protected workspace provides `/decisions/new`, `/decisions/history`, and `/decisions/:decisionId`. Drafts can be saved, resumed, edited, submitted, or deleted. Submitted records render as read-only. TanStack Query fetches lists and summary data; the dashboard labels unsupported AI/agent features as later-phase scope.

Drafts also link to `/decisions/:decisionId/understanding`, which prepares a transparent, user-reviewed context. Its persistence and readiness boundary are described in [problem understanding](../development/problem-understanding.md).

## Migration and tests

Revision `0003_decisions` follows `0002_auth_users_sessions`. It is additive and can be reverted with Alembic downgrade. Backend tests cover authentication, ownership isolation, CRUD transitions, validation, search/filter/pagination, summary results, and migration upgrade/downgrade. Frontend tests cover decision submission, read-only rendering, history, and dashboard data.
