"""Explainable compatibility scoring for candidate exchange cycles (Section 7.6).

Ranks candidate cycles using:
- Exact wanted-item match
- Category compatibility
- Item condition & preference alignment
- User-selected preference priority
- Geographical convenience
- Listing verification status & availability
- User reputation as a secondary signal (never blocks participation)
- Cycle simplicity (2-way & 3-way slightly favored over long chains when tied)
"""

from __future__ import annotations

from graph_builder import GraphContext
from models import (
    AvailabilityStatus,
    CandidateCycle,
    MatchingConfig,
    ScoreBreakdown,
    VerificationStatus,
)

# Weights sum to 1.00; reputation is strictly secondary (0.05).
_WEIGHTS = {
    "exact_match": 0.30,
    "category": 0.10,
    "condition": 0.15,
    "priority": 0.10,
    "geo": 0.20,
    "verification_availability": 0.05,
    "reputation": 0.05,
    "simplicity": 0.05,
}


def score_cycle(
    cycle: CandidateCycle,
    context: GraphContext,
    config: MatchingConfig | None = None,
) -> CandidateCycle:
    """Compute an explainable compatibility score (0.0 to 1.0) and reason tags."""
    cfg = config or MatchingConfig()
    n = len(cycle.edges)
    if n == 0:
        return cycle

    # 1. Exact wanted-item match quality
    exact_match_score = sum(e.match_quality.weight for e in cycle.edges) / n

    # 2. Category compatibility (bonus when target category aligns with preference/offered)
    cat_matches = 0.0
    for edge in cycle.edges:
        offered = context.items_by_id.get(edge.offered_item_id)
        target = context.items_by_id.get(edge.target_item_id)
        if offered and target:
            wanted = next(
                (w for w in offered.wanted_preferences if w.wanted_id == edge.wanted_id),
                None,
            )
            if wanted and wanted.preferred_category:
                if wanted.preferred_category.lower() == target.category_id.lower():
                    cat_matches += 1.0
                else:
                    cat_matches += 0.5
            else:
                cat_matches += 0.85
    category_score = cat_matches / n

    # 3. Item condition (normalized 1..5 scale)
    condition_score = sum(hop.item_condition.rank / 5.0 for hop in cycle.hops) / n

    # 4. User-selected preference priority (rank 1 = 1.0, rank 2 = 0.85, rank 3+ = 0.7)
    prio_values = []
    for edge in cycle.edges:
        if edge.preference_priority <= 1:
            prio_values.append(1.0)
        elif edge.preference_priority == 2:
            prio_values.append(0.85)
        else:
            prio_values.append(0.70)
    priority_score = sum(prio_values) / n

    # 5. Geographical convenience (pairwise handover distances)
    if cycle.avg_handover_distance_km is None:
        geo_score = 0.60  # Neutral when coordinates are unavailable
    else:
        ratio = cycle.avg_handover_distance_km / max(cfg.default_radius_km, 1.0)
        geo_score = max(0.0, min(1.0, 1.0 - (ratio * 0.6)))

    # 6. Listing verification & availability readiness
    ready_count = 0
    for item_id in cycle.item_ids:
        item = context.items_by_id.get(item_id)
        if (
            item is not None
            and item.verification_status == VerificationStatus.VERIFIED
            and item.availability_status == AvailabilityStatus.AVAILABLE
            and not item.is_reserved
        ):
            ready_count += 1
    verification_availability_score = ready_count / max(len(cycle.item_ids), 1)

    # 7. User reputation (strictly secondary; new users with 0 reviews receive neutral 0.70)
    rep_values = []
    for uid in cycle.participant_ids:
        user = context.users_by_id.get(uid)
        if user and user.review_count > 0 and user.avg_rating is not None:
            rep_values.append(max(0.0, min(1.0, user.avg_rating / 5.0)))
        else:
            rep_values.append(0.70)
    reputation_score = sum(rep_values) / len(rep_values)

    # 8. Cycle simplicity (2-way=1.0, 3-way=0.95, 4-way=0.80, 5+=0.65)
    if n == 2:
        simplicity_score = 1.0
    elif n == 3:
        simplicity_score = 0.95
    elif n == 4:
        simplicity_score = 0.80
    else:
        simplicity_score = 0.65

    total = (
        _WEIGHTS["exact_match"] * exact_match_score
        + _WEIGHTS["category"] * category_score
        + _WEIGHTS["condition"] * condition_score
        + _WEIGHTS["priority"] * priority_score
        + _WEIGHTS["geo"] * geo_score
        + _WEIGHTS["verification_availability"] * verification_availability_score
        + _WEIGHTS["reputation"] * reputation_score
        + _WEIGHTS["simplicity"] * simplicity_score
    )

    reasons: list[str] = []
    if exact_match_score >= 0.95:
        reasons.append(f"All {n} participants receive an exact wanted item")
    elif exact_match_score >= 0.75:
        reasons.append("Strong item-name and description match across the circle")
    else:
        reasons.append("Category-compatible match across participants")

    if cycle.max_handover_distance_km is not None:
        reasons.append(f"Max handover distance ~{round(cycle.max_handover_distance_km, 1)} km")

    if condition_score >= 0.8:
        reasons.append("High average item condition")

    if n == 3:
        reasons.append("3-person circular exchange closes without direct swap")
    elif n >= 4:
        reasons.append(f"{n}-person extended circle (more coordination required)")

    if cycle.has_item_conflict:
        reasons.append("One or more items appear in other candidate circles")

    cycle.compatibility_score = round(total, 4)
    cycle.score_breakdown = ScoreBreakdown(
        exact_match_score=round(exact_match_score, 4),
        category_compatibility_score=round(category_score, 4),
        condition_score=round(condition_score, 4),
        preference_priority_score=round(priority_score, 4),
        geographical_convenience_score=round(geo_score, 4),
        verification_availability_score=round(verification_availability_score, 4),
        reputation_signal_score=round(reputation_score, 4),
        cycle_simplicity_score=round(simplicity_score, 4),
    )
    cycle.reasons = tuple(reasons)
    return cycle


def rank_cycles(
    cycles: list[CandidateCycle],
    context: GraphContext,
    config: MatchingConfig | None = None,
) -> list[CandidateCycle]:
    """Score and sort candidate cycles from highest compatibility to lowest."""
    cfg = config or MatchingConfig()
    scored = [score_cycle(c, context, cfg) for c in cycles]
    scored.sort(
        key=lambda c: (
            -c.compatibility_score,
            c.participant_count,
            c.avg_handover_distance_km if c.avg_handover_distance_km is not None else 9999.0,
            c.cycle_hash,
        )
    )
    return scored[: cfg.max_cycles_per_user]
