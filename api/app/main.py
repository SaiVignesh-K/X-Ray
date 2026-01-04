"""
X-Ray API - FastAPI Application

Provides REST endpoints for ingesting and querying X-Ray data.
"""
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from typing import Optional, List
import logging

from .database import init_db, get_db
from .routes import ingest, query

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("xray-api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup."""
    init_db()
    logger.info("X-Ray API started, database initialized")
    yield
    logger.info("X-Ray API shutting down")


app = FastAPI(
    title="X-Ray API",
    description="Debug non-deterministic, multi-step algorithmic systems",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(ingest.router, prefix="/v1", tags=["Ingest"])
app.include_router(query.router, prefix="/v1", tags=["Query"])


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "xray-api"}
