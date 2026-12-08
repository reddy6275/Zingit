"""End-to-end verification, finder approval, notifications, atomic recovery, and conflict prevention tests."""

from tests.conftest import auth_headers


def _create_matched_pair(client):
    r_lost = client.post(
        "/api/reports",
        headers=auth_headers("owner_u"),
        json={
            "report_type": "lost",
            "item_name": "Blue Herschel Backpack",
            "category": "Wallets & Bags",
            "brand": "Herschel",
            "color": "Navy Blue",
            "description": "Navy blue Herschel backpack with tan straps and laptop sleeve",
            "location": "Student Union Cafe",
            "event_date": "2026-12-07",
            "private_details": "Red keychain inside front zipper pocket",
        },
    )
    assert r_lost.status_code == 201

    r_found = client.post(
        "/api/reports",
        headers=auth_headers("finder_u"),
        json={
            "report_type": "found",
            "item_name": "Navy Herschel Backpack",
            "category": "Wallets & Bags",
            "brand": "Herschel",
            "color": "Navy Blue",
            "description": "Found navy Herschel backpack with tan straps at Student Union Cafe",
            "location": "Student Union Cafe",
            "event_date": "2026-12-07",
            "private_details": "Red keychain inside front zipper pocket",
        },
    )
    assert r_found.status_code == 201
    matches = r_found.get_json()["matches"]
    assert len(matches) == 1
    return matches[0]["match_id"], r_lost.get_json()["report"]["report_id"], r_found.get_json()["report"]["report_id"]


def test_full_lost_to_recovery_workflow_and_dual_handover(client):
    match_id, lost_id, found_id = _create_matched_pair(client)

    # Both users received match notifications
    assert len(client.get("/api/notifications", headers=auth_headers("owner_u")).get_json()["notifications"]) >= 1
    assert len(client.get("/api/notifications", headers=auth_headers("finder_u")).get_json()["notifications"]) >= 1

    # Recovery must NOT exist before finder approval
    assert client.get(f"/api/recoveries/{match_id}", headers=auth_headers("owner_u")).status_code == 404

    # Owner answers 3 verification questions one by one
    for ans in [
        "Red keychain inside front zipper pocket",
        "Red keychain inside front zipper",
        "Student Union Cafe around 2026-12-07",
    ]:
        r = client.post(
            f"/api/verifications/{match_id}/answer",
            headers=auth_headers("owner_u"),
            json={"answer": ans},
        )
        assert r.status_code == 200

    # Verification passed, still awaiting finder approval (must NOT establish ownership independently)
    verif_state = client.get(f"/api/verifications/{match_id}", headers=auth_headers("owner_u")).get_json()["verification"]
    assert verif_state["status"] in ("passed_pending_finder_approval", "finder_review")

    # Claimant cannot approve their own claim
    bad_approve = client.post(
        f"/api/verifications/{match_id}/decision",
        headers=auth_headers("owner_u"),
        json={"decision": "approve"},
    )
    assert bad_approve.status_code == 403

    # Finder approves claim -> Recovery Agent initializes
    ok_approve = client.post(
        f"/api/verifications/{match_id}/decision",
        headers=auth_headers("finder_u"),
        json={"decision": "approve", "note": "Verified red keychain"},
    )
    assert ok_approve.status_code == 200
    assert ok_approve.get_json()["recovery"]["status"] == "awaiting_pickup_proposal"

    # Finder proposes campus pickup
    prop = client.post(
        f"/api/recoveries/{match_id}/propose",
        headers=auth_headers("finder_u"),
        json={
            "pickup_location": "Student Union Reception",
            "pickup_date": "2026-12-09",
            "pickup_time": "14:30",
        },
    )
    assert prop.status_code == 200
    assert prop.get_json()["recovery"]["status"] == "pickup_proposed"

    # Owner accepts pickup
    acc = client.post(f"/api/recoveries/{match_id}/accept", headers=auth_headers("owner_u"))
    assert acc.status_code == 200
    assert acc.get_json()["recovery"]["status"] == "pickup_accepted"

    # Owner confirms handover first -> NOT yet recovered!
    c1 = client.post(f"/api/recoveries/{match_id}/confirm", headers=auth_headers("owner_u"))
    assert c1.status_code == 200
    assert c1.get_json()["recovery"]["status"] == "handover_pending"
    assert c1.get_json()["recovery"]["owner_confirmed"] is True
    assert c1.get_json()["recovery"]["finder_confirmed"] is False

    # Finder confirms handover -> NOW recovered!
    c2 = client.post(f"/api/recoveries/{match_id}/confirm", headers=auth_headers("finder_u"))
    assert c2.status_code == 200
    assert c2.get_json()["recovery"]["status"] == "recovered"
    assert c2.get_json()["recovery"]["owner_confirmed"] is True
    assert c2.get_json()["recovery"]["finder_confirmed"] is True

    # Verify persistence on reports & dashboard stats
    rep_lost = client.get(f"/api/reports/{lost_id}", headers=auth_headers("owner_u")).get_json()["report"]
    rep_found = client.get(f"/api/reports/{found_id}", headers=auth_headers("finder_u")).get_json()["report"]
    assert rep_lost["status"] == "recovered"
    assert rep_found["status"] == "recovered"

    stats = client.get("/api/dashboard", headers=auth_headers("owner_u")).get_json()["stats"]
    assert stats["recovered_items"] == 2  # both lost & found records marked recovered


def test_duplicate_recovery_and_attempt_limits_prevented(client):
    match_id, _lost_id, _found_id = _create_matched_pair(client)

    # Second claimant files another lost report matching the same found item
    r_other = client.post(
        "/api/reports",
        headers=auth_headers("claimant_2"),
        json={
            "report_type": "lost",
            "item_name": "Blue Herschel Backpack",
            "category": "Wallets & Bags",
            "brand": "Herschel",
            "color": "Navy Blue",
            "description": "Navy blue Herschel backpack with tan straps lost at Student Union",
            "location": "Student Union Cafe",
            "event_date": "2026-12-07",
        },
    )
    match_2 = r_other.get_json()["matches"][0]["match_id"]

    # Attempt limit on claimant_2: 3 wrong answers -> status=failed, 4th attempt returns 400
    for _ in range(3):
        client.post(f"/api/verifications/{match_2}/answer", headers=auth_headers("claimant_2"), json={"answer": "wrong guess"})
    fourth = client.post(f"/api/verifications/{match_2}/answer", headers=auth_headers("claimant_2"), json={"answer": "another"})
    assert fourth.status_code == 400

    # Finder approves owner_u on match_id -> locks found_id atomically
    assert client.post(
        f"/api/verifications/{match_id}/decision",
        headers=auth_headers("finder_u"),
        json={"decision": "approve"},
    ).status_code == 200

    # Trying to approve claimant_2 on match_2 for the SAME found item must fail with 409 Conflict!
    conflict = client.post(
        f"/api/verifications/{match_2}/decision",
        headers=auth_headers("finder_u"),
        json={"decision": "approve"},
    )
    assert conflict.status_code == 409
