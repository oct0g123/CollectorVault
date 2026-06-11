"""Valuation math, the eBay provider (HTTP stubbed), and the revalue flow."""

from __future__ import annotations

from decimal import Decimal

import pytest

from vault.models import Category, Item, Status, Valuation, ValuationSource
from vault.valuation.compute import (
    Estimate,
    estimate_from_prices,
    median,
    trim,
    trimmed_median,
)


# ---- trimmed median ----

def test_median_odd_and_even():
    assert median([3, 1, 2]) == Decimal("2")
    assert median([1, 2, 3, 4]) == Decimal("2.5")
    assert median([]) is None


def test_trim_drops_from_both_ends():
    # 10 values, 10% trim → drop 1 from each end.
    vals = list(range(1, 11))  # 1..10
    trimmed = trim(vals, 0.1)
    assert trimmed[0] == Decimal("2") and trimmed[-1] == Decimal("9")
    assert len(trimmed) == 8


def test_trim_skips_when_too_few():
    assert trim([5, 10], 0.1) == [Decimal("5"), Decimal("10")]


def test_trimmed_median_ignores_outliers():
    # One absurd outlier shouldn't move the trimmed median much.
    prices = [9, 10, 10, 11, 12, 10, 9, 11, 10, 5000]
    tm = trimmed_median(prices, 0.1)
    assert Decimal("9") <= tm <= Decimal("12")


def test_estimate_applies_discount_and_filters_nonpositive():
    prices = [100, 100, 100, 0, -5, "bad"]  # junk filtered out
    est = estimate_from_prices(prices, discount=Decimal("0.85"))
    assert isinstance(est, Estimate)
    assert est.raw_median == Decimal("100.00")
    assert est.adjusted == Decimal("85.00")   # 100 × 0.85
    assert est.sample_size == 3                # only the three valid 100s
    assert est.discount == Decimal("0.85")


def test_estimate_none_when_no_prices():
    assert estimate_from_prices([]) is None
    assert estimate_from_prices([0, -1, "x"]) is None


def test_estimate_low_high_are_discounted_iqr():
    # Interquartile band (25th–75th pct), discounted: sorted [10,20,30,40,50]
    # → p25=20, p75=40 → ×0.9 → 18.00 / 36.00.
    est = estimate_from_prices([10, 20, 30, 40, 50], discount=Decimal("0.9"))
    assert est.low == Decimal("18.00")
    assert est.high == Decimal("36.00")


def test_estimate_band_robust_to_outliers():
    # The $1 and $9999 outliers must not blow out the confidence band.
    est = estimate_from_prices([1, 44, 50, 56, 9999], discount=Decimal("0.85"))
    assert est.adjusted == Decimal("42.50")          # median 50 × 0.85
    assert Decimal("30") < est.low < est.high < Decimal("60")


# ---- eBay provider (HTTP layer stubbed) ----

def _make_item(query="2024 Prizm CJ Stroud"):
    it = Item(category=Category.sports_card, name="Card", search_query=query)
    it.id = 1
    return it


def test_ebay_provider_unconfigured_returns_none(monkeypatch):
    monkeypatch.delenv("EBAY_APP_ID", raising=False)
    monkeypatch.delenv("EBAY_CERT_ID", raising=False)
    from vault import config
    config.get_settings.cache_clear()

    from vault.valuation.ebay import EbayProvider
    prov = EbayProvider()
    assert prov.configured is False
    assert prov.get_valuation(_make_item()) is None


def _configured_provider(monkeypatch):
    monkeypatch.setenv("EBAY_APP_ID", "app")
    monkeypatch.setenv("EBAY_CERT_ID", "cert")
    from vault import config
    config.get_settings.cache_clear()
    from vault.valuation.ebay import EbayProvider
    return EbayProvider()


def test_ebay_provider_builds_valuation(monkeypatch):
    prov = _configured_provider(monkeypatch)
    monkeypatch.setattr(prov, "_fetch_active_prices",
                        lambda q: [Decimal("40"), Decimal("50"), Decimal("60")])
    result = prov.get_valuation(_make_item())
    assert result is not None
    assert result.source == ValuationSource.ebay_active
    assert result.value == Decimal("42.50")  # median 50 × 0.85
    assert result.sample_size == 3
    assert "discount" in result.notes


def test_ebay_provider_no_comps_returns_none(monkeypatch):
    prov = _configured_provider(monkeypatch)
    monkeypatch.setattr(prov, "_fetch_active_prices", lambda q: [])
    assert prov.get_valuation(_make_item()) is None


def test_ebay_provider_swallows_errors(monkeypatch):
    prov = _configured_provider(monkeypatch)
    def boom(q):
        raise RuntimeError("network down")
    monkeypatch.setattr(prov, "_fetch_active_prices", boom)
    # Graceful by contract: returns None instead of raising.
    assert prov.get_valuation(_make_item()) is None


def test_extract_prices_prefers_fixed_price():
    from vault.valuation.ebay import _extract_prices
    payload = {"itemSummaries": [
        {"price": {"value": "10.00", "currency": "USD"}, "buyingOptions": ["FIXED_PRICE"]},
        {"price": {"value": "99.00", "currency": "USD"}, "buyingOptions": ["AUCTION"]},
        {"price": {"value": "20.00", "currency": "USD"}, "buyingOptions": ["FIXED_PRICE"]},
        {"price": {"value": "5.00", "currency": "EUR"}, "buyingOptions": ["FIXED_PRICE"]},  # non-USD dropped
    ]}
    prices = _extract_prices(payload)
    assert sorted(prices) == [Decimal("10.00"), Decimal("20.00")]


# ---- revalue flow ----

class _StubProvider:
    name = "stub"
    configured = True
    def __init__(self, value): self._value = value
    def get_valuation(self, item):
        from vault.valuation.base import ValuationResult
        if self._value is None:
            return None
        return ValuationResult(value=self._value, source=ValuationSource.ebay_active, sample_size=7)


def _owned(session, name, current=None):
    it = Item(category=Category.lego, name=name, status=Status.owned, acquired_price=Decimal("100"))
    if current is not None:
        it.valuations.append(Valuation(value=current, source=ValuationSource.manual))
    session.add(it)
    session.commit()
    return it


def test_revalue_appends_and_flags_big_moves(session):
    from vault.revalue import revalue_items, select_items

    _owned(session, "Mover", current=Decimal("100"))   # → 150 = +50% flagged
    items = select_items(session, all_items=True)
    report = revalue_items(session, _StubProvider(Decimal("150")), items)

    assert report.updated_count == 1
    assert report.skipped_count == 0
    c = report.changes[0]
    assert c.old_value == Decimal("100")
    assert c.new_value == Decimal("150")
    assert abs(c.pct_change - 0.5) < 1e-9
    assert c.flagged is True
    assert len(report.flagged) == 1
    # Valuation was appended and is now current.
    session.refresh(items[0])
    assert items[0].current_value == Decimal("150")


def test_revalue_small_move_not_flagged(session):
    from vault.revalue import revalue_items, select_items

    _owned(session, "Steady", current=Decimal("100"))   # → 105 = +5%
    items = select_items(session, all_items=True)
    report = revalue_items(session, _StubProvider(Decimal("105")), items)
    assert report.changes[0].flagged is False


def test_revalue_skips_items_without_value(session):
    from vault.revalue import revalue_items, select_items

    _owned(session, "Nocomps", current=Decimal("100"))
    items = select_items(session, all_items=True)
    report = revalue_items(session, _StubProvider(None), items)
    assert report.updated_count == 0
    assert report.skipped_count == 1
    assert "no value" in report.skipped[0].reason


def test_select_items_excludes_sold(session):
    from vault.revalue import select_items

    _owned(session, "Owned")
    sold = Item(category=Category.lego, name="Sold", status=Status.sold)
    session.add(sold)
    session.commit()
    names = {i.name for i in select_items(session, all_items=True)}
    assert names == {"Owned"}
