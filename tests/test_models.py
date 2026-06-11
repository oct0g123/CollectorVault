"""Model constraints, the Money type, and the current-value rule."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from vault.models import (
    CardDetails,
    Category,
    Item,
    Status,
    Valuation,
    ValuationSource,
)


def _card(session, **kwargs) -> Item:
    item = Item(category=Category.sports_card, name="Test Card", **kwargs)
    item.card_details = CardDetails(player="Tester")
    session.add(item)
    session.commit()
    return item


def test_money_roundtrips_as_exact_decimal(session):
    # A value that is not representable exactly as a float.
    item = _card(session, acquired_price=Decimal("19.99"))
    session.expunge_all()

    fetched = session.execute(select(Item)).scalar_one()
    assert isinstance(fetched.acquired_price, Decimal)
    assert fetched.acquired_price == Decimal("19.99")
    # The classic float trap: 0.1 + 0.2 != 0.3. With Decimal it holds.
    assert fetched.acquired_price + Decimal("0.01") == Decimal("20.00")


def test_money_quantizes_to_cents(session):
    item = _card(session, acquired_price=Decimal("5"))
    session.expunge_all()
    fetched = session.execute(select(Item)).scalar_one()
    assert str(fetched.acquired_price) == "5.00"


def test_quantity_must_be_positive(session):
    with pytest.raises(IntegrityError):
        _card(session, quantity=0)


def test_default_status_is_owned(session):
    item = _card(session)
    assert item.status == Status.owned


def test_current_value_is_latest_valuation(session):
    item = _card(session)
    now = datetime.now(timezone.utc)
    # Add out of chronological order to prove ordering by recorded_at.
    item.valuations.append(
        Valuation(value=Decimal("100.00"), source=ValuationSource.manual,
                  recorded_at=now - timedelta(days=10))
    )
    item.valuations.append(
        Valuation(value=Decimal("150.00"), source=ValuationSource.manual,
                  recorded_at=now)
    )
    item.valuations.append(
        Valuation(value=Decimal("120.00"), source=ValuationSource.manual,
                  recorded_at=now - timedelta(days=5))
    )
    session.commit()
    assert item.current_value == Decimal("150.00")


def test_current_value_none_when_unvalued(session):
    item = _card(session)
    assert item.current_value is None


def test_deleting_item_cascades_to_details_and_valuations(session):
    item = _card(session, acquired_price=Decimal("10.00"))
    item.valuations.append(
        Valuation(value=Decimal("12.00"), source=ValuationSource.manual)
    )
    session.commit()
    item_id = item.id

    session.delete(item)
    session.commit()

    from vault.models import CardDetails as CD

    assert session.get(Item, item_id) is None
    assert session.execute(select(Valuation)).first() is None
    assert session.execute(select(CD)).first() is None
