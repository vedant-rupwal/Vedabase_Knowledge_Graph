# Storage budget and ingestion gate

`storage_manager.py budget` measures active non-Git project storage, local disk
free space and the configured warning/critical thresholds. New source crawl,
direct ingestion and task-result imports call the same gate before writing.
At the critical threshold, the policy blocks new ingestion; cleanup,
verification and report generation remain available.

Current measured state:

- active project storage: 3.851 GiB
- warning threshold: 8 GiB
- critical threshold: 12 GiB
- free disk: approximately 127.0 GiB
- gate: `normal`, ingestion allowed

The report is written to `reports/storage_budget.json`. The gate is
deterministic and policy-driven; it does not delete data or silently change
provider behavior.
