"""Dashboard analytics, CSV export, and the manual-valuation endpoint."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from vault.analytics import dashboard
from vault.exports import inventory_csv
from vault.models import (
    CardDetails,
    Category,
    Item,
    Status,
    Valuation,
    ValuationSource,
)


@pytest.fixture
def client(session):
    from vault.server import app
    return TestClient(app)


def _item(session, name, paid, value, status=Status.owned, category=Category.sports_card,
          acquired=None, val_days_ago=10):
    item = Item(category=category, name=name, status=status,
                acquired_price=Decimal(paid) if paid is not None else None,
                acquired_date=acquired)
    if category == Category.sports_card:
        item.card_details = CardDetails(player="P")
    if value is not None:
        recorded = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=val_days_ago)
        item.valuations.append(Valuation(
            value=Decimal(value), source=ValuationSource.manual, recorded_at=recorded))
    session.add(item)
    session.commit()
    return item


# ---- analytics ----

def test_dashboard_totals_and_movers(session):
    _item(session, "Winner", "100", "180")     # +80
    _item(session, "Loser", "200", "150")       # -50
    _item(session, "Sold", "100", "300", status=Status.sold)  # excluded
    d = dashboard(session)

    assert d["total_count"] == 2
    assert d["total_cost"] == "300.00"
    assert d["total_value"] == "330.00"
    assert d["total_gain"] == "30.00"
    assert [g["name"] for g in d["top_gainers"]] == ["Winner"]
    assert [l["name"] for l in d["top_losers"]] == ["Loser"]


def test_dashboard_value_over_time_is_cumulative(session):
    # Two items valued at different times; series should step up over time.
    _item(session, "A", "100", "120", acquired=date(2024, 1, 1), val_days_ago=200)
    _item(session, "B", "50", "90", acquired=date(2024, 6, 1), val_days_ago=20)
    series = dashboard(session)["value_over_time"]

    assert len(series) >= 2
    # Cost basis is non-decreasing; final value is the sum of latest valuations.
    costs = [Decimal(p["cost"]) for p in series]
    assert costs == sorted(costs)
    assert Decimal(series[-1]["value"]) == Decimal("210.00")
    assert Decimal(series[-1]["cost"]) == Decimal("150.00")


def test_dashboard_handles_unvalued_items(session):
    _item(session, "Valued", "100", "150")
    _item(session, "Unvalued", "80", None)
    d = dashboard(session)
    assert d["unvalued_count"] == 1
    assert d["total_value"] == "150.00"   # unvalued contributes nothing
    assert d["total_cost"] == "180.00"


# ---- CSV export ----

def test_inventory_csv_includes_all_statuses_and_details(session):
    _item(session, "Owned card", "100", "150")
    _item(session, "Sold card", "200", "250", status=Status.sold)
    text = inventory_csv(session)

    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == 2  # both statuses present
    owned = next(r for r in rows if r["name"] == "Owned card")
    assert owned["current_value"] == "150.00"
    assert owned["gain"] == "50.00"
    assert owned["player"] == "P"          # detail column flattened in
    assert owned["status"] == "owned"


def test_inventory_csv_money_has_no_symbols(session):
    _item(session, "Card", "1234.50", "2000")
    text = inventory_csv(session)
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["acquired_price"] == "1234.50"  # no $ or commas


# ---- manual valuation endpoint ----

def test_add_manual_valuation_becomes_current_value(client):
    item = client.post("/api/items", json={"category": "other", "name": "Thing", "acquired_price": "10"}).json()
    assert item["current_value"] is None

    r = client.post(f"/api/items/{item['id']}/valuations",
                     json={"value": "42.50", "notes": "eBay sold avg"})
    assert r.status_code == 201, r.text
    updated = r.json()
    assert updated["current_value"] == "42.50"
    assert len(updated["valuations"]) == 1
    assert updated["valuations"][0]["source"] == "manual"

    # A second, newer valuation supersedes it (append-only).
    r2 = client.post(f"/api/items/{item['id']}/valuations", json={"value": "55.00"})
    assert r2.json()["current_value"] == "55.00"
    assert len(r2.json()["valuations"]) == 2


def test_export_csv_endpoint_sets_download_headers(client):
    client.post("/api/items", json={"category": "lego", "name": "Set"})
    r = client.get("/api/export/csv")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    assert "Set" in r.text


def test_dashboard_endpoint(client):
    client.post("/api/items", json={"category": "lego", "name": "A", "acquired_price": "100"})
    d = client.get("/api/dashboard").json()
    assert d["total_count"] == 1
    assert "value_over_time" in d
