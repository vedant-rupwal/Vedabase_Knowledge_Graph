---
title: Vedabase KG Inference
emoji: 🕉️
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
startup_duration_timeout: 1h
short_description: Authenticated llama.cpp KG extraction
---

# Vedabase KG Inference

This private Docker Space is an isolated CPU inference service for the Gauḍīya
Vaiṣṇava knowledge graph. It uses llama.cpp with a configurable GGUF model and
exposes a small authenticated OpenAI-compatible surface:

- `GET /health` (non-sensitive service status)
- `GET /v1/models` (Bearer authentication required)
- `POST /v1/chat/completions` (Bearer authentication required)

The default model is downloaded directly into the running Space container on
first use:

```text
Qwen/Qwen2.5-3B-Instruct-GGUF
qwen2.5-3b-instruct-q4_k_m.gguf
```

No canonical scripture corpus is included. The knowledge-graph repository
retains source evidence, entity resolution, ontology checks and promotion
decisions locally. Model responses are candidates only.

## Space secrets

Configure `INFERENCE_API_KEY` as a Space secret before enabling requests. Set
`HF_TOKEN` only when selecting a gated/private alternative model. Never commit
either value. Non-sensitive model configuration is supplied as Space variables:

```text
MODEL_REPO_ID=Qwen/Qwen2.5-3B-Instruct-GGUF
MODEL_FILENAME=qwen2.5-3b-instruct-q4_k_m.gguf
MODEL_CONTEXT_WINDOW=4096
MODEL_THREADS=2
MAX_CONCURRENT_REQUESTS=1
```

Alternative instruction-tuned GGUF repositories can be benchmarked by changing
`MODEL_REPO_ID`, `MODEL_FILENAME` and optionally `MODEL_REVISION`.

## Request example

```http
POST /v1/chat/completions
Authorization: Bearer <INFERENCE_API_KEY>
Content-Type: application/json

{
  "model": "Qwen/Qwen2.5-3B-Instruct-GGUF:qwen2.5-3b-instruct-q4_k_m.gguf",
  "messages": [
    {"role": "system", "content": "Return JSON only."},
    {"role": "user", "content": "Extract explicit relationships from this text."}
  ],
  "max_tokens": 512,
  "temperature": 0,
  "response_format": {"type": "json_object"}
}
```

The service supports JSON-schema constrained generation through llama.cpp
grammar construction. It intentionally starts with one concurrent request on
CPU Basic to keep memory and latency measurable.
