"""Valuation math: turning a bag of asking prices into a value estimate.

Kept free of any I/O so it can be unit-tested in isolation (acceptance bar
calls out trimmed-median and discount-factor tests). The approach, per brief
§8: active listings skew high, so take a *trimmed median* of asking prices to
shrug off outliers (junk listings, mispriced lots), then apply a discount
factor to approximate realistic sale prices.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, Optional

CENTS = Decimal("0.01")


def _to_decimals(values: Iterable) -> list[Decimal]:
    out: list[Decimal] = []
    for v in values:
        try:
            d = v if isinstance(v, Decimal) else Decimal(str(v))
        except Exception:
            continue
        if d > 0:
            out.append(d)
    return out


def trim(values: Iterable, fraction: float = 0.1) -> list[Decimal]:
    """Return the sorted values with ``fraction`` of items removed from *each*
    end. Trimming is skipped when it would leave nothing.
    """
    vals = sorted(_to_decimals(values))
    n = len(vals)
    if n == 0:
        return []
    k = int(n * fraction)
    if k == 0 or n - 2 * k < 1:
        return vals
    return vals[k : n - k]


def median(values: Iterable) -> Optional[Decimal]:
    vals = sorted(_to_decimals(values))
    n = len(vals)
    if n == 0:
        return None
    mid = n // 2
    if n % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2


def trimmed_median(values: Iterable, fraction: float = 0.1) -> Optional[Decimal]:
    """Median of the values after trimming ``fraction`` off each end."""
    return median(trim(values, fraction))


def percentile(values: Iterable, p: float) -> Optional[Decimal]:
    """Linear-interpolated percentile (``p`` in 0–100). Robust to outliers
    regardless of sample size, unlike min/max of a small trimmed set."""
    vals = sorted(_to_decimals(values))
    n = len(vals)
    if n == 0:
        return None
    if n == 1:
        return vals[0]
    rank = (Decimal(str(p)) / 100) * (n - 1)
    lo = int(rank)
    hi = min(lo + 1, n - 1)
    frac = rank - lo
    return vals[lo] + (vals[hi] - vals[lo]) * frac


def _q(value: Decimal) -> Decimal:
    return value.quantize(CENTS, rounding=ROUND_HALF_UP)


@dataclass
class Estimate:
    """Result of estimating value from a set of active asking prices."""

    raw_median: Decimal      # trimmed median of asking prices (undiscounted)
    adjusted: Decimal        # raw_median × discount  → the headline value
    low: Decimal             # discounted low of the trimmed range
    high: Decimal            # discounted high of the trimmed range
    sample_size: int         # number of comps considered (before trimming)
    trimmed_count: int       # number of comps after trimming
    discount: Decimal


def estimate_from_prices(
    prices: Iterable,
    discount: Decimal = Decimal("0.85"),
    fraction: float = 0.1,
) -> Optional[Estimate]:
    """Estimate value from active-listing asking prices.

    Returns ``None`` if there are no usable prices. The headline value is the
    discounted trimmed median; ``low``/``high`` are the discounted ends of the
    trimmed range, giving a rough confidence band.
    """
    cleaned = _to_decimals(prices)
    if not cleaned:
        return None
    trimmed = trim(cleaned, fraction)
    raw = median(trimmed)
    if raw is None:
        return None
    # Confidence band is the discounted interquartile range (25th–75th pct) of
    # the full cleaned set — robust to outliers even when there are too few
    # comps to trim.
    low = percentile(cleaned, 25) * discount
    high = percentile(cleaned, 75) * discount
    return Estimate(
        raw_median=_q(raw),
        adjusted=_q(raw * discount),
        low=_q(low),
        high=_q(high),
        sample_size=len(cleaned),
        trimmed_count=len(trimmed),
        discount=discount,
    )
