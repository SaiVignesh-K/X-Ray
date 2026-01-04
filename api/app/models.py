"""
X-Ray API - Pydantic Models

Request/Response schemas for the API.
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from enum import Enum


class StepType(str, Enum):
    LLM = "llm"
    FILTER = "filter"
    SEARCH = "search"
    TRANSFORM = "transform"
    RANK = "rank"
    SELECT = "select"
    CUSTOM = "custom"


class RunStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# --- Request Models ---

class ReasoningCreate(BaseModel):
    type: str = "heuristic"
    summary: str
    confidence: Optional[float] = None
    model: Optional[str] = None
    prompt_hash: Optional[str] = None
    factors: List[str] = []


class CandidateCreate(BaseModel):
    id: str
    attributes: Dict[str, Any] = {}
    rejection_reason: Optional[str] = None
    score: Optional[float] = None


class RejectionSummaryCreate(BaseModel):
    reasons: Dict[str, int] = {}
    total: Optional[int] = None
    sample_rejections: List[CandidateCreate] = []


class StepCreate(BaseModel):
    id: str
    run_id: str
    step_name: str
    step_type: StepType = StepType.CUSTOM
    sequence: int
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    duration_ms: Optional[int] = None
    input: Dict[str, Any] = {}
    output: Dict[str, Any] = {}
    candidates_before: int = 0
    candidates_after: int = 0
    elimination_rate: Optional[float] = None
    sample_candidates: List[CandidateCreate] = []
    rejection_summary: Optional[RejectionSummaryCreate] = None
    reasoning: Optional[ReasoningCreate] = None
    metadata: Dict[str, Any] = {}


class RunCreate(BaseModel):
    id: str
    pipeline_name: str
    pipeline_version: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    status: RunStatus = RunStatus.RUNNING
    context: Dict[str, Any] = {}
    tags: List[str] = []
    steps: List[StepCreate] = []


# --- Response Models ---

class StepResponse(BaseModel):
    id: str
    run_id: str
    step_name: str
    step_type: str
    sequence: int
    started_at: Optional[str] = None
    ended_at: Optional[str] = None
    duration_ms: Optional[int] = None
    input: Dict[str, Any] = {}
    output: Dict[str, Any] = {}
    candidates_before: int = 0
    candidates_after: int = 0
    elimination_rate: Optional[float] = None
    sample_candidates: List[Dict[str, Any]] = []
    rejection_summary: Optional[Dict[str, Any]] = None
    reasoning: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = {}


class RunResponse(BaseModel):
    id: str
    pipeline_name: str
    pipeline_version: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    status: str
    context: Dict[str, Any] = {}
    tags: List[str] = []
    steps: List[StepResponse] = []


class RunListItem(BaseModel):
    id: str
    pipeline_name: str
    pipeline_version: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    status: str
    tags: List[str] = []
    step_count: int = 0


class RunListResponse(BaseModel):
    runs: List[RunListItem]
    total: int
    offset: int
    limit: int


# --- Query Models ---

class QueryFilter(BaseModel):
    """Advanced query filter for cross-pipeline analysis."""
    pipeline_name: Optional[str] = None
    step_type: Optional[StepType] = None
    step_name: Optional[str] = None
    min_elimination_rate: Optional[float] = None
    max_elimination_rate: Optional[float] = None
    min_confidence: Optional[float] = None
    max_confidence: Optional[float] = None
    status: Optional[RunStatus] = None
    tags: List[str] = []
    date_from: Optional[str] = None
    date_to: Optional[str] = None


class QueryResponse(BaseModel):
    results: List[Dict[str, Any]]
    total: int
    query: QueryFilter
