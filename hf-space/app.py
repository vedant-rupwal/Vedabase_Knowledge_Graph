"""Private, authenticated llama.cpp inference service for the Vedabase KG.

The Space contains only the inference service.  It never receives the local
corpus automatically and it does not implement graph promotion or source
verification.  Callers must send an explicit authorization header and retain
all evidence/review decisions in the knowledge-graph repository.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


class Settings:
    model_repo_id = os.environ.get("MODEL_REPO_ID", "Qwen/Qwen2.5-3B-Instruct-GGUF")
    model_filename = os.environ.get("MODEL_FILENAME", "qwen2.5-3b-instruct-q4_k_m.gguf")
    model_revision = os.environ.get("MODEL_REVISION") or None
    model_id = os.environ.get(
        "MODEL_ID", f"{model_repo_id}:{model_filename.rsplit('/', 1)[-1]}"
    )
    model_dir = Path(os.environ.get("MODEL_DIR", "/data/models"))
    context_window = max(512, int(os.environ.get("MODEL_CONTEXT_WINDOW", "4096")))
    cpu_threads = max(1, int(os.environ.get("MODEL_THREADS", "2")))
    batch_threads = max(1, int(os.environ.get("MODEL_BATCH_THREADS", "2")))
    max_output_tokens = max(16, int(os.environ.get("MAX_OUTPUT_TOKENS", "768")))
    max_concurrent = max(1, int(os.environ.get("MAX_CONCURRENT_REQUESTS", "1")))
    hf_token = os.environ.get("HF_TOKEN")
    inference_api_key = os.environ.get("INFERENCE_API_KEY")


DEFAULT_EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "passage_id": {"type": "string"},
                    "relationships": {"type": "array", "items": {"type": "object"}},
                    "entities": {"type": "array", "items": {"type": "object"}},
                    "events": {"type": "array", "items": {"type": "object"}},
                },
                "required": ["passage_id", "relationships", "entities", "events"],
            },
        }
    },
    "required": ["results"],
}


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    messages: list[dict[str, Any]] = Field(min_length=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    top_p: float = Field(default=1.0, gt=0.0, le=1.0)
    max_tokens: int = Field(default=512, ge=1, le=8192)
    response_format: dict[str, Any] | None = None
    stream: bool = False
    seed: int | None = None


class ModelManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None
        self._model_path: str | None = None
        self._load_error: str | None = None
        self._load_started_at: float | None = None
        self._load_finished_at: float | None = None

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def load_error(self) -> str | None:
        return self._load_error

    @property
    def load_seconds(self) -> float | None:
        if self._load_started_at is None or self._load_finished_at is None:
            return None
        return round(self._load_finished_at - self._load_started_at, 3)

    def ensure_loaded(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            self._load_started_at = time.perf_counter()
            try:
                from huggingface_hub import hf_hub_download
                from llama_cpp import Llama

                Settings.model_dir.mkdir(parents=True, exist_ok=True)
                model_path = hf_hub_download(
                    repo_id=Settings.model_repo_id,
                    filename=Settings.model_filename,
                    revision=Settings.model_revision,
                    token=Settings.hf_token,
                    local_dir=str(Settings.model_dir),
                )
                self._model_path = str(model_path)
                self._model = Llama(
                    model_path=str(model_path),
                    n_ctx=Settings.context_window,
                    n_threads=Settings.cpu_threads,
                    n_threads_batch=Settings.batch_threads,
                    n_batch=256,
                    n_gpu_layers=0,
                    verbose=False,
                )
                self._load_error = None
                return self._model
            except Exception as exc:  # pragma: no cover - Space-only dependency path
                self._model = None
                self._load_error = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                self._load_finished_at = time.perf_counter()


manager = ModelManager()
inference_slots = threading.BoundedSemaphore(Settings.max_concurrent)
app = FastAPI(title="Vedabase KG Inference", version="hf-space-llama.cpp-v1")


def _rss_mb() -> float | None:
    try:
        import psutil
        return round(psutil.Process().memory_info().rss / (1024 * 1024), 2)
    except Exception:
        return None


def _require_auth(authorization: str | None) -> None:
    expected = Settings.inference_api_key
    if not expected:
        raise HTTPException(status_code=503, detail="inference authentication is not configured")
    supplied = authorization or ""
    if not supplied.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer authentication required")
    if not hmac.compare_digest(supplied[7:], expected):
        raise HTTPException(status_code=401, detail="invalid bearer token")


def _schema_for(requested: dict[str, Any] | None) -> dict[str, Any] | None:
    if not requested:
        return None
    kind = requested.get("type")
    if kind == "json_object":
        return DEFAULT_EXTRACTION_SCHEMA
    if kind == "json_schema":
        wrapper = requested.get("json_schema") or {}
        schema = wrapper.get("schema")
        if not isinstance(schema, dict):
            raise HTTPException(status_code=400, detail="json_schema.schema must be an object")
        return schema
    raise HTTPException(status_code=400, detail="response_format must be json_object or json_schema")


def _grammar_for(schema: dict[str, Any] | None) -> Any:
    if schema is None:
        return None
    try:
        from llama_cpp import LlamaGrammar
        return LlamaGrammar.from_json_schema(json.dumps(schema, ensure_ascii=False))
    except Exception as exc:  # pragma: no cover - Space-only dependency path
        raise HTTPException(
            status_code=503,
            detail=f"JSON-schema grammar is unavailable: {type(exc).__name__}",
        ) from exc


def _safe_error(exc: Exception) -> str:
    # Do not include model paths, request bodies or environment values in a
    # response.  The type is enough for a caller to correlate with Space logs.
    return f"{type(exc).__name__}: inference failed"


@app.get("/health")
def health() -> dict[str, Any]:
    """Return non-sensitive service and model-load status."""
    if manager.loaded:
        status = "ok"
    elif manager.load_error:
        status = "degraded"
    else:
        status = "starting"
    return {
        "status": status,
        "service": "vedabase-kg-inference",
        "model": Settings.model_id,
        "model_repo_id": Settings.model_repo_id,
        "model_filename": Settings.model_filename,
        "context_window": Settings.context_window,
        "cpu_threads": Settings.cpu_threads,
        "max_concurrent_requests": Settings.max_concurrent,
        "model_loaded": manager.loaded,
        "model_load_seconds": manager.load_seconds,
        "current_rss_mb": _rss_mb(),
        "auth_configured": bool(Settings.inference_api_key),
        "source_text_policy": "caller-controlled; no corpus is stored in the Space",
    }


@app.get("/v1/models")
def models(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """List the configured model using the OpenAI models response shape."""
    _require_auth(authorization)
    now = int(time.time())
    return {
        "object": "list",
        "data": [{
            "id": Settings.model_id,
            "object": "model",
            "created": now,
            "owned_by": "Qwen",
        }],
    }


@app.post("/v1/chat/completions")
def chat_completions(
    request: ChatCompletionRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """Generate an authenticated OpenAI-compatible llama.cpp completion."""
    _require_auth(authorization)
    if request.stream:
        raise HTTPException(status_code=400, detail="streaming is not enabled in the initial CPU service")
    if request.model and request.model not in {Settings.model_id, Settings.model_filename}:
        raise HTTPException(status_code=404, detail="requested model is not configured")
    if not inference_slots.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="inference concurrency limit reached")
    try:
        model = manager.ensure_loaded()
        schema = _schema_for(request.response_format)
        grammar = _grammar_for(schema)
        generation: dict[str, Any] = {
            "messages": request.messages,
            "temperature": request.temperature,
            "top_p": request.top_p,
            "max_tokens": min(request.max_tokens, Settings.max_output_tokens),
        }
        if request.seed is not None:
            generation["seed"] = request.seed
        if grammar is not None:
            generation["grammar"] = grammar
        result = model.create_chat_completion(**generation)
        if not isinstance(result, dict):
            raise RuntimeError("llama.cpp returned a non-object response")
        choices = result.get("choices") or []
        usage = result.get("usage") or {}
        return {
            "id": result.get("id") or f"chatcmpl-{uuid.uuid4().hex}",
            "object": "chat.completion",
            "created": int(result.get("created") or time.time()),
            "model": Settings.model_id,
            "choices": choices,
            "usage": {
                "prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
                "completion_tokens": int(usage.get("completion_tokens", 0) or 0),
                "total_tokens": int(usage.get("total_tokens", 0) or 0),
            },
            "system_fingerprint": "llama.cpp-cpu",
            "x_resource": {"rss_mb": _rss_mb()},
        }
    except HTTPException:
        raise
    except Exception as exc:  # pragma: no cover - Space-only dependency path
        raise HTTPException(status_code=500, detail=_safe_error(exc)) from exc
    finally:
        inference_slots.release()


if __name__ == "__main__":  # pragma: no cover - Space launches uvicorn
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=7860, workers=1)
