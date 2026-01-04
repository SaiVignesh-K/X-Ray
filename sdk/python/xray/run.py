"""
X-Ray Run Context Manager

Provides the run-level instrumentation for capturing pipeline execution.
"""
from typing import Optional, List, Dict, Any, Union, TYPE_CHECKING
from datetime import datetime
import uuid

from .models import RunData, StepData, StepType
from .step import XRayStep

if TYPE_CHECKING:
    from .client import XRayClient


class XRayRun:
    """
    Context manager for instrumenting a complete pipeline run.
    
    Usage:
        with XRayClient().run("competitor_selection") as run:
            with run.step("keyword_generation", type="llm") as step:
                step.set_input({"product_title": title})
                keywords = generate_keywords(title)
                step.set_output({"keywords": keywords})
    """
    
    def __init__(
        self,
        client: "XRayClient",
        pipeline_name: str,
        pipeline_version: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
    ):
        self._client = client
        self._data = RunData(
            id=str(uuid.uuid4()),
            pipeline_name=pipeline_name,
            pipeline_version=pipeline_version,
            context=context or {},
            tags=tags or [],
        )
        self._sequence_counter = 0
        self._steps: List[StepData] = []
    
    @property
    def id(self) -> str:
        return self._data.id
    
    @property
    def pipeline_name(self) -> str:
        return self._data.pipeline_name
    
    def __enter__(self) -> "XRayRun":
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self._data.completed_at = datetime.utcnow()
        
        if exc_type is not None:
            self._data.status = "failed"
            self._data.context["error"] = str(exc_val)
            self._data.context["error_type"] = exc_type.__name__
        else:
            self._data.status = "completed"
        
        # Attach steps to run data
        self._data.steps = self._steps
        
        # Flush to backend
        self._client._flush_run(self._data)
        
        return False  # Don't suppress exceptions
    
    def _next_sequence(self) -> int:
        """Get next step sequence number."""
        self._sequence_counter += 1
        return self._sequence_counter
    
    def _add_step(self, step_data: StepData):
        """Register a completed step."""
        self._steps.append(step_data)
        
        # Async flush step (if configured)
        self._client._flush_step(step_data)
    
    def step(
        self,
        step_name: str,
        type: Union[StepType, str] = StepType.CUSTOM,
        sequence: Optional[int] = None,
    ) -> XRayStep:
        """
        Create a step context manager.
        
        Args:
            step_name: Human-readable name for this step
            type: Type of step (llm, filter, search, transform, rank, select, custom)
            sequence: Optional explicit sequence number
            
        Returns:
            XRayStep context manager
        """
        if isinstance(type, str):
            type = StepType(type)
        
        return XRayStep(
            run=self,
            step_name=step_name,
            step_type=type,
            sequence=sequence,
        )
    
    def set_context(self, key: str, value: Any) -> "XRayRun":
        """Set a context value for this run."""
        self._data.context[key] = value
        return self
    
    def add_context(self, data: Dict[str, Any]) -> "XRayRun":
        """Merge context dictionary."""
        self._data.context.update(data)
        return self
    
    def add_tag(self, tag: str) -> "XRayRun":
        """Add a tag to this run."""
        if tag not in self._data.tags:
            self._data.tags.append(tag)
        return self
    
    def add_tags(self, tags: List[str]) -> "XRayRun":
        """Add multiple tags."""
        for tag in tags:
            self.add_tag(tag)
        return self
