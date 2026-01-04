"""
X-Ray SDK Data Models

Defines the core data structures for X-Ray instrumentation.
"""
from enum import Enum
from typing import Optional, List, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime
import uuid
import hashlib
import json


class StepType(str, Enum):
    """Types of steps in a pipeline."""
    LLM = "llm"
    FILTER = "filter"
    SEARCH = "search"
    TRANSFORM = "transform"
    RANK = "rank"
    SELECT = "select"
    CUSTOM = "custom"


class ReasoningType(str, Enum):
    """Types of reasoning for decision steps."""
    LLM = "llm"
    HEURISTIC = "heuristic"
    RULE = "rule"


class FailureMode(str, Enum):
    """How the SDK handles backend failures."""
    LOG_AND_CONTINUE = "log_and_continue"
    RAISE = "raise"
    BUFFER_TO_DISK = "buffer_to_disk"


class SamplingStrategy(str, Enum):
    """Strategies for sampling candidates."""
    RANDOM = "random"
    FIRST_LAST = "first_last"


@dataclass
class Candidate:
    """
    Represents a candidate with stable identity.
    
    We don't store all candidates — but we always preserve identity.
    """
    id: str  # Stable external ID or hash
    attributes: Dict[str, Any] = field(default_factory=dict)
    rejection_reason: Optional[str] = None
    score: Optional[float] = None
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any], id_field: str = "id") -> "Candidate":
        """Create a Candidate from a dictionary, extracting or generating ID."""
        if id_field in data:
            cid = str(data[id_field])
        else:
            # Generate stable hash from content
            cid = hashlib.md5(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]
        
        return cls(id=cid, attributes=data)


@dataclass
class Reasoning:
    """
    Structured reasoning object — queryable, not just text.
    
    Enables queries like: "Show runs where LLM confidence < 0.5"
    """
    type: ReasoningType
    summary: str
    confidence: Optional[float] = None  # 0-1
    model: Optional[str] = None  # e.g., "gpt-4o"
    prompt_hash: Optional[str] = None  # For regression detection
    factors: List[str] = field(default_factory=list)  # Key decision factors
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type.value,
            "summary": self.summary,
            "confidence": self.confidence,
            "model": self.model,
            "prompt_hash": self.prompt_hash,
            "factors": self.factors,
        }


@dataclass
class RejectionSummary:
    """Aggregated rejection reasons with counts."""
    reasons: Dict[str, int] = field(default_factory=dict)  # {reason: count}
    sample_rejections: List[Candidate] = field(default_factory=list)
    
    def add_rejection(self, reason: str, count: int = 1):
        self.reasons[reason] = self.reasons.get(reason, 0) + count
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "reasons": self.reasons,
            "total": sum(self.reasons.values()),
            "sample_rejections": [
                {"id": c.id, "rejection_reason": c.rejection_reason, "attributes": c.attributes, "score": c.score}
                for c in self.sample_rejections
            ]
        }


@dataclass
class StepData:
    """Complete data for a step, ready for API submission."""
    id: str
    run_id: str
    step_name: str
    step_type: StepType
    sequence: int
    started_at: datetime
    ended_at: Optional[datetime] = None
    input: Dict[str, Any] = field(default_factory=dict)
    output: Dict[str, Any] = field(default_factory=dict)
    candidates_before: int = 0
    candidates_after: int = 0
    sample_candidates: List[Candidate] = field(default_factory=list)
    rejection_summary: Optional[RejectionSummary] = None
    reasoning: Optional[Reasoning] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    @property
    def elimination_rate(self) -> Optional[float]:
        """Computed: (before - after) / before"""
        if self.candidates_before == 0:
            return None
        return (self.candidates_before - self.candidates_after) / self.candidates_before
    
    @property
    def duration_ms(self) -> Optional[int]:
        if self.ended_at and self.started_at:
            return int((self.ended_at - self.started_at).total_seconds() * 1000)
        return None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "run_id": self.run_id,
            "step_name": self.step_name,
            "step_type": self.step_type.value,
            "sequence": self.sequence,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
            "duration_ms": self.duration_ms,
            "input": self.input,
            "output": self.output,
            "candidates_before": self.candidates_before,
            "candidates_after": self.candidates_after,
            "elimination_rate": self.elimination_rate,
            "sample_candidates": [
                {"id": c.id, "attributes": c.attributes, "score": c.score}
                for c in self.sample_candidates
            ],
            "rejection_summary": self.rejection_summary.to_dict() if self.rejection_summary else None,
            "reasoning": self.reasoning.to_dict() if self.reasoning else None,
            "metadata": self.metadata,
        }


@dataclass
class RunData:
    """Complete data for a run."""
    id: str
    pipeline_name: str
    pipeline_version: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    status: str = "running"  # running, completed, failed
    context: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    steps: List[StepData] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "pipeline_name": self.pipeline_name,
            "pipeline_version": self.pipeline_version,
            "created_at": self.created_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "status": self.status,
            "context": self.context,
            "tags": self.tags,
            "steps": [s.to_dict() for s in self.steps],
        }
