"""search_query generation, tag get-or-create, and stats aggregation."""

from __future__ import annotations

from decimal import Decimal

from vault.models import (
    CardDetails,
    Category,
    GradingCompany,
    Item,
    LegoDetails,
    Status,
    Valuation,
    ValuationSource,
)
from vault.queries import build_search_query, compute_stats, get_or_create_tags


def test_build_search_query_for_graded_card():
    item = Item(category=Category.sports_card, name="ignored")
    item.card_details = CardDetails(
        player="LeBron James", year="2003", brand="Topps Chrome",
        card_number="111", graded=True, grading_company=GradingCompany.PSA, grade="9",
    )
    q = build_search_query(item)
    assert q == "2003 Topps Chrome LeBron James 111 PSA 9"


def test_build_search_query_falls_back_to_name():
    item = Item(category=Category.other, name="Mystery widget")
    assert build_search_query(item) == "Mystery widget"


def test_build_search_query_lego_prefixes_brand():
    item = Item(category=Category.lego, name="ignored")
    item.lego_details = LegoDetails(set_number="75192", theme="Star Wars")
    assert build_search_query(item) == "LEGO 75192 Star Wars"


def test_get_or_create_tags_dedupes(session):
    a = get_or_create_tags(session, ["PC", "football"])
    session.commit()
    b = get_or_create_tags(session, ["PC", "baseball"])
    session.commit()
    names = {t.name for t in a + b}
    assert names == {"PC", "football", "baseball"}
    from sqlalchemy import func, select
    from vault.models import Tag
    assert session.execute(select(func.count(Tag.id))).scalar_one() == 3


def _owned_card(session, paid, value, status=Status.owned):
    item = Item(category=Category.sports_card, name="C", status=status,
                acquired_price=Decimal(paid))
    item.card_details = CardDetails()
    if value is not None:
        item.valuations.append(
            Valuation(value=Decimal(value), source=ValuationSource.manual)
        )
    session.add(item)
    return item


def test_stats_excludes_sold_and_wishlist_by_default(session):
    _owned_card(session, "100", "150")                         # counted
    _owned_card(session, "200", "300", status=Status.sold)      # excluded
    _owned_card(session, "50", "75", status=Status.wishlist)    # excluded
    session.commit()

    s = compute_stats(session)
    assert s.total_count == 1
    assert s.total_cost == Decimal("100.00")
    assert s.total_value == Decimal("150.00")
    assert s.total_gain == Decimal("50.00")


def test_stats_can_include_wishlist(session):
    _owned_card(session, "100", "150")
    _owned_card(session, "50", "75", status=Status.wishlist)
    session.commit()

    s = compute_stats(session, include_wishlist=True)
    assert s.total_count == 2
    assert s.total_cost == Decimal("150.00")


def test_stats_counts_unvalued_items(session):
    _owned_card(session, "100", "150")
    _owned_card(session, "80", None)  # owned but never valued
    session.commit()

    s = compute_stats(session)
    assert s.total_count == 2
    assert s.valued_count == 1
    assert s.unvalued_count == 1
    # Unvalued item contributes to cost basis but $0 to current value.
    assert s.total_cost == Decimal("180.00")
    assert s.total_value == Decimal("150.00")
