# General Task Conversations

General tasks use the existing owner-scoped `general_tasks` record for prompts,
clarifications, conversation messages, and results. Migration
`0010_general_task_conversations` adds a JSON conversation field; it does not
create a second conversation or question model.

## Lifecycle

`GET /api/v1/intelligence/tasks/{task_id}` returns the conversation revision,
messages, follow-up questions, and prior result snapshots. Questions have stable
task-scoped identifiers and `PENDING`, `ANSWERED`, or `SKIPPED` status. Each
answer or skip reassesses the task and advances the revision. Mutations require
the current `expected_revision`; stale requests receive HTTP 409.

The task intent records user-stated information limits as `UNKNOWN`,
`NOT_DECIDED`, or `CANNOT_PROVIDE`, separately from whether the information is
`REQUIRED` or `OPTIONAL`. Explicitly undecided or unavailable information is
not asked again; it is carried into the analysis as a limitation rather than an
invented value. Before execution begins, previously answered or skipped
questions can be reviewed and answers edited. Editing replaces the current
answer in task context, while navigating between questions does not change
their saved or skipped states.

Available actions:

- `POST /api/v1/intelligence/tasks/{task_id}/questions/{question_id}/answer`
- `POST /api/v1/intelligence/tasks/{task_id}/questions/{question_id}/skip`
- `POST /api/v1/intelligence/tasks/{task_id}/questions/skip-optional`
- `POST /api/v1/intelligence/tasks/{task_id}/reassess`
- `POST /api/v1/intelligence/tasks/{task_id}/messages`

Optional questions can be skipped individually or together. Planning also
records unanswered optional questions as skipped. An essential dataset request
cannot be skipped or answered with text; attach a ready dataset using
`PUT /api/v1/intelligence/tasks/{task_id}/documents`. Continuing a completed
task preserves its previous result before reassessing the follow-up.

Every task and mutation is filtered by the authenticated owner. The frontend
keeps the initial prompt and subsequent messages visible after reload, and
workflow activity is read from persisted execution events.

## Setup and focused tests

Apply the migration before using the updated backend:

```powershell
Set-Location backend
uv run alembic upgrade head
uv run pytest -q tests/test_workflow_api.py tests/test_migrations.py
```
