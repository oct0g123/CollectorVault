"""SQLAlchemy 2.x models for Vault.

Design notes
------------
* **Money is always ``Decimal``.** SQLite has no decimal column type and the
  stock ``Numeric`` type round-trips through ``float`` on SQLite, which would
  violate the "never float" rule. ``Money`` below is a ``TypeDecorator`` that
  stores values as zero-padded TEXT and hands back ``Decimal`` on read, so cents
  are exact end to end.
* **Valuations are append-only.** An item's current value is its most recent
  ``Valuation`` row; the full history powers the value-over-time charts. Nothing
  in the code updates a valuation in place.
* Each item has exactly one category-specific detail row (``card_details`` /
  ``lego_details`` / ``train_details``), created alongside the item.
"""

from __future__ import annotations

import enum
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Table,
    Column,
    Text,
    TypeDecorator,
    UniqueConstraint,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    mapped_column,
    relationship,
)


# --------------------------------------------------------------------------- #
# Custom column types
# --------------------------------------------------------------------------- #

_CENTS = Decimal("0.01")


def money_str(value) -> Optional[str]:
    """Format a money value as a 2-decimal string, or ``None``.

    Used wherever money is serialized (API, CSV, dashboard) so the output is
    consistent whether the Decimal came fresh from the DB (already quantized)
    or straight off an in-memory object (possibly not).
    """
    if value is None:
        return None
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return str(value.quantize(_CENTS))


class Money(TypeDecorator):
    """Exact decimal money, stored as TEXT so SQLite never sees a float.

    Values are normalised to 2 decimal places on write. ``None`` passes through
    unchanged so nullable money columns (e.g. ``sold_price``) work as expected.
    """

    impl = String
    cache_ok = True

    _QUANT = Decimal("0.01")

    def process_bind_param(self, value, dialect):  # noqa: D401 - SQLAlchemy hook
        if value is None:
            return None
        if not isinstance(value, Decimal):
            value = Decimal(str(value))
        return str(value.quantize(self._QUANT))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return Decimal(value)


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #

class Category(str, enum.Enum):
    sports_card = "sports_card"
    lego = "lego"
    train = "train"
    other = "other"


class Status(str, enum.Enum):
    owned = "owned"
    sold = "sold"
    wishlist = "wishlist"


class GradingCompany(str, enum.Enum):
    PSA = "PSA"
    BGS = "BGS"
    SGC = "SGC"
    CGC = "CGC"


class LegoCondition(str, enum.Enum):
    sealed = "sealed"
    built_complete = "built_complete"
    built_incomplete = "built_incomplete"
    parts = "parts"


class TrainItemType(str, enum.Enum):
    locomotive = "locomotive"
    rolling_stock = "rolling_stock"
    track = "track"
    structure = "structure"
    accessory = "accessory"


class ValuationSource(str, enum.Enum):
    ebay_sold = "ebay_sold"
    ebay_active = "ebay_active"
    bricklink = "bricklink"
    manual = "manual"


def _utcnow() -> datetime:
    # Naive UTC: SQLite's DateTime is timezone-naive, so storing tz-aware values
    # would make in-memory and round-tripped rows incomparable. Keep everything
    # naive and uniformly in UTC.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


# --------------------------------------------------------------------------- #
# Association table: items <-> tags
# --------------------------------------------------------------------------- #

item_tags = Table(
    "item_tags",
    Base.metadata,
    Column("item_id", ForeignKey("items.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


# --------------------------------------------------------------------------- #
# Core item
# --------------------------------------------------------------------------- #

class Item(Base):
    __tablename__ = "items"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_items_quantity_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[Category] = mapped_column(
        SAEnum(Category, name="category"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(
        SAEnum(Status, name="status"), nullable=False, default=Status.owned, index=True
    )
    location: Mapped[Optional[str]] = mapped_column(Text)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    acquired_date: Mapped[Optional[date]] = mapped_column(Date)
    acquired_price: Mapped[Optional[Decimal]] = mapped_column(Money)
    acquired_from: Mapped[Optional[str]] = mapped_column(Text)

    sold_date: Mapped[Optional[date]] = mapped_column(Date)
    sold_price: Mapped[Optional[Decimal]] = mapped_column(Money)

    # The exact query string valuation providers use for this item. Critical to
    # comp quality (see brief §8); auto-generated on create but editable.
    search_query: Mapped[Optional[str]] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow, onupdate=_utcnow
    )

    # Relationships -------------------------------------------------------- #
    card_details: Mapped[Optional["CardDetails"]] = relationship(
        back_populates="item", cascade="all, delete-orphan", uselist=False
    )
    lego_details: Mapped[Optional["LegoDetails"]] = relationship(
        back_populates="item", cascade="all, delete-orphan", uselist=False
    )
    train_details: Mapped[Optional["TrainDetails"]] = relationship(
        back_populates="item", cascade="all, delete-orphan", uselist=False
    )
    photos: Mapped[list["Photo"]] = relationship(
        back_populates="item", cascade="all, delete-orphan",
        order_by="Photo.id",
    )
    valuations: Mapped[list["Valuation"]] = relationship(
        back_populates="item", cascade="all, delete-orphan",
        order_by="Valuation.recorded_at",
    )
    tags: Mapped[list["Tag"]] = relationship(
        secondary=item_tags, back_populates="items"
    )

    # Convenience ---------------------------------------------------------- #
    @property
    def current_value(self) -> Optional[Decimal]:
        """Most recent valuation's value, or ``None`` if never valued."""
        if not self.valuations:
            return None
        latest = max(self.valuations, key=lambda v: v.recorded_at)
        return latest.value

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"<Item id={self.id} {self.category.value!r} {self.name!r}>"


# --------------------------------------------------------------------------- #
# Category-specific detail tables (1:1 with items)
# --------------------------------------------------------------------------- #

class CardDetails(Base):
    __tablename__ = "card_details"

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    player: Mapped[Optional[str]] = mapped_column(Text)
    year: Mapped[Optional[str]] = mapped_column(String(16))
    brand: Mapped[Optional[str]] = mapped_column(Text)  # brand / set
    card_number: Mapped[Optional[str]] = mapped_column(String(32))
    parallel: Mapped[Optional[str]] = mapped_column(Text)  # parallel / insert
    graded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    grading_company: Mapped[Optional[GradingCompany]] = mapped_column(
        SAEnum(GradingCompany, name="grading_company")
    )
    grade: Mapped[Optional[str]] = mapped_column(String(16))
    cert_number: Mapped[Optional[str]] = mapped_column(String(64))
    serial_numbered: Mapped[Optional[str]] = mapped_column(String(32))  # e.g. "/99"

    item: Mapped["Item"] = relationship(back_populates="card_details")


class LegoDetails(Base):
    __tablename__ = "lego_details"

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    set_number: Mapped[Optional[str]] = mapped_column(String(32))
    theme: Mapped[Optional[str]] = mapped_column(Text)
    piece_count: Mapped[Optional[int]] = mapped_column(Integer)
    minifig_count: Mapped[Optional[int]] = mapped_column(Integer)
    condition: Mapped[Optional[LegoCondition]] = mapped_column(
        SAEnum(LegoCondition, name="lego_condition")
    )
    has_box: Mapped[Optional[bool]] = mapped_column(Boolean)
    has_instructions: Mapped[Optional[bool]] = mapped_column(Boolean)
    retired: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    retirement_date: Mapped[Optional[date]] = mapped_column(Date)

    item: Mapped["Item"] = relationship(back_populates="lego_details")


class TrainDetails(Base):
    __tablename__ = "train_details"

    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), primary_key=True
    )
    scale: Mapped[str] = mapped_column(String(16), nullable=False, default="N")
    road_name: Mapped[Optional[str]] = mapped_column(Text)
    item_type: Mapped[Optional[TrainItemType]] = mapped_column(
        SAEnum(TrainItemType, name="train_item_type")
    )
    manufacturer: Mapped[Optional[str]] = mapped_column(Text)  # Kato, Tomix, Atlas...
    product_number: Mapped[Optional[str]] = mapped_column(String(64))
    dcc_equipped: Mapped[Optional[bool]] = mapped_column(Boolean)
    condition: Mapped[Optional[str]] = mapped_column(Text)

    item: Mapped["Item"] = relationship(back_populates="train_details")


# --------------------------------------------------------------------------- #
# Photos
# --------------------------------------------------------------------------- #

class Photo(Base):
    __tablename__ = "photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    thumb_path: Mapped[Optional[str]] = mapped_column(Text)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    caption: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )

    item: Mapped["Item"] = relationship(back_populates="photos")


# --------------------------------------------------------------------------- #
# Valuations (append-only)
# --------------------------------------------------------------------------- #

class Valuation(Base):
    __tablename__ = "valuations"
    __table_args__ = (
        CheckConstraint("sample_size >= 0", name="ck_valuations_sample_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    value: Mapped[Decimal] = mapped_column(Money, nullable=False)
    low: Mapped[Optional[Decimal]] = mapped_column(Money)
    high: Mapped[Optional[Decimal]] = mapped_column(Money)
    source: Mapped[ValuationSource] = mapped_column(
        SAEnum(ValuationSource, name="valuation_source"), nullable=False
    )
    sample_size: Mapped[Optional[int]] = mapped_column(Integer)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow, index=True
    )

    item: Mapped["Item"] = relationship(back_populates="valuations")


# --------------------------------------------------------------------------- #
# Tags (many-to-many)
# --------------------------------------------------------------------------- #

class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("name", name="uq_tags_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)

    items: Mapped[list["Item"]] = relationship(
        secondary=item_tags, back_populates="tags"
    )


# --------------------------------------------------------------------------- #
# Engine-level pragmas
# --------------------------------------------------------------------------- #

@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):  # pragma: no cover
    """Enforce foreign keys on SQLite (off by default), so ON DELETE CASCADE
    and FK integrity actually hold."""
    try:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    except Exception:
        # Non-SQLite backends won't recognise the pragma; ignore.
        pass
