"""Bounded, item-consistent cycle detection for SwapCircle (Section 7).

Detects:
- 2-person reciprocal exchanges (A -> B -> A)
- Mandatory 3-person circular exchanges (A -> B -> C -> A)
- Extended 4+ person cycles up to `config.max_cycle_length`

Guarantees:
- Item-level consistency across every node in the cycle (`prev_edge.target_item_id == next_edge.offered_item_id`).
- Bounded DFS traversal to prevent exponential cycle explosion.
- Canonical deduplication (A->B->C->A == B->C->A->B).
- Overlapping-item conflict identification across candidate cycles.
"""

from __future__ import annotations

import hashlib
from typing import Optional

import networkx as nx

from graph_builder import GraphContext
from location import evaluate_cycle_distances
from models import (
    CandidateCycle,
    ExchangeType,
    HandoverHop,
    MatchEdge,
    MatchingConfig,
)


def _canonical_cycle_hash(edges: tuple[MatchEdge, ...]) -> str:
    """Rotate cycle edges to a canonical starting edge and hash deterministically."""
    tokens = [
        (e.from_user_id, e.offered_item_id, e.to_user_id, e.target_item_id)
        for e in edges
    ]
    min_idx = min(range(len(tokens)), key=lambda idx: tokens[idx])
    rotated = tokens[min_idx:] + tokens[:min_idx]
    serialized = "|".join(f"{a}:{b}->{c}:{d}" for a, b, c, d in rotated)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:24]


def _build_candidate_cycle(
    edges: tuple[MatchEdge, ...], context: GraphContext
) -> CandidateCycle:
    """Convert raw directed want-edges into a CandidateCycle with HandoverHops."""
    raw_hops: list[HandoverHop] = []
    for edge in edges:
        # In edge u -> v: u wants target_item owned by v.
        # Therefore in physical handover: v (giver) hands target_item to u (receiver).
        giver = context.users_by_id[edge.to_user_id]
        receiver = context.users_by_id[edge.from_user_id]
        item = context.items_by_id[edge.target_item_id]
        raw_hops.append(
            HandoverHop(
                giver_user_id=giver.user_id,
                giver_display_name=giver.display_name,
                receiver_user_id=receiver.user_id,
                receiver_display_name=receiver.display_name,
                item_id=item.item_id,
                item_name=item.item_name,
                item_condition=item.condition,
                match_quality=edge.match_quality,
                approximate_distance_km=None,
            )
        )

    hops_with_dist, max_leg_km, avg_leg_km, total_km = evaluate_cycle_distances(
        raw_hops, context.users_by_id
    )

    participant_ids = tuple(edge.from_user_id for edge in edges)
    item_ids = frozenset(edge.offered_item_id for edge in edges)
    cycle_hash = _canonical_cycle_hash(edges)

    return CandidateCycle(
        cycle_hash=cycle_hash,
        exchange_type=ExchangeType.from_length(len(edges)),
        participant_count=len(edges),
        edges=edges,
        hops=hops_with_dist,
        item_ids=item_ids,
        participant_ids=participant_ids,
        max_handover_distance_km=max_leg_km,
        avg_handover_distance_km=avg_leg_km,
        total_distance_km=total_km,
    )


def _search_cycles_from_user(
    graph: nx.MultiDiGraph,
    context: GraphContext,
    start_user_id: str,
    config: MatchingConfig,
    seen_hashes: dict[str, CandidateCycle],
) -> None:
    """Bounded item-consistent DFS starting and ending at `start_user_id`."""
    if start_user_id not in graph:
        return

    expansions = 0

    # Index outgoing edges by (user_id, offered_item_id) for O(1) item-consistent jumps.
    outgoing_by_user_item: dict[tuple[str, str], list[MatchEdge]] = {}
    for u, _, _, data in graph.edges(keys=True, data=True):
        edge: MatchEdge = data["data"]
        outgoing_by_user_item.setdefault((u, edge.offered_item_id), []).append(edge)

    start_edges: list[MatchEdge] = [
        data["data"] for _, _, _, data in graph.out_edges(start_user_id, keys=True, data=True)
    ]

    for first_edge in start_edges:
        stack: list[tuple[list[MatchEdge], frozenset[str]]] = [
            ([first_edge], frozenset({start_user_id, first_edge.to_user_id}))
        ]

        while stack:
            if expansions >= config.max_dfs_expansions:
                return
            path, visited_users = stack.pop()
            expansions += 1

            last_edge = path[-1]
            curr_user = last_edge.to_user_id
            required_offered_item = last_edge.target_item_id

            # Only follow edges where `curr_user` offers the exact item `last_edge` targeted.
            next_edges = outgoing_by_user_item.get((curr_user, required_offered_item), [])
            for next_edge in next_edges:
                next_user = next_edge.to_user_id

                if next_user == start_user_id:
                    # Closing back to start requires matching start_edge's offered item!
                    if next_edge.target_item_id == first_edge.offered_item_id:
                        full_path = tuple(path + [next_edge])
                        if 2 <= len(full_path) <= config.max_cycle_length:
                            cycle = _build_candidate_cycle(full_path, context)
                            if cycle.cycle_hash not in seen_hashes:
                                seen_hashes[cycle.cycle_hash] = cycle
                    continue

                if len(path) + 1 >= config.max_cycle_length:
                    continue
                if next_user in visited_users:
                    continue

                stack.append((path + [next_edge], visited_users | {next_user}))


def annotate_item_conflicts(cycles: list[CandidateCycle]) -> list[CandidateCycle]:
    """Identify overlapping items shared across multiple candidate cycles (Section 7.7)."""
    by_item: dict[str, list[str]] = {}
    for cycle in cycles:
        for item_id in cycle.item_ids:
            by_item.setdefault(item_id, []).append(cycle.cycle_hash)

    for cycle in cycles:
        conflicts: set[str] = set()
        for item_id in cycle.item_ids:
            for other_hash in by_item.get(item_id, []):
                if other_hash != cycle.cycle_hash:
                    conflicts.add(other_hash)
        cycle.has_item_conflict = len(conflicts) > 0
        cycle.conflicting_cycle_hashes = tuple(sorted(conflicts))

    return cycles


def detect_cycles_for_user(
    graph: nx.MultiDiGraph,
    context: GraphContext,
    target_user_id: str,
    config: Optional[MatchingConfig] = None,
) -> list[CandidateCycle]:
    """Find deduplicated, item-consistent cycles involving `target_user_id`."""
    cfg = config or MatchingConfig()
    seen: dict[str, CandidateCycle] = {}
    _search_cycles_from_user(graph, context, target_user_id, cfg, seen)
    cycles = list(seen.values())
    return annotate_item_conflicts(cycles)


def detect_all_cycles(
    graph: nx.MultiDiGraph,
    context: GraphContext,
    config: Optional[MatchingConfig] = None,
) -> list[CandidateCycle]:
    """Find all deduplicated, item-consistent cycles up to `config.max_cycle_length`."""
    cfg = config or MatchingConfig()
    seen: dict[str, CandidateCycle] = {}
    for user_id in sorted(graph.nodes):
        _search_cycles_from_user(graph, context, user_id, cfg, seen)
    cycles = list(seen.values())
    return annotate_item_conflicts(cycles)
