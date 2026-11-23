import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import predict  # noqa: E402
import routing  # noqa: E402
from app import create_app  # noqa: E402

DEV = {"X-Device-Key": "test-key"}
XHR = {"X-Requested-With": "fetch"}


@pytest.fixture()
def app(tmp_path):
    return create_app(str(tmp_path / "t.db"), device_key="test-key")


def session(app, email, pw):
    c = app.test_client()
    r = c.post("/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.get_json()
    return c


@pytest.fixture()
def admin(app):
    return session(app, "admin@wastegrid.city", "Admin@123")


def post(c, url, json=None):
    return c.post(url, json=json or {}, headers=XHR)


# ---------------------------------------------------------------- algorithms
def test_haversine_known_distance():
    # Chennai Central -> Marina Beach is roughly 3-4 km as the crow flies
    d = routing.haversine_km((13.0827, 80.2707), (13.0500, 80.2824))
    assert 3.4 < d < 4.2


def test_two_opt_never_worse_than_nearest_neighbour():
    import random
    rng = random.Random(1)
    pts = [(13 + rng.random() * 0.1, 80.2 + rng.random() * 0.1) for _ in range(9)]
    start, end = (13.0, 80.2), (12.96, 80.24)
    nn = routing.nearest_neighbour(start, pts)
    opt = routing.optimise(start, pts, end)
    assert sorted(opt) == list(range(9))
    assert routing.route_length(start, [pts[i] for i in opt], end) <= routing.route_length(start, [pts[i] for i in nn], end) + 1e-9


def test_plan_respects_capacity():
    cands = [{"id": f"B{i}", "lat": 13 + i * 0.001, "lng": 80.2, "load_kg": 100, "priority": 100 - i, "zone": "A"} for i in range(5)]
    veh = [{"id": "V1", "zone": "A", "depot": (13.0, 80.2), "capacity_kg": 250}]
    routes, un = routing.plan(cands, veh, (12.9, 80.2))
    assert len(routes[0]["bin_ids"]) == 2 and len(un) == 3
    assert routes[0]["bin_ids"][0] in ("B0", "B1")  # highest priority get the capacity


def test_forecast_rising_and_reset():
    pts = [(i * 3600, 10 + 5 * i) for i in range(6)]  # 5 %/h, now 35
    f = predict.forecast(pts, threshold=85)
    assert f["rate_per_hour"] == pytest.approx(5, abs=0.01)
    assert f["hours_to_full"] == pytest.approx(10, abs=0.1)
    pts += [(6 * 3600, 3), (7 * 3600, 5), (8 * 3600, 7)]  # emptied, then slow rise
    f2 = predict.forecast(pts, threshold=85)
    assert f2["rate_per_hour"] == pytest.approx(2, abs=0.01)


def test_forecast_needs_enough_history():
    assert predict.forecast([(0, 10), (30, 11), (60, 12)])["hours_to_full"] is None   # only 1 minute of data
    assert predict.forecast([(0, 10), (3600, 20)])["hours_to_full"] is None           # too few points


# ---------------------------------------------------------------- auth & RBAC
def test_login_and_wrong_password(app):
    c = app.test_client()
    assert c.post("/api/auth/login", json={"email": "admin@wastegrid.city", "password": "nope"}).status_code == 401
    assert c.get("/api/state").status_code == 401


def test_lockout_after_five_failures(app):
    c = app.test_client()
    for _ in range(5):
        c.post("/api/auth/login", json={"email": "admin@wastegrid.city", "password": "bad"})
    r = c.post("/api/auth/login", json={"email": "admin@wastegrid.city", "password": "Admin@123"})
    assert r.status_code == 429


def test_role_based_access(app):
    res = session(app, "priya@example.com", "Resident@123")
    assert res.get("/api/state").status_code == 403
    assert res.get("/api/users").status_code == 403
    assert post(res, "/api/dispatch/plan").status_code == 403
    drv = session(app, "kumar@wastegrid.city", "Driver@123")
    assert drv.get("/api/state").status_code == 403
    assert drv.get("/api/driver/job").status_code == 200


def test_csrf_header_required(admin):
    r = admin.post("/api/alerts/1/ack", json={})
    assert r.status_code == 403


def test_register_validation_and_success(app):
    c = app.test_client()
    bad = c.post("/api/auth/register", json={"name": "A", "email": "x", "password": "short", "home_bin_id": "BIN-014"})
    assert bad.status_code == 400
    ok = c.post("/api/auth/register", json={"name": "Meera", "email": "meera@example.com", "password": "Passw0rdX", "home_bin_id": "BIN-014"})
    assert ok.status_code == 201 and ok.get_json()["user"]["role"] == "resident"
    dup = app.test_client().post("/api/auth/register", json={"name": "Meera", "email": "meera@example.com", "password": "Passw0rdX", "home_bin_id": "BIN-014"})
    assert dup.status_code == 409
    assert c.get("/api/resident/home").status_code == 200


def test_register_cannot_choose_role(app):
    c = app.test_client()
    r = c.post("/api/auth/register", json={"name": "Eve", "email": "eve@example.com", "password": "Passw0rdX", "home_bin_id": "BIN-014", "role": "admin"})
    assert r.get_json()["user"]["role"] == "resident"


# ---------------------------------------------------------------- ingest & alerts
def test_ingest_requires_device_key(app):
    c = app.test_client()
    assert c.post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 50}).status_code == 401
    assert c.post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 50}, headers={"X-Device-Key": "wrong"}).status_code == 401


def test_ingest_converts_distance_and_raises_then_clears_overflow(app, admin):
    r = app.test_client().post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 10, "temp_c": 30, "battery": 80}, headers=DEV)
    j = r.get_json()
    assert j["accepted"] and j["fill"] > 90 and j["status"] == "overflow"
    open_alerts = admin.get("/api/alerts").get_json()
    assert any(a["bin_id"] == "BIN-045" and a["kind"] == "overflow" for a in open_alerts)
    app.test_client().post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 90, "temp_c": 30}, headers=DEV)
    assert not any(a["bin_id"] == "BIN-045" and a["kind"] == "overflow" for a in admin.get("/api/alerts").get_json())


def test_ingest_overflow_alert_is_not_duplicated(app, admin):
    for _ in range(3):
        app.test_client().post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 8}, headers=DEV)
    n = [a for a in admin.get("/api/alerts").get_json() if a["bin_id"] == "BIN-045" and a["kind"] == "overflow"]
    assert len(n) == 1


def test_ingest_rejects_bad_input_and_flags_sensor_fault(app, admin):
    c = app.test_client()
    assert c.post("/api/ingest", json={"bin_id": "NOPE", "distance_cm": 50}, headers=DEV).status_code == 404
    assert c.post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": "abc"}, headers=DEV).status_code == 400
    assert c.post("/api/ingest", json={"bin_id": "BIN-045"}, headers=DEV).status_code == 400
    r = c.post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 900}, headers=DEV)
    assert r.status_code == 202 and r.get_json()["accepted"] is False
    assert any(a["kind"] == "sensor" for a in admin.get("/api/alerts").get_json())


def test_fire_and_battery_alerts(app, admin):
    app.test_client().post("/api/ingest", json={"bin_id": "BIN-045", "distance_cm": 60, "temp_c": 75, "battery": 10}, headers=DEV)
    kinds = {a["kind"] for a in admin.get("/api/alerts").get_json() if a["bin_id"] == "BIN-045"}
    assert {"fire", "battery"} <= kinds


# ---------------------------------------------------------------- dispatch lifecycle
def test_preview_does_not_create_jobs(admin):
    r = post(admin, "/api/dispatch/plan", {"commit": False}).get_json()
    assert r["routes"] and not r["created_job_ids"]
    assert admin.get("/api/jobs").get_json() == [j for j in admin.get("/api/jobs").get_json() if j["status"] == "completed"]


def test_full_collection_lifecycle(app, admin):
    plan = post(admin, "/api/dispatch/plan", {"commit": True}).get_json()
    assert plan["created_job_ids"]
    for rt in plan["routes"]:
        assert rt["planned_km"] <= rt["baseline_km"] + 1e-6  # optimised route is no worse than visiting every bin
    state = admin.get("/api/state").get_json()
    scheduled = [b for b in state["bins"] if b["scheduled"]]
    assert scheduled and all(b["state"] == "scheduled" for b in scheduled)

    # second plan must not double-book bins
    again = post(admin, "/api/dispatch/plan", {"commit": False}).get_json()
    planned_bins = {s["bin_id"] for rt in plan["routes"] for s in rt["stops"]}
    assert not planned_bins & {s["bin_id"] for rt in again["routes"] for s in rt["stops"]}

    jid = plan["created_job_ids"][0]
    job = next(j for j in admin.get("/api/jobs").get_json() if j["id"] == jid)
    assert post(admin, f"/api/jobs/{jid}/start").status_code == 200
    assert post(admin, f"/api/jobs/{jid}/start").status_code == 409
    for s in job["stops"]:
        bin_before = next(b for b in state["bins"] if b["id"] == s["bin_id"])
        r = post(admin, f"/api/jobs/{jid}/stops/{s['id']}/collect")
        assert r.status_code == 200
        assert post(admin, f"/api/jobs/{jid}/stops/{s['id']}/collect").status_code == 409
    assert r.get_json()["job_completed"] is True
    after = {b["id"]: b for b in admin.get("/api/state").get_json()["bins"]}
    for s in job["stops"]:
        assert after[s["bin_id"]]["fill"] == 3.0 and not after[s["bin_id"]]["scheduled"]
    done = next(j for j in admin.get("/api/jobs").get_json() if j["id"] == jid)
    assert done["status"] == "completed" and done["completed_at"]


def test_collection_resolves_complaint_and_notifies_resident(app, admin):
    arun = session(app, "arun@example.com", "Resident@123")  # home bin BIN-014 has an open overflow complaint
    home = arun.get("/api/resident/home").get_json()
    assert any(c["status"] == "open" for c in home["complaints"])
    plan = post(admin, "/api/dispatch/plan", {"commit": True}).get_json()
    jid = next(rt for rt in plan["routes"] if any(s["bin_id"] == "BIN-014" for s in rt["stops"]))
    job = next(j for j in admin.get("/api/jobs").get_json() if j["vehicle_id"] == jid["vehicle_id"] and j["status"] == "planned")
    stop = next(s for s in job["stops"] if s["bin_id"] == "BIN-014")
    eta = arun.get("/api/resident/home").get_json()["eta"]
    assert eta and eta["stops_before"] >= 0
    post(admin, f"/api/jobs/{job['id']}/stops/{stop['id']}/collect")
    home = arun.get("/api/resident/home").get_json()
    assert all(c["status"] == "resolved" for c in home["complaints"] if c["bin_id"] == "BIN-014")
    assert any("collected" in n["message"].lower() for n in home["notifications"])


def test_driver_cannot_touch_other_drivers_job(app, admin):
    plan = post(admin, "/api/dispatch/plan", {"commit": True}).get_json()
    other = next(rt for rt in plan["routes"] if rt["vehicle_id"] != "TN-04")
    job = next(j for j in admin.get("/api/jobs").get_json() if j["vehicle_id"] == other["vehicle_id"] and j["status"] == "planned")
    kumar = session(app, "kumar@wastegrid.city", "Driver@123")
    assert post(kumar, f"/api/jobs/{job['id']}/start").status_code == 403


def test_skip_requires_reason(app, admin):
    plan = post(admin, "/api/dispatch/plan", {"commit": True}).get_json()
    job = admin.get("/api/jobs").get_json()[0]
    sid = job["stops"][0]["id"]
    assert post(admin, f"/api/jobs/{job['id']}/stops/{sid}/skip").status_code == 400
    assert post(admin, f"/api/jobs/{job['id']}/stops/{sid}/skip", {"note": "Vehicle blocking bin"}).status_code == 200


def test_cancel_job_frees_bins(admin):
    plan = post(admin, "/api/dispatch/plan", {"commit": True}).get_json()
    for jid in plan["created_job_ids"]:
        assert post(admin, f"/api/jobs/{jid}/cancel").status_code == 200
    assert not any(b["scheduled"] for b in admin.get("/api/state").get_json()["bins"])


# ---------------------------------------------------------------- GPS, complaints, bins, reports
def test_gps_updates_vehicle_and_validates(app, admin):
    c = app.test_client()
    assert c.post("/api/vehicles/TN-04/gps", json={"lat": 13.07, "lng": 80.26, "speed": 22}, headers=DEV).status_code == 200
    assert c.post("/api/vehicles/TN-04/gps", json={"lat": 999, "lng": 80.26}, headers=DEV).status_code == 400
    v = next(v for v in admin.get("/api/vehicles").get_json() if v["id"] == "TN-04")
    assert v["lat"] == 13.07 and v["speed_kmph"] == 22
    assert len(admin.get("/api/vehicles/TN-04/trail").get_json()) >= 1


def test_complaint_flow(app, admin):
    p = session(app, "priya@example.com", "Resident@123")
    assert post(p, "/api/complaints", {"kind": "bogus"}).status_code == 400
    r = post(p, "/api/complaints", {"kind": "illegal_dump", "note": "<script>alert(1)</script>"})
    assert r.status_code == 201
    cid = r.get_json()["id"]
    assert post(p, "/api/complaints", {"kind": "other", "bin_id": "NOPE"}).status_code == 400
    assert admin.put(f"/api/complaints/{cid}", json={"status": "in_progress"}, headers=XHR).status_code == 200
    assert any("in progress" in n["message"] for n in p.get("/api/resident/home").get_json()["notifications"])


def test_bin_crud(admin):
    r = post(admin, "/api/bins", {"location": "Test Lane", "zone": "North", "lat": 13.1, "lng": 80.2})
    assert r.status_code == 201
    bid = r.get_json()["id"]
    assert post(admin, "/api/bins", {"location": "x", "zone": "North", "lat": 200, "lng": 80}).status_code == 400
    assert admin.put(f"/api/bins/{bid}", json={"location": "Renamed Lane"}, headers=XHR).status_code == 200
    assert admin.delete(f"/api/bins/{bid}", headers=XHR).status_code == 200
    assert bid not in [b["id"] for b in admin.get("/api/state").get_json()["bins"]]


def test_settings_validation(admin):
    assert admin.put("/api/settings", json={"overflow_pct": 50, "half_max_pct": 60}, headers=XHR).status_code == 400
    assert admin.put("/api/settings", json={"nonsense": 1}, headers=XHR).status_code == 400
    assert admin.put("/api/settings", json={"overflow_pct": 90}, headers=XHR).status_code == 200


def test_reports_and_export(admin):
    s = admin.get("/api/reports/summary?days=7").get_json()
    assert len(s["per_day"]) == 7 and s["totals"]["collections"] > 0
    assert s["totals"]["baseline_km"] >= s["totals"]["planned_km"]
    r = admin.get("/api/export/bins.csv")
    assert r.status_code == 200 and r.data.startswith(b"id,location,zone")
    assert admin.get("/api/export/passwords.csv").status_code == 404


def test_csv_formula_injection_neutralised(app, admin):
    post(admin, "/api/bins", {"location": "=HYPERLINK(\"http://evil\")", "zone": "North", "lat": 13.1, "lng": 80.2})
    csv_text = admin.get("/api/export/bins.csv").data.decode()
    assert "'=HYPERLINK" in csv_text


def test_audit_trail_records_actions(admin):
    post(admin, "/api/dispatch/plan", {"commit": True})
    actions = [a["action"] for a in admin.get("/api/audit").get_json()]
    assert "job_create" in actions and "login" in actions
