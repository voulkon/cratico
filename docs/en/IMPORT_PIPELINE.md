# Import Pipeline

This is the full path a `seed_quickstart` (or scheduled daily) import takes
through the worker. For quick-start steps see
[CONTRIBUTING.md](../../CONTRIBUTING.md#quick-start).

Dashed edges run only with `--full` (`seed_quickstart --full`); the flag named
in a node gates that step.

```mermaid
flowchart TD
    A["seed_quickstart<br/>pick day + apply flag profile"] --> B["ImportJobQueue<br/>global DAILY ImportJob"]
    B --> C["Fetch day from Diavgeia"]
    C --> D["Chunk payload in Redis<br/>~10 decisions per chunk"]
    D --> E["DecisionImporter<br/>decisions, organizations, units, signers, act types"]
    E --> F["DecisionPipelineOrchestrator<br/>one Celery task per decision"]
    F --> G["Entities, amounts,<br/>direct-assignment classification"]
    F --> H["Index decision<br/>Postgres FTS"]
    F -. "full · EXTRACT_THE_DOCS_FROM_PDFS" .-> I["Download PDF + extract text<br/>OCR + counterpart recovery"]
    F -. "full · HAVE_AFM_FETCH_JOB" .-> J["Queue GEMI/AFM lookups"]
    E --> K["ImportJob completes"]
    K -->|"60s countdown"| L["Post-import orchestrator"]
    L --> M{"Amount verification enabled?"}
    M -->|"full · POST_IMPORT_AMOUNT_VERIFICATION_ENABLED"| N["Verify high-value amounts"]
    M -->|"light / flag off"| O["Post-verification tail"]
    N --> O
    O --> P["Recover self-counterparts<br/>full · COUNTERPART_RECOVERY_ENABLED"]
    P --> Q["Warm analytics caches<br/>ANALYTICS_WARMUP_ENABLED"]
    Q --> R["Check subscriptions<br/>POST_IMPORT_NOTIFICATIONS_ENABLED"]
```

## Light vs full profile

`seed_quickstart` applies the light profile by default: analytics cache warming
is on, while PDF extraction, GEMI enrichment, counterpart recovery, and amount
verification are off. Decisions are queryable as chunks finish, and the
post-import tail warms dashboards shortly after the 60-second countdown.

With `--full`, the per-decision PDF and GEMI work competes with the post-import
chain on the same worker, so a day of ~1,000 decisions takes several minutes.
`--no-post-import` leaves the feature flags untouched.

Code references:

- Command: `backend/core/management/commands/seed_quickstart.py`
- Chunk import and pipeline fan-out: `backend/core/tasks/tasks_decisions_import.py`
- Pipeline stages: `backend/core/services/pipeline_orchestrator.py`
- Post-import chain: `backend/core/tasks/tasks_post_import.py`
