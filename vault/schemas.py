"""Pydantic schemas for the JSON API.

Money is serialized as a string to preserve exact cents over the wire; the
frontend formats it for display. Read schemas map straight off the ORM objects
(``from_attributes``), including the computed ``current_value`` property.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_serializer

from .models import (
    Category,
    GradingCompany,
    LegoCondition,
    Status,
    TrainItemType,
    ValuationSource,
    money_str,
)


# --------------------------------------------------------------------------- #
# Detail schemas (all fields optional; one block per category)
# --------------------------------------------------------------------------- #

class CardDetailsSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    player: Optional[str] = None
    year: Optional[str] = None
    brand: Optional[str] = None
    card_number: Optional[str] = None
    parallel: Optional[str] = None
    graded: bool = False
    grading_company: Optional[GradingCompany] = None
    grade: Optional[str] = None
    cert_number: Optional[str] = None
    serial_numbered: Optional[str] = None


class LegoDetailsSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    set_number: Optional[str] = None
    theme: Optional[str] = None
    piece_count: Optional[int] = None
    minifig_count: Optional[int] = None
    condition: Optional[LegoCondition] = None
    has_box: Optional[bool] = None
    has_instructions: Optional[bool] = None
    retired: bool = False
    retirement_date: Optional[date] = None


class TrainDetailsSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    scale: str = "N"
    road_name: Optional[str] = None
    item_type: Optional[TrainItemType] = None
    manufacturer: Optional[str] = None
    product_number: Optional[str] = None
    dcc_equipped: Optional[bool] = None
    condition: Optional[str] = None


# --------------------------------------------------------------------------- #
# Photos, valuations, tags
# --------------------------------------------------------------------------- #

class PhotoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    file_path: str
    thumb_path: Optional[str] = None
    is_primary: bool
    caption: Optional[str] = None


class ValuationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    value: Decimal
    low: Optional[Decimal] = None
    high: Optional[Decimal] = None
    source: ValuationSource
    sample_size: Optional[int] = None
    notes: Optional[str] = None
    recorded_at: datetime

    @field_serializer("value", "low", "high")
    def _money(self, v: Optional[Decimal]) -> Optional[str]:
        return money_str(v)


class ValuationCreate(BaseModel):
    """A manually entered valuation. Source is always ``manual`` here; the
    automated providers (Session 4+) write their own rows server-side."""
    value: Decimal
    low: Optional[Decimal] = None
    high: Optional[Decimal] = None
    notes: Optional[str] = None


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


# --------------------------------------------------------------------------- #
# Item create / update / read
# --------------------------------------------------------------------------- #

class ItemCreate(BaseModel):
    category: Category
    name: str
    description: Optional[str] = None
    status: Status = Status.owned
    location: Optional[str] = None
    quantity: int = 1
    acquired_date: Optional[date] = None
    acquired_price: Optional[Decimal] = None
    acquired_from: Optional[str] = None
    search_query: Optional[str] = None
    tags: list[str] = []
    card_details: Optional[CardDetailsSchema] = None
    lego_details: Optional[LegoDetailsSchema] = None
    train_details: Optional[TrainDetailsSchema] = None


class ItemUpdate(BaseModel):
    # All optional: only provided fields are applied (PATCH semantics).
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[Status] = None
    location: Optional[str] = None
    quantity: Optional[int] = None
    acquired_date: Optional[date] = None
    acquired_price: Optional[Decimal] = None
    acquired_from: Optional[str] = None
    sold_date: Optional[date] = None
    sold_price: Optional[Decimal] = None
    search_query: Optional[str] = None
    tags: Optional[list[str]] = None
    card_details: Optional[CardDetailsSchema] = None
    lego_details: Optional[LegoDetailsSchema] = None
    train_details: Optional[TrainDetailsSchema] = None


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    category: Category
    name: str
    description: Optional[str] = None
    status: Status
    location: Optional[str] = None
    quantity: int
    acquired_date: Optional[date] = None
    acquired_price: Optional[Decimal] = None
    acquired_from: Optional[str] = None
    sold_date: Optional[date] = None
    sold_price: Optional[Decimal] = None
    search_query: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    current_value: Optional[Decimal] = None
    card_details: Optional[CardDetailsSchema] = None
    lego_details: Optional[LegoDetailsSchema] = None
    train_details: Optional[TrainDetailsSchema] = None
    photos: list[PhotoRead] = []
    valuations: list[ValuationRead] = []
    tags: list[TagRead] = []
    ebay_sold_url: Optional[str] = None

    @field_serializer("acquired_price", "sold_price", "current_value")
    def _money(self, v: Optional[Decimal]) -> Optional[str]:
        return money_str(v)
