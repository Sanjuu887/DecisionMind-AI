# API Reference

All application endpoints use `/api/v1` and require bearer authentication where noted.

| Area | Method | Endpoint | Purpose |
|---|---|---|---|
| Health | GET | `/health` | API health |
| Health | GET | `/health/infrastructure` | PostgreSQL/Qdrant health |
| Auth | POST | `/auth/register` | Create account |
| Auth | POST | `/auth/login` | Create access/refresh session |
| Auth | POST | `/auth/refresh` | Refresh access token |
| Decisions | POST/GET/PATCH | `/decisions` | Create/list/update decisions |
| Understanding | POST/GET/PATCH | `/decisions/{decision_id}/understanding` | Problem understanding and confirmation |
| Knowledge | POST/GET/DELETE | `/knowledge-documents` | Upload, inspect and delete documents |
| Documents | POST/DELETE | `/decisions/{decision_id}/documents` | Attach/detach documents |
| Agent Factory | POST | `/agent-factory/validate` | Validate dynamic team |
| Intelligence | POST | `/intelligence/decisions/{decision_id}/plan` | Plan a team from server-registered executable capabilities |
| Workflows | POST | `/workflows/decisions/{decision_id}/runs` | Start workflow |
| Workflows | GET | `/workflows/runs/{run_id}` | Retrieve workflow |
| Workflows | GET | `/workflows/runs/{run_id}/events` | Retrieve persisted events |
| Intelligence | GET | `/intelligence/status` | Ollama/model status |
| Intelligence | POST | `/intelligence/retrieval` | Retrieve owner-scoped evidence |
| Intelligence | POST | `/intelligence/documents/{document_id}/analysis` | Deterministic dataset analysis |
| Results | POST | `/decisions/{decision_id}/results?workflow_run_id={id}` | Generate versioned result |
| Results | GET | `/decisions/{decision_id}/results/latest` | Latest result |
| Results | GET | `/decisions/{decision_id}/results` | Result versions |
| Results | POST | `/decisions/results/{result_id}/regenerate` | Generate a new version |
| Results | PATCH | `/decisions/results/{result_id}/action-plan` | Edit persisted actions |
| Results | GET | `/decisions/results/{result_id}/evidence` | Referenced evidence |
| Results | PATCH | `/decisions/results/{result_id}/approval` | Persist human review state |
| Results | PATCH | `/decisions/results/{result_id}/outcome` | Record reported outcome |

Operational errors use the existing structured `{ error: { code, message, details, request_id } }` envelope.
