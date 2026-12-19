"""Item-level directed graph construction using NetworkX (Section 7.1).

Nodes represent eligible users; directed edges A -> B represent item-level
compatibility where User A offers `offered_item_id` and wants `target_item_id`
currently owned by User B.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional

import networkx as nx

from location import compute_pairwise_distance_km
from models import (
    AccountStatus,
    AvailabilityStatus,
    ListingItem,
    MatchEdge,
    MatchQuality,
    MatchingConfig,
    PreferenceType,
    UserProfile,
    VerificationStatus,
    WantedPreference,
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "for",
        "with",
        "in",
        "on",
        "of",
        "to",
        "any",
        "item",
    }
)


@dataclass(frozen=True)
class GraphContext:
    """In-memory lookup index paired with the NetworkX MultiDiGraph."""

    users_by_id: dict[str, UserProfile]
    items_by_id: dict[str, ListingItem]
    items_by_owner: dict[str, list[ListingItem]]


def _normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", value.lower())).strip()


def _tokenize(value: Optional[str]) -> set[str]:
    norm = _normalize_text(value)
    if not norm:
        return set()
    return {tok for tok in norm.split(" ") if tok and tok not in _STOPWORDS}


def is_user_eligible(user: Optional[UserProfile]) -> bool:
    """Return True if the user is active and permitted to participate."""
    if user is None:
        return False
    return user.account_status == AccountStatus.ACTIVE


def is_item_eligible(item: ListingItem, owner: Optional[UserProfile]) -> bool:
    """Return True if the listing is verified, available, unreserved, and active."""
    if not is_user_eligible(owner):
        return False
    return (
        item.availability_status == AvailabilityStatus.AVAILABLE
        and item.verification_status == VerificationStatus.VERIFIED
        and not item.is_reserved
    )


def are_users_blocked(user_a: UserProfile, user_b: UserProfile) -> bool:
    """Return True if either user has blocked the other (Section 16)."""
    return (
        user_b.user_id in user_a.blocked_user_ids
        or user_a.user_id in user_b.blocked_user_ids
    )


def evaluate_preference_match(
    pref: WantedPreference, candidate: ListingItem
) -> Optional[MatchQuality]:
    """Check whether `candidate` listing satisfies `pref` (Section 5).

    Supports:
    1. Specific item (by preferred_item_id or exact item_name)
    2. Multiple acceptable items (multiple WantedPreference rows per listing)
    3. Acceptable item categories
    4. Text-based description of desired items
    """
    if pref.min_condition is not None and candidate.condition.rank < pref.min_condition.rank:
        return None

    cand_name = _normalize_text(candidate.item_name)
    cand_cat = _normalize_text(candidate.category_id)
    pref_name = _normalize_text(pref.preferred_item_name)
    pref_cat = _normalize_text(pref.preferred_category)

    if pref.preference_type in (PreferenceType.SPECIFIC_ITEM, PreferenceType.MULTIPLE_ITEMS):
        if pref.preferred_item_id and pref.preferred_item_id == candidate.item_id:
            return MatchQuality.EXACT_ITEM
        if pref_name and (pref_name == cand_name or pref_name in cand_name):
            # If preference specifies a category too, validate it aligns.
            if pref_cat and cand_cat and pref_cat != cand_cat:
                return None
            return MatchQuality.EXACT_NAME
        return None

    if pref.preference_type == PreferenceType.CATEGORY:
        if pref_cat and cand_cat and pref_cat == cand_cat:
            if pref_name:
                pref_tokens = _tokenize(pref_name)
                cand_tokens = _tokenize(candidate.item_name) | _tokenize(candidate.description)
                if pref_tokens and pref_tokens.issubset(cand_tokens):
                    return MatchQuality.EXACT_NAME
            return MatchQuality.CATEGORY_MATCH
        return None

    if pref.preference_type == PreferenceType.TEXT_DESCRIPTION:
        query_tokens = _tokenize(pref.description) | _tokenize(pref.preferred_item_name)
        if not query_tokens:
            return None
        if pref_cat and cand_cat and pref_cat != cand_cat:
            return None
        cand_tokens = _tokenize(candidate.item_name) | _tokenize(candidate.description)
        overlap = query_tokens & cand_tokens
        if not overlap:
            return None
        # Require meaningful overlap: all query tokens for short queries, or >= 50%.
        ratio = len(overlap) / len(query_tokens)
        if len(query_tokens) <= 2 and ratio == 1.0:
            return MatchQuality.TEXT_MATCH
        if len(query_tokens) > 2 and ratio >= 0.5:
            return MatchQuality.TEXT_MATCH
        return None

    return None


def build_matching_graph(
    users: Iterable[UserProfile],
    items: Iterable[ListingItem],
    config: Optional[MatchingConfig] = None,
) -> tuple[nx.MultiDiGraph, GraphContext]:
    """Construct the item-level compatibility MultiDiGraph."""
    cfg = config or MatchingConfig()
    graph = nx.MultiDiGraph()

    users_by_id: dict[str, UserProfile] = {
        u.user_id: u for u in users if is_user_eligible(u)
    }

    eligible_items: list[ListingItem] = []
    items_by_id: dict[str, ListingItem] = {}
    items_by_owner: dict[str, list[ListingItem]] = {}

    for item in items:
        owner = users_by_id.get(item.owner_id)
        if is_item_eligible(item, owner):
            eligible_items.append(item)
            items_by_id[item.item_id] = item
            items_by_owner.setdefault(item.owner_id, []).append(item)

    for user_id, user in users_by_id.items():
        if user_id in items_by_owner:
            graph.add_node(user_id, display_name=user.display_name)

    # Deduplicate identical (from_user, to_user, offered_item, target_item) edges
    # keeping the highest match quality if multiple wanted rows match.
    best_edges: dict[tuple[str, str, str, str], MatchEdge] = {}

    for offered_item in eligible_items:
        wanter = users_by_id[offered_item.owner_id]
        if not offered_item.wanted_preferences:
            continue

        for target_item in eligible_items:
            if target_item.owner_id == wanter.user_id:
                continue
            target_owner = users_by_id[target_item.owner_id]
            if are_users_blocked(wanter, target_owner):
                continue

            handover_km = compute_pairwise_distance_km(wanter, target_owner)
            if (
                cfg.strict_handover_radius
                and handover_km is not None
                and handover_km > cfg.max_handover_distance_km
            ):
                continue

            for pref in offered_item.wanted_preferences:
                quality = evaluate_preference_match(pref, target_item)
                if quality is None:
                    continue

                key = (
                    wanter.user_id,
                    target_owner.user_id,
                    offered_item.item_id,
                    target_item.item_id,
                )
                candidate_edge = MatchEdge(
                    from_user_id=wanter.user_id,
                    to_user_id=target_owner.user_id,
                    offered_item_id=offered_item.item_id,
                    target_item_id=target_item.item_id,
                    wanted_id=pref.wanted_id,
                    match_quality=quality,
                    preference_priority=pref.priority_rank,
                    handover_distance_km=handover_km,
                )
                existing = best_edges.get(key)
                if existing is None or candidate_edge.match_quality.weight > existing.match_quality.weight:
                    best_edges[key] = candidate_edge

    for edge in best_edges.values():
        graph.add_edge(
            edge.from_user_id,
            edge.to_user_id,
            key=f"{edge.offered_item_id}->{edge.target_item_id}",
            data=edge,
        )

    context = GraphContext(
        users_by_id=users_by_id,
        items_by_id=items_by_id,
        items_by_owner=items_by_owner,
    )
    return graph, context
