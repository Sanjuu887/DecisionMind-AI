# Analysis and Verification

## Deterministic dataset analysis

`POST /api/v1/intelligence/documents/{document_id}/analysis` reads an owner-owned
CSV or XLSX original and returns:

- row and column counts
- detected numeric/text columns
- missing-value counts
- duplicate-row counts
- descriptive statistics
- category distributions
- per-category aggregates for numeric columns, when a text category has at most
  20 distinct values
- Pearson correlations for numeric columns
- data-quality warnings

Original datasets are never modified. XLSX sheets are processed independently.
Grouped summaries report counts, means, minima and maxima without copying raw
rows into the result. They describe the uploaded data and do not establish that
a category represents an alternative unless the uploaded columns say so. The
API does not claim a recommendation.

## Registered capabilities

The default capability registry includes real or bounded implementations for:

- `local_llm_reasoning`
- `evidence_retrieval`
- `dataset_analysis`
- `risk_identification`
- `alternative_comparison`
- `contradiction_detection`
- `verification`

The local reasoning handler fails clearly when Ollama or the selected model is
unavailable. Evidence retrieval and dataset analysis execute owner-scoped
operations through attached documents and real BGE-M3/Qdrant or deterministic
Python processing. Risk, comparison, contradiction and verification handlers
remain bounded and inspect supplied workflow context or prerequisite outputs.
The registry marks their status accurately; no handler fabricates external
research or successful dataset results.

## Verification contract

Agent outputs must distinguish claims, supporting evidence, source references,
method, assumptions, limitations and unresolved issues. Verification uses only
authorized retrieved excerpts and deterministic dataset summaries to check
evidence references, objective/constraint coverage and textual contradictions.
Coverage is deliberately conservative; shared generic words or reasoning-model
claims alone are not evidence. A failed or incomplete check keeps synthesis at
`PARTIAL` and prevents a recommendation. Verification never guarantees
correctness.

Evidence excerpts retrieved by multiple specialists are deduplicated by
document/chunk reference during synthesis. Explicitly unverified constraints
are recorded as risks and uncertainties rather than silently treated as
assumptions or satisfied requirements.

## Tests

```powershell
Set-Location backend
uv run pytest -q tests/test_intelligence.py
uv run pytest -q
```

Focused tests cover deterministic CSV/XLSX quality calculations, category-level
numeric summaries, Ollama connection failure, invalid research URLs, duplicate
research-source removal, dependency ordering for risk and verification
specialists, conservative coverage checks, evidence deduplication, and partial
synthesis when a constraint is unverified.

Live verification includes a persisted dynamic team containing evidence,
dataset, local LLM, risk and independent-verification agents. The live workflow
completed with real evidence retrieval, deterministic CSV analysis, Qwen3
structured output and verifier output. Browser reload restored the completed
run and timeline. Temporary accounts, documents, datasets and workflows were
deleted after verification.
