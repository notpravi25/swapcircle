"""Unit tests for SwapCircle's Graph-Based Matching Engine and Location Helpers."""

from __future__ import annotations

import pytest

from cycle_detector import detect_all_cycles, detect_cycles_for_user
from graph_builder import build_matching_graph
from location import (
    evaluate_cycle_distances,
    haversine_km,
    is_within_radius,
    sanitize_distance_km,
    validate_coordinates,
)
from models import (
    AccountStatus,
    AvailabilityStatus,
    Coordinates,
    ExchangeType,
    ItemCondition,
    ListingItem,
    MatchingConfig,
    PreferenceType,
    UserProfile,
    VerificationStatus,
    WantedPreference,
)
from scoring import rank_cycles


def _user(
    uid: str,
    lat: float = 12.9716,
    lon: float = 77.6412,
    status: AccountStatus = AccountStatus.ACTIVE,
    rating: float | None = 4.5,
    reviews: int = 3,
    blocked: frozenset[str] = frozenset(),
) -> UserProfile:
    return UserProfile(
        user_id=uid,
        display_name=f"User-{uid}",
        account_status=status,
        location=Coordinates(lat, lon),
        general_locality=f"Locality-{uid}",
        avg_rating=rating,
        review_count=reviews,
        blocked_user_ids=blocked,
    )


def _item(
    iid: str,
    owner_id: str,
    name: str,
    cat: str = "Electronics",
    cond: ItemCondition = ItemCondition.GOOD,
    avail: AvailabilityStatus = AvailabilityStatus.AVAILABLE,
    verif: VerificationStatus = VerificationStatus.VERIFIED,
    reserved: bool = False,
    wants: tuple[WantedPreference, ...] = (),
) -> ListingItem:
    return ListingItem(
        item_id=iid,
        owner_id=owner_id,
        item_name=name,
        category_id=cat,
        condition=cond,
        availability_status=avail,
        verification_status=verif,
        is_reserved=reserved,
        wanted_preferences=wants,
    )


def test_two_person_reciprocal_cycle_and_no_match() -> None:
    users = [_user("A"), _user("B")]
    items = [
        _item(
            "i_kb",
            "A",
            "Mechanical Keyboard",
            wants=(
                WantedPreference(
                    wanted_id="w1",
                    item_id="i_kb",
                    preference_type=PreferenceType.SPECIFIC_ITEM,
                    preferred_item_name="Headphones",
                ),
            ),
        ),
        _item(
            "i_hp",
            "B",
            "Wireless Headphones",
            wants=(
                WantedPreference(
                    wanted_id="w2",
                    item_id="i_hp",
                    preference_type=PreferenceType.SPECIFIC_ITEM,
                    preferred_item_name="Mechanical Keyboard",
                ),
            ),
        ),
    ]
    graph, ctx = build_matching_graph(users, items)
    cycles = detect_cycles_for_user(graph, ctx, "A")
    assert len(cycles) == 1
    assert cycles[0].exchange_type == ExchangeType.TWO_WAY
    assert cycles[0].participant_count == 2

    # Break reciprocal match
    items_broken = [
        items[0],
        _item(
            "i_hp",
            "B",
            "Wireless Headphones",
            wants=(
                WantedPreference(
                    wanted_id="w2",
                    item_id="i_hp",
                    preference_type=PreferenceType.SPECIFIC_ITEM,
                    preferred_item_name="Bicycle",
                ),
            ),
        ),
    ]
    g2, ctx2 = build_matching_graph(users, items_broken)
    assert detect_cycles_for_user(g2, ctx2, "A") == []


def test_mandatory_three_person_circular_exchange() -> None:
    # Doc Section 7.3 example: A (Keyboard->Camera), B (Camera->Bicycle), C (Bicycle->Keyboard)
    users = [_user("A", 12.97, 77.64), _user("B", 12.95, 77.62), _user("C", 12.98, 77.66)]
    items = [
        _item(
            "i_kb",
            "A",
            "Keyboard",
            wants=(WantedPreference("w1", "i_kb", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_cam"),),
        ),
        _item(
            "i_cam",
            "B",
            "Camera",
            wants=(WantedPreference("w2", "i_cam", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_bike"),),
        ),
        _item(
            "i_bike",
            "C",
            "Bicycle",
            wants=(WantedPreference("w3", "i_bike", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_kb"),),
        ),
    ]
    graph, ctx = build_matching_graph(users, items)
    cycles_all = detect_all_cycles(graph, ctx)
    # Must canonicalize A->B->C->A, B->C->A->B, C->A->B->C into ONE cycle
    assert len(cycles_all) == 1
    c = cycles_all[0]
    assert c.exchange_type == ExchangeType.THREE_WAY
    assert c.participant_count == 3
    assert c.item_ids == frozenset({"i_kb", "i_cam", "i_bike"})


def test_multi_item_user_trap_prevented() -> None:
    """User A owns two items with DIFFERENT wanted preferences.
    Must NOT allow receiving Camera (wanted for Keyboard) while giving Jacket!
    """
    users = [_user("A"), _user("B")]
    items = [
        _item(
            "i_a_kb",
            "A",
            "Keyboard",
            wants=(WantedPreference("w1", "i_a_kb", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_b_cam"),),
        ),
        _item(
            "i_a_jacket",
            "A",
            "Denim Jacket",
            wants=(WantedPreference("w2", "i_a_jacket", PreferenceType.SPECIFIC_ITEM, preferred_item_name="Desk Lamp"),),
        ),
        _item(
            "i_b_cam",
            "B",
            "Camera",
            wants=(WantedPreference("w3", "i_b_cam", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a_jacket"),),
        ),
    ]
    graph, ctx = build_matching_graph(users, items)
    assert detect_cycles_for_user(graph, ctx, "A") == []


def test_extended_four_person_cycle_respects_max_length() -> None:
    users = [_user("A"), _user("B"), _user("C"), _user("D")]
    items = [
        _item("i1", "A", "Item1", wants=(WantedPreference("w1", "i1", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i2"),)),
        _item("i2", "B", "Item2", wants=(WantedPreference("w2", "i2", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i3"),)),
        _item("i3", "C", "Item3", wants=(WantedPreference("w3", "i3", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i4"),)),
        _item("i4", "D", "Item4", wants=(WantedPreference("w4", "i4", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i1"),)),
    ]

    cfg3 = MatchingConfig(max_cycle_length=3)
    g3, ctx3 = build_matching_graph(users, items, cfg3)
    assert detect_cycles_for_user(g3, ctx3, "A", cfg3) == []

    cfg4 = MatchingConfig(max_cycle_length=4)
    g4, ctx4 = build_matching_graph(users, items, cfg4)
    found = detect_cycles_for_user(g4, ctx4, "A", cfg4)
    assert len(found) == 1
    assert found[0].exchange_type == ExchangeType.EXTENDED_CIRCULAR
    assert found[0].participant_count == 4


def test_overlapping_item_conflict_and_scoring_ranking() -> None:
    users = [
        _user("A", 12.97, 77.64, rating=None, reviews=0),  # 0 reviews must NOT block A!
        _user("B", 12.96, 77.64),
        _user("C", 13.10, 77.64),  # farther away
    ]
    items = [
        _item(
            "i_a",
            "A",
            "Headphones",
            cat="Electronics",
            cond=ItemCondition.NEW,
            wants=(
                WantedPreference("w1", "i_a", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_b", priority_rank=1),
                WantedPreference("w2", "i_a", PreferenceType.CATEGORY, preferred_category="Electronics", priority_rank=2),
            ),
        ),
        _item(
            "i_b",
            "B",
            "Keyboard",
            cat="Electronics",
            cond=ItemCondition.LIKE_NEW,
            wants=(WantedPreference("w3", "i_b", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a"),),
        ),
        _item(
            "i_c",
            "C",
            "Bluetooth Speaker",
            cat="Electronics",
            cond=ItemCondition.FAIR,
            wants=(WantedPreference("w4", "i_c", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a"),),
        ),
    ]
    graph, ctx = build_matching_graph(users, items)
    cycles = detect_cycles_for_user(graph, ctx, "A")
    assert len(cycles) == 2
    assert all(c.has_item_conflict for c in cycles)

    ranked = rank_cycles(cycles, ctx)
    # Exact nearby match with B must outrank distant category match with C
    assert "B" in ranked[0].participant_ids
    assert ranked[0].compatibility_score > ranked[1].compatibility_score
    assert ranked[0].score_breakdown is not None
    assert len(ranked[0].reasons) >= 1


def test_ineligible_reserved_unverified_and_blocked_excluded() -> None:
    users = [
        _user("A"),
        _user("B", blocked=frozenset({"A"})),
        _user("C"),
        _user("D", status=AccountStatus.SUSPENDED),
    ]
    items = [
        _item(
            "i_a",
            "A",
            "ItemA",
            wants=(WantedPreference("w1", "i_a", PreferenceType.CATEGORY, preferred_category="Books"),),
        ),
        _item(
            "i_b",
            "B",
            "BookB",
            cat="Books",
            wants=(WantedPreference("w2", "i_b", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a"),),
        ),
        _item(
            "i_c_res",
            "C",
            "ReservedBook",
            cat="Books",
            reserved=True,
            wants=(WantedPreference("w3", "i_c_res", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a"),),
        ),
        _item(
            "i_c_unverif",
            "C",
            "UnverifiedBook",
            cat="Books",
            verif=VerificationStatus.PENDING,
            wants=(WantedPreference("w4", "i_c_unverif", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a"),),
        ),
        _item(
            "i_d",
            "D",
            "SuspendedBook",
            cat="Books",
            wants=(WantedPreference("w5", "i_d", PreferenceType.SPECIFIC_ITEM, preferred_item_id="i_a"),),
        ),
    ]
    graph, ctx = build_matching_graph(users, items)
    assert detect_cycles_for_user(graph, ctx, "A") == []


def test_location_helpers_and_coordinate_validation() -> None:
    with pytest.raises(ValueError):
        validate_coordinates(95.0, 77.0)
    with pytest.raises(ValueError):
        validate_coordinates(12.0, 185.0)

    c1 = validate_coordinates(12.9716, 77.6412)
    c2 = validate_coordinates(12.9352, 77.6245)
    d = haversine_km(c1, c2)
    assert 3.5 < d < 5.5
    assert is_within_radius(c1, c2, 20.0) is True
    assert is_within_radius(c1, c2, 2.0) is False
    assert sanitize_distance_km(0.2) == 1.0
    assert sanitize_distance_km(3.74) == 3.5
