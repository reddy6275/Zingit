"""Tests for Detective weighted scoring, normalization, caching, and Gemini failure handling."""

import io
from types import SimpleNamespace

from app.agents import detective_agent
from app.schemas import VisionExtractionResult
from tests.conftest import auth_headers, make_test_jpeg_with_exif


def test_weight_normalization_when_evidence_missing():
    # All 4 present: 0.4*1 + 0.35*1 + 0.15*0 + 0.10*0 = 0.75 -> 75%
    s_all, _ = detective_agent.normalize_weighted_score(1.0, 1.0, 0.0, 0.0)
    assert s_all == 75

    # Missing location & timestamp: active weights 0.40 + 0.35 = 0.75 -> both 1.0 => 100%
    s_norm, bd = detective_agent.normalize_weighted_score(1.0, 1.0, None, None)
    assert s_norm == 100
    assert bd["normalized_weight_sum"] == 0.75
    assert bd["location"] is None


def test_unrelated_items_do_not_match(client):
    client.post(
        "/api/reports",
        headers=auth_headers("user_a"),
        json={
            "report_type": "lost",
            "item_name": "Red HydroFlask Water Bottle",
            "category": "Other",
            "brand": "HydroFlask",
            "color": "Red",
            "description": "Insulated red steel water bottle with sports cap",
            "location": "Sports Complex",
            "event_date": "2026-12-01",
        },
    )
    res = client.post(
        "/api/reports",
        headers=auth_headers("user_b"),
        json={
            "report_type": "found",
            "item_name": "Black MacBook Charger",
            "category": "Electronics",
            "brand": "Apple",
            "color": "White",
            "description": "67W USB-C power adapter and white charging cable",
            "location": "Engineering Lab 4",
            "event_date": "2026-12-07",
        },
    )
    assert res.status_code == 201
    assert res.get_json()["matches_found"] == 0


def test_same_user_and_duplicate_matches_prevented(client):
    # Same user submits both lost and found -> must NOT self-match
    client.post(
        "/api/reports",
        headers=auth_headers("user_same"),
        json={
            "report_type": "lost",
            "item_name": "Ti-84 Calculator",
            "category": "Electronics",
            "brand": "Texas Instruments",
            "color": "Black",
            "description": "Black graphing calculator in slide cover",
            "location": "Science Block",
            "event_date": "2026-12-07",
        },
    )
    res_same = client.post(
        "/api/reports",
        headers=auth_headers("user_same"),
        json={
            "report_type": "found",
            "item_name": "Ti-84 Calculator",
            "category": "Electronics",
            "brand": "Texas Instruments",
            "color": "Black",
            "description": "Black graphing calculator in slide cover",
            "location": "Science Block",
            "event_date": "2026-12-07",
        },
    )
    assert res_same.get_json()["matches_found"] == 0

    # Different user submits matching found report -> 1 match; updating does not duplicate match or notifications
    res_other = client.post(
        "/api/reports",
        headers=auth_headers("user_other"),
        json={
            "report_type": "found",
            "item_name": "Ti-84 Calculator",
            "category": "Electronics",
            "brand": "Texas Instruments",
            "color": "Black",
            "description": "Black graphing calculator with slide cover found in Science Block",
            "location": "Science Block",
            "event_date": "2026-12-07",
        },
    )
    assert res_other.get_json()["matches_found"] == 1
    found_id = res_other.get_json()["report"]["report_id"]

    # Update report again
    client.patch(
        f"/api/reports/{found_id}",
        headers=auth_headers("user_other"),
        json={"description": "Black graphing calculator with slide cover found near Science Block desk"},
    )
    matches = client.get("/api/matches", headers=auth_headers("user_other")).get_json()["matches"]
    assert len(matches) == 1
    notifs = client.get("/api/notifications", headers=auth_headers("user_same")).get_json()["notifications"]
    assert len(notifs) == 1


def test_vision_agent_caching_and_ai_failure_fallback(client, monkeypatch):
    calls = {"n": 0}

    class FakeModels:
        def generate_content(self, **_kwargs):
            calls["n"] += 1
            return SimpleNamespace(
                parsed=VisionExtractionResult(
                    item_name="Silver Laptop",
                    category="Electronics",
                    color="Silver",
                    brand="Apple",
                    material="Aluminum",
                    shape="Rectangular",
                    visible_features=["Metallic chassis"],
                    description="Silver aluminum laptop on wooden desk.",
                )
            )

    monkeypatch.setattr("app.agents.vision_agent.get_genai_client", lambda: SimpleNamespace(models=FakeModels()))

    img_bytes = make_test_jpeg_with_exif()
    res1 = client.post(
        "/api/vision/analyze",
        headers=auth_headers("finder_1"),
        data={"image": (io.BytesIO(img_bytes), "laptop.jpg")},
        content_type="multipart/form-data",
    )
    assert res1.status_code == 200
    d1 = res1.get_json()
    assert d1["ok"] is True
    assert d1["cached"] is False
    assert d1["attributes"]["brand"] == "Apple"

    # Second call with identical image must hit SHA-256 cache (calls["n"] stays 1)
    res2 = client.post(
        "/api/vision/analyze",
        headers=auth_headers("finder_2"),
        data={"image": (io.BytesIO(img_bytes), "laptop.jpg")},
        content_type="multipart/form-data",
    )
    assert res2.status_code == 200
    assert res2.get_json()["cached"] is True
    assert calls["n"] == 1

    # Simulate Gemini API failure with a fresh image color -> must return graceful failure & log it
    monkeypatch.setattr("app.agents.vision_agent.get_genai_client", lambda: None)
    fresh_img = make_test_jpeg_with_exif(color=(12, 200, 90))
    res_fail = client.post(
        "/api/vision/analyze",
        headers=auth_headers("finder_1"),
        data={"image": (io.BytesIO(fresh_img), "fresh.jpg")},
        content_type="multipart/form-data",
    )
    assert res_fail.status_code == 200
    assert res_fail.get_json()["ok"] is False
    feed = client.get("/api/agents/feed", headers=auth_headers("finder_1")).get_json()
    assert any(l["agent_name"] == "vision" and l["status"] == "failed" for l in feed["logs"])
