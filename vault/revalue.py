"""Batch revaluation: run a provider over a set of items, append valuations,
and report significant value changes.

A single failed item never aborts the run (the provider returns ``None`` on
failure); it's recorded as skipped and the batch continues. Moves beyond a
threshold (default 15%, per brief §7) are flagged in the report so a scheduled
``vault revalue --all`` can surface what actually moved.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Category, Item, Status, Valuation
from .valuation.base import ValuationProvider

FLAG_THRESHOLD = 0.15


@dataclass
class ValueChange:
    item_id: int
    name: str
    category: str
    old_value: Optional[Decimal]
    new_value: Decimal
    sample_size: Optional[int]
    source: str
    pct_change: Optional[float]
    flagged: bool


@dataclass
class Skip:
    item_id: int
    name: str
    reason: str


@dataclass
class RevalueReport:
    provider: str
    changes: list[ValueChange] = field(default_factory=list)
    skipped: list[Skip] = field(default_factory=list)

    @property
    def updated_count(self) -> int:
        return len(self.changes)

    @property
    def skipped_count(self) -> int:
        return len(self.skipped)

    @property
    def flagged(self) -> list[ValueChange]:
        return [c for c in self.changes if c.flagged]


def select_items(
    session: Session,
    *,
    all_items: bool = False,
    category: Optional[Category] = None,
    item_id: Optional[int] = None,
    include_wishlist: bool = False,
) -> list[Item]:
    """Pick the items to revalue. Defaults to owned items; ``--item`` overrides
    everything and ``--category`` narrows. Sold items are never revalued."""
    stmt = select(Item).options(selectinload(Item.valuations))
    if item_id is not None:
        stmt = stmt.where(Item.id == item_id)
    else:
        statuses = [Status.owned] + ([Status.wishlist] if include_wishlist else [])
        stmt = stmt.where(Item.status.in_(statuses))
        if category is not None:
            stmt = stmt.where(Item.category == category)
    return list(session.execute(stmt).scalars().unique().all())


def revalue_items(
    session: Session,
    provider: ValuationProvider,
    items: list[Item],
    *,
    threshold: float = FLAG_THRESHOLD,
) -> RevalueReport:
    report = RevalueReport(provider=getattr(provider, "name", "?"))
    for item in items:
        old_value = item.current_value
        try:
            result = provider.get_valuation(item)
        except Exception as exc:  # noqa: BLE001 - providers shouldn't raise, but be safe
            report.skipped.append(Skip(item.id, item.name, f"error: {exc}"))
            continue
        if result is None:
            report.skipped.append(Skip(item.id, item.name, "no value returned"))
            continue

        item.valuations.append(
            Valuation(
                value=result.value,
                low=result.low,
                high=result.high,
                source=result.source,
                sample_size=result.sample_size,
                notes=result.notes,
            )
        )

        pct: Optional[float] = None
        if old_value is not None and old_value != 0:
            pct = float((result.value - old_value) / old_value)
        flagged = pct is not None and abs(pct) >= threshold
        report.changes.append(
            ValueChange(
                item_id=item.id,
                name=item.name,
                category=item.category.value,
                old_value=old_value,
                new_value=result.value,
                sample_size=result.sample_size,
                source=result.source.value,
                pct_change=pct,
                flagged=flagged,
            )
        )
    session.flush()
    # Biggest movers first.
    report.changes.sort(key=lambda c: abs(c.pct_change) if c.pct_change is not None else 0, reverse=True)
    return report
