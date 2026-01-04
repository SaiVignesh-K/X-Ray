# X-Ray Architecture

## Overview

X-Ray provides debugging visibility into non-deterministic, multi-step algorithmic systems. Unlike traditional tracing (Jaeger, Zipkin) which answers "What functions were called?", X-Ray answers **"Why did the system make this decision?"**

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         Your Pipeline                                │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐              │
│  │  Step 1:     │  │  Step 2:     │  │  Step 3:     │              │
│  │  Keywords    │→ │  Search      │→ │  Filter      │→  ...        │
│  │  (LLM)       │  │  (API)       │  │  (Rules)     │              │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘              │
│         │                 │                 │                       │
│         └────────────────────────────────────                       │
│                           │ X-Ray SDK                               │
└───────────────────────────┼─────────────────────────────────────────┘
                            │
                            ▼
                   ┌────────────────┐
                   │   X-Ray API    │
                   │   (FastAPI)    │
                   └────────┬───────┘
                            │
                            ▼
                   ┌────────────────┐
                   │    SQLite      │
                   │  (runs/steps)  │
                   └────────────────┘
```

---

## Data Model

### Physical Schema (SQLite)

```sql
-- Runs: Top-level execution context
CREATE TABLE runs (
    id TEXT PRIMARY KEY,
    pipeline_name TEXT NOT NULL,
    pipeline_version TEXT,
    created_at TEXT,
    completed_at TEXT,
    status TEXT,       -- running, completed, failed
    context TEXT,      -- JSON: global context
    tags TEXT          -- JSON: array of tags
);

-- Steps: Flat for cross-pipeline queries
CREATE TABLE steps (
    id TEXT PRIMARY KEY,
    run_id TEXT REFERENCES runs(id),
    step_name TEXT NOT NULL,
    step_type TEXT NOT NULL,  -- llm, filter, search, rank, select
    sequence INTEGER,
    candidates_before INTEGER,
    candidates_after INTEGER,
    sample_candidates TEXT,   -- JSON: sampled candidates with IDs
    rejection_summary TEXT,   -- JSON: {reason: count}
    reasoning TEXT,           -- JSON: structured reasoning
    metadata TEXT             -- JSON: extensible
);
```

### Logical Model (API Response)

```
Run
├── id, pipeline_name, status, tags
└── steps[]
    ├── step_name, step_type, sequence
    ├── candidates_before, candidates_after
    ├── elimination_rate (computed)
    ├── sample_candidates: [{id, attributes}]
    ├── rejection_summary: {reasons: {reason: count}}
    └── reasoning: {type, summary, confidence, model, prompt_hash}
```

### Why This Structure?

| Alternative | Why Not Chosen |
|-------------|----------------|
| Single document per run | Can't query individual steps across pipelines |
| Fully normalized (candidates table) | Overkill for debugging, expensive JOINs |
| Flat events with tags | Loses hierarchical context |
| Graph-based DAG | Over-engineered for linear pipelines |

**What would break with different choices?**
- Document-per-run: Can't answer "show all filter steps with >90% elimination"

---

## API Specification

### Ingest Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/v1/runs` | POST | Create run with all steps. Body: full run JSON. Returns: created run. |
| `/v1/runs/{id}` | PUT | Update run status/context. Body: partial update. Returns: success. |
| `/v1/runs/{id}/steps` | POST | Add step to run. Body: step JSON. Returns: created step. |
| `/v1/runs/{id}/complete` | POST | Mark run complete. Returns: success. |

### Query Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/v1/runs` | GET | List runs. Params: pipeline_name, status, tags, date_from, date_to, limit, offset. Returns: paginated run list. |
| `/v1/runs/{id}` | GET | Get run with steps. Returns: full run with steps array. |
| `/v1/runs/{id}/steps` | GET | List steps for run. Returns: steps array. |
| `/v1/runs/{id}/steps/{step_id}` | GET | Get single step. Returns: step details. |
| `/v1/runs/{id}/candidates/{candidate_id}/trace` | GET | Track candidate across steps. Returns: where it appeared, rejected/selected status. |
| `/v1/query` | POST | Advanced cross-pipeline query. Body: QueryFilter. Returns: matching steps with run context. |

### Query Filter Schema
```json
{
  "pipeline_name": "competitor_selection",
  "step_type": "filter",
  "min_elimination_rate": 0.9,
  "min_confidence": 0.5,
  "date_from": "2026-01-01",
  "tags": ["production"]
}
```

---

## Debugging Walkthrough

**Scenario:** A phone case matched against a laptop stand. Where did it go wrong?

### Step 1: Get the run
```bash
GET /v1/runs/{run_id}
```

### Step 2: Examine the filtering step
```json
{
  "step_name": "candidate_filtering",
  "step_type": "filter",
  "candidates_before": 5000,
  "candidates_after": 12,
  "elimination_rate": 0.9976,
  "rejection_summary": {
    "reasons": {"category_mismatch": 4200, "low_rating": 650, "price_too_high": 138}
  }
}
```
**Finding:** Category filter eliminated 4200 candidates, but some wrong items slipped through.

### Step 3: Check the ranking step
```json
{
  "step_name": "relevance_ranking",
  "step_type": "llm",
  "reasoning": {
    "type": "llm",
    "confidence": 0.42,
    "model": "gpt-4o"
  },
  "sample_candidates": [
    {"id": "laptop_stand_001", "score": 0.89},
    {"id": "phone_case_premium", "score": 0.87}
  ]
}
```
**Finding:** LLM confidence was only 0.42—below threshold. Laptop stand scored higher than phone case.

### Step 4: Trace the root cause
The laptop stand passed filtering because its `category` field contained "Accessories" (partial match). The LLM then ranked it highly due to shared keywords like "Premium" and "Pro".

---

## Queryability Across Pipelines

### Required Invariants by Step Type

| Step Type | Must Emit |
|-----------|-----------|
| All | `candidates_before`, `candidates_after` |
| filter | `rejection_summary` |
| llm | `reasoning.confidence` |
| rank | (scoring in metadata) |
| select | `selected_id` in output |

### Cross-Pipeline Query Example
```sql
-- "Show all filter steps eliminating >90% candidates"
SELECT r.pipeline_name, s.step_name, s.candidates_before, s.candidates_after
FROM steps s
JOIN runs r ON s.run_id = r.id
WHERE s.step_type = 'filter'
  AND (s.candidates_before - s.candidates_after) * 1.0 / s.candidates_before > 0.9;
```

---

## Performance & Scale

### Large Candidate Sets (5000→30)

```python
step.set_candidates_before(
    candidates,
    sample_size=50,            # Store 50 samples
    sample_strategy="random"   # Random sampling
)
step.set_rejections(
    rejections,
    sample_size=20             # Keep 20 full records
)
```

**Trade-offs:**

| Approach | Storage | Debuggability |
|----------|---------|---------------|
| Full capture | 100x | Complete |
| Summary only | 1x | Limited |
| **Developer-controlled (chosen)** | 2-5x | Good |

**Developer-controlled** is chosen because they know which steps matter most.

---

## Developer Experience

### Minimal Instrumentation (5 lines)
```python
with xray.run("my_pipeline") as run:
    with run.step("my_step") as step:
        step.set_input(input_data)
        result = do_work()
        step.set_output(result)
```

### Full Instrumentation (15 lines)
```python
with run.step("filtering", type=StepType.FILTER) as step:
    step.set_candidates_before(candidates, sample_size=50)
    filtered, rejections = apply_filters(candidates)
    step.set_candidates_after(filtered)
    step.set_rejections(rejections, reason_field="reason")
    step.set_reasoning(
        summary="Applied category and price filters",
        type=ReasoningType.RULE,
        confidence=1.0,
        factors=["category_match", "price_range"]
    )
```

### If Backend is Unavailable
```python
xray = XRayClient(
    endpoint="http://xray-api/v1",
    on_failure="log_and_continue"  # Pipeline continues, data logged locally
)
```

Options: `log_and_continue`, `buffer_to_disk`, `raise`

---

## What Next?

To ship for real-world use:

1. **Authentication & Multi-tenancy** – API keys, org isolation
2. **Retention Policies** – Auto-delete after N days, archive to S3
3. **Streaming Ingest** – WebSocket for real-time step updates
4. **Visual UI** – Step-by-step debug explorer with candidate diffs
5. **Alerts** – Notify when elimination rate or confidence drops
6. **SDK for Other Languages** – TypeScript, Go, Java
7. **Comparison Mode** – Diff two runs to see what changed

---
