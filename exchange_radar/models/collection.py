"""Pydantic models for collection pipeline state and summaries."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CollectionSummary(BaseModel):
    """Summary of a completed collection tick."""

    scan_run_id: int
    markets_seen: int
    markets_with_books: int
    market_books_failed: int
    runners_seen: int
    snapshots_written: int
    app_key_mode: str


class CollectionState(BaseModel):
    """State carried through the LangGraph collection pipeline."""

    scan_run_id: Optional[int] = None
    catalogues: List[Dict[str, Any]] = Field(default_factory=list)
    books: List[Dict[str, Any]] = Field(default_factory=list)
    market_books_failed: int = 0
    app_key_mode: str = "delayed"
    summary: Optional[CollectionSummary] = None
