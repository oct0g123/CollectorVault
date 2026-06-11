"""Shared read helpers and small domain functions used by the CLI (and later
the web API). Keeping the value/P&L math here means the CLI ``stats`` command
and the future dashboard compute totals the same way.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import (
    Category,
    Item,
    Status,
    Tag,
)

ZERO = Decimal("0.00")


def build_search_query(item: Item) -> str:
    """Auto-generate a sensible default valuation query from an item's fields.

    Bad queries produce garbage comps (brief §8), so this is a best-effort
    starting point the owner is expected to refine per-item. Falls back to the
    display name when category details are sparse.
    """
    parts: list[str] = []
    if item.category == Category.sports_card and item.card_details:
        d = item.card_details
        parts = [d.year, d.brand, d.player, d.card_number, d.parallel]
        if d.graded and d.grading_company and d.grade:
            parts.append(f"{d.grading_company.value} {d.grade}")
    elif item.category == Category.lego and item.lego_details:
        d = item.lego_details
        parts = ["LEGO", d.set_number, d.theme]
    elif item.category == Category.train and item.train_details:
        d = item.train_details
        parts = [d.manufacturer, d.product_number, d.road_name, d.scale, "scale"]

    query = " ".join(p.strip() for p in parts if p and str(p).strip())
    return query or item.name


@dataclass
class CategoryStats:
    category: Category
    count: int = 0
    cost_basis: Decimal = ZERO
    current_value: Decimal = ZERO

    @property
    def gain(self) -> Decimal:
        return self.current_value - self.cost_basis

    @property
    def gain_pct(self) -> Optional[float]:
        if self.cost_basis == ZERO:
            return None
        return float(self.gain / self.cost_basis)


@dataclass
class CollectionStats:
    by_category: dict[Category, CategoryStats] = field(default_factory=dict)
    valued_count: int = 0
    unvalued_count: int = 0

    @property
    def total_count(self) -> int:
        return sum(c.count for c in self.by_category.values())

    @property
    def total_cost(self) -> Decimal:
        return sum((c.cost_basis for c in self.by_category.values()), ZERO)

    @property
    def total_value(self) -> Decimal:
        return sum((c.current_value for c in self.by_category.values()), ZERO)

    @property
    def total_gain(self) -> Decimal:
        return self.total_value - self.total_cost

    @property
    def total_gain_pct(self) -> Optional[float]:
        if self.total_cost == ZERO:
            return None
        return float(self.total_gain / self.total_cost)


def compute_stats(session: Session, include_wishlist: bool = False) -> CollectionStats:
    """Aggregate cost basis and current value per category.

    Only ``owned`` items count toward collection totals. ``sold`` items are
    excluded (their P&L is realized, tracked separately in a later phase), and
    ``wishlist`` items are excluded unless explicitly requested.
    """
    statuses = [Status.owned]
    if include_wishlist:
        statuses.append(Status.wishlist)

    items = (
        session.execute(
            select(Item)
            .where(Item.status.in_(statuses))
            .options(selectinload(Item.valuations))
        )
        .scalars()
        .all()
    )

    stats = CollectionStats()
    for item in items:
        cat = stats.by_category.setdefault(item.category, CategoryStats(item.category))
        cat.count += 1
        if item.acquired_price is not None:
            cat.cost_basis += item.acquired_price
        value = item.current_value
        if value is not None:
            cat.current_value += value
            stats.valued_count += 1
        else:
            stats.unvalued_count += 1
    return stats


def get_or_create_tags(session: Session, names: Iterable[str]) -> list[Tag]:
    """Return Tag rows for the given names, creating any that don't exist."""
    result: list[Tag] = []
    for raw in names:
        name = raw.strip()
        if not name:
            continue
        tag = session.execute(
            select(Tag).where(Tag.name == name)
        ).scalar_one_or_none()
        if tag is None:
            tag = Tag(name=name)
            session.add(tag)
        result.append(tag)
    return result
