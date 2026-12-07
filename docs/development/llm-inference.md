# Local LLM and Ollama Inference

## Provider status

Ollama is the only local inference provider implemented in this batch. Ollama
availability is checked through `GET /api/v1/intelligence/status`. When Ollama
is unavailable or the configured model is missing, workflow tasks that request
`local_llm_reasoning` report `NOT_CONFIGURED` or a safe failure. The system does
not silently use a paid provider or fabricate successful model output.

## Installation

Install Ollama on Windows from the official Ollama distribution. Verify a local
server:

```powershell
ollama serve
curl.exe http://localhost:11434/api/tags
```

Pull a resource-appropriate model. Qwen3 4B quantized is a candidate:

```powershell
ollama pull qwen3:4b
```

Pull the embedding model selected for Qdrant:

```powershell
ollama pull bge-m3
```

## Configuration

Set these variables in `.env`:

```text
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3:4b
OLLAMA_EMBEDDING_MODEL=bge-m3
OLLAMA_TEMPERATURE=0.2
OLLAMA_TIMEOUT_SECONDS=120
OLLAMA_MAX_TOKENS=2048
OLLAMA_MAX_CONCURRENCY=1
```

Compose forwards Ollama through `host.docker.internal:11434` by default.
Local Python processes use `127.0.0.1:11434` by default.

## Resource policy

- A single shared inference service and bounded semaphore limit concurrent work.
- The default concurrency is one.
- Ollama GPU/CPU offloading remains Ollama's responsibility.
- No separate model is loaded per agent.
- Structured inference uses Pydantic validation and Ollama JSON format where supported.
- Prompt text is not intentionally logged.

## Verification record

Live Ollama verification passed for `qwen3:4b` and `bge-m3`:

- Ollama server: `http://localhost:11434`
- Qwen3 generation returned valid JSON with `think=false`.
- BGE-M3 live embedding length: `1024`.
- Pydantic structured output validation passed.
- Ollama model availability and timeout/failure handling remain covered.
- Default concurrency is one shared inference semaphore.
- Docker backend access to Ollama was verified through `host.docker.internal:11434`.
- One live Docker workflow completed Qwen3 generation in approximately 38 seconds.
- Ollama JSON generation used `think=false` to avoid Qwen3 thinking text in structured `response`.

The reranker runtime uses CPU currently; it does not load the Qwen or
BGE-M3 model itself and is independent of Ollama inference concurrency.

## API

- `GET /api/v1/intelligence/status`
- `POST /api/v1/intelligence/decisions/{decision_id}/plan`
