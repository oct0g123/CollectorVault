"""Insurance-grade PDF export.

A single document an insurer (or you) can use to substantiate the collection:
a summary page with totals and a per-category breakdown, followed by one row
per item — primary photo, description, serial/cert numbers, acquired price, and
current value. Built with reportlab (pure-Python, no system dependencies).

Owned items only by default: insurance covers what you currently hold.
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .config import get_settings
from .models import Category, Item, Status, money_str

ZERO = Decimal("0.00")

# Palette echoing the app's dark teal accent, but on white for print.
ACCENT = colors.HexColor("#1c8a7e")
HAIRLINE = colors.HexColor("#d0d7de")
MUTED = colors.HexColor("#57606a")


def _detail_line(item: Item) -> str:
    if item.card_details:
        c = item.card_details
        bits = [c.year, c.brand, f"#{c.card_number}" if c.card_number else None, c.parallel]
        if c.graded and c.grading_company and c.grade:
            bits.append(f"{c.grading_company.value} {c.grade}")
        return " · ".join(b for b in bits if b)
    if item.lego_details:
        l = item.lego_details
        bits = [f"Set {l.set_number}" if l.set_number else None, l.theme,
                l.condition.value.replace("_", " ") if l.condition else None,
                f"{l.piece_count} pcs" if l.piece_count else None]
        return " · ".join(b for b in bits if b)
    if item.train_details:
        t = item.train_details
        bits = [t.manufacturer, t.product_number, t.road_name,
                t.item_type.value if t.item_type else None,
                f"{t.scale} scale" if t.scale else None]
        return " · ".join(b for b in bits if b)
    return ""


def _serial_cert(item: Item) -> str:
    if item.card_details:
        c = item.card_details
        parts = []
        if c.cert_number:
            parts.append(f"Cert {c.cert_number}")
        if c.serial_numbered:
            parts.append(f"Serial {c.serial_numbered}")
        return "\n".join(parts)
    return ""


def _thumb_flowable(item: Item, max_size: float):
    """Return a reportlab Image for the item's primary photo, or None."""
    if not item.photos:
        return None
    photo = next((p for p in item.photos if p.is_primary), item.photos[0])
    rel = photo.thumb_path or photo.file_path
    path = get_settings().home / rel
    if not path.exists():
        return None
    try:
        from reportlab.lib.utils import ImageReader

        iw, ih = ImageReader(str(path)).getSize()
        scale = min(max_size / iw, max_size / ih)
        return Image(str(path), width=iw * scale, height=ih * scale)
    except Exception:
        return None


def inventory_pdf(session: Session, include_wishlist: bool = False) -> bytes:
    statuses = [Status.owned] + ([Status.wishlist] if include_wishlist else [])
    items = (
        session.execute(
            select(Item)
            .where(Item.status.in_(statuses))
            .options(
                selectinload(Item.card_details),
                selectinload(Item.lego_details),
                selectinload(Item.train_details),
                selectinload(Item.photos),
                selectinload(Item.valuations),
            )
            .order_by(Item.category, Item.name)
        )
        .scalars()
        .unique()
        .all()
    )

    styles = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=styles["BodyText"], fontSize=8.5, leading=11)
    cell_name = ParagraphStyle("name", parent=cell, fontName="Helvetica-Bold", fontSize=9)
    cell_muted = ParagraphStyle("muted", parent=cell, textColor=MUTED, fontSize=7.5, leading=9)
    title = ParagraphStyle("title", parent=styles["Title"], textColor=ACCENT)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], textColor=colors.HexColor("#24292f"))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=letter, title="Collection Insurance Inventory",
        leftMargin=0.6 * inch, rightMargin=0.6 * inch,
        topMargin=0.6 * inch, bottomMargin=0.6 * inch,
    )
    story = []

    # ---- Summary page ----
    story.append(Paragraph("Collection Insurance Inventory", title))
    story.append(Paragraph(f"Generated {date.today().isoformat()}", cell_muted))
    story.append(Spacer(1, 0.25 * inch))

    total_cost = total_value = ZERO
    by_cat: dict[str, dict] = {}
    for it in items:
        c = by_cat.setdefault(it.category.value, {"n": 0, "cost": ZERO, "value": ZERO})
        c["n"] += 1
        if it.acquired_price is not None:
            total_cost += it.acquired_price
            c["cost"] += it.acquired_price
        cv = it.current_value
        if cv is not None:
            total_value += cv
            c["value"] += cv

    summary_rows = [["Category", "Items", "Cost basis", "Current value"]]
    for cat in Category:
        c = by_cat.get(cat.value)
        if not c:
            continue
        summary_rows.append([
            cat.value.replace("_", " "), str(c["n"]),
            f"${money_str(c['cost'])}", f"${money_str(c['value'])}",
        ])
    summary_rows.append([
        "Total", str(len(items)), f"${money_str(total_cost)}", f"${money_str(total_value)}",
    ])

    summary = Table(summary_rows, colWidths=[2.4 * inch, 0.9 * inch, 1.6 * inch, 1.6 * inch])
    summary.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEABOVE", (0, -1), (-1, -1), 1, HAIRLINE),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f6f8fa")]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(summary)
    story.append(Spacer(1, 0.3 * inch))
    story.append(Paragraph("Itemized inventory", h2))
    story.append(Spacer(1, 0.1 * inch))

    # ---- Itemized rows ----
    header = ["Photo", "Item", "Serial / cert", "Paid", "Value"]
    rows = [header]
    for it in items:
        thumb = _thumb_flowable(it, 0.85 * inch)
        name_cell = [Paragraph(it.name, cell_name)]
        detail = _detail_line(it)
        if detail:
            name_cell.append(Paragraph(detail, cell_muted))
        if it.location:
            name_cell.append(Paragraph(f"Location: {it.location}", cell_muted))
        rows.append([
            thumb or Paragraph("—", cell_muted),
            name_cell,
            Paragraph(_serial_cert(it).replace("\n", "<br/>") or "—", cell),
            Paragraph(f"${money_str(it.acquired_price)}" if it.acquired_price is not None else "—", cell),
            Paragraph(f"${money_str(it.current_value)}" if it.current_value is not None else "—", cell),
        ])

    table = Table(
        rows,
        colWidths=[1.0 * inch, 3.0 * inch, 1.3 * inch, 0.85 * inch, 0.85 * inch],
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#24292f")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.5, HAIRLINE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f6f8fa")]),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(table)

    if not items:
        story.append(Paragraph("No items to report.", cell_muted))

    doc.build(story)
    return buf.getvalue()
