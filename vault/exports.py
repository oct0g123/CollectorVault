"""Inventory export.

Session 3 ships CSV (full inventory, every status). Insurance PDF lands in
Session 5. Money is written as plain decimal strings (no currency symbols or
thousands separators) so the file round-trips cleanly into a spreadsheet.
"""

from __future__ import annotations

import csv
import io
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Item, money_str

ZERO = Decimal("0.00")

# Stable column order. Category-specific detail fields are flattened into a
# single set of columns; only the ones relevant to a row are populated.
FIELDNAMES = [
    "id", "category", "name", "status", "location", "quantity",
    "acquired_date", "acquired_price", "acquired_from",
    "sold_date", "sold_price",
    "current_value", "gain", "gain_pct",
    "search_query", "tags", "description", "primary_photo",
    # card
    "player", "year", "brand", "card_number", "parallel",
    "graded", "grading_company", "grade", "cert_number", "serial_numbered",
    # lego
    "set_number", "theme", "piece_count", "minifig_count",
    "lego_condition", "has_box", "has_instructions", "retired", "retirement_date",
    # train
    "scale", "road_name", "train_item_type", "manufacturer",
    "product_number", "dcc_equipped", "train_condition",
]


def _enum(v):
    return v.value if v is not None and hasattr(v, "value") else v


def _row(item: Item) -> dict:
    cv = item.current_value
    cost = item.acquired_price
    gain = (cv - cost) if (cv is not None and cost is not None) else None
    gain_pct = (
        round(float(gain / cost), 4) if (gain is not None and cost and cost != ZERO) else None
    )
    primary = None
    if item.photos:
        p = next((p for p in item.photos if p.is_primary), item.photos[0])
        primary = p.file_path

    row = {
        "id": item.id,
        "category": item.category.value,
        "name": item.name,
        "status": item.status.value,
        "location": item.location,
        "quantity": item.quantity,
        "acquired_date": item.acquired_date.isoformat() if item.acquired_date else None,
        "acquired_price": money_str(cost),
        "acquired_from": item.acquired_from,
        "sold_date": item.sold_date.isoformat() if item.sold_date else None,
        "sold_price": money_str(item.sold_price),
        "current_value": money_str(cv),
        "gain": money_str(gain),
        "gain_pct": gain_pct,
        "search_query": item.search_query,
        "tags": ", ".join(sorted(t.name for t in item.tags)),
        "description": item.description,
        "primary_photo": primary,
    }
    if item.card_details:
        c = item.card_details
        row.update(
            player=c.player, year=c.year, brand=c.brand, card_number=c.card_number,
            parallel=c.parallel, graded=c.graded, grading_company=_enum(c.grading_company),
            grade=c.grade, cert_number=c.cert_number, serial_numbered=c.serial_numbered,
        )
    if item.lego_details:
        l = item.lego_details
        row.update(
            set_number=l.set_number, theme=l.theme, piece_count=l.piece_count,
            minifig_count=l.minifig_count, lego_condition=_enum(l.condition),
            has_box=l.has_box, has_instructions=l.has_instructions, retired=l.retired,
            retirement_date=l.retirement_date.isoformat() if l.retirement_date else None,
        )
    if item.train_details:
        t = item.train_details
        row.update(
            scale=t.scale, road_name=t.road_name, train_item_type=_enum(t.item_type),
            manufacturer=t.manufacturer, product_number=t.product_number,
            dcc_equipped=t.dcc_equipped, train_condition=t.condition,
        )
    return row


def inventory_csv(session: Session) -> str:
    """Return the full inventory as CSV text (all items, every status)."""
    items = (
        session.execute(
            select(Item).options(
                selectinload(Item.card_details),
                selectinload(Item.lego_details),
                selectinload(Item.train_details),
                selectinload(Item.photos),
                selectinload(Item.valuations),
                selectinload(Item.tags),
            ).order_by(Item.category, Item.name)
        )
        .scalars()
        .unique()
        .all()
    )
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDNAMES, extrasaction="ignore")
    writer.writeheader()
    for item in items:
        writer.writerow(_row(item))
    return buf.getvalue()
