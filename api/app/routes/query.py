"""
X-Ray API - Query Routes

Endpoints for querying and analyzing X-Ray data.
"""
from fastapi import APIRouter, HTTPException, Query
from typing import Optional, List
import json
import logging

from ..database import get_db, dict_from_row
from ..models import (
    RunResponse, RunListResponse, RunListItem, 
    StepResponse, QueryFilter, QueryResponse
)

router = APIRouter()
logger = logging.getLogger("xray-api")


@router.get("/runs", response_model=RunListResponse)
async def list_runs(
    pipeline_name: Optional[str] = None,
    status: Optional[str] = None,
    tags: Optional[str] = Query(None, description="Comma-separated tags"),
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    offset: int = 0,
    limit: int = 50,
):
    """
    List runs with optional filters.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Build query
        where_clauses = []
        params = []
        
        if pipeline_name:
            where_clauses.append("r.pipeline_name = ?")
            params.append(pipeline_name)
        
        if status:
            where_clauses.append("r.status = ?")
            params.append(status)
        
        if date_from:
            where_clauses.append("r.created_at >= ?")
            params.append(date_from)
        
        if date_to:
            where_clauses.append("r.created_at <= ?")
            params.append(date_to)
        
        if tags:
            tag_list = [t.strip() for t in tags.split(",")]
            for tag in tag_list:
                where_clauses.append("r.tags LIKE ?")
                params.append(f'%"{tag}"%')
        
        where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
        
        # Get total count
        cursor.execute(f"SELECT COUNT(*) FROM runs r WHERE {where_sql}", params)
        total = cursor.fetchone()[0]
        
        # Get runs with step count
        cursor.execute(f"""
            SELECT r.*, COUNT(s.id) as step_count
            FROM runs r
            LEFT JOIN steps s ON r.id = s.run_id
            WHERE {where_sql}
            GROUP BY r.id
            ORDER BY r.created_at DESC
            LIMIT ? OFFSET ?
        """, params + [limit, offset])
        
        runs = []
        for row in cursor.fetchall():
            row_dict = dict_from_row(row)
            runs.append(RunListItem(
                id=row_dict['id'],
                pipeline_name=row_dict['pipeline_name'],
                pipeline_version=row_dict.get('pipeline_version'),
                created_at=row_dict['created_at'],
                completed_at=row_dict.get('completed_at'),
                status=row_dict['status'],
                tags=row_dict.get('tags', []) or [],
                step_count=row_dict['step_count'],
            ))
    
    return RunListResponse(runs=runs, total=total, offset=offset, limit=limit)


@router.get("/runs/{run_id}", response_model=RunResponse)
async def get_run(run_id: str):
    """
    Get a complete run with all its steps.
    
    The API returns a hierarchical structure (reconstructed via JOIN).
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Get run
        cursor.execute("SELECT * FROM runs WHERE id = ?", (run_id,))
        run_row = cursor.fetchone()
        
        if not run_row:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        
        run = dict_from_row(run_row)
        
        # Get steps
        cursor.execute(
            "SELECT * FROM steps WHERE run_id = ? ORDER BY sequence",
            (run_id,)
        )
        
        steps = []
        for step_row in cursor.fetchall():
            step = dict_from_row(step_row)
            
            # Compute elimination rate
            if step['candidates_before'] and step['candidates_before'] > 0:
                step['elimination_rate'] = (
                    (step['candidates_before'] - step['candidates_after']) 
                    / step['candidates_before']
                )
            else:
                step['elimination_rate'] = None
            
            # Compute duration
            if step.get('started_at') and step.get('ended_at'):
                from datetime import datetime
                try:
                    start = datetime.fromisoformat(step['started_at'])
                    end = datetime.fromisoformat(step['ended_at'])
                    step['duration_ms'] = int((end - start).total_seconds() * 1000)
                except:
                    step['duration_ms'] = None
            
            steps.append(StepResponse(**step))
        
        return RunResponse(
            id=run['id'],
            pipeline_name=run['pipeline_name'],
            pipeline_version=run.get('pipeline_version'),
            created_at=run['created_at'],
            completed_at=run.get('completed_at'),
            status=run['status'],
            context=run.get('context', {}) or {},
            tags=run.get('tags', []) or [],
            steps=steps,
        )


@router.get("/runs/{run_id}/steps")
async def list_steps(run_id: str):
    """List all steps for a run."""
    with get_db() as conn:
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT * FROM steps WHERE run_id = ? ORDER BY sequence",
            (run_id,)
        )
        
        steps = [dict_from_row(row) for row in cursor.fetchall()]
        
        if not steps:
            # Check if run exists
            cursor.execute("SELECT id FROM runs WHERE id = ?", (run_id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    
    return {"steps": steps}


@router.get("/runs/{run_id}/steps/{step_id}")
async def get_step(run_id: str, step_id: str):
    """Get a specific step."""
    with get_db() as conn:
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT * FROM steps WHERE id = ? AND run_id = ?",
            (step_id, run_id)
        )
        
        step_row = cursor.fetchone()
        
        if not step_row:
            raise HTTPException(status_code=404, detail=f"Step {step_id} not found")
        
        step = dict_from_row(step_row)
    
    return step


@router.get("/runs/{run_id}/candidates/{candidate_id}/trace")
async def trace_candidate(run_id: str, candidate_id: str):
    """
    Trace a specific candidate across all steps in a run.
    
    Returns where the candidate appeared, what happened to it at each step,
    and whether it was rejected or selected.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Check run exists
        cursor.execute("SELECT * FROM runs WHERE id = ?", (run_id,))
        run_row = cursor.fetchone()
        if not run_row:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        
        run = dict_from_row(run_row)
        
        # Get all steps for this run
        cursor.execute(
            "SELECT * FROM steps WHERE run_id = ? ORDER BY sequence",
            (run_id,)
        )
        
        trace = []
        final_status = "not_found"
        
        for step_row in cursor.fetchall():
            step = dict_from_row(step_row)
            
            appearance = {
                "step_sequence": step["sequence"],
                "step_name": step["step_name"],
                "step_type": step["step_type"],
                "status": "not_present",
                "details": None
            }
            
            # Check in sample_candidates
            sample_candidates = step.get("sample_candidates") or []
            for candidate in sample_candidates:
                if candidate.get("id") == candidate_id:
                    appearance["status"] = "present"
                    appearance["details"] = {
                        "attributes": candidate.get("attributes"),
                        "score": candidate.get("score")
                    }
                    break
            
            # Check in rejection_summary
            rejection_summary = step.get("rejection_summary") or {}
            sample_rejections = rejection_summary.get("sample_rejections") or []
            for rejection in sample_rejections:
                if rejection.get("id") == candidate_id:
                    appearance["status"] = "rejected"
                    appearance["details"] = {
                        "rejection_reason": rejection.get("rejection_reason"),
                        "attributes": rejection.get("attributes")
                    }
                    final_status = "rejected"
                    break
            
            # Check in output (for select steps)
            output = step.get("output") or {}
            if output.get("selected_id") == candidate_id:
                appearance["status"] = "selected"
                appearance["details"] = {
                    "selected_name": output.get("selected_name"),
                    "relevance_score": output.get("relevance_score")
                }
                final_status = "selected"
            
            # Only include steps where candidate appeared
            if appearance["status"] != "not_present":
                trace.append(appearance)
        
        if trace and final_status == "not_found":
            final_status = "passed_through"
        
        return {
            "run_id": run_id,
            "candidate_id": candidate_id,
            "pipeline_name": run["pipeline_name"],
            "final_status": final_status,
            "trace": trace,
            "summary": {
                "steps_appeared": len(trace),
                "was_rejected": final_status == "rejected",
                "was_selected": final_status == "selected"
            }
        }


@router.post("/query", response_model=QueryResponse)
async def advanced_query(filters: QueryFilter):
    """
    Advanced query for cross-pipeline analysis.
    
    Example queries:
    - "Show all filter steps with >90% elimination across ALL pipelines"
    - "Show all LLM steps with confidence < 0.5"
    """
    with get_db() as conn:
        cursor = conn.cursor()
        
        # Build query joining runs and steps
        where_clauses = []
        params = []
        
        if filters.pipeline_name:
            where_clauses.append("r.pipeline_name = ?")
            params.append(filters.pipeline_name)
        
        if filters.step_type:
            where_clauses.append("s.step_type = ?")
            params.append(filters.step_type.value)
        
        if filters.step_name:
            where_clauses.append("s.step_name LIKE ?")
            params.append(f"%{filters.step_name}%")
        
        if filters.min_elimination_rate is not None:
            where_clauses.append("""
                CAST((s.candidates_before - s.candidates_after) AS FLOAT) 
                / NULLIF(s.candidates_before, 0) >= ?
            """)
            params.append(filters.min_elimination_rate)
        
        if filters.max_elimination_rate is not None:
            where_clauses.append("""
                CAST((s.candidates_before - s.candidates_after) AS FLOAT) 
                / NULLIF(s.candidates_before, 0) <= ?
            """)
            params.append(filters.max_elimination_rate)
        
        if filters.min_confidence is not None:
            where_clauses.append("""
                CAST(json_extract(s.reasoning, '$.confidence') AS FLOAT) >= ?
            """)
            params.append(filters.min_confidence)
        
        if filters.max_confidence is not None:
            where_clauses.append("""
                CAST(json_extract(s.reasoning, '$.confidence') AS FLOAT) <= ?
            """)
            params.append(filters.max_confidence)
        
        if filters.status:
            where_clauses.append("r.status = ?")
            params.append(filters.status.value)
        
        if filters.date_from:
            where_clauses.append("r.created_at >= ?")
            params.append(filters.date_from)
        
        if filters.date_to:
            where_clauses.append("r.created_at <= ?")
            params.append(filters.date_to)
        
        where_sql = " AND ".join(where_clauses) if where_clauses else "1=1"
        
        cursor.execute(f"""
            SELECT 
                r.id as run_id,
                r.pipeline_name,
                r.created_at as run_created_at,
                r.status as run_status,
                s.id as step_id,
                s.step_name,
                s.step_type,
                s.sequence,
                s.candidates_before,
                s.candidates_after,
                CAST((s.candidates_before - s.candidates_after) AS FLOAT) 
                    / NULLIF(s.candidates_before, 0) as elimination_rate,
                s.reasoning,
                s.rejection_summary
            FROM steps s
            JOIN runs r ON s.run_id = r.id
            WHERE {where_sql}
            ORDER BY r.created_at DESC, s.sequence
            LIMIT 100
        """, params)
        
        results = []
        for row in cursor.fetchall():
            row_dict = dict_from_row(row)
            results.append(row_dict)
        
        # Get total count
        cursor.execute(f"""
            SELECT COUNT(*)
            FROM steps s
            JOIN runs r ON s.run_id = r.id
            WHERE {where_sql}
        """, params)
        total = cursor.fetchone()[0]
    
    return QueryResponse(results=results, total=total, query=filters)
