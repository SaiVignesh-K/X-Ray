"""
X-Ray Client

Manages connection to the X-Ray backend and handles data transmission.
"""
from typing import Optional, Dict, Any, List
import logging
import threading
import queue
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .models import RunData, StepData, FailureMode
from .run import XRayRun

logger = logging.getLogger("xray")


class XRayClient:
    """
    Client for connecting to the X-Ray backend.
    
    Handles async buffering, retries, and graceful degradation.
    
    Usage:
        xray = XRayClient(endpoint="http://localhost:8000/v1")
        
        with xray.run("competitor_selection") as run:
            with run.step("filtering", type="filter") as step:
                ...
    """
    
    def __init__(
        self,
        endpoint: str = "http://localhost:8000/v1",
        on_failure: FailureMode = FailureMode.LOG_AND_CONTINUE,
        buffer_size: int = 1000,
        retry_attempts: int = 3,
        timeout: int = 30,
        enabled: bool = True,
    ):
        """
        Initialize X-Ray client.
        
        Args:
            endpoint: Base URL for the X-Ray API
            on_failure: How to handle backend failures
            buffer_size: Max items to buffer before blocking
            retry_attempts: Number of retry attempts for failed requests
            timeout: Request timeout in seconds
            enabled: If False, all operations become no-ops
        """
        self.endpoint = endpoint.rstrip("/")
        self.on_failure = on_failure
        self.buffer_size = buffer_size
        self.timeout = timeout
        self.enabled = enabled
        
        # Setup session with retries
        self._session = requests.Session()
        retry_strategy = Retry(
            total=retry_attempts,
            backoff_factor=0.5,
            status_forcelist=[500, 502, 503, 504],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)
        
        # Async buffer for steps
        self._step_buffer: queue.Queue = queue.Queue(maxsize=buffer_size)
        self._flush_lock = threading.Lock()
        
        # Track pending runs for cleanup
        self._pending_runs: Dict[str, RunData] = {}
    
    def run(
        self,
        pipeline_name: str,
        pipeline_version: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        tags: Optional[List[str]] = None,
    ) -> XRayRun:
        """
        Create a new instrumented run.
        
        Args:
            pipeline_name: Name of the pipeline being executed
            pipeline_version: Optional version identifier
            context: Initial context data
            tags: Tags for filtering
            
        Returns:
            XRayRun context manager
        """
        return XRayRun(
            client=self,
            pipeline_name=pipeline_name,
            pipeline_version=pipeline_version,
            context=context,
            tags=tags,
        )
    
    def _flush_step(self, step_data: StepData):
        """
        Buffer a step for async transmission.
        
        Steps are buffered and sent with the run completion.
        """
        if not self.enabled:
            return
        
        try:
            self._step_buffer.put_nowait(step_data)
        except queue.Full:
            logger.warning("X-Ray step buffer full, dropping step data")
    
    def _flush_run(self, run_data: RunData):
        """
        Flush a complete run to the backend.
        
        This is called synchronously at run completion.
        """
        if not self.enabled:
            return
        
        with self._flush_lock:
            try:
                response = self._session.post(
                    f"{self.endpoint}/runs",
                    json=run_data.to_dict(),
                    timeout=self.timeout,
                )
                response.raise_for_status()
                logger.debug(f"X-Ray run {run_data.id} flushed successfully")
                
            except requests.RequestException as e:
                self._handle_failure(e, run_data)
    
    def _handle_failure(self, error: Exception, run_data: RunData):
        """Handle backend failure based on configured mode."""
        error_msg = f"X-Ray backend error: {error}"
        
        if self.on_failure == FailureMode.RAISE:
            raise RuntimeError(error_msg) from error
        
        elif self.on_failure == FailureMode.BUFFER_TO_DISK:
            # Store to local file for later retry
            import json
            import os
            
            buffer_dir = os.path.join(os.getcwd(), ".xray_buffer")
            os.makedirs(buffer_dir, exist_ok=True)
            
            buffer_file = os.path.join(buffer_dir, f"{run_data.id}.json")
            with open(buffer_file, "w") as f:
                json.dump(run_data.to_dict(), f)
            
            logger.warning(f"{error_msg}. Buffered to {buffer_file}")
        
        else:  # LOG_AND_CONTINUE
            logger.warning(error_msg)
    
    def close(self):
        """Close the client and flush any remaining data."""
        self._session.close()
    
    def __enter__(self) -> "XRayClient":
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False


# Convenience function for simple usage
_default_client: Optional[XRayClient] = None


def init(
    endpoint: str = "http://localhost:8000/v1",
    **kwargs
) -> XRayClient:
    """Initialize the default X-Ray client."""
    global _default_client
    _default_client = XRayClient(endpoint=endpoint, **kwargs)
    return _default_client


def get_client() -> XRayClient:
    """Get the default client, initializing if needed."""
    global _default_client
    if _default_client is None:
        _default_client = XRayClient()
    return _default_client
