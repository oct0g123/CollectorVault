"""Insurance PDF export, BrickLink provider, and auto-routing."""

from __future__ import annotations

from decimal import Decimal

import pytest

from vault.models import (
    Category,
    Item,
    LegoCondition,
    LegoDetails,
    Status,
    Valuation,
    ValuationSource,
)


# --------------------------------------------------------------------------- #
# Insurance PDF
# --------------------------------------------------------------------------- #

def test_inventory_pdf_is_valid_and_nonempty(session):
    from vault.pdf_export import inventory_pdf

    it = Item(category=Category.lego, name="Hogwarts Castle", status=Status.owned,
              acquired_price=Decimal("400"))
    it.lego_details = LegoDetails(set_number="71043", theme="Harry Potter",
                                  condition=LegoCondition.sealed, piece_count=6020)
    it.valuations.append(Valuation(value=Decimal("480"), source=ValuationSource.manual))
    session.add(it)
    session.commit()

    data = inventory_pdf(session)
    assert data[:5] == b"%PDF-"
    assert len(data) > 1500


def test_inventory_pdf_empty_collection_still_valid(session):
    from vault.pdf_export import inventory_pdf
    data = inventory_pdf(session)
    assert data[:5] == b"%PDF-"


# --------------------------------------------------------------------------- #
# BrickLink: OAuth + parsing + selection
# --------------------------------------------------------------------------- #

def test_oauth1_header_is_deterministic_and_well_formed():
    from vault.valuation.bricklink import oauth1_header

    h1 = oauth1_header("GET", "https://api.bricklink.com/api/store/v1/items/SET/75192-1/price",
                       {"guide_type": "sold"}, "ck", "cs", "tok", "tsec",
                       nonce="abc", timestamp="1700000000")
    h2 = oauth1_header("GET", "https://api.bricklink.com/api/store/v1/items/SET/75192-1/price",
                       {"guide_type": "sold"}, "ck", "cs", "tok", "tsec",
                       nonce="abc", timestamp="1700000000")
    assert h1 == h2                       # deterministic for fixed nonce/timestamp
    assert h1.startswith("OAuth ")
    assert 'oauth_signature_method="HMAC-SHA1"' in h1
    assert 'oauth_consumer_key="ck"' in h1
    assert "oauth_signature=" in h1


def test_normalize_set_number():
    from vault.valuation.bricklink import normalize_set_number
    assert normalize_set_number("75192") == "75192-1"
    assert normalize_set_number("75192-1") == "75192-1"
    assert normalize_set_number(" 10261 ") == "10261-1"


def test_result_from_guide_uses_qty_avg_and_quantity():
    from vault.valuation.bricklink import _result_from_guide

    data = {
        "qty_avg_price": "512.3400", "avg_price": "500.0000",
        "min_price": "450.0000", "max_price": "650.0000", "total_quantity": "37",
    }
    r = _result_from_guide(data, "N")
    assert r.source == ValuationSource.bricklink
    assert r.value == Decimal("512.3400")
    assert r.low == Decimal("450.0000")
    assert r.high == Decimal("650.0000")
    assert r.sample_size == 37


def test_result_from_guide_none_when_no_data():
    from vault.valuation.bricklink import _result_from_guide
    assert _result_from_guide(None, "N") is None
    assert _result_from_guide({"qty_avg_price": "0.0000"}, "N") is None


def _bricklink_provider(monkeypatch):
    for k in ["CONSUMER_KEY", "CONSUMER_SECRET", "TOKEN", "TOKEN_SECRET"]:
        monkeypatch.setenv(f"BRICKLINK_{k}", k.lower())
    from vault import config
    config.get_settings.cache_clear()
    from vault.valuation.bricklink import BrickLinkProvider
    return BrickLinkProvider()


def _lego_item(set_number="75192", condition=LegoCondition.sealed):
    it = Item(category=Category.lego, name="Set")
    it.id = 1
    it.lego_details = LegoDetails(set_number=set_number, condition=condition)
    return it


def test_bricklink_get_valuation_new_vs_used(monkeypatch):
    prov = _bricklink_provider(monkeypatch)
    captured = {}

    def fake_fetch(set_no, new_or_used):
        captured["set_no"] = set_no
        captured["nou"] = new_or_used
        return {"qty_avg_price": "300.00", "total_quantity": "12"}

    monkeypatch.setattr(prov, "_fetch_price_guide", fake_fetch)

    sealed = prov.get_valuation(_lego_item(condition=LegoCondition.sealed))
    assert sealed.value == Decimal("300.00") and captured["nou"] == "N"

    used = prov.get_valuation(_lego_item(condition=LegoCondition.built_complete))
    assert captured["nou"] == "U"


def test_bricklink_ignores_non_lego_and_unconfigured(monkeypatch):
    prov = _bricklink_provider(monkeypatch)
    monkeypatch.setattr(prov, "_fetch_price_guide", lambda *a: {"qty_avg_price": "9"})
    card = Item(category=Category.sports_card, name="card"); card.id = 2
    assert prov.get_valuation(card) is None       # not lego

    monkeypatch.delenv("BRICKLINK_TOKEN", raising=False)
    from vault import config
    config.get_settings.cache_clear()
    from vault.valuation.bricklink import BrickLinkProvider
    assert BrickLinkProvider().get_valuation(_lego_item()) is None  # unconfigured


def test_bricklink_swallows_errors(monkeypatch):
    prov = _bricklink_provider(monkeypatch)
    def boom(*a):
        raise RuntimeError("down")
    monkeypatch.setattr(prov, "_fetch_price_guide", boom)
    assert prov.get_valuation(_lego_item()) is None


# --------------------------------------------------------------------------- #
# Auto provider routing
# --------------------------------------------------------------------------- #

def test_auto_prefers_bricklink_for_lego(monkeypatch):
    from vault.valuation.auto import AutoProvider
    from vault.valuation.base import ValuationResult

    auto = AutoProvider()
    # Force both sub-providers to "configured" with stubbed results.
    monkeypatch.setattr(type(auto.bricklink), "configured", property(lambda self: True))
    monkeypatch.setattr(type(auto.ebay), "configured", property(lambda self: True))
    monkeypatch.setattr(auto.bricklink, "get_valuation",
                        lambda item: ValuationResult(value=Decimal("99"), source=ValuationSource.bricklink))
    monkeypatch.setattr(auto.ebay, "get_valuation",
                        lambda item: ValuationResult(value=Decimal("1"), source=ValuationSource.ebay_active))

    r = auto.get_valuation(_lego_item())
    assert r.source == ValuationSource.bricklink and r.value == Decimal("99")


def test_auto_falls_back_to_ebay_for_cards(monkeypatch):
    from vault.valuation.auto import AutoProvider
    from vault.valuation.base import ValuationResult

    auto = AutoProvider()
    monkeypatch.setattr(type(auto.bricklink), "configured", property(lambda self: True))
    monkeypatch.setattr(type(auto.ebay), "configured", property(lambda self: True))
    monkeypatch.setattr(auto.ebay, "get_valuation",
                        lambda item: ValuationResult(value=Decimal("42"), source=ValuationSource.ebay_active))

    card = Item(category=Category.sports_card, name="card"); card.id = 3
    r = auto.get_valuation(card)
    assert r.source == ValuationSource.ebay_active
