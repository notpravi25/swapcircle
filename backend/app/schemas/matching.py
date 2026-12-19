"""Pydantic schemas for Graph-Based Matching APIs (Section 7, 15, 23, 26.2)."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class HandoverHopOut(BaseModel):
    """Item transfer leg in a candidate cycle."""

    giver_user_id: str
    giver_display_name: str
    receiver_user_id: str
    receiver_display_name: str
    item_id: str
    item_name: str
    item_condition: str
    match_quality: str
    approximate_distance_km: Optional[float] = None


class ScoreBreakdownOut(BaseModel):
    """Transparent compatibility sub-scores."""

    exact_match_score: float
    category_compatibility_score: float
    condition_score: float
    preference_priority_score: float
    geographical_convenience_score: float
    verification_availability_score: float
    reputation_signal_score: float
    cycle_simplicity_score: float


class CandidateCycleOut(BaseModel):
    """Full candidate exchange cycle returned to Frontend (M1) & Lifecycle (M4)."""

    match_id: str
    cycle_hash: str
    exchange_type: str
    participant_count: int
    compatibility_score: float
    score_breakdown: ScoreBreakdownOut
    reasons: list[str]
    max_handover_distance_km: Optional[float] = None
    avg_handover_distance_km: Optional[float] = None
    has_item_conflict: bool
    conflicting_cycle_hashes: list[str]
    hops: list[HandoverHopOut]


class GenerateMatchesRequest(BaseModel):
    """Optional parameters when requesting candidate cycle generation."""

    radius_km: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    max_cycle_length: Optional[int] = Field(default=None, ge=2, le=8)
    strict_handover_radius: Optional[bool] = None


class MatchListResponse(BaseModel):
    """List of ranked candidate cycles for the authenticated user."""

    user_id: str
    total: int
    cycles: list[CandidateCycleOut]


class DismissMatchResponse(BaseModel):
    """Confirmation that a candidate match suggestion was dismissed."""

    match_id: str
    dismissed: bool
    message: str


class ValidateMatchRequest(BaseModel):
    """Pre-reservation validation request (Section 7.5 #13 & 7.7)."""

    match_id: str


class ValidateMatchResponse(BaseModel):
    """Pre-reservation eligibility result before Member 2 locks items."""

    match_id: str
    is_valid: bool
    invalid_reasons: list[str] = Field(default_factory=list)


class WishlistAlertCheckResponse(BaseModel):
    """Summary of wishlist match alerts emitted for a newly verified listing."""

    item_id: str
    notified_user_ids: list[str]
    alert_count: int
