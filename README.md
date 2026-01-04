# X-Ray: Debug Non-Deterministic Multi-Step Systems

X-Ray provides transparency into multi-step decision processes. While traditional tracing answers "What happened?", X-Ray answers **"Why did the system make this decision?"**

## Quick Start

### 1. Start the API Server
```bash
cd api
pip install -r requirements.txt
uvicorn app.main:app --reload
```

### 2. Run the Example Pipeline
```bash
cd examples
pip install -r ../sdk/python/requirements.txt
python competitor_selection.py
```

### 3. Query the Results
```bash
# List all runs
curl http://localhost:8000/v1/runs

# Get specific run with all steps
curl http://localhost:8000/v1/runs/{run_id}

# Find high-elimination filter steps
curl -X POST http://localhost:8000/v1/query \
  -H "Content-Type: application/json" \
  -d '{"step_type": "filter", "min_elimination_rate": 0.9}'
```

## SDK Usage

### Minimal Instrumentation
```python
from xray import XRayClient, StepType

xray = XRayClient(endpoint="http://localhost:8000/v1")

with xray.run("my_pipeline") as run:
    with run.step("my_step", type=StepType.FILTER) as step:
        step.set_input({"query": "..."})
        result = do_something()
        step.set_output({"result": result})
```

### Full Instrumentation
```python
with run.step("filtering", type=StepType.FILTER) as step:
    step.set_candidates_before(candidates, sample_size=50)
    
    filtered, rejections = apply_filters(candidates)
    
    step.set_candidates_after(filtered)
    step.set_rejections(rejections, reason_field="reason")
    step.set_reasoning(
        summary="Applied price and rating filters",
        type=ReasoningType.RULE,
        confidence=1.0,
        factors=["price_range", "min_rating"]
    )
```

## Project Structure
```
x-ray/
├── sdk/python/xray/     # Python SDK
│   ├── client.py        # XRayClient with retry/buffering
│   ├── run.py           # Run context manager
│   ├── step.py          # Step context manager with invariants
│   └── models.py        # Data models (Candidate, Reasoning, etc.)
├── api/app/             # FastAPI backend
│   ├── routes/ingest.py # POST endpoints
│   ├── routes/query.py  # GET + advanced query endpoints
│   └── database.py      # SQLite setup
├── examples/            # Demo pipelines
├── postman/             # Postman collection for APIs
├── ARCHITECTURE.md      # Architecture documentation
└── README.md            # README file
```

## Key Features
- **Structured Reasoning**: Queryable confidence scores, model versions, prompt hashes
- **Candidate Identity**: Track specific items across pipeline steps
- **Invariant Enforcement**: SDK validates required fields per step type
- **Graceful Degradation**: Pipeline continues if X-Ray backend is unavailable

## Known Limitations
- SQLite for demo (would use PostgreSQL in production)
- No authentication (add API keys for production)

## Future Improvements
- SDK for other languages (TypeScript, Go)
- Real-time streaming via WebSockets
- Visual debugging UI
- Diff comparison between runs
