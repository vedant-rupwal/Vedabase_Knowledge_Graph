# Hugging Face CPU inference deployment

The isolated Space package is in hf-space/. It contains a Dockerfile, llama.cpp service, configurable GGUF model selection and no canonical corpus. Model weights are downloaded at runtime inside the Space.

## Current eligibility result

The authenticated account is vedantrupwal with isPro=false. Hugging Face's current Spaces documentation states that a new Docker or Gradio Space running on compute requires a paid plan, even though CPU Basic has no hourly charge. A private duplication attempt returned HTTP 403 before any subscription or billing action. The existing vedantrupwal/Ask-The-Pandit Space was inspected and left running unchanged.

## Deployment when eligibility is available

From this directory, create the requested private Space without placing any secret in the repository:

```powershell
hf repos create vedantrupwal/vedabase-kg-inference --type space --space-sdk docker --flavor cpu-basic --private
hf spaces secrets add vedantrupwal/vedabase-kg-inference --secrets INFERENCE_API_KEY=<one-time-generated-value>
Push-Location hf-space
hf upload vedantrupwal/vedabase-kg-inference . --repo-type space --exclude "**/__pycache__/**"
Pop-Location
```

Set MODEL_REPO_ID, MODEL_FILENAME, MODEL_CONTEXT_WINDOW=4096, MODEL_THREADS=2 and MAX_CONCURRENT_REQUESTS=1 as non-secret Space variables. Set HF_TOKEN only when a gated alternative model requires it.

Verify the Space in this order:

```powershell
hf spaces info vedantrupwal/vedabase-kg-inference --expand runtime --format json
hf spaces logs vedantrupwal/vedabase-kg-inference --tail 200
```

Then use an authenticated HTTP client against /health, /v1/models and /v1/chat/completions. The first request downloads the selected GGUF into the Space container; a restart reuses it if the container filesystem still has it, otherwise the deterministic startup path downloads the same pinned filename again. No paid volume is configured.

## Local graph configuration

After the Space is running, configure the local process without putting the secret in source control:

```powershell
$env:HF_SPACE_URL = "https://vedantrupwal-vedabase-kg-inference.hf.space"
$env:HF_SPACE_API_KEY = "<same-space-secret>"
$env:HF_SPACE_REMOTE_PROCESSING_AUTHORIZED = "true"
$env:HF_SPACE_ZERO_COST_CONFIRMED = "true"
$env:HF_SPACE_MAX_AUTHORIZED_USD = "0"
python pipeline.py hf-space-status
python pipeline.py hf-space-semantic --sample-size 100 --batch-size 1 --allow-remote-corpus
```

The adapter caches each batch by passage IDs, source hashes, model and prompt version, records usage/rate-limit headers, and writes only candidate files. Accepted assertions still require the existing ontology validation and review ledger. If the Space is unavailable, deterministic processing continues; Groq remains reserved for complex or ambiguous cases.

Do not set the remote authorization variable until the rights/provider scope for canonical text is confirmed.
