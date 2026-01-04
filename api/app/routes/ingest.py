"""
X-Ray API - Ingest Routes

Endpoints for ingesting X-Ray data from the SDK.
"""
from fastapi import APIRouter, HTTPException
import json
import logging

from ..database import get_db
from ..models import RunCreate, RunResponse, StepCreate

router = APIRouter()
logger = logging.getLogger("xray-api")


@router.post("/runs", response_model=RunResponse)
async def create_run(run: RunCreate):
    """
    Create a new X-Ray run with all its steps.
    
    This is the primary endpoint called by the SDK when a run completes.
    The run includes all steps captured during execution.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Check if run already exists
        cursor.execute("SELECT id FROM runs WHERE id = ?", (run.id,))
        if cursor.fetchone():
            raise HTTPException(status_code=409, detail=f"Run {run.id} already exists")
        
        # Insert run
        cursor.execute("""
            INSERT INTO runs (id, pipeline_name, pipeline_version, created_at, 
                            completed_at, status, context, tags)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            run.id,
            run.pipeline_name,
            run.pipeline_version,
            run.created_at,
            run.completed_at,
            run.status.value,
            json.dumps(run.context),
            json.dumps(run.tags),
        ))
        
        # Insert steps
        for step in run.steps:
            cursor.execute("""
                INSERT INTO steps (id, run_id, step_name, step_type, sequence,
                                 started_at, ended_at, input, output,
                                 candidates_before, candidates_after,
                                 sample_candidates, rejection_summary,
                                 reasoning, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                step.id,
                step.run_id,
                step.step_name,
                step.step_type.value,
                step.sequence,
                step.started_at,
                step.ended_at,
                json.dumps(step.input),
                json.dumps(step.output),
                step.candidates_before,
                step.candidates_after,
                json.dumps([c.model_dump() for c in step.sample_candidates]),
                json.dumps(step.rejection_summary.model_dump()) if step.rejection_summary else None,
                json.dumps(step.reasoning.model_dump()) if step.reasoning else None,
                json.dumps(step.metadata),
            ))
        
        logger.info(f"Created run {run.id} with {len(run.steps)} steps")
    
    # Convert to response format (Pydantic models to dicts)
    return RunResponse(
        id=run.id,
        pipeline_name=run.pipeline_name,
        pipeline_version=run.pipeline_version,
        created_at=run.created_at,
        completed_at=run.completed_at,
        status=run.status.value,
        context=run.context,
        tags=run.tags,
        steps=[
            {
                "id": s.id,
                "run_id": s.run_id,
                "step_name": s.step_name,
                "step_type": s.step_type.value,
                "sequence": s.sequence,
                "started_at": s.started_at,
                "ended_at": s.ended_at,
                "duration_ms": s.duration_ms,
                "input": s.input,
                "output": s.output,
                "candidates_before": s.candidates_before,
                "candidates_after": s.candidates_after,
                "elimination_rate": s.elimination_rate,
                "sample_candidates": [c.model_dump() for c in s.sample_candidates],
                "rejection_summary": s.rejection_summary.model_dump() if s.rejection_summary else None,
                "reasoning": s.reasoning.model_dump() if s.reasoning else None,
                "metadata": s.metadata,
            }
            for s in run.steps
        ],
    )


@router.put("/runs/{run_id}")
async def update_run(run_id: str, updates: dict):
    """
    Update an existing run (status, context, etc).
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Check run exists
        cursor.execute("SELECT id FROM runs WHERE id = ?", (run_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        
        # Build update query
        allowed_fields = ['status', 'completed_at', 'context', 'tags']
        set_clauses = []
        values = []
        
        for field in allowed_fields:
            if field in updates:
                set_clauses.append(f"{field} = ?")
                value = updates[field]
                if field in ['context', 'tags']:
                    value = json.dumps(value)
                values.append(value)
        
        if not set_clauses:
            raise HTTPException(status_code=400, detail="No valid fields to update")
        
        values.append(run_id)
        cursor.execute(
            f"UPDATE runs SET {', '.join(set_clauses)} WHERE id = ?",
            values
        )
    
    return {"status": "updated", "run_id": run_id}


@router.post("/runs/{run_id}/steps")
async def add_step(run_id: str, step: StepCreate):
    """
    Add a step to an existing run.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Check run exists
        cursor.execute("SELECT id FROM runs WHERE id = ?", (run_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        
        cursor.execute("""
            INSERT INTO steps (id, run_id, step_name, step_type, sequence,
                             started_at, ended_at, input, output,
                             candidates_before, candidates_after,
                             sample_candidates, rejection_summary,
                             reasoning, metadata)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            step.id,
            run_id,
            step.step_name,
            step.step_type.value,
            step.sequence,
            step.started_at,
            step.ended_at,
            json.dumps(step.input),
            json.dumps(step.output),
            step.candidates_before,
            step.candidates_after,
            json.dumps([c.model_dump() for c in step.sample_candidates]),
            json.dumps(step.rejection_summary.model_dump()) if step.rejection_summary else None,
            json.dumps(step.reasoning.model_dump()) if step.reasoning else None,
            json.dumps(step.metadata),
        ))
    
    return {"status": "created", "step_id": step.id}


@router.post("/runs/{run_id}/complete")
async def complete_run(run_id: str):
    """
    Mark a run as complete.
    """
    from datetime import datetime
    
    with get_db() as conn:
        cursor = conn.cursor()
        
        cursor.execute(
            "UPDATE runs SET status = 'completed', completed_at = ? WHERE id = ?",
            (datetime.utcnow().isoformat(), run_id)
        )
        
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    
    return {"status": "completed", "run_id": run_id}
