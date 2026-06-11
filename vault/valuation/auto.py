"""Auto provider: route each item to the best available source.

Per brief §7, BrickLink is preferred for Lego when configured (real sold data),
falling back to eBay for everything else (and for Lego if BrickLink yields
nothing). Lets ``vault revalue --all --provider auto`` do the sensible thing
across a mixed collection in one pass.
"""

from __future__ import annotations

from typing import Optional

from ..models import Category, Item
from .base import ValuationProvider, ValuationResult
from .bricklink import BrickLinkProvider
from .ebay import EbayProvider


class AutoProvider(ValuationProvider):
    name = "auto"

    def __init__(self) -> None:
        self.ebay = EbayProvider()
        self.bricklink = BrickLinkProvider()

    @property
    def configured(self) -> bool:
        return self.ebay.configured or self.bricklink.configured

    def get_valuation(self, item: Item) -> Optional[ValuationResult]:
        if item.category == Category.lego and self.bricklink.configured:
            result = self.bricklink.get_valuation(item)
            if result is not None:
                return result
        return self.ebay.get_valuation(item)
