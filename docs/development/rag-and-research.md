# RAG and Research Engine

## RAG pipeline

The implemented pipeline is:

```text
Document -> existing text extraction -> provenance chunks
-> Ollama BGE-M3 embedding -> Qdrant owner-filtered points
-> semantic retrieval -> relevance threshold -> evidence records
```

The existing Knowledge Base remains the source of original files and processed
artifacts. CSV/XLSX files remain in the deterministic structured-data path and
are not ordinary text chunks.

## Qdrant

The evidence collection is `decisionmind_evidence`. Qdrant points contain:

- owner ID
- document ID and filename
- stable SHA-256-based chunk ID
- chunk text
- source provenance

Retrieval filters owner and attached decision-document IDs together. Cross-user
documents cannot be returned. Deleting an owner document synchronizes removal
of matching Qdrant points.

## Embedding and reranking status

Embeddings use the configured Ollama `OLLAMA_EMBEDDING_MODEL`, default
`bge-m3`. Similarity filtering applies a bounded cosine relevance threshold.
Local reranking uses
`cross-encoder/ms-marco-MiniLM-L-6-v2` through `sentence-transformers`.
It runs locally on CPU in this environment and loads lazily. Initial model load was approximately 5.7 seconds after the CPU-only runtime
was warmed in the current verification environment; subsequent reranking
predictions completed in approximately 0.266 seconds for two candidates.
The reranker is optional when unavailable: vector-ranked candidates are
returned without fabricated reranking scores.

Configuration:

```text
RERANKER_MODEL=cross-encoder/ms-marco-MiniLM-L-6-v2
RERANKER_ENABLED=true
RERANKER_TOP_K=20
RERANKER_FINAL_LIMIT=8
```

Live BGE-M3/Qdrant verification passed for index, filtered retrieve,
source-reference return and document-delete synchronization.

## APIs

- `POST /api/v1/knowledge-documents/from-url`
- `POST /api/v1/intelligence/documents/{document_id}/index`
- `POST /api/v1/intelligence/retrieval`

URL imports accept public HTTP/HTTPS pages only. The server validates resolved
addresses and redirects, limits response size and content type, and stores the
retrieved text as an owner-scoped Knowledge Base document with its source URL
and retrieval metadata. URL imports are subject to the same indexing and
retrieval ownership checks as uploaded documents.

General-task evidence retrieval can use the task's attached documents and the
owner's indexed Knowledge Base documents. A document that is not indexed is
not treated as retrieved evidence and is reported as a limitation. Dataset
files remain in the deterministic analysis path.

## Research

External research is enabled by default:

```text
RESEARCH_ENABLED=true
RESEARCH_PROVIDER_URL=
TAVILY_API_KEY=
TAVILY_MONTHLY_CREDIT_LIMIT=1000
```

A scholarly search uses OpenAlex. When no custom provider or Tavily key is
configured, general research also falls back to OpenAlex and returns relevant
scholarly abstracts rather than silently reporting research as unavailable.
Set `RESEARCH_ENABLED=false` to disable external research. A general web search
can use Tavily when `TAVILY_API_KEY` is configured. Tavily's Basic Search depth
is fixed at one
credit per request, and the task workflow requests at most three results. The
free Tavily Researcher plan currently includes 1,000 credits per month. The
application reserves one credit against a shared, UTC-calendar-month budget
before every Tavily search and blocks searches at the configured cap; failed
requests also consume the local allowance conservatively. Tavily usage outside
this application is not included in the local counter, so use a dedicated
free-tier API key and do not enable paid overage if the project must remain
within that plan.

OpenAlex does not consume Tavily credits. An explicitly configured
`RESEARCH_PROVIDER_URL` overrides Tavily for general searches and must implement a JSON `GET` response with
`?q=<query>&limit=<limit>` and a `results` array. The provider may return title,
URL, snippet, source type, publication date and quality indicator. URLs are
validated as HTTP/HTTPS, and duplicate normalized URLs are removed.

Up to 500 characters of the user's task prompt are sent as a search query;
attached documents, private decision context, and Knowledge Base contents are
not sent to these public providers. Avoid putting sensitive personal
information in a prompt that may use public research.

Retrieved excerpts and source metadata are persisted with task results. A
source reference confirms that a source was retrieved, not that it semantically
proves every claim. The generated result discloses this limitation and exposes
the excerpts and URLs so users can inspect them. Provider outages, inaccessible
pages, disabled research, and missing indexed evidence are reported as
limitations rather than represented as completed research.
