"""Security, input validation, EXIF-stripping, privacy isolation, and IDOR tests."""

import io
from PIL import Image

from app.security import ImageValidationError, process_uploaded_image
from tests.conftest import auth_headers, make_test_jpeg_with_exif


def test_protected_endpoints_require_auth(client):
    assert client.get("/api/dashboard").status_code == 401
    assert client.post("/api/reports", json={}).status_code == 401
    assert client.get("/api/matches").status_code == 401
    assert client.get("/api/notifications").status_code == 401


def test_invalid_token_rejected(client):
    res = client.get("/api/me", headers={"Authorization": "Bearer forged-token"})
    assert res.status_code == 401


def test_exif_stripped_and_image_validated():
    raw = make_test_jpeg_with_exif()
    clean_bytes, mime, sha, w, h = process_uploaded_image(raw)
    assert mime == "image/webp"
    assert len(sha) == 64
    assert w <= 1280 and h <= 1280

    # Verify EXIF metadata is completely absent from processed image
    with Image.open(io.BytesIO(clean_bytes)) as clean_img:
        assert len(clean_img.getexif()) == 0
        assert "exif" not in clean_img.info


def test_rejects_corrupt_and_oversized_images():
    try:
        process_uploaded_image(b"not an image at all")
        assert False, "Expected ImageValidationError"
    except ImageValidationError:
        pass

    try:
        process_uploaded_image(b"x" * (5 * 1024 * 1024 + 10))
        assert False, "Expected ImageValidationError for >5MB"
    except ImageValidationError:
        pass


def test_input_validation_rejects_bad_dates_and_short_desc(client):
    res = client.post(
        "/api/reports",
        headers=auth_headers("user_a"),
        json={
            "report_type": "lost",
            "item_name": "Wallet",
            "category": "Wallets & Bags",
            "description": "short",
            "location": "Library",
            "event_date": "12-08-2026",
        },
    )
    assert res.status_code == 400


def test_private_info_protection_and_idor_blocking(client):
    # User A creates lost report with secret
    r_lost = client.post(
        "/api/reports",
        headers=auth_headers("user_a"),
        json={
            "report_type": "lost",
            "item_name": "Sony WH-1000XM5 Headphones",
            "category": "Electronics",
            "brand": "Sony",
            "color": "Black",
            "description": "Black Sony noise cancelling headphones in fabric travel case",
            "location": "Main Library 2nd Floor",
            "event_date": "2026-12-07",
            "private_details": "TOP_SECRET_SERIAL_9912",
        },
    )
    assert r_lost.status_code == 201
    lost_id = r_lost.get_json()["report"]["report_id"]

    # User B creates matching found report with image & private details
    img_bytes = make_test_jpeg_with_exif()
    r_found = client.post(
        "/api/reports",
        headers=auth_headers("user_b"),
        data={
            "report_type": "found",
            "item_name": "Sony WH-1000XM5 Headphones",
            "category": "Electronics",
            "brand": "Sony",
            "color": "Black",
            "description": "Black Sony wireless headphones inside gray travel case",
            "location": "Main Library 2nd Floor",
            "event_date": "2026-12-07",
            "private_details": "GOLDEN_PICK_INSIDE_POUCH",
            "image": (io.BytesIO(img_bytes), "found.jpg"),
        },
        content_type="multipart/form-data",
    )
    assert r_found.status_code == 201
    found_data = r_found.get_json()
    found_id = found_data["report"]["report_id"]
    match_id = found_data["matches"][0]["match_id"]

    # Verify private details NEVER leak on match detail or verification endpoint
    match_detail = client.get(f"/api/matches/{match_id}", headers=auth_headers("user_a"))
    assert match_detail.status_code == 200
    body_str = match_detail.get_data(as_text=True)
    assert "GOLDEN_PICK_INSIDE_POUCH" not in body_str

    verif_res = client.get(f"/api/verifications/{match_id}", headers=auth_headers("user_a"))
    assert verif_res.status_code == 200
    assert "GOLDEN_PICK_INSIDE_POUCH" not in verif_res.get_data(as_text=True)

    # User C (unrelated third party) must be blocked from reports, images, matches, and verification (IDOR protection)
    assert client.get(f"/api/reports/{lost_id}", headers=auth_headers("user_c")).status_code == 403
    assert client.get(f"/api/images/{found_id}", headers=auth_headers("user_c")).status_code == 403
    assert client.get(f"/api/matches/{match_id}", headers=auth_headers("user_c")).status_code == 403
    assert client.get(f"/api/verifications/{match_id}", headers=auth_headers("user_c")).status_code == 403

    # Matched user A CAN view authorized image of found item
    assert client.get(f"/api/images/{found_id}", headers=auth_headers("user_a")).status_code == 200
