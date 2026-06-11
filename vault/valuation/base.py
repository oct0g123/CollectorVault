"""Valuation provider interface.

Every provider takes an :class:`~vault.models.Item` and returns a value
estimate (or ``None`` if it can't price the item). Per brief §8, providers must
be defensive: rate-limit themselves, retry with backoff, and *never* crash a
batch run because one item failed — log and continue. The concrete eBay /
BrickLink implementations land in later sessions; this just pins the contract.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from ..models import Item, ValuationSource


@dataclass
class ValuationResult:
    """A provider's estimate for one item. Maps onto a ``valuations`` row."""

    value: Decimal
    source: ValuationSource
    low: Optional[Decimal] = None
    high: Optional[Decimal] = None
    sample_size: Optional[int] = None
    notes: Optional[str] = None


class ValuationProvider(ABC):
    """Base class for all valuation providers."""

    #: Stable identifier used to select the provider from the CLI/config.
    name: str = "base"

    @abstractmethod
    def get_valuation(self, item: Item) -> Optional[ValuationResult]:
        """Return an estimate for ``item``, or ``None`` if it can't be priced.

        Implementations must not raise for ordinary failures (network errors,
        no comps found); they should return ``None`` so batch runs continue.
        """
        raise NotImplementedError
