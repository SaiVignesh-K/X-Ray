"""
X-Ray API - Database Setup (SQLite)

Logically hierarchical, physically flat storage.
"""
import sqlite3
import json
from pathlib import Path
from contextlib import contextmanager
from typing import Generator
import logging

logger = logging.getLogger("xray-api")

# Database file location
DB_PATH = Path(__file__).parent.parent / "xray.db"


def get_connection() -> sqlite3.Connection:
    """Get a database connection with row factory."""
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # Enable foreign keys
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def get_db() -> Generator[sqlite3.Connection, None, None]:
    """Context manager for database connections."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Initialize the database schema."""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Runs table (top-level execution)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            pipeline_name TEXT NOT NULL,
            pipeline_version TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            status TEXT DEFAULT 'running',
            context TEXT,  -- JSON
            tags TEXT      -- JSON array
        )
    """)
    
    # Steps table (flat for queryability)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS steps (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            step_name TEXT NOT NULL,
            step_type TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            input TEXT,             -- JSON
            output TEXT,            -- JSON
            candidates_before INTEGER DEFAULT 0,
            candidates_after INTEGER DEFAULT 0,
            sample_candidates TEXT, -- JSON array
            rejection_summary TEXT, -- JSON
            reasoning TEXT,         -- JSON (structured)
            metadata TEXT,          -- JSON
            FOREIGN KEY (run_id) REFERENCES runs(id)
        )
    """)
    
    # Create indexes for common queries
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_runs_pipeline ON runs(pipeline_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_runs_created ON runs(created_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_steps_run_id ON steps(run_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_steps_type ON steps(step_type)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_steps_candidates ON steps(candidates_before, candidates_after)")
    
    conn.commit()
    conn.close()
    
    logger.info(f"Database initialized at {DB_PATH}")


def dict_from_row(row: sqlite3.Row) -> dict:
    """Convert a sqlite3.Row to a dictionary, parsing JSON fields."""
    d = dict(row)
    
    # Parse JSON fields
    json_fields = ['context', 'tags', 'input', 'output', 'sample_candidates', 
                   'rejection_summary', 'reasoning', 'metadata']
    
    for field in json_fields:
        if field in d and d[field]:
            try:
                d[field] = json.loads(d[field])
            except (json.JSONDecodeError, TypeError):
                pass
    
    return d
