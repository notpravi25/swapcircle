"""Matching orchestration service bridging PostgreSQL/Repository and `matching-engine`."""

from __future__ import annotations

from typing import Optional

from fastapi import HTTPException, status

from app.core.assumed_interfaces import MatchingDataRepository, NotificationEmitter
from app.core.config import settings
from app.schemas.matching import (
    CandidateCycleOut,
    DismissMatchResponse,
    GenerateMatchesRequest,
    HandoverHopOut,
    MatchListResponse,
    ScoreBreakdownOut,
    ValidateMatchResponse,
    WishlistAlertCheckResponse,
)
from app.services import _engine as _  # noqa: F401
from cycle_detector import detect_cycles_for_user
from graph_builder import (
    are_users_blocked,
    build_matching_graph,
    evaluate_preference_match,
    is_item_eligible,
)
from location import haversine_km, sanitize_distance_km
from models import CandidateCycle, MatchingConfig
from scoring import rank_cycles


def _to_cycle_out(match_id: str, cycle: CandidateCycle) -> CandidateCycleOut:
    assert cycle.score_breakdown is not None
    return CandidateCycleOut(
        match_id=match_id,
        cycle_hash=cycle.cycle_hash,
        exchange_type=cycle.exchange_type.value,
        participant_count=cycle.participant_count,
        compatibility_score=cycle.compatibility_score,
        score_breakdown=ScoreBreakdownOut(
            exact_match_score=cycle.score_breakdown.exact_match_score,
            category_compatibility_score=cycle.score_breakdown.category_compatibility_score,
            condition_score=cycle.score_breakdown.condition_score,
            preference_priority_score=cycle.score_breakdown.preference_priority_score,
            geographical_convenience_score=cycle.score_breakdown.geographical_convenience_score,
            verification_availability_score=cycle.score_breakdown.verification_availability_score,
            reputation_signal_score=cycle.score_breakdown.reputation_signal_score,
            cycle_simplicity_score=cycle.score_breakdown.cycle_simplicity_score,
        ),
        reasons=list(cycle.reasons),
        max_handover_distance_km=sanitize_distance_km(cycle.max_handover_distance_km),
        avg_handover_distance_km=sanitize_distance_km(cycle.avg_handover_distance_km),
        has_item_conflict=cycle.has_item_conflict,
        conflicting_cycle_hashes=list(cycle.conflicting_cycle_hashes),
        hops=[
            HandoverHopOut(
                giver_user_id=hop.giver_user_id,
                giver_display_name=hop.giver_display_name,
                receiver_user_id=hop.receiver_user_id,
                receiver_display_name=hop.receiver_display_name,
                item_id=hop.item_id,
                item_name=hop.item_name,
                item_condition=hop.item_condition.value,
                match_quality=hop.match_quality.value,
                approximate_distance_km=hop.approximate_distance_km,
            )
            for hop in cycle.hops
        ],
    )


class MatchingService:
    """Orchestrates cycle generation, ranking, dismissal, revalidation, and wishlist alerts."""

    def __init__(
        self,
        repo: MatchingDataRepository,
        notifier: Optional[NotificationEmitter] = None,
    ) -> None:
        self.repo = repo
        self.notifier = notifier

    def _build_config(self, payload: Optional[GenerateMatchesRequest] = None) -> MatchingConfig:
        radius = payload.radius_km if payload and payload.radius_km else settings.default_radius_km
        max_len = (
            payload.max_cycle_length
            if payload and payload.max_cycle_length
            else settings.max_cycle_length
        )
        strict = (
            payload.strict_handover_radius
            if payload and payload.strict_handover_radius is not None
            else settings.strict_handover_radius
        )
        return MatchingConfig(
            max_cycle_length=max_len,
            default_radius_km=radius,
            strict_handover_radius=strict,
            max_handover_distance_km=radius,
            max_cycles_per_user=settings.max_cycles_per_user,
        )

    def generate_matches_for_user(
        self, user_id: str, payload: Optional[GenerateMatchesRequest] = None
    ) -> MatchListResponse:
        """Build compatibility graph, find bounded cycles for `user_id`, score & persist."""
        cfg = self._build_config(payload)
        users = self.repo.list_eligible_users()
        items = self.repo.list_eligible_items()

        graph, context = build_matching_graph(users, items, cfg)
        raw_cycles = detect_cycles_for_user(graph, context, user_id, cfg)
        ranked = rank_cycles(raw_cycles, context, cfg)

        # Exclude cycles previously dismissed by this user
        visible_cycles = [
            c for c in ranked if not self.repo.is_cycle_dismissed(user_id, c.cycle_hash)
        ]
        id_map = self.repo.save_candidate_cycles(visible_cycles)

        out = [_to_cycle_out(id_map[c.cycle_hash], c) for c in visible_cycles]
        return MatchListResponse(user_id=user_id, total=len(out), cycles=out)

    def list_user_matches(self, user_id: str) -> MatchListResponse:
        """Retrieve existing non-dismissed candidate cycles for `user_id`."""
        stored = self.repo.list_candidate_cycles_for_user(user_id)
        if not stored:
            return self.generate_matches_for_user(user_id)
        out = [_to_cycle_out(match_id, cycle) for match_id, cycle in stored]
        return MatchListResponse(user_id=user_id, total=len(out), cycles=out)

    def get_match_details(self, user_id: str, match_id: str) -> CandidateCycleOut:
        """Fetch full details of a candidate cycle if the user participates in it."""
        found = self.repo.get_candidate_cycle_by_match_id(match_id)
        if found is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Candidate match '{match_id}' not found",
            )
        _, cycle = found
        if user_id not in cycle.participant_ids:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not a participant in this candidate circle",
            )
        return _to_cycle_out(match_id, cycle)

    def dismiss_match(self, user_id: str, match_id: str) -> DismissMatchResponse:
        """Dismiss a suggested circle ('Not this one') without reserving or altering items."""
        ok = self.repo.dismiss_cycle(user_id, match_id)
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Candidate match '{match_id}' not found for this user",
            )
        return DismissMatchResponse(
            match_id=match_id,
            dismissed=True,
            message="Match suggestion dismissed.",
        )

    def validate_match_for_reservation(self, match_id: str) -> ValidateMatchResponse:
        """Revalidate all items, owners, blocks, and preferences before Member 2 reserves."""
        found = self.repo.get_candidate_cycle_by_match_id(match_id)
        if found is None:
            return ValidateMatchResponse(
                match_id=match_id,
                is_valid=False,
                invalid_reasons=[f"Candidate match '{match_id}' does not exist."],
            )
        _, cycle = found
        reasons: list[str] = []

        users_by_id = {u.user_id: u for u in self.repo.list_eligible_users()}

        for edge in cycle.edges:
            giver = users_by_id.get(edge.to_user_id)
            receiver = users_by_id.get(edge.from_user_id)
            if giver is None:
                reasons.append(f"Participant '{edge.to_user_id}' is no longer active.")
            if receiver is None:
                reasons.append(f"Participant '{edge.from_user_id}' is no longer active.")
            if giver and receiver and are_users_blocked(giver, receiver):
                reasons.append("Participants in this cycle have blocked one another.")

            target_item = self.repo.get_item(edge.target_item_id)
            if target_item is None:
                reasons.append(f"Item '{edge.target_item_id}' no longer exists.")
                continue

            if target_item.is_reserved:
                reasons.append(
                    f"Item '{target_item.item_name}' is already reserved in another exchange."
                )
            elif not is_item_eligible(target_item, giver):
                reasons.append(
                    f"Item '{target_item.item_name}' is currently {target_item.availability_status.value} "
                    f"or not verified."
                )

            offered_item = self.repo.get_item(edge.offered_item_id)
            if offered_item is None or not is_item_eligible(offered_item, receiver):
                reasons.append(f"Offered item '{edge.offered_item_id}' is no longer eligible.")
            else:
                # Confirm the wanted preference still matches target_item
                still_matches = any(
                    evaluate_preference_match(pref, target_item) is not None
                    for pref in offered_item.wanted_preferences
                )
                if not still_matches:
                    reasons.append(
                        f"Wanted preferences on '{offered_item.item_name}' no longer match '{target_item.item_name}'."
                    )

        return ValidateMatchResponse(
            match_id=match_id,
            is_valid=len(reasons) == 0,
            invalid_reasons=reasons,
        )

    def check_new_listing_alerts(
        self, item_id: str, radius_km: Optional[float] = None
    ) -> WishlistAlertCheckResponse:
        """Section 15: Trigger wishlist match alerts when a new verified item is listed.

        Does NOT create an exchange proposal or reserve any item.
        """
        new_item = self.repo.get_item(item_id)
        if new_item is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Listing '{item_id}' not found",
            )
        owner = self.repo.get_user(new_item.owner_id)
        if not is_item_eligible(new_item, owner) or owner is None or owner.location is None:
            return WishlistAlertCheckResponse(item_id=item_id, notified_user_ids=[], alert_count=0)

        effective_radius = radius_km if radius_km is not None else settings.default_radius_km
        users_by_id = {u.user_id: u for u in self.repo.list_eligible_users()}
        eligible_items = self.repo.list_eligible_items()

        notified: set[str] = set()
        for existing_item in eligible_items:
            if existing_item.owner_id == new_item.owner_id:
                continue
            if existing_item.owner_id in notified:
                continue
            candidate_user = users_by_id.get(existing_item.owner_id)
            if candidate_user is None or candidate_user.location is None:
                continue
            if are_users_blocked(owner, candidate_user):
                continue

            dist_km = haversine_km(owner.location, candidate_user.location)
            if dist_km > effective_radius:
                continue

            matches_wishlist = any(
                evaluate_preference_match(pref, new_item) is not None
                for pref in existing_item.wanted_preferences
            )
            if matches_wishlist:
                notified.add(candidate_user.user_id)
                if self.notifier is not None:
                    self.notifier.emit_new_compatible_item_alert(
                        recipient_user_id=candidate_user.user_id,
                        new_item_id=new_item.item_id,
                        new_item_name=new_item.item_name,
                        approximate_distance_km=sanitize_distance_km(dist_km) or 1.0,
                        general_locality=owner.general_locality,
                    )

        sorted_users = sorted(notified)
        return WishlistAlertCheckResponse(
            item_id=item_id,
            notified_user_ids=sorted_users,
            alert_count=len(sorted_users),
        )
