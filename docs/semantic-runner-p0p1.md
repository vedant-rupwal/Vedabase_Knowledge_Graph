# P0-P1 semantic runner

`semantic_runner.py` is the only production controller for the Phase 5B
semantic task ledger. It does not create a corpus, source database, registry,
or graph. The frozen source adapter remains read-only and all model output is
candidate-only until the existing review lifecycle accepts it.

## Safe inspection

```powershell
python semantic_runner.py status
python semantic_runner.py verify
```

`verify` checks the frozen-source fingerprint, SQLite read-only mode, duplicate
task identities, and completed-result validation without compiling or publishing
the graph.

## Bounded model benchmark

Remote providers require explicit owner authorization because selected canonical
source text leaves the repository. After authorization and provider setup:

```powershell
python semantic_runner.py benchmark --provider codex --limit 10 --allow-remote
python semantic_runner.py benchmark --provider groq --limit 10 --batch-size 10 --allow-remote
python semantic_runner.py benchmark --provider local --limit 10 --batch-size 10
```

The benchmark is read-only. It records request sizes, token estimates or usage,
retries, evidence validation, exact reconstruction, and candidate counts in
`reports/semantic_runner_benchmark.json`.

The Codex adapter automatically prefers the per-user npm `codex.cmd` on Windows,
runs a read-only non-interactive health check, and passes a strict JSON Schema
requiring `results`, task identity, `candidate_only=true`, `extraction`, and all
eight extraction arrays. Response diagnostics retain only keys, counts, byte
lengths and hashes. The contract-regression sequence is recorded in
`reports/semantic_runner_contract_regression.json`.

Provider reliability is handled by one shared circuit breaker per run. Codex
subprocess failures retain only bounded diagnostics (exit status, elapsed time,
stderr length/hash, sanitized explicit error lines, failure class and retry-after
when supplied). Authentication and usage-limit failures pause scheduling;
recoverable rate-limit, timeout, network and transient subprocess failures use
bounded exponential backoff with jitter and honor retry-after values. Deferred
tasks are released without being marked completed. The controller halves worker
concurrency after provider trouble and increases it only after sustained
successful plans. A paused run can be resumed from its checkpoint without
reprocessing validated rows.

For a reliability benchmark, use explicit bounds and keep the benchmark
read-only:

```powershell
python semantic_runner.py benchmark --provider codex --limit 500 --batch-size 10 `
  --workers 8 --min-workers 1 --max-workers 8 --allow-remote `
  --timeout 900 --max-retries 2 --circuit-failure-threshold 5 --circuit-cooldown 30
```

The report separates attempted, validated, failed, deferred and unattempted
passages. It does not treat exit code 1 by itself as authentication or quota
evidence, and it never writes graph or candidate artifacts during `benchmark`.
Per-request elapsed milliseconds are retained as bounded telemetry alongside
the aggregate wall-clock and throughput values.

## Production-style bounded run

Stop other task writers first, compare the selected model/prompt against the
review set, then run a bounded batch:

```powershell
python semantic_runner.py run --provider codex --workers 4 --batch-size 10 `
  --limit 100 --allow-remote --confirm-exclusive --confirm-compatible
```

The controller claims only bounded work, uses chapter-aware token scheduling,
retries each invalid passage independently, persists each valid result through
the fenced Phase 5B transaction, and releases failed work back to `pending`.

Resume an interrupted invocation without reprocessing completed tasks:

```powershell
python semantic_runner.py resume --allow-remote `
  --confirm-exclusive --confirm-compatible
```

Do not use `--recover-expired` until the historical claimed tasks have been
reconciled. `--until-complete` remains gated and never performs graph
compilation or promotion.

## Provider configuration

- `codex`: uses the installed Codex CLI in an ephemeral read-only directory.
- `groq`: uses the existing OpenAI-compatible Groq configuration and
  `GROQ_API_KEY` without writing the credential to reports.
- `openai` / `openai-compatible`: uses `KG_LLM_BASE_URL`, `KG_LLM_API_KEY`, or
  `OPENAI_API_KEY`.
- `local`: uses an Ollama endpoint or a llama.cpp OpenAI-compatible endpoint;
  model weights remain outside this repository. The default Ollama check targets
  `http://127.0.0.1:11434` and `qwen3:4b`; it fails before scheduling if the
  endpoint or requested model is unavailable.

Each run fingerprints provider, model, prompt, schema, ontology, context policy,
token budgets, and provider capabilities in
`reports/semantic_runner_config.json`.
