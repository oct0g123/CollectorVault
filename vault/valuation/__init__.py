"""Pluggable valuation providers.

The provider contract lives in ``base.py``. The manual provider is always
available; the eBay Browse provider (Session 4) needs API keys; BrickLink
(Session 5) is not built yet.
"""

from __future__ import annotations

from .base import ValuationProvider, ValuationResult


def get_provider(name: str) -> ValuationProvider:
    """Return a provider instance by name. Raises ``ValueError`` for unknown
    or not-yet-implemented providers."""
    key = (name or "").lower()
    if key == "manual":
        from .manual import ManualProvider

        return ManualProvider()
    if key == "ebay":
        from .ebay import EbayProvider

        return EbayProvider()
    if key == "bricklink":
        from .bricklink import BrickLinkProvider

        return BrickLinkProvider()
    if key == "auto":
        from .auto import AutoProvider

        return AutoProvider()
    raise ValueError(f"Unknown valuation provider: {name!r}")


__all__ = ["ValuationProvider", "ValuationResult", "get_provider"]
