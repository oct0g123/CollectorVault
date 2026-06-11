"""API endpoint tests using FastAPI's TestClient."""

from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image


@pytest.fixture
def client(session):
    # `session` fixture creates the schema under a tmp VAULT_HOME.
    from vault.server import app

    return TestClient(app)


def _png_bytes(color=(200, 60, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), color).save(buf, "PNG")
    return buf.getvalue()


def test_create_and_get_item(client):
    payload = {
        "category": "sports_card",
        "name": "2024 Prizm CJ Stroud",
        "acquired_price": "45.00",
        "acquired_from": "ebay",
        "tags": ["football", "PC"],
        "card_details": {"player": "CJ Stroud", "year": "2024", "brand": "Panini Prizm"},
    }
    r = client.post("/api/items", json=payload)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["name"] == "2024 Prizm CJ Stroud"
    assert item["acquired_price"] == "45.00"  # money as string
    assert item["card_details"]["player"] == "CJ Stroud"
    assert {t["name"] for t in item["tags"]} == {"football", "PC"}
    # search_query auto-generated from card fields
    assert "Stroud" in item["search_query"]
    assert "LH_Sold=1" in item["ebay_sold_url"]

    got = client.get(f"/api/items/{item['id']}")
    assert got.status_code == 200
    assert got.json()["id"] == item["id"]


def test_update_item_patches_fields_and_details(client):
    item = client.post("/api/items", json={"category": "lego", "name": "Hogwarts"}).json()
    r = client.patch(
        f"/api/items/{item['id']}",
        json={"location": "Shelf A", "lego_details": {"set_number": "71043", "piece_count": 6020}},
    )
    assert r.status_code == 200
    updated = r.json()
    assert updated["location"] == "Shelf A"
    assert updated["lego_details"]["set_number"] == "71043"
    assert updated["lego_details"]["piece_count"] == 6020
    assert updated["name"] == "Hogwarts"  # untouched


def test_filtering_and_search(client):
    client.post("/api/items", json={"category": "lego", "name": "Millennium Falcon"})
    client.post("/api/items", json={"category": "train", "name": "Kato SD70"})
    client.post("/api/items", json={"category": "lego", "name": "Tree House"})

    assert len(client.get("/api/items?category=lego").json()) == 2
    assert len(client.get("/api/items?category=train").json()) == 1
    found = client.get("/api/items?q=falcon").json()
    assert len(found) == 1 and found[0]["name"] == "Millennium Falcon"


def test_delete_item(client):
    item = client.post("/api/items", json={"category": "other", "name": "X"}).json()
    assert client.delete(f"/api/items/{item['id']}").status_code == 204
    assert client.get(f"/api/items/{item['id']}").status_code == 404


def test_photo_upload_thumbnail_and_primary(client):
    item = client.post("/api/items", json={"category": "other", "name": "Photo test"}).json()
    files = [("files", ("a.png", _png_bytes(), "image/png")),
             ("files", ("b.png", _png_bytes((60, 60, 200)), "image/png"))]
    r = client.post(f"/api/items/{item['id']}/photos", files=files)
    assert r.status_code == 201, r.text
    photos = r.json()["photos"]
    assert len(photos) == 2
    # First uploaded becomes primary; both have thumbnails.
    assert sum(p["is_primary"] for p in photos) == 1
    assert photos[0]["is_primary"] is True
    assert all(p["thumb_path"] for p in photos)

    # Promote the second photo.
    second = photos[1]["id"]
    after = client.post(f"/api/photos/{second}/primary").json()
    assert next(p for p in after["photos"] if p["id"] == second)["is_primary"] is True

    # Deleting the primary promotes another.
    out = client.delete(f"/api/photos/{second}").json()
    assert len(out["photos"]) == 1
    assert out["photos"][0]["is_primary"] is True


def test_photo_upload_rejects_non_image(client):
    item = client.post("/api/items", json={"category": "other", "name": "Bad"}).json()
    files = [("files", ("notes.txt", b"hello", "text/plain"))]
    r = client.post(f"/api/items/{item['id']}/photos", files=files)
    assert r.status_code == 400


def test_stats_endpoint_excludes_sold(client):
    client.post("/api/items", json={"category": "lego", "name": "A", "acquired_price": "100"})
    client.post("/api/items", json={"category": "lego", "name": "B", "acquired_price": "200", "status": "sold"})
    s = client.get("/api/stats").json()
    assert s["total_count"] == 1
    assert s["total_cost"] == "100.00"
