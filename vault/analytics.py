"""Dashboard analytics.

Everything here is derived from the append-only ``valuations`` log and the
items' acquisition data — there is no separate snapshot table. The
value-over-time series is reconstructed by replaying valuation events in time
order: at any date an item contributes its most recent valuation as of that
date (and $0 before its first), which is exactly the "sum of latest
valuations, snapshotted" the brief asks for.

Only ``owned`` items count toward dashboard figures (sold items are realized,
wishlist is aspirational), matching ``compute_stats``.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Item, Status, money_str

ZERO = Decimal("0.00")


def _primary_thumb(item: Item) -> Optional[str]:
    if not item.photos:
        return None
    primary = next((p for p in item.photos if p.is_primary), item.photos[0])
    return primary.thumb_path or primary.file_path


def _item_brief(item: Item) -> dict:
    cv = item.current_value
    cost = item.acquired_price
    gain = (cv - cost) if (cv is not None and cost is not None) else None
    gain_pct = (
        float(gain / cost) if (gain is not None and cost and cost != ZERO) else None
    )
    return {
        "id": item.id,
        "name": item.name,
        "category": item.category.value,
        "acquired_price": money_str(cost),
        "current_value": money_str(cv),
        "gain": money_str(gain),
        "gain_pct": gain_pct,
        "thumb_path": _primary_thumb(item),
    }


def _value_over_time(items: list[Item]) -> list[dict]:
    """Reconstruct portfolio value and cost basis over time.

    Returns a step series sampled at every date on which something changed
    (an acquisition or a new valuation), so the line chart shows the real
    history without a snapshot table.
    """
    # Collect the events that move the two lines.
    val_events: list[tuple[date, int, Decimal]] = []
    for it in items:
        for v in it.valuations:
            val_events.append((v.recorded_at.date(), it.id, v.value))
    val_events.sort(key=lambda e: e[0])

    # Cost basis steps up when an item is acquired (fallback: created date).
    cost_events: list[tuple[date, Decimal]] = []
    for it in items:
        if it.acquired_price is None:
            continue
        d = it.acquired_date or it.created_at.date()
        cost_events.append((d, it.acquired_price))
    cost_events.sort(key=lambda e: e[0])

    all_dates = sorted({d for d, *_ in val_events} | {d for d, _ in cost_events})
    if not all_dates:
        return []

    latest_val: dict[int, Decimal] = {}
    series: list[dict] = []
    vi = ci = 0
    running_cost = ZERO
    for d in all_dates:
        while vi < len(val_events) and val_events[vi][0] <= d:
            _, item_id, value = val_events[vi]
            latest_val[item_id] = value
            vi += 1
        while ci < len(cost_events) and cost_events[ci][0] <= d:
            running_cost += cost_events[ci][1]
            ci += 1
        total_value = sum(latest_val.values(), ZERO)
        series.append(
            {"date": d.isoformat(), "value": money_str(total_value), "cost": money_str(running_cost)}
        )
    return series


def dashboard(session: Session, include_wishlist: bool = False) -> dict:
    statuses = [Status.owned] + ([Status.wishlist] if include_wishlist else [])
    items = (
        session.execute(
            select(Item)
            .where(Item.status.in_(statuses))
            .options(selectinload(Item.valuations), selectinload(Item.photos))
        )
        .scalars()
        .unique()
        .all()
    )

    total_cost = ZERO
    total_value = ZERO
    by_category: dict[str, dict] = {}
    valued = unvalued = 0
    movers: list[tuple[Decimal, dict]] = []  # (gain, brief) for ranking

    for it in items:
        cat = by_category.setdefault(
            it.category.value, {"count": 0, "cost": ZERO, "value": ZERO}
        )
        cat["count"] += 1
        if it.acquired_price is not None:
            total_cost += it.acquired_price
            cat["cost"] += it.acquired_price
        cv = it.current_value
        if cv is not None:
            total_value += cv
            cat["value"] += cv
            valued += 1
        else:
            unvalued += 1
        if cv is not None and it.acquired_price is not None:
            movers.append((cv - it.acquired_price, _item_brief(it)))

    movers.sort(key=lambda m: m[0], reverse=True)
    gainers = [b for g, b in movers if g > 0][:5]
    losers = [b for g, b in movers if g < 0]
    losers = losers[-5:][::-1] if losers else []

    recent = sorted(items, key=lambda it: it.created_at, reverse=True)[:8]

    total_gain = total_value - total_cost
    return {
        "total_count": len(items),
        "total_cost": money_str(total_cost),
        "total_value": money_str(total_value),
        "total_gain": money_str(total_gain),
        "total_gain_pct": (float(total_gain / total_cost) if total_cost != ZERO else None),
        "valued_count": valued,
        "unvalued_count": unvalued,
        "by_category": {
            name: {
                "count": c["count"],
                "cost": money_str(c["cost"]),
                "value": money_str(c["value"]),
                "gain": money_str(c["value"] - c["cost"]),
            }
            for name, c in by_category.items()
        },
        "top_gainers": gainers,
        "top_losers": losers,
        "recent": [_item_brief(it) for it in recent],
        "value_over_time": _value_over_time(items),
    }
