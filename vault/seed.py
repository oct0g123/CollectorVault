"""Seed the database with realistic sample data for development and demos.

Creates ~10 items per category (sports cards, Lego, trains), each with its
detail row, a couple of tags, and an append-only valuation history so that the
future dashboard and ``stats`` have meaningful numbers to show. Idempotent-ish:
running it refuses to clobber a non-empty database unless ``--force`` is given.

Run with:  python -m vault.seed   (or  vault seed)
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select

from .db import session_scope
from .models import (
    CardDetails,
    Category,
    GradingCompany,
    Item,
    LegoCondition,
    LegoDetails,
    Status,
    TrainDetails,
    TrainItemType,
    Valuation,
    ValuationSource,
)
from .queries import build_search_query, get_or_create_tags


def _utc(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _D(x: str | int | float) -> Decimal:
    return Decimal(str(x))


# (name, paid, from, acquired_date, status, location, tags, detail-kwargs,
#  [(value, source, days_ago, sample_size, low, high), ...])
CARDS = [
    ("1996 Topps Chrome Kobe Bryant RC #138 PSA 8", "1400", "eBay", date(2021, 3, 12),
     dict(player="Kobe Bryant", year="1996", brand="Topps Chrome", card_number="138",
          graded=True, grading_company=GradingCompany.PSA, grade="8", cert_number="12345678"),
     ["PC", "gift from dad"],
     [("1200", 365), ("1850", 30)]),
    ("2024 Prizm CJ Stroud Silver #301", "45", "eBay", date(2024, 9, 1),
     dict(player="CJ Stroud", year="2024", brand="Panini Prizm", card_number="301",
          parallel="Silver", graded=False),
     ["football"],
     [("60", 120), ("38", 10)]),
    ("2003 Topps Chrome LeBron James RC #111 PSA 9", "3200", "PWCC", date(2022, 1, 20),
     dict(player="LeBron James", year="2003", brand="Topps Chrome", card_number="111",
          graded=True, grading_company=GradingCompany.PSA, grade="9", cert_number="44556677"),
     ["PC", "basketball"],
     [("3000", 400), ("4100", 25)]),
    ("2018 Prizm Luka Doncic RC #280 BGS 9.5", "900", "eBay", date(2023, 6, 5),
     dict(player="Luka Doncic", year="2018", brand="Panini Prizm", card_number="280",
          graded=True, grading_company=GradingCompany.BGS, grade="9.5"),
     ["basketball"],
     [("950", 200), ("780", 15)]),
    ("2011 Topps Update Mike Trout RC #US175", "300", "LCS", date(2020, 11, 2),
     dict(player="Mike Trout", year="2011", brand="Topps Update", card_number="US175",
          graded=False),
     ["baseball", "PC"],
     [("280", 300), ("260", 40)]),
    ("2017 Prizm Patrick Mahomes RC #269 PSA 10", "2200", "eBay", date(2022, 8, 14),
     dict(player="Patrick Mahomes", year="2017", brand="Panini Prizm", card_number="269",
          graded=True, grading_company=GradingCompany.PSA, grade="10", cert_number="88990011"),
     ["football", "PC"],
     [("2100", 300), ("2650", 20)]),
    ("2023 Bowman Chrome Jackson Holliday Auto /99", "180", "eBay", date(2023, 12, 1),
     dict(player="Jackson Holliday", year="2023", brand="Bowman Chrome",
          parallel="Refractor Auto", serial_numbered="/99", graded=False),
     ["baseball", "for sale"],
     [("220", 90), ("160", 12)]),
    ("2019 Prizm Zion Williamson RC #248 SGC 9", "260", "eBay", date(2023, 2, 18),
     dict(player="Zion Williamson", year="2019", brand="Panini Prizm", card_number="248",
          graded=True, grading_company=GradingCompany.SGC, grade="9"),
     ["basketball"],
     [("300", 150), ("210", 8)]),
    ("1989 Upper Deck Ken Griffey Jr RC #1", "60", "card show", date(2019, 5, 30),
     dict(player="Ken Griffey Jr", year="1989", brand="Upper Deck", card_number="1",
          graded=False),
     ["baseball", "PC"],
     [("55", 400), ("48", 60)]),
    ("2020 Prizm Justin Herbert RC #325 PSA 10", "420", "eBay", date(2022, 3, 9),
     dict(player="Justin Herbert", year="2020", brand="Panini Prizm", card_number="325",
          graded=True, grading_company=GradingCompany.PSA, grade="10", cert_number="22334455"),
     ["football"],
     [("400", 250), ("330", 18)]),
]

LEGO = [
    ("LEGO Star Wars UCS Millennium Falcon 75192", "850", "LEGO Store", date(2020, 2, 1),
     dict(set_number="75192", theme="Star Wars", piece_count=7541, minifig_count=8,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=False),
     ["sealed", "PC"],
     [("800", 365), ("1050", 30)]),
    ("LEGO Creator Expert Roller Coaster 10261", "380", "Amazon", date(2019, 8, 15),
     dict(set_number="10261", theme="Creator Expert", piece_count=4124,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=True, retirement_date=date(2022, 12, 31)),
     ["sealed", "retired"],
     [("360", 300), ("520", 25)]),
    ("LEGO Ideas Tree House 21318", "200", "LEGO Store", date(2021, 4, 10),
     dict(set_number="21318", theme="Ideas", piece_count=3036,
          condition=LegoCondition.built_complete, has_box=True, has_instructions=True,
          retired=True, retirement_date=date(2023, 1, 1)),
     ["built", "display"],
     [("210", 200), ("260", 20)]),
    ("LEGO Technic Bugatti Chiron 42083", "350", "eBay", date(2022, 6, 20),
     dict(set_number="42083", theme="Technic", piece_count=3599,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=True, retirement_date=date(2022, 1, 1)),
     ["sealed", "retired", "for sale"],
     [("330", 180), ("470", 22)]),
    ("LEGO Hogwarts Castle 71043", "400", "LEGO Store", date(2018, 11, 1),
     dict(set_number="71043", theme="Harry Potter", piece_count=6020, minifig_count=4,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=False),
     ["sealed"],
     [("400", 365), ("480", 28)]),
    ("LEGO Icons NASA Apollo Saturn V 92176", "120", "Target", date(2021, 7, 4),
     dict(set_number="92176", theme="Icons", piece_count=1969,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=True, retirement_date=date(2022, 6, 1)),
     ["sealed", "retired"],
     [("120", 250), ("180", 24)]),
    ("LEGO City Cargo Train 60198", "180", "Walmart", date(2020, 12, 12),
     dict(set_number="60198", theme="City", piece_count=1226,
          condition=LegoCondition.built_complete, has_box=True, has_instructions=False,
          retired=True, retirement_date=date(2022, 12, 1)),
     ["built", "trains"],
     [("170", 200), ("150", 30)]),
    ("LEGO Ideas International Space Station 21321", "70", "LEGO Store", date(2020, 10, 1),
     dict(set_number="21321", theme="Ideas", piece_count=864,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=True, retirement_date=date(2023, 4, 1)),
     ["sealed", "retired"],
     [("70", 300), ("130", 26)]),
    ("LEGO Architecture Statue of Liberty 21042", "100", "Amazon", date(2022, 9, 9),
     dict(set_number="21042", theme="Architecture", piece_count=1685,
          condition=LegoCondition.built_incomplete, has_box=False, has_instructions=True,
          retired=False),
     ["built"],
     [("90", 120), ("80", 18)]),
    ("LEGO Star Wars Razor Crest 75331", "520", "LEGO Store", date(2022, 10, 3),
     dict(set_number="75331", theme="Star Wars", piece_count=6187, minifig_count=4,
          condition=LegoCondition.sealed, has_box=True, has_instructions=True,
          retired=True, retirement_date=date(2024, 3, 1)),
     ["sealed", "retired", "PC"],
     [("500", 200), ("700", 21)]),
]

TRAINS = [
    ("Kato N Scale SD70ACe Union Pacific #176-8411", "120", "eBay", date(2021, 1, 15),
     dict(road_name="Union Pacific", item_type=TrainItemType.locomotive,
          manufacturer="Kato", product_number="176-8411", dcc_equipped=False,
          condition="like new"),
     ["locomotive", "DC"],
     [("110", 300), ("135", 30)]),
    ("Kato N Scale GS-4 Southern Pacific Daylight #126-0309", "180", "LHS", date(2020, 5, 22),
     dict(road_name="Southern Pacific", item_type=TrainItemType.locomotive,
          manufacturer="Kato", product_number="126-0309", dcc_equipped=True,
          condition="excellent"),
     ["locomotive", "steam", "PC"],
     [("175", 280), ("210", 25)]),
    ("Atlas N Scale GP38 BNSF #40005010", "95", "eBay", date(2022, 3, 2),
     dict(road_name="BNSF", item_type=TrainItemType.locomotive,
          manufacturer="Atlas", product_number="40005010", dcc_equipped=True,
          condition="new"),
     ["locomotive", "DCC"],
     [("90", 200), ("105", 20)]),
    ("Tomix N Scale 0 Series Shinkansen 4-car set #98646", "210", "HobbySearch", date(2021, 9, 18),
     dict(road_name="JR", item_type=TrainItemType.rolling_stock,
          manufacturer="Tomix", product_number="98646", dcc_equipped=False,
          condition="new"),
     ["rolling stock", "japanese"],
     [("200", 220), ("250", 28)]),
    ("Kato N Scale Unitrack V11 Set #20-871", "85", "Amazon", date(2020, 2, 14),
     dict(item_type=TrainItemType.track, manufacturer="Kato",
          product_number="20-871", condition="new"),
     ["track"],
     [("85", 300), ("80", 40)]),
    ("Atlas N Scale 40' Boxcar Santa Fe #50001234", "22", "LHS", date(2021, 6, 1),
     dict(road_name="Santa Fe", item_type=TrainItemType.rolling_stock,
          manufacturer="Atlas", product_number="50001234", condition="excellent"),
     ["rolling stock"],
     [("20", 200), ("24", 30)]),
    ("Kato N Scale F7 A-B Santa Fe Warbonnet #106-0421", "165", "eBay", date(2019, 12, 20),
     dict(road_name="Santa Fe", item_type=TrainItemType.locomotive,
          manufacturer="Kato", product_number="106-0421", dcc_equipped=False,
          condition="good"),
     ["locomotive", "PC"],
     [("160", 400), ("195", 35)]),
    ("Faller N Scale Town Station Kit #212107", "40", "Reynauld's", date(2022, 7, 7),
     dict(item_type=TrainItemType.structure, manufacturer="Faller",
          product_number="212107", condition="sealed kit"),
     ["structure", "scenery"],
     [("38", 150), ("45", 22)]),
    ("Kato N Scale EMD E5 City of Los Angeles #176-5400", "140", "eBay", date(2023, 1, 9),
     dict(road_name="Union Pacific", item_type=TrainItemType.locomotive,
          manufacturer="Kato", product_number="176-5400", dcc_equipped=False,
          condition="like new"),
     ["locomotive", "for sale"],
     [("150", 120), ("130", 18)]),
    ("Tomix N Scale Multi Rail Track Set #91076", "60", "HobbySearch", date(2021, 11, 11),
     dict(item_type=TrainItemType.track, manufacturer="Tomix",
          product_number="91076", condition="new"),
     ["track", "japanese"],
     [("60", 200), ("58", 25)]),
]


def _add_group(session, category: Category, rows, detail_cls) -> int:
    added = 0
    for name, paid, src, acq_date, details, tags, vals in rows:
        item = Item(
            category=category,
            name=name,
            status=Status.owned,
            quantity=1,
            acquired_price=_D(paid),
            acquired_from=src,
            acquired_date=acq_date,
        )
        setattr(item, _detail_attr(category), detail_cls(**details))
        item.tags = get_or_create_tags(session, tags)
        item.search_query = build_search_query(item)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for value, days_ago in vals:
            item.valuations.append(
                Valuation(
                    value=_D(value),
                    source=ValuationSource.manual,
                    recorded_at=now - timedelta(days=days_ago),
                    notes="seed data",
                )
            )
        session.add(item)
        added += 1
    return added


def _detail_attr(category: Category) -> str:
    return {
        Category.sports_card: "card_details",
        Category.lego: "lego_details",
        Category.train: "train_details",
    }[category]


def seed(force: bool = False) -> int:
    """Populate the database. Returns the number of items added."""
    with session_scope() as session:
        existing = session.execute(select(func.count(Item.id))).scalar_one()
        if existing and not force:
            raise SystemExit(
                f"Database already has {existing} item(s). "
                f"Re-run with --force to seed anyway."
            )
        total = 0
        total += _add_group(session, Category.sports_card, CARDS, CardDetails)
        total += _add_group(session, Category.lego, LEGO, LegoDetails)
        total += _add_group(session, Category.train, TRAINS, TrainDetails)
        return total


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Vault with sample data.")
    parser.add_argument(
        "--force", action="store_true", help="Seed even if the DB is non-empty."
    )
    args = parser.parse_args()
    added = seed(force=args.force)
    print(f"Seeded {added} items across 3 categories.")


if __name__ == "__main__":  # pragma: no cover
    main()
