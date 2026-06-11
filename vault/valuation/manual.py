"""Manual valuation provider — always available, no network or API key.

This is the fallback the brief leans on for true sold comps: a human checks
eBay sold listings (via the deep link surfaced in the UI) and types in the
number. It's also the provider behind the web UI's "manual valuation entry".
"""

from __future__ import annotations

import urllib.parse
from decimal import Decimal
from typing import Optional

from ..models import Item, ValuationSource
from .base import ValuationProvider, ValuationResult

EBAY_SOLD_SEARCH = "https://www.ebay.com/sch/i.html"


def ebay_sold_listings_url(item: Item) -> str:
    """Deep link to a pre-built eBay *sold listings* search for this item, so
    the owner can eyeball real comps in one click (LH_Sold / LH_Complete)."""
    query = item.search_query or item.name
    params = {"_nkw": query, "LH_Sold": "1", "LH_Complete": "1"}
    return f"{EBAY_SOLD_SEARCH}?{urllib.parse.urlencode(params)}"


class ManualProvider(ValuationProvider):
    name = "manual"

    def record(
        self,
        value: Decimal,
        *,
        low: Optional[Decimal] = None,
        high: Optional[Decimal] = None,
        notes: Optional[str] = None,
    ) -> ValuationResult:
        """Build a manual valuation result from a human-entered number."""
        return ValuationResult(
            value=value,
            source=ValuationSource.manual,
            low=low,
            high=high,
            sample_size=None,
            notes=notes,
        )

    def get_valuation(self, item: Item) -> Optional[ValuationResult]:
        # Manual entry has no automatic value to fetch.
        return None
