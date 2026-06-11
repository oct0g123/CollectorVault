"""FastAPI application: JSON API + static SPA.

Serves three things off one origin:
* ``/api/*``        — the JSON API the SPA talks to
* ``/photos/*``     — uploaded images and thumbnails (from $VAULT_HOME/photos)
* everything else   — the single-page frontend in ``vault/static/``

Bound to localhost only; there is no auth (by design, per the brief's
non-goals).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Iterator, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .config import ensure_dirs, get_settings
from .db import get_sessionmaker
from .models import (
    CardDetails,
    Category,
    Item,
    LegoDetails,
    Photo,
    Status,
    Tag,
    TrainDetails,
    Valuation,
    ValuationSource,
)
from .analytics import dashboard as build_dashboard
from .exports import inventory_csv
from .photos import UnsupportedImage, delete_photo_files, save_photo
from .queries import build_search_query, compute_stats, get_or_create_tags
from .schemas import ItemCreate, ItemRead, ItemUpdate, TagRead, ValuationCreate
from .valuation.manual import ebay_sold_listings_url

STATIC_DIR = Path(__file__).parent / "static"

ZERO = Decimal("0")

DETAIL_MODEL = {
    Category.sports_card: ("card_details", CardDetails),
    Category.lego: ("lego_details", LegoDetails),
    Category.train: ("train_details", TrainDetails),
}

app = FastAPI(title="Vault", docs_url="/api/docs", openapi_url="/api/openapi.json")


# --------------------------------------------------------------------------- #
# Dependencies & helpers
# --------------------------------------------------------------------------- #

def get_db() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


_LOAD_ALL = (
    selectinload(Item.card_details),
    selectinload(Item.lego_details),
    selectinload(Item.train_details),
    selectinload(Item.photos),
    selectinload(Item.valuations),
    selectinload(Item.tags),
)


def _get_item_or_404(session: Session, item_id: int) -> Item:
    item = session.execute(
        select(Item).where(Item.id == item_id).options(*_LOAD_ALL)
    ).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail=f"Item {item_id} not found")
    return item


def _to_read(item: Item) -> ItemRead:
    read = ItemRead.model_validate(item)
    read.ebay_sold_url = ebay_sold_listings_url(item)
    return read


def _apply_details(item: Item, payload) -> None:
    """Create/update the category-specific detail row from a create/update
    payload. Only the block matching the item's category is used."""
    attr, model = DETAIL_MODEL.get(item.category, (None, None))
    if attr is None:
        return
    incoming = getattr(payload, attr, None)
    if incoming is None:
        if getattr(item, attr) is None:
            setattr(item, attr, model())
        return
    existing = getattr(item, attr)
    if existing is None:
        existing = model()
        setattr(item, attr, existing)
    for field, value in incoming.model_dump(exclude_unset=True).items():
        setattr(existing, field, value)


# --------------------------------------------------------------------------- #
# Item endpoints
# --------------------------------------------------------------------------- #

@app.get("/api/items", response_model=list[ItemRead])
def list_items(
    db: Session = Depends(get_db),
    category: Optional[Category] = None,
    status: Optional[Status] = None,
    tag: Optional[str] = None,
    q: Optional[str] = None,
    sort: str = Query("name", pattern="^(name|value|gain|acquired|created)$"),
) -> list[ItemRead]:
    stmt = select(Item).options(*_LOAD_ALL)
    if category:
        stmt = stmt.where(Item.category == category)
    if status:
        stmt = stmt.where(Item.status == status)
    if tag:
        stmt = stmt.join(Item.tags).where(Tag.name == tag)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(Item.name.ilike(like) | Item.description.ilike(like))

    items = list(db.execute(stmt).scalars().unique().all())

    def gain(it: Item) -> Decimal:
        cv = it.current_value
        if cv is None or it.acquired_price is None:
            return ZERO
        return cv - it.acquired_price

    from datetime import date as _date

    keys = {
        "name": lambda it: it.name.lower(),
        "value": lambda it: it.current_value or ZERO,
        "gain": gain,
        "acquired": lambda it: it.acquired_date or _date.min,
        "created": lambda it: it.created_at,
    }
    items.sort(key=keys[sort], reverse=sort in {"value", "gain", "acquired", "created"})
    return [_to_read(it) for it in items]


@app.post("/api/items", response_model=ItemRead, status_code=201)
def create_item(payload: ItemCreate, db: Session = Depends(get_db)) -> ItemRead:
    data = payload.model_dump(
        exclude={"tags", "card_details", "lego_details", "train_details"}
    )
    item = Item(**data)
    _apply_details(item, payload)
    item.tags = get_or_create_tags(db, payload.tags)
    if not item.search_query:
        item.search_query = build_search_query(item)
    db.add(item)
    db.flush()
    return _to_read(item)


@app.get("/api/items/{item_id}", response_model=ItemRead)
def get_item(item_id: int, db: Session = Depends(get_db)) -> ItemRead:
    return _to_read(_get_item_or_404(db, item_id))


@app.patch("/api/items/{item_id}", response_model=ItemRead)
def update_item(
    item_id: int, payload: ItemUpdate, db: Session = Depends(get_db)
) -> ItemRead:
    item = _get_item_or_404(db, item_id)
    fields = payload.model_dump(
        exclude_unset=True,
        exclude={"tags", "card_details", "lego_details", "train_details"},
    )
    for field, value in fields.items():
        setattr(item, field, value)
    _apply_details(item, payload)
    if payload.tags is not None:
        item.tags = get_or_create_tags(db, payload.tags)
    db.flush()
    return _to_read(item)


@app.delete("/api/items/{item_id}", status_code=204)
def delete_item(item_id: int, db: Session = Depends(get_db)) -> None:
    item = _get_item_or_404(db, item_id)
    photo_files = [(p.file_path, p.thumb_path) for p in item.photos]
    db.delete(item)
    db.flush()
    for fp, tp in photo_files:
        delete_photo_files(fp, tp)


# --------------------------------------------------------------------------- #
# Photo endpoints
# --------------------------------------------------------------------------- #

@app.post("/api/items/{item_id}/photos", response_model=ItemRead, status_code=201)
async def upload_photos(
    item_id: int,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> ItemRead:
    item = _get_item_or_404(db, item_id)
    had_primary = any(p.is_primary for p in item.photos)
    for upload in files:
        try:
            file_path, thumb_path = save_photo(
                item_id, upload.file, upload.filename or "upload"
            )
        except UnsupportedImage as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        is_primary = not had_primary
        had_primary = True
        item.photos.append(
            Photo(file_path=file_path, thumb_path=thumb_path, is_primary=is_primary)
        )
    db.flush()
    return _to_read(item)


@app.post("/api/photos/{photo_id}/primary", response_model=ItemRead)
def set_primary_photo(photo_id: int, db: Session = Depends(get_db)) -> ItemRead:
    photo = db.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    item = _get_item_or_404(db, photo.item_id)
    for p in item.photos:
        p.is_primary = p.id == photo_id
    db.flush()
    return _to_read(item)


@app.delete("/api/photos/{photo_id}", response_model=ItemRead)
def delete_photo(photo_id: int, db: Session = Depends(get_db)) -> ItemRead:
    photo = db.get(Photo, photo_id)
    if photo is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    item_id = photo.item_id
    was_primary = photo.is_primary
    fp, tp = photo.file_path, photo.thumb_path
    db.delete(photo)
    db.flush()
    item = _get_item_or_404(db, item_id)
    # If we removed the primary, promote the first remaining photo.
    if was_primary and item.photos and not any(p.is_primary for p in item.photos):
        item.photos[0].is_primary = True
    db.flush()
    delete_photo_files(fp, tp)
    return _to_read(item)


# --------------------------------------------------------------------------- #
# Tags, meta, stats
# --------------------------------------------------------------------------- #

@app.get("/api/tags", response_model=list[TagRead])
def list_tags(db: Session = Depends(get_db)) -> list[Tag]:
    return list(db.execute(select(Tag).order_by(Tag.name)).scalars().all())


@app.get("/api/meta")
def meta() -> dict:
    """Enum values for building the frontend's dropdowns."""
    from .models import GradingCompany, LegoCondition, TrainItemType

    return {
        "categories": [c.value for c in Category],
        "statuses": [s.value for s in Status],
        "grading_companies": [g.value for g in GradingCompany],
        "lego_conditions": [c.value for c in LegoCondition],
        "train_item_types": [t.value for t in TrainItemType],
    }


@app.post("/api/items/{item_id}/valuations", response_model=ItemRead, status_code=201)
def add_valuation(
    item_id: int, payload: ValuationCreate, db: Session = Depends(get_db)
) -> ItemRead:
    """Append a manual valuation. Valuations are never updated in place — this
    adds a new row and becomes the item's current value."""
    item = _get_item_or_404(db, item_id)
    item.valuations.append(
        Valuation(
            value=payload.value,
            low=payload.low,
            high=payload.high,
            notes=payload.notes,
            source=ValuationSource.manual,
        )
    )
    db.flush()
    return _to_read(item)


@app.post("/api/items/{item_id}/revalue", response_model=ItemRead)
def revalue_item(
    item_id: int, provider: str = "ebay", db: Session = Depends(get_db)
) -> ItemRead:
    """Refresh a single item's value via a provider (the "Refresh value"
    button). 400 if the provider isn't configured; 422 if no comps were found."""
    from .valuation import get_provider

    item = _get_item_or_404(db, item_id)
    try:
        prov = get_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not getattr(prov, "configured", True):
        raise HTTPException(
            status_code=400,
            detail="The eBay provider isn't configured. Add EBAY_APP_ID and "
            "EBAY_CERT_ID to your .env, or enter a value manually.",
        )
    result = prov.get_valuation(item)
    if result is None:
        raise HTTPException(
            status_code=422,
            detail="No comparable active listings found. Try refining the search query.",
        )
    item.valuations.append(
        Valuation(
            value=result.value, low=result.low, high=result.high,
            source=result.source, sample_size=result.sample_size, notes=result.notes,
        )
    )
    db.flush()
    return _to_read(item)


@app.post("/api/revalue")
def revalue_batch(
    provider: str = "ebay",
    category: Optional[Category] = None,
    include_wishlist: bool = False,
    db: Session = Depends(get_db),
) -> dict:
    """Batch revaluation. Returns a summary report; significant moves flagged."""
    from .models import money_str
    from .revalue import revalue_items, select_items
    from .valuation import get_provider

    try:
        prov = get_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not getattr(prov, "configured", True):
        raise HTTPException(status_code=400, detail="The eBay provider isn't configured.")

    items = select_items(
        db, all_items=category is None, category=category, include_wishlist=include_wishlist
    )
    report = revalue_items(db, prov, items)

    def _change(c) -> dict:
        return {
            "item_id": c.item_id, "name": c.name, "category": c.category,
            "old_value": money_str(c.old_value), "new_value": money_str(c.new_value),
            "pct_change": c.pct_change, "sample_size": c.sample_size,
            "source": c.source, "flagged": c.flagged,
        }

    return {
        "provider": report.provider,
        "updated_count": report.updated_count,
        "skipped_count": report.skipped_count,
        "changes": [_change(c) for c in report.changes],
        "flagged": [_change(c) for c in report.flagged],
    }


@app.get("/api/dashboard")
def dashboard(
    include_wishlist: bool = False, db: Session = Depends(get_db)
) -> dict:
    return build_dashboard(db, include_wishlist=include_wishlist)


@app.get("/api/export/csv")
def export_csv(db: Session = Depends(get_db)) -> Response:
    from datetime import datetime

    csv_text = inventory_csv(db)
    stamp = datetime.now().strftime("%Y%m%d")
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="vault-inventory-{stamp}.csv"'},
    )


@app.get("/api/export/insurance-pdf")
def export_insurance_pdf(
    include_wishlist: bool = False, db: Session = Depends(get_db)
) -> Response:
    from datetime import datetime

    from .pdf_export import inventory_pdf

    data = inventory_pdf(db, include_wishlist=include_wishlist)
    stamp = datetime.now().strftime("%Y%m%d")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="vault-insurance-{stamp}.pdf"'},
    )


@app.get("/api/stats")
def stats(
    include_wishlist: bool = False, db: Session = Depends(get_db)
) -> dict:
    s = compute_stats(db, include_wishlist=include_wishlist)
    from .models import money_str

    return {
        "total_count": s.total_count,
        "total_cost": money_str(s.total_cost),
        "total_value": money_str(s.total_value),
        "total_gain": money_str(s.total_gain),
        "total_gain_pct": s.total_gain_pct,
        "unvalued_count": s.unvalued_count,
        "by_category": {
            cat.value: {
                "count": cs.count,
                "cost_basis": money_str(cs.cost_basis),
                "current_value": money_str(cs.current_value),
                "gain": money_str(cs.gain),
                "gain_pct": cs.gain_pct,
            }
            for cat, cs in s.by_category.items()
        },
    }


# --------------------------------------------------------------------------- #
# Static files: photos + SPA. Mounted last so /api wins.
# --------------------------------------------------------------------------- #

def _mount_static() -> None:
    ensure_dirs()
    app.mount(
        "/photos",
        StaticFiles(directory=str(get_settings().photos_dir)),
        name="photos",
    )
    if STATIC_DIR.exists():
        app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="spa")


_mount_static()


def run() -> None:
    """Entry point for ``vault serve``."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host="127.0.0.1", port=settings.port)
