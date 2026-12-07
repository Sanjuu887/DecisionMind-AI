# Technical Report Support

## Abstract
DecisionMind AI is a local-first evidence-grounded decision support platform combining dynamic specialist agents, LangGraph workflow orchestration, PostgreSQL persistence, Qdrant retrieval, BGE-M3 embeddings, Ollama/Qwen3 inference and a local cross-encoder reranker. It produces versioned decision results and editable action plans while preserving owner isolation and distinguishing evidence, assumptions and limitations.

## Methodology
The system validates structured agent teams, executes dependency-aware capability tasks, persists evidence and events, retrieves owner-scoped document chunks, performs deterministic dataset analysis, applies bounded reranking and synthesizes a structured result only after a completed or partial workflow.

## Verified evidence
Use only test totals and live observations from the final verification report. Do not add invented accuracy metrics or benchmark comparisons.

## Limitations
- External research uses OpenAlex by default; broader Tavily search is optional.
- Ollama and reranker availability can affect live execution.
- A result is not a guarantee of correctness.
- Human approval and reported-outcome tracking are persisted review controls; they do not execute actions or prove that a decision succeeded.
- Synthesis remains conservative and deterministic: absent approved evidence references or sufficient independent verification, it does not produce a recommendation.
