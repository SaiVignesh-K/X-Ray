"""
X-Ray Step Context Manager

Provides the step-level instrumentation for capturing decision context.
"""
from typing import Optional, List, Dict, Any, TYPE_CHECKING
from datetime import datetime
import uuid
import random
import warnings

from .models import (
    StepData, StepType, Candidate, Reasoning, ReasoningType,
    RejectionSummary, SamplingStrategy
)

if TYPE_CHECKING:
    from .run import XRayRun


# Required fields per step type (invariants)
STEP_INVARIANTS = {
    StepType.FILTER: ["rejection_summary"],
    StepType.LLM: ["reasoning"],
    StepType.RANK: [],  # scoring_method in metadata
    StepType.SEARCH: [],  # query in input
    StepType.SELECT: [],  # selected_id in output
    StepType.TRANSFORM: [],
    StepType.CUSTOM: [],
}


class XRayStep:
    """
    Context manager for instrumenting a single step in a pipeline.
    
    Usage:
        with run.step("filtering", type="filter") as step:
            step.set_candidates_before(candidates)
            filtered = apply_filters(candidates)
            step.set_candidates_after(filtered)
            step.set_rejections(rejections)
    """
    
    def __init__(
        self,
        run: "XRayRun",
        step_name: str,
        step_type: StepType = StepType.CUSTOM,
        sequence: Optional[int] = None,
    ):
        self._run = run
        self._data = StepData(
            id=str(uuid.uuid4()),
            run_id=run.id,
            step_name=step_name,
            step_type=step_type,
            sequence=sequence if sequence is not None else run._next_sequence(),
            started_at=datetime.utcnow(),
        )
        self._candidates_before_list: List[Candidate] = []
        self._candidates_after_list: List[Candidate] = []
    
    @property
    def id(self) -> str:
        return self._data.id
    
    @property
    def step_name(self) -> str:
        return self._data.step_name
    
    def __enter__(self) -> "XRayStep":
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self._data.ended_at = datetime.utcnow()
        
        if exc_type is not None:
            self._data.metadata["error"] = str(exc_val)
            self._data.metadata["error_type"] = exc_type.__name__
        
        # Validate invariants (warn, don't block)
        self._validate_invariants()
        
        # Register step with run
        self._run._add_step(self._data)
        
        return False  # Don't suppress exceptions
    
    def _validate_invariants(self):
        """Check required fields for step type and warn if missing."""
        required = STEP_INVARIANTS.get(self._data.step_type, [])
        
        # All steps require candidates_before and candidates_after
        if self._data.candidates_before == 0 and self._data.candidates_after == 0:
            if self._data.step_type in [StepType.FILTER, StepType.RANK, StepType.SELECT]:
                warnings.warn(
                    f"Step '{self._data.step_name}' ({self._data.step_type.value}): "
                    "candidates_before and candidates_after not set. "
                    "Consider using set_candidates_before/after for better debugging.",
                    UserWarning
                )
        
        if "rejection_summary" in required and self._data.rejection_summary is None:
            warnings.warn(
                f"Step '{self._data.step_name}' (filter): rejection_summary not set. "
                "Consider using set_rejections() for better debugging.",
                UserWarning
            )
        
        if "reasoning" in required and self._data.reasoning is None:
            warnings.warn(
                f"Step '{self._data.step_name}' (llm): reasoning not set. "
                "Consider using set_reasoning() for better debugging.",
                UserWarning
            )
    
    # --- Input/Output ---
    
    def set_input(self, data: Dict[str, Any]) -> "XRayStep":
        """Set the input data for this step."""
        self._data.input = data
        return self
    
    def set_output(self, data: Dict[str, Any]) -> "XRayStep":
        """Set the output data for this step."""
        self._data.output = data
        return self
    
    # --- Candidates ---
    
    def set_candidates_before(
        self,
        candidates: List[Any],
        sample_size: int = 50,
        sample_strategy: SamplingStrategy = SamplingStrategy.RANDOM,
        id_field: str = "id",
    ) -> "XRayStep":
        """
        Record candidates before processing.
        
        Args:
            candidates: List of candidate objects (dicts or objects with attributes)
            sample_size: Number of candidates to sample for storage
            sample_strategy: Strategy for sampling
            id_field: Field name to use as candidate ID
        """
        self._data.candidates_before = len(candidates)
        
        # Convert to Candidate objects
        self._candidates_before_list = [
            Candidate.from_dict(c if isinstance(c, dict) else vars(c), id_field)
            for c in candidates
        ]
        
        # Sample for storage
        sampled = self._sample_candidates(
            self._candidates_before_list, sample_size, sample_strategy
        )
        self._data.sample_candidates = sampled
        
        return self
    
    def set_candidates_after(
        self,
        candidates: List[Any],
        id_field: str = "id",
    ) -> "XRayStep":
        """Record candidates after processing."""
        self._data.candidates_after = len(candidates)
        
        self._candidates_after_list = [
            Candidate.from_dict(c if isinstance(c, dict) else vars(c), id_field)
            for c in candidates
        ]
        
        return self
    
    def _sample_candidates(
        self,
        candidates: List[Candidate],
        sample_size: int,
        strategy: SamplingStrategy,
    ) -> List[Candidate]:
        """Sample candidates based on strategy."""
        if len(candidates) <= sample_size:
            return candidates
        
        if strategy == SamplingStrategy.RANDOM:
            return random.sample(candidates, sample_size)
        elif strategy == SamplingStrategy.FIRST_LAST:
            half = sample_size // 2
            return candidates[:half] + candidates[-half:]
        else:  # use random for now
            return random.sample(candidates, sample_size)
    
    # --- Rejections ---
    
    def set_rejections(
        self,
        rejections: List[Dict[str, Any]],
        reason_field: str = "reason",
        sample_size: int = 20,
        id_field: str = "id",
    ) -> "XRayStep":
        """
        Record rejection information with aggregation.
        
        Args:
            rejections: List of {id, reason, ...} dicts
            reason_field: Field containing the rejection reason
            sample_size: Number of full rejection records to keep
        """
        summary = RejectionSummary()
        
        for rej in rejections:
            reason = rej.get(reason_field, "unknown")
            summary.add_rejection(reason)
        
        # Sample detailed rejections
        sample = rejections[:sample_size] if len(rejections) > sample_size else rejections
        summary.sample_rejections = [
            Candidate(
                id=str(r.get(id_field, hash(str(r)))),
                attributes=r,
                rejection_reason=r.get(reason_field)
            )
            for r in sample
        ]
        
        self._data.rejection_summary = summary
        return self
    
    def add_rejection(self, reason: str, count: int = 1) -> "XRayStep":
        """Add to rejection summary without full objects."""
        if self._data.rejection_summary is None:
            self._data.rejection_summary = RejectionSummary()
        self._data.rejection_summary.add_rejection(reason, count)
        return self
    
    # --- Reasoning ---
    
    def set_reasoning(
        self,
        summary: str,
        type: ReasoningType = ReasoningType.HEURISTIC,
        confidence: Optional[float] = None,
        model: Optional[str] = None,
        prompt_hash: Optional[str] = None,
        factors: Optional[List[str]] = None,
    ) -> "XRayStep":
        """
        Set structured reasoning for this step.
        
        Reasoning isn't just text — it's structured evidence.
        """
        self._data.reasoning = Reasoning(
            type=type,
            summary=summary,
            confidence=confidence,
            model=model,
            prompt_hash=prompt_hash,
            factors=factors or [],
        )
        return self
    
    # --- Metadata ---
    
    def set_metadata(self, key: str, value: Any) -> "XRayStep":
        """Add custom metadata to this step."""
        self._data.metadata[key] = value
        return self
    
    def add_metadata(self, data: Dict[str, Any]) -> "XRayStep":
        """Merge metadata dictionary."""
        self._data.metadata.update(data)
        return self
