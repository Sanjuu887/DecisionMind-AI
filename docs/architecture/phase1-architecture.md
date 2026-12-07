# Phase 1 Architecture

## High-level architecture

```mermaid
flowchart LR
  Browser[React Decision Workspace] --> API[FastAPI API]
  API --> Auth[Authentication and CSRF]
  API --> PG[(PostgreSQL)]
  API --> KB[Knowledge Base Storage]
  KB --> Extract[Extraction and Chunking]
  Extract --> Embed[BGE-M3 via Ollama]
  Embed --> Qdrant[(Qdrant)]
  API --> Graph[LangGraph Workflow]
  API --> Planner[Local Meta-Agent Planner]
  Planner --> Factory[Dynamic Agent Factory]
  Graph --> Factory
  Graph --> Registry[Capability Registry]
  Graph --> Ollama[(Ollama / Qwen3)]
  Graph --> Reranker[Local Cross-Encoder]
  Graph --> Synth[Decision Synthesis]
  Synth --> PG
  Synth --> Review[Human Review and Outcome]
  Review --> PG
```

## Decision to final output

```mermaid
flowchart TD
  Decision[Confirmed Decision] --> Workflow[Completed or Partial Workflow]
  Workflow --> Tasks[Agent Tasks and Outputs]
  Tasks --> Verify[Criticism and Verification]
  Verify --> Gate{Evidence and verification sufficient?}
  Gate -->|No| Partial[Partial or Blocked Result]
  Gate -->|Yes| Result[Evidence-supported Result]
  Partial --> Version[Versioned Persistence]
  Result --> Version
  Version --> Approval[Human Approval and Outcome]
  Version --> Action[Editable Action Plan]
```

## RAG

```mermaid
flowchart LR
  Upload[Document Upload] --> Extract[Text Extraction]
  Extract --> Chunk[Provenance Chunks]
  Chunk --> Embed[BGE-M3 Embeddings]
  Embed --> Store[Qdrant Points]
  Query[Decision Query] --> Embed
  Embed --> Retrieve[Owner-Filtered Retrieval]
  Retrieve --> Rerank[Cross-Encoder Reranking]
  Rerank --> Evidence[Traceable Evidence]
```
