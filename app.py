"""WasteGrid - Smart Waste Collection Management System (prototype server).

Run:  python app.py        (then open http://127.0.0.1:5000)
"""
import csv
import hmac
import io
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, Response, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

import db
import predict
import routing

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
COMPLAINT_KINDS = {"missed", "overflow", "illegal_dump", "damaged", "other"}
ROLES = {"admin", "driver", "resident"}
SAFE = ("GET", "HEAD", "OPTIONS")


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def num(v, name, lo=None, hi=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{name} must be a number")
    if v != v or (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{name} out of range")
    return float(v)


def password_problem(pw):
    if not isinstance(pw, str) or len(pw) < 8:
        return "Password must be at least 8 characters"
    if not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
        return "Password must contain a letter and a number"
    return None


def create_app(db_path=None, device_key=None):
    app = Flask(__name__, static_folder="static", static_url_path="")
    path = db_path or db.DEFAULT_DB
    key_file = path + ".secret"
    if os.environ.get("WASTEGRID_SECRET"):
        secret = os.environ["WASTEGRID_SECRET"]
    elif os.path.exists(key_file):
        secret = open(key_file).read().strip()
    else:
        secret = secrets.token_hex(32)
        with open(key_file, "w") as fh:
            fh.write(secret)
    app.config.update(
        DB_PATH=path, SECRET_KEY=secret,
        DEVICE_KEY=device_key or os.environ.get("WASTEGRID_DEVICE_KEY", "dev-device-key"),
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    db.init_db(path).close()
    login_fails = {}  # email -> (count, first_fail_epoch)

    # ------------------------------------------------------------------ plumbing
    def conn():
        if "db" not in g:
            g.db = db.connect(app.config["DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        c = g.pop("db", None)
        if c is not None:
            c.close()

    def q(sql, args=()):
        return conn().execute(sql, args).fetchall()

    def q1(sql, args=()):
        return conn().execute(sql, args).fetchone()

    def err(msg, code=400):
        return jsonify(error=msg), code

    def body():
        d = request.get_json(silent=True)
        return d if isinstance(d, dict) else {}

    def settings():
        if "settings" not in g:
            out = {}
            for r in q("SELECT key,value FROM settings"):
                try:
                    out[r["key"]] = float(r["value"])
                except ValueError:
                    out[r["key"]] = r["value"]
            g.settings = out
        return g.settings

    def device_ok():
        return hmac.compare_digest(request.headers.get("X-Device-Key", ""), app.config["DEVICE_KEY"])

    def auth(*roles):
        def deco(fn):
            @wraps(fn)
            def wrapper(*a, **kw):
                if "device" in roles and device_ok():
                    g.actor = {"id": None, "role": "device", "name": "device"}
                    return fn(*a, **kw)
                uid = session.get("uid")
                u = q1("SELECT * FROM users WHERE id=? AND active=1", (uid,)) if uid else None
                if not u:
                    return err("Not signed in", 401)
                if u["role"] not in roles:
                    return err("You do not have permission for this action", 403)
                if request.method not in SAFE and request.headers.get("X-Requested-With") != "fetch":
                    return err("Missing CSRF header", 403)
                g.actor = dict(u)
                return fn(*a, **kw)
            return wrapper
        return deco

    def audit(action, detail=""):
        a = g.get("actor") or {}
        conn().execute("INSERT INTO audit(user_id,actor,action,detail,created_at) VALUES (?,?,?,?,?)",
                       (a.get("id"), a.get("name", "system"), action, detail, db.utcnow()))

    def notify(user_id, msg):
        conn().execute("INSERT INTO notifications(user_id,message,created_at) VALUES (?,?,?)", (user_id, msg, db.utcnow()))

    def notify_bin_residents(bin_id, msg):
        for r in q("SELECT id FROM users WHERE role='resident' AND active=1 AND home_bin_id=?", (bin_id,)):
            dup = q1("SELECT 1 FROM notifications WHERE user_id=? AND message=? AND created_at>?",
                     (r["id"], msg, db.iso(db.now() - timedelta(minutes=30))))
            if not dup:
                notify(r["id"], msg)

    # ------------------------------------------------------------------ domain helpers
    def status_of(fill):
        S = settings()
        if fill >= S["overflow_pct"]:
            return "overflow"
        if fill >= S["half_max_pct"]:
            return "full"
        if fill >= S["empty_max_pct"]:
            return "half"
        return "empty"

    def scheduled_map():
        rows = q("""SELECT s.bin_id, j.id AS job_id, j.vehicle_id, j.status FROM job_stops s
                    JOIN jobs j ON j.id=s.job_id WHERE s.status='pending' AND j.status IN ('planned','in_progress')""")
        return {r["bin_id"]: dict(r) for r in rows}

    def forecast_for(bin_id):
        since = db.iso(db.now() - timedelta(hours=3))
        rows = q("""SELECT MAX(ts) ts, AVG(fill) fill FROM readings WHERE bin_id=? AND ts>=?
                    GROUP BY substr(ts,1,16) ORDER BY ts""", (bin_id, since))   # one averaged point per minute
        pts = [(predict.epoch(r["ts"]), r["fill"]) for r in rows]
        return predict.forecast(pts, threshold=settings()["overflow_pct"])

    def bin_dict(r, sched, with_forecast=True):
        d = {k: r[k] for k in ("id", "location", "zone", "lat", "lng", "capacity_l", "depth_cm", "fill", "temp_c",
                               "battery", "last_reading_at", "last_collected_at")}
        d["status"] = status_of(r["fill"])
        s = sched.get(r["id"])
        d["scheduled"] = bool(s)
        d["state"] = "scheduled" if s else d["status"]
        d["scheduled_vehicle"] = s["vehicle_id"] if s else None
        d["load_kg"] = round(r["fill"] / 100 * r["capacity_l"] * settings()["density_kg_per_l"], 1)
        if with_forecast:
            d.update(forecast_for(r["id"]))
        return d

    def vehicle_dict(r):
        job = q1("SELECT * FROM jobs WHERE vehicle_id=? AND status IN ('planned','in_progress') ORDER BY id DESC LIMIT 1", (r["id"],))
        d = {k: r[k] for k in ("id", "zone", "driver_id", "capacity_kg", "lat", "lng", "speed_kmph", "last_ping_at", "depot_lat", "depot_lng", "active")}
        drv = q1("SELECT name FROM users WHERE id=?", (r["driver_id"],)) if r["driver_id"] else None
        d["driver"] = drv["name"] if drv else None
        d["job_id"] = job["id"] if job else None
        d["status"] = ("on_route" if job["status"] == "in_progress" else "assigned") if job else "idle"
        if job:
            tot = q1("SELECT COUNT(*) c, SUM(status!='pending') done FROM job_stops WHERE job_id=?", (job["id"],))
            d["stops_total"], d["stops_done"] = tot["c"], tot["done"] or 0
            d["delayed"] = is_delayed(job)
        else:
            d["stops_total"] = d["stops_done"] = 0
            d["delayed"] = False
        return d

    def is_delayed(job):
        if job["status"] != "in_progress" or not job["started_at"]:
            return False
        S = settings()
        n = q1("SELECT COUNT(*) c FROM job_stops WHERE job_id=?", (job["id"],))["c"]
        expected = (job["planned_km"] or 0) / S["avg_speed_kmph"] * 60 + n * S["minutes_per_stop"]
        elapsed = (db.now() - datetime.strptime(job["started_at"], db.FMT).replace(tzinfo=timezone.utc)).total_seconds() / 60
        return elapsed > expected * 1.25 + 5

    def dump_point():
        S = settings()
        return (S["dump_lat"], S["dump_lng"], S["dump_name"])

    def job_dict(j):
        S = settings()
        v = q1("SELECT * FROM vehicles WHERE id=?", (j["vehicle_id"],))
        stops = q("""SELECT s.*, b.location, b.lat, b.lng, b.fill AS fill_now FROM job_stops s
                     JOIN bins b ON b.id=s.bin_id WHERE s.job_id=? ORDER BY s.seq""", (j["id"],))
        d = {k: j[k] for k in ("id", "vehicle_id", "status", "created_at", "started_at", "completed_at", "planned_km", "baseline_km", "load_kg")}
        d["saved_km"] = round((j["baseline_km"] or 0) - (j["planned_km"] or 0), 2)
        d["stops"] = [dict(s) for s in stops]
        d["depot"] = [v["depot_lat"], v["depot_lng"]]
        d["dump"] = {"lat": S["dump_lat"], "lng": S["dump_lng"], "name": S["dump_name"]}
        d["driver"] = (q1("SELECT name FROM users WHERE id=?", (v["driver_id"],)) or {"name": None})["name"] if v["driver_id"] else None
        d["delayed"] = is_delayed(j)
        d["expected_minutes"] = round((j["planned_km"] or 0) / S["avg_speed_kmph"] * 60 + len(stops) * S["minutes_per_stop"])
        return d

    def eta_for_bin(bin_id):
        row = q1("""SELECT j.id job_id, j.vehicle_id, j.status FROM job_stops s JOIN jobs j ON j.id=s.job_id
                    WHERE s.bin_id=? AND s.status='pending' AND j.status IN ('planned','in_progress') ORDER BY j.id DESC LIMIT 1""", (bin_id,))
        if not row:
            return None
        S = settings()
        v = q1("SELECT * FROM vehicles WHERE id=?", (row["vehicle_id"],))
        pending = q("""SELECT s.bin_id, b.lat, b.lng FROM job_stops s JOIN bins b ON b.id=s.bin_id
                       WHERE s.job_id=? AND s.status='pending' ORDER BY s.seq""", (row["job_id"],))
        pos = (v["lat"], v["lng"])
        total, before = 0.0, 0
        for p in pending:
            total += routing.dist(pos, (p["lat"], p["lng"]))
            pos = (p["lat"], p["lng"])
            if p["bin_id"] == bin_id:
                break
            before += 1
        mins = total / S["avg_speed_kmph"] * 60 + before * S["minutes_per_stop"]
        return {"job_id": row["job_id"], "vehicle_id": row["vehicle_id"], "job_status": row["status"], "stops_before": before,
                "distance_km": round(total, 2), "eta_min": round(mins), "vehicle": {"lat": v["lat"], "lng": v["lng"]}}

    def raise_alert(bin_id, kind, msg):
        if q1("SELECT 1 FROM alerts WHERE bin_id=? AND kind=? AND resolved_at IS NULL", (bin_id, kind)):
            return False
        conn().execute("INSERT INTO alerts(bin_id,kind,message,created_at) VALUES (?,?,?,?)", (bin_id, kind, msg, db.utcnow()))
        return True

    def resolve_alerts(bin_id, kind):
        conn().execute("UPDATE alerts SET resolved_at=? WHERE bin_id=? AND kind=? AND resolved_at IS NULL", (db.utcnow(), bin_id, kind))

    def local_day_start_utc(days_back=0):
        off = timedelta(minutes=settings()["tz_offset_min"])
        local = db.now() + off
        start_local = local.replace(hour=0, minute=0, second=0) - timedelta(days=days_back)
        return start_local - off

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/api/health")
    def health():
        return jsonify(ok=True, time=db.utcnow())

    # ------------------------------------------------------------------ auth
    @app.get("/api/public/bins")
    def public_bins():
        return jsonify([{"id": r["id"], "location": r["location"], "zone": r["zone"]}
                        for r in q("SELECT id,location,zone FROM bins WHERE active=1 ORDER BY location")])

    def user_public(u):
        return {"id": u["id"], "name": u["name"], "email": u["email"], "role": u["role"], "home_bin_id": u["home_bin_id"], "phone": u["phone"]}

    @app.post("/api/auth/login")
    def login():
        d = body()
        email = str(d.get("email", "")).strip().lower()
        pw = str(d.get("password", ""))
        cnt, first = login_fails.get(email, (0, 0))
        if cnt >= 5 and time.time() - first < 60:
            return err("Too many failed attempts. Try again in a minute.", 429)
        if time.time() - first >= 60:
            cnt = 0
        u = q1("SELECT * FROM users WHERE email=?", (email,))
        if not u or not u["active"] or not check_password_hash(u["pw_hash"], pw):
            login_fails[email] = (cnt + 1, first if cnt else time.time())
            return err("Invalid email or password", 401)
        login_fails.pop(email, None)
        session.clear()
        session["uid"] = u["id"]
        g.actor = dict(u)
        audit("login", email)
        conn().commit()
        return jsonify(user=user_public(u))

    @app.post("/api/auth/register")
    def register():
        d = body()
        name = str(d.get("name", "")).strip()
        email = str(d.get("email", "")).strip().lower()
        pw = d.get("password")
        home = d.get("home_bin_id")
        if not (2 <= len(name) <= 60):
            return err("Name must be 2-60 characters")
        if not EMAIL_RE.match(email):
            return err("Enter a valid email address")
        p = password_problem(pw)
        if p:
            return err(p)
        if not q1("SELECT 1 FROM bins WHERE id=? AND active=1", (home,)):
            return err("Choose your nearest bin / street")
        if q1("SELECT 1 FROM users WHERE email=?", (email,)):
            return err("An account with this email already exists", 409)
        cur = conn().execute("INSERT INTO users(name,email,pw_hash,role,home_bin_id,created_at) VALUES (?,?,?,?,?,?)",
                             (name, email, generate_password_hash(pw), "resident", home, db.utcnow()))
        session.clear()
        session["uid"] = cur.lastrowid
        g.actor = {"id": cur.lastrowid, "name": name}
        audit("register", email)
        conn().commit()
        return jsonify(user=user_public(q1("SELECT * FROM users WHERE id=?", (cur.lastrowid,)))), 201

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.get("/api/auth/me")
    def me():
        uid = session.get("uid")
        u = q1("SELECT * FROM users WHERE id=? AND active=1", (uid,)) if uid else None
        return jsonify(user=user_public(u) if u else None)

    @app.post("/api/auth/password")
    @auth("admin", "driver", "resident")
    def change_password():
        d = body()
        if not check_password_hash(g.actor["pw_hash"], str(d.get("current", ""))):
            return err("Current password is incorrect", 403)
        p = password_problem(d.get("new"))
        if p:
            return err(p)
        conn().execute("UPDATE users SET pw_hash=? WHERE id=?", (generate_password_hash(d["new"]), g.actor["id"]))
        audit("password_change")
        conn().commit()
        return jsonify(ok=True)

    # ------------------------------------------------------------------ IoT ingest + devices
    @app.post("/api/ingest")
    @auth("device")
    def ingest():
        d = body()
        b = q1("SELECT * FROM bins WHERE id=? AND active=1", (d.get("bin_id"),))
        if not b:
            return err("Unknown bin", 404)
        S = settings()
        try:
            temp = num(d["temp_c"], "temp_c", -40, 150) if d.get("temp_c") is not None else None
            batt = num(d["battery"], "battery", 0, 100) if d.get("battery") is not None else None
            dist = num(d["distance_cm"], "distance_cm", 0, 1000) if d.get("distance_cm") is not None else None
            fill = num(d["fill"], "fill", 0, 100) if d.get("fill") is not None else None
        except ValueError as e:
            return err(str(e))
        if dist is None and fill is None:
            return err("Send distance_cm or fill")
        if dist is not None:
            if dist < 2 or dist > b["depth_cm"] + 30:
                raise_alert(b["id"], "sensor", f"{b['id']} sensor returned an impossible reading ({dist:.0f} cm)")
                conn().commit()
                return jsonify(accepted=False, reason="sensor fault"), 202
            fill = clamp((b["depth_cm"] - dist) / (b["depth_cm"] - 5) * 100, 0, 100)
        fill = round(fill, 1)
        ts = db.utcnow()
        conn().execute("INSERT INTO readings(bin_id,fill,distance_cm,temp_c,battery,ts) VALUES (?,?,?,?,?,?)", (b["id"], fill, dist, temp, batt, ts))
        conn().execute("UPDATE bins SET fill=?, temp_c=COALESCE(?,temp_c), battery=COALESCE(?,battery), last_reading_at=? WHERE id=?",
                       (fill, temp, batt, ts, b["id"]))
        resolve_alerts(b["id"], "sensor")
        if fill >= S["overflow_pct"]:
            raise_alert(b["id"], "overflow", f"{b['id']} at {b['location']} reached {fill:.0f}% (overflow threshold)")
        else:
            resolve_alerts(b["id"], "overflow")
        eff_temp = temp if temp is not None else b["temp_c"]
        if eff_temp is not None and eff_temp >= S["fire_temp_c"]:
            raise_alert(b["id"], "fire", f"{b['id']} temperature {eff_temp:.0f}C - possible fire risk")
        elif eff_temp is not None:
            resolve_alerts(b["id"], "fire")
        if batt is not None:
            if batt <= S["low_battery_pct"]:
                raise_alert(b["id"], "battery", f"{b['id']} sensor battery low ({batt:.0f}%)")
            elif batt > S["low_battery_pct"] + 10:
                resolve_alerts(b["id"], "battery")
        conn().commit()
        return jsonify(accepted=True, fill=fill, status=status_of(fill))

    @app.get("/api/devices/config")
    @auth("device")
    def device_config():
        bins = [{"id": r["id"], "lat": r["lat"], "lng": r["lng"], "depth_cm": r["depth_cm"], "fill": r["fill"], "battery": r["battery"]}
                for r in q("SELECT * FROM bins WHERE active=1")]
        vehicles = []
        for v in q("SELECT * FROM vehicles WHERE active=1"):
            job = q1("SELECT * FROM jobs WHERE vehicle_id=? AND status IN ('planned','in_progress') ORDER BY id DESC LIMIT 1", (v["id"],))
            stops = []
            if job:
                stops = [dict(s) for s in q("""SELECT s.id, s.bin_id, s.status, b.lat, b.lng FROM job_stops s JOIN bins b ON b.id=s.bin_id
                                                WHERE s.job_id=? ORDER BY s.seq""", (job["id"],))]
            vehicles.append({"id": v["id"], "lat": v["lat"], "lng": v["lng"], "depot": [v["depot_lat"], v["depot_lng"]],
                             "job": {"id": job["id"], "status": job["status"], "stops": stops} if job else None})
        dl = dump_point()
        return jsonify(bins=bins, vehicles=vehicles, dump={"lat": dl[0], "lng": dl[1]})

    # ------------------------------------------------------------------ dashboard state
    @app.get("/api/state")
    @auth("admin")
    def state():
        sched = scheduled_map()
        bins = [bin_dict(r, sched) for r in q("SELECT * FROM bins WHERE active=1 ORDER BY id")]
        vehicles = [vehicle_dict(r) for r in q("SELECT * FROM vehicles WHERE active=1 ORDER BY id")]
        alerts = [dict(r) for r in q("""SELECT a.*, b.location FROM alerts a LEFT JOIN bins b ON b.id=a.bin_id
                                         WHERE a.resolved_at IS NULL ORDER BY a.created_at DESC LIMIT 50""")]
        today = db.iso(local_day_start_utc())
        collected = q1("SELECT COUNT(*) c FROM job_stops WHERE status='collected' AND collected_at>=?", (today,))["c"]
        S = settings()
        kpis = {
            "total_bins": len(bins),
            "overflow": sum(1 for b in bins if b["status"] == "overflow"),
            "avg_fill": round(sum(b["fill"] for b in bins) / len(bins), 1) if bins else 0,
            "vehicles_on_route": sum(1 for v in vehicles if v["status"] == "on_route"),
            "vehicles_total": len(vehicles),
            "collections_today": collected,
            "open_alerts": len(alerts),
            "open_complaints": q1("SELECT COUNT(*) c FROM complaints WHERE status!='resolved'")["c"],
            "due_soon": sum(1 for b in bins if not b["scheduled"] and b["status"] != "overflow" and b.get("hours_to_full") is not None
                            and b["hours_to_full"] <= S["plan_predict_hours"]),
        }
        return jsonify(bins=bins, vehicles=vehicles, alerts=alerts, kpis=kpis, now=db.utcnow(),
                       dump={"lat": S["dump_lat"], "lng": S["dump_lng"], "name": S["dump_name"]})

    # ------------------------------------------------------------------ bins CRUD
    def bin_payload(d, existing=None):
        out = {}
        out["location"] = str(d.get("location", existing["location"] if existing else "")).strip()
        out["zone"] = str(d.get("zone", existing["zone"] if existing else "")).strip()
        if not (2 <= len(out["location"]) <= 80) or not (1 <= len(out["zone"]) <= 30):
            raise ValueError("Location (2-80 chars) and zone are required")
        out["lat"] = num(d.get("lat", existing["lat"] if existing else None), "lat", -90, 90)
        out["lng"] = num(d.get("lng", existing["lng"] if existing else None), "lng", -180, 180)
        out["capacity_l"] = int(num(d.get("capacity_l", existing["capacity_l"] if existing else 660), "capacity_l", 50, 5000))
        out["depth_cm"] = num(d.get("depth_cm", existing["depth_cm"] if existing else 100), "depth_cm", 20, 400)
        return out

    @app.post("/api/bins")
    @auth("admin")
    def bin_create():
        d = body()
        try:
            p = bin_payload(d)
        except ValueError as e:
            return err(str(e))
        bid = str(d.get("id") or "").strip().upper()
        if not bid:
            n = q1("SELECT COUNT(*) c FROM bins")["c"] + 100
            while q1("SELECT 1 FROM bins WHERE id=?", (f"BIN-{n:03d}",)):
                n += 1
            bid = f"BIN-{n:03d}"
        if not re.match(r"^[A-Z0-9-]{3,20}$", bid):
            return err("Bin ID may contain letters, digits and dashes (3-20 chars)")
        if q1("SELECT 1 FROM bins WHERE id=?", (bid,)):
            return err("Bin ID already exists", 409)
        conn().execute("INSERT INTO bins(id,location,zone,lat,lng,capacity_l,depth_cm,fill,last_reading_at) VALUES (?,?,?,?,?,?,?,0,?)",
                       (bid, p["location"], p["zone"], p["lat"], p["lng"], p["capacity_l"], p["depth_cm"], db.utcnow()))
        audit("bin_create", bid)
        conn().commit()
        return jsonify(bin_dict(q1("SELECT * FROM bins WHERE id=?", (bid,)), {})), 201

    @app.put("/api/bins/<bid>")
    @auth("admin")
    def bin_update(bid):
        b = q1("SELECT * FROM bins WHERE id=? AND active=1", (bid,))
        if not b:
            return err("Bin not found", 404)
        try:
            p = bin_payload(body(), b)
        except ValueError as e:
            return err(str(e))
        conn().execute("UPDATE bins SET location=?, zone=?, lat=?, lng=?, capacity_l=?, depth_cm=? WHERE id=?",
                       (p["location"], p["zone"], p["lat"], p["lng"], p["capacity_l"], p["depth_cm"], bid))
        audit("bin_update", bid)
        conn().commit()
        return jsonify(ok=True)

    @app.delete("/api/bins/<bid>")
    @auth("admin")
    def bin_delete(bid):
        if q1("SELECT 1 FROM job_stops s JOIN jobs j ON j.id=s.job_id WHERE s.bin_id=? AND s.status='pending' AND j.status IN ('planned','in_progress')", (bid,)):
            return err("Bin is part of an active collection job", 409)
        cur = conn().execute("UPDATE bins SET active=0 WHERE id=? AND active=1", (bid,))
        if not cur.rowcount:
            return err("Bin not found", 404)
        audit("bin_deactivate", bid)
        conn().commit()
        return jsonify(ok=True)

    @app.get("/api/bins/<bid>/readings")
    @auth("admin")
    def bin_readings(bid):
        b = q1("SELECT * FROM bins WHERE id=?", (bid,))
        if not b:
            return err("Bin not found", 404)
        hours = int(clamp(num(request.args.get("hours", 48), "hours", 1, 24 * 14), 1, 24 * 14))
        since = db.iso(db.now() - timedelta(hours=hours))
        rows = q("SELECT ts, fill, temp_c, battery FROM readings WHERE bin_id=? AND ts>=? ORDER BY ts", (bid, since))
        if len(rows) > 400:  # thin out for the chart
            step = len(rows) // 400 + 1
            rows = rows[::step]
        colls = q("SELECT collected_at, fill_at_collection FROM job_stops WHERE bin_id=? AND status='collected' ORDER BY collected_at DESC LIMIT 10", (bid,))
        return jsonify(bin=bin_dict(b, scheduled_map()), readings=[dict(r) for r in rows], collections=[dict(c) for c in colls])

    # ------------------------------------------------------------------ alerts
    @app.get("/api/alerts")
    @auth("admin")
    def alerts_list():
        where = "a.resolved_at IS NULL" if request.args.get("status", "open") == "open" else "1=1"
        rows = q(f"""SELECT a.*, b.location, u.name AS ack_by FROM alerts a LEFT JOIN bins b ON b.id=a.bin_id
                     LEFT JOIN users u ON u.id=a.acknowledged_by WHERE {where} ORDER BY a.created_at DESC LIMIT 200""")
        return jsonify([dict(r) for r in rows])

    @app.post("/api/alerts/<int:aid>/ack")
    @auth("admin")
    def alert_ack(aid):
        cur = conn().execute("UPDATE alerts SET acknowledged_by=?, acknowledged_at=? WHERE id=? AND acknowledged_at IS NULL",
                             (g.actor["id"], db.utcnow(), aid))
        audit("alert_ack", str(aid))
        conn().commit()
        return jsonify(ok=True, changed=cur.rowcount)

    @app.post("/api/alerts/<int:aid>/resolve")
    @auth("admin")
    def alert_resolve(aid):
        conn().execute("UPDATE alerts SET resolved_at=?, acknowledged_by=COALESCE(acknowledged_by,?), acknowledged_at=COALESCE(acknowledged_at,?) WHERE id=? AND resolved_at IS NULL",
                       (db.utcnow(), g.actor["id"], db.utcnow(), aid))
        audit("alert_resolve", str(aid))
        conn().commit()
        return jsonify(ok=True)

    # ------------------------------------------------------------------ dispatch / planning
    def build_plan(threshold, horizon_h, vehicle_ids=None):
        S = settings()
        sched = scheduled_map()
        complaint_bins = {r["bin_id"]: r["c"] for r in q("SELECT bin_id, COUNT(*) c FROM complaints WHERE status!='resolved' AND kind IN ('overflow','missed') GROUP BY bin_id")}
        cands, reasons = [], {}
        for r in q("SELECT * FROM bins WHERE active=1"):
            if r["id"] in sched:
                continue
            fc = forecast_for(r["id"])
            hrs = fc["hours_to_full"]
            why = None
            if r["fill"] >= threshold:
                why = f"fill {r['fill']:.0f}% >= {threshold:.0f}%"
            elif hrs is not None and hrs <= horizon_h and r["fill"] >= 40:
                why = f"predicted full in {hrs:.1f} h"
            elif r["id"] in complaint_bins:
                why = "open resident complaint"
            if not why:
                continue
            prio = r["fill"] + (15 if r["fill"] >= S["overflow_pct"] else 0) + 10 * complaint_bins.get(r["id"], 0) \
                + (8 if hrs is not None and hrs <= horizon_h else 0)
            reasons[r["id"]] = why
            cands.append({"id": r["id"], "lat": r["lat"], "lng": r["lng"], "zone": r["zone"], "priority": prio,
                          "load_kg": r["fill"] / 100 * r["capacity_l"] * S["density_kg_per_l"], "fill": r["fill"], "location": r["location"]})
        busy = {r["vehicle_id"] for r in q("SELECT vehicle_id FROM jobs WHERE status IN ('planned','in_progress')")}
        vehicles = [{"id": v["id"], "zone": v["zone"], "depot": (v["depot_lat"], v["depot_lng"]), "capacity_kg": v["capacity_kg"]}
                    for v in q("SELECT * FROM vehicles WHERE active=1") if v["id"] not in busy and (not vehicle_ids or v["id"] in vehicle_ids)]
        dump = (S["dump_lat"], S["dump_lng"])
        routes, unassigned = routing.plan(cands, vehicles, dump)
        by_id = {c["id"]: c for c in cands}
        vmap = {v["id"]: v for v in vehicles}
        for rt in routes:
            v = vmap[rt["vehicle_id"]]
            zone_bins = q("SELECT lat,lng FROM bins WHERE active=1 AND zone=? ORDER BY id", (v["zone"],))
            rt["baseline_km"] = round(routing.route_length(v["depot"], [(z["lat"], z["lng"]) for z in zone_bins], dump), 2)
            rt["saved_km"] = round(rt["baseline_km"] - rt["planned_km"], 2)
            rt["depot"] = list(v["depot"])
            rt["stops"] = [{"bin_id": i, "location": by_id[i]["location"], "fill": by_id[i]["fill"], "reason": reasons[i],
                            "lat": by_id[i]["lat"], "lng": by_id[i]["lng"]} for i in rt["bin_ids"]]
        return routes, [{"bin_id": i, "location": by_id[i]["location"], "fill": by_id[i]["fill"]} for i in unassigned], \
            {"candidates": len(cands), "idle_vehicles": len(vehicles)}

    @app.post("/api/dispatch/plan")
    @auth("admin")
    def dispatch_plan():
        d = body()
        S = settings()
        try:
            thr = num(d.get("threshold", S["plan_threshold_pct"]), "threshold", 1, 100)
            hor = num(d.get("horizon_hours", S["plan_predict_hours"]), "horizon_hours", 0, 48)
        except ValueError as e:
            return err(str(e))
        routes, unassigned, meta = build_plan(thr, hor, d.get("vehicle_ids"))
        created = []
        if d.get("commit"):
            for rt in routes:
                jid = conn().execute("INSERT INTO jobs(vehicle_id,status,created_at,planned_km,baseline_km,load_kg,created_by) VALUES (?,?,?,?,?,?,?)",
                                     (rt["vehicle_id"], "planned", db.utcnow(), rt["planned_km"], rt["baseline_km"], rt["load_kg"], g.actor["id"])).lastrowid
                for seq, bid in enumerate(rt["bin_ids"], 1):
                    conn().execute("INSERT INTO job_stops(job_id,bin_id,seq) VALUES (?,?,?)", (jid, bid, seq))
                    notify_bin_residents(bid, f"Collection scheduled for your bin ({bid}) today.")
                created.append(jid)
                audit("job_create", f"job {jid} -> {rt['vehicle_id']} ({len(rt['bin_ids'])} stops)")
            conn().commit()
        dl = dump_point()
        return jsonify(routes=routes, unassigned=unassigned, meta=meta, created_job_ids=created, committed=bool(d.get("commit")),
                       dump={"lat": dl[0], "lng": dl[1], "name": dl[2]})

    @app.get("/api/jobs")
    @auth("admin")
    def jobs_list():
        st = request.args.get("status")
        rows = q("SELECT * FROM jobs WHERE status=? ORDER BY id DESC LIMIT 100", (st,)) if st else \
            q("SELECT * FROM jobs ORDER BY id DESC LIMIT 100")
        return jsonify([job_dict(r) for r in rows])

    def get_job_for_actor(jid):
        j = q1("SELECT * FROM jobs WHERE id=?", (jid,))
        if not j:
            return None, err("Job not found", 404)
        if g.actor["role"] == "driver":
            v = q1("SELECT driver_id FROM vehicles WHERE id=?", (j["vehicle_id"],))
            if not v or v["driver_id"] != g.actor["id"]:
                return None, err("This job is assigned to another driver", 403)
        return j, None

    @app.post("/api/jobs/<int:jid>/start")
    @auth("admin", "driver", "device")
    def job_start(jid):
        j, e = get_job_for_actor(jid)
        if e:
            return e
        if j["status"] != "planned":
            return err(f"Job is already {j['status']}", 409)
        conn().execute("UPDATE jobs SET status='in_progress', started_at=? WHERE id=?", (db.utcnow(), jid))
        for s in q("SELECT bin_id FROM job_stops WHERE job_id=? ORDER BY seq LIMIT 1", (jid,)):
            notify_bin_residents(s["bin_id"], f"Truck {j['vehicle_id']} has started its route - your bin is next.")
        audit("job_start", str(jid))
        conn().commit()
        return jsonify(ok=True)

    @app.post("/api/jobs/<int:jid>/cancel")
    @auth("admin")
    def job_cancel(jid):
        j = q1("SELECT * FROM jobs WHERE id=?", (jid,))
        if not j or j["status"] not in ("planned", "in_progress"):
            return err("Only planned or in-progress jobs can be cancelled", 409)
        conn().execute("UPDATE jobs SET status='cancelled', completed_at=? WHERE id=?", (db.utcnow(), jid))
        audit("job_cancel", str(jid))
        conn().commit()
        return jsonify(ok=True)

    def finish_stop(jid, sid, action):
        j, e = get_job_for_actor(jid)
        if e:
            return e
        s = q1("SELECT * FROM job_stops WHERE id=? AND job_id=?", (sid, jid))
        if not s:
            return err("Stop not found", 404)
        if j["status"] not in ("planned", "in_progress"):
            return err(f"Job is {j['status']}", 409)
        if s["status"] != "pending":
            return err("Stop already completed", 409)
        ts = db.utcnow()
        if j["status"] == "planned":
            conn().execute("UPDATE jobs SET status='in_progress', started_at=? WHERE id=?", (ts, jid))
        b = q1("SELECT * FROM bins WHERE id=?", (s["bin_id"],))
        if action == "collect":
            conn().execute("UPDATE job_stops SET status='collected', collected_at=?, fill_at_collection=? WHERE id=?", (ts, b["fill"], sid))
            conn().execute("UPDATE bins SET fill=3, last_collected_at=?, last_reading_at=? WHERE id=?", (ts, ts, b["id"]))
            conn().execute("INSERT INTO readings(bin_id,fill,distance_cm,temp_c,battery,ts) VALUES (?,?,?,?,?,?)",
                           (b["id"], 3.0, round(b["depth_cm"] * 0.97, 1), b["temp_c"], b["battery"], ts))
            resolve_alerts(b["id"], "overflow")
            for c in q("SELECT * FROM complaints WHERE bin_id=? AND status!='resolved' AND kind IN ('missed','overflow')", (b["id"],)):
                conn().execute("UPDATE complaints SET status='resolved', updated_at=?, resolution_note=? WHERE id=?",
                               (ts, f"Bin serviced by {j['vehicle_id']}", c["id"]))
                notify(c["user_id"], f"Your report about {b['id']} was resolved - the bin has been collected.")
            notify_bin_residents(b["id"], f"Your bin ({b['id']}) was collected by {j['vehicle_id']}.")
            audit("stop_collect", f"job {jid} {b['id']}")
        else:
            note = str(body().get("note", "")).strip()[:200]
            if not note:
                return err("Give a reason for skipping this bin")
            conn().execute("UPDATE job_stops SET status='skipped', note=? WHERE id=?", (note, sid))
            audit("stop_skip", f"job {jid} {b['id']}: {note}")
        nxt = q1("SELECT bin_id FROM job_stops WHERE job_id=? AND status='pending' ORDER BY seq LIMIT 1", (jid,))
        if nxt:
            notify_bin_residents(nxt["bin_id"], f"Truck {j['vehicle_id']} is heading to your bin ({nxt['bin_id']}) next.")
        else:
            conn().execute("UPDATE jobs SET status='completed', completed_at=? WHERE id=?", (ts, jid))
            audit("job_complete", str(jid))
        conn().commit()
        return jsonify(ok=True, job_completed=not nxt)

    @app.post("/api/jobs/<int:jid>/stops/<int:sid>/collect")
    @auth("admin", "driver", "device")
    def stop_collect(jid, sid):
        return finish_stop(jid, sid, "collect")

    @app.post("/api/jobs/<int:jid>/stops/<int:sid>/skip")
    @auth("admin", "driver")
    def stop_skip(jid, sid):
        return finish_stop(jid, sid, "skip")

    @app.get("/api/driver/job")
    @auth("driver")
    def driver_job():
        v = q1("SELECT * FROM vehicles WHERE driver_id=? AND active=1", (g.actor["id"],))
        if not v:
            return jsonify(vehicle=None, job=None)
        j = q1("SELECT * FROM jobs WHERE vehicle_id=? AND status IN ('planned','in_progress') ORDER BY id DESC LIMIT 1", (v["id"],))
        recent = q("SELECT * FROM jobs WHERE vehicle_id=? AND status='completed' ORDER BY id DESC LIMIT 5", (v["id"],))
        return jsonify(vehicle=vehicle_dict(v), job=job_dict(j) if j else None,
                       recent=[{"id": r["id"], "completed_at": r["completed_at"], "planned_km": r["planned_km"], "load_kg": r["load_kg"]} for r in recent])

    # ------------------------------------------------------------------ vehicles + GPS
    @app.get("/api/vehicles")
    @auth("admin")
    def vehicles_list():
        return jsonify([vehicle_dict(r) for r in q("SELECT * FROM vehicles ORDER BY id")])

    @app.put("/api/vehicles/<vid>")
    @auth("admin")
    def vehicle_update(vid):
        v = q1("SELECT * FROM vehicles WHERE id=?", (vid,))
        if not v:
            return err("Vehicle not found", 404)
        d = body()
        driver_id = d.get("driver_id", v["driver_id"])
        if driver_id is not None and not q1("SELECT 1 FROM users WHERE id=? AND role='driver' AND active=1", (driver_id,)):
            return err("Driver not found")
        try:
            cap = num(d.get("capacity_kg", v["capacity_kg"]), "capacity_kg", 50, 20000)
        except ValueError as e:
            return err(str(e))
        conn().execute("UPDATE vehicles SET driver_id=?, capacity_kg=? WHERE id=?", (driver_id, cap, vid))
        audit("vehicle_update", vid)
        conn().commit()
        return jsonify(ok=True)

    @app.post("/api/vehicles/<vid>/gps")
    @auth("device", "driver")
    def vehicle_gps(vid):
        v = q1("SELECT * FROM vehicles WHERE id=?", (vid,))
        if not v:
            return err("Vehicle not found", 404)
        if g.actor["role"] == "driver" and v["driver_id"] != g.actor["id"]:
            return err("Not your vehicle", 403)
        d = body()
        try:
            lat, lng = num(d.get("lat"), "lat", -90, 90), num(d.get("lng"), "lng", -180, 180)
            spd = num(d.get("speed", 0), "speed", 0, 200)
        except ValueError as e:
            return err(str(e))
        ts = db.utcnow()
        conn().execute("UPDATE vehicles SET lat=?, lng=?, speed_kmph=?, last_ping_at=? WHERE id=?", (lat, lng, spd, ts, vid))
        conn().execute("INSERT INTO gps_points(vehicle_id,lat,lng,speed,ts) VALUES (?,?,?,?,?)", (vid, lat, lng, spd, ts))
        conn().execute("DELETE FROM gps_points WHERE vehicle_id=? AND ts<?", (vid, db.iso(db.now() - timedelta(days=2))))
        conn().commit()
        return jsonify(ok=True)

    @app.get("/api/vehicles/<vid>/trail")
    @auth("admin")
    def vehicle_trail(vid):
        since = db.iso(db.now() - timedelta(minutes=int(clamp(num(request.args.get("minutes", 60), "minutes", 1, 1440), 1, 1440))))
        rows = q("SELECT lat,lng,speed,ts FROM gps_points WHERE vehicle_id=? AND ts>=? ORDER BY ts", (vid, since))
        return jsonify([dict(r) for r in rows][-300:])

    # ------------------------------------------------------------------ residents + complaints
    @app.get("/api/resident/home")
    @auth("resident")
    def resident_home():
        u = g.actor
        sched = scheduled_map()
        b = q1("SELECT * FROM bins WHERE id=? AND active=1", (u["home_bin_id"],))
        bd = bin_dict(b, sched) if b else None
        eta = eta_for_bin(b["id"]) if b else None
        neighbours = [bin_dict(r, sched, with_forecast=False) for r in
                      q("SELECT * FROM bins WHERE active=1 AND zone=? AND id!=? ORDER BY location", (b["zone"], b["id"]))] if b else []
        notes = q("SELECT id,message,created_at,read FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 20", (u["id"],))
        comps = q("SELECT * FROM complaints WHERE user_id=? ORDER BY id DESC LIMIT 20", (u["id"],))
        return jsonify(user=user_public(u), bin=bd, eta=eta, nearby=neighbours,
                       notifications=[dict(n) for n in notes], complaints=[dict(c) for c in comps])

    @app.post("/api/notifications/read")
    @auth("resident")
    def notifications_read():
        conn().execute("UPDATE notifications SET read=1 WHERE user_id=?", (g.actor["id"],))
        conn().commit()
        return jsonify(ok=True)

    @app.post("/api/complaints")
    @auth("resident")
    def complaint_create():
        d = body()
        kind = d.get("kind")
        note = str(d.get("note", "")).strip()[:500]
        bid = d.get("bin_id") or g.actor["home_bin_id"]
        if kind not in COMPLAINT_KINDS:
            return err("Choose a valid report type")
        if not q1("SELECT 1 FROM bins WHERE id=? AND active=1", (bid,)):
            return err("Unknown bin")
        if q1("SELECT COUNT(*) c FROM complaints WHERE user_id=? AND status!='resolved'", (g.actor["id"],))["c"] >= 5:
            return err("You already have 5 open reports. Please wait for them to be resolved.", 429)
        ts = db.utcnow()
        cur = conn().execute("INSERT INTO complaints(user_id,bin_id,kind,note,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                             (g.actor["id"], bid, kind, note, "open", ts, ts))
        audit("complaint_create", f"{kind} {bid}")
        conn().commit()
        return jsonify(id=cur.lastrowid), 201

    @app.get("/api/complaints")
    @auth("admin")
    def complaints_list():
        rows = q("""SELECT c.*, u.name AS user_name, b.location FROM complaints c JOIN users u ON u.id=c.user_id
                    LEFT JOIN bins b ON b.id=c.bin_id ORDER BY (c.status='resolved'), c.created_at DESC LIMIT 200""")
        return jsonify([dict(r) for r in rows])

    @app.put("/api/complaints/<int:cid>")
    @auth("admin")
    def complaint_update(cid):
        d = body()
        c = q1("SELECT * FROM complaints WHERE id=?", (cid,))
        if not c:
            return err("Report not found", 404)
        st = d.get("status")
        if st not in ("open", "in_progress", "resolved"):
            return err("Invalid status")
        note = str(d.get("resolution_note", "")).strip()[:300]
        conn().execute("UPDATE complaints SET status=?, resolution_note=?, updated_at=? WHERE id=?", (st, note or c["resolution_note"], db.utcnow(), cid))
        notify(c["user_id"], f"Your report #{cid} is now '{st.replace('_', ' ')}'." + (f" {note}" if note else ""))
        audit("complaint_update", f"{cid} -> {st}")
        conn().commit()
        return jsonify(ok=True)

    # ------------------------------------------------------------------ users + settings + audit
    @app.get("/api/users")
    @auth("admin")
    def users_list():
        return jsonify([{**user_public(u), "active": u["active"], "created_at": u["created_at"]} for u in q("SELECT * FROM users ORDER BY role, name")])

    @app.post("/api/users")
    @auth("admin")
    def user_create():
        d = body()
        name, email, role = str(d.get("name", "")).strip(), str(d.get("email", "")).strip().lower(), d.get("role")
        if not (2 <= len(name) <= 60) or not EMAIL_RE.match(email) or role not in ROLES:
            return err("Name, valid email and role are required")
        p = password_problem(d.get("password"))
        if p:
            return err(p)
        if q1("SELECT 1 FROM users WHERE email=?", (email,)):
            return err("Email already registered", 409)
        home = d.get("home_bin_id") if role == "resident" else None
        cur = conn().execute("INSERT INTO users(name,email,pw_hash,role,home_bin_id,created_at) VALUES (?,?,?,?,?,?)",
                             (name, email, generate_password_hash(d["password"]), role, home, db.utcnow()))
        audit("user_create", f"{email} ({role})")
        conn().commit()
        return jsonify(id=cur.lastrowid), 201

    @app.put("/api/users/<int:uid>")
    @auth("admin")
    def user_update(uid):
        d = body()
        u = q1("SELECT * FROM users WHERE id=?", (uid,))
        if not u:
            return err("User not found", 404)
        if uid == g.actor["id"] and d.get("active") in (0, False):
            return err("You cannot deactivate your own account", 409)
        active = 1 if d.get("active", u["active"]) in (1, True) else 0
        conn().execute("UPDATE users SET active=? WHERE id=?", (active, uid))
        audit("user_update", f"{u['email']} active={active}")
        conn().commit()
        return jsonify(ok=True)

    @app.get("/api/settings")
    @auth("admin")
    def settings_get():
        return jsonify({r["key"]: r["value"] for r in q("SELECT key,value FROM settings")})

    @app.put("/api/settings")
    @auth("admin")
    def settings_put():
        d = body()
        textual = {"dump_name"}
        cleaned = {}
        for k, v in d.items():
            if k not in db.DEFAULT_SETTINGS:
                return err(f"Unknown setting: {k}")
            if k in textual:
                cleaned[k] = str(v).strip()[:80]
                continue
            try:
                cleaned[k] = str(num(v, k, -1000 if k.startswith("dump") else 0, 100000))
            except ValueError as e:
                return err(str(e))
        merged = {**{r["key"]: r["value"] for r in q("SELECT key,value FROM settings")}, **cleaned}
        if not (float(merged["empty_max_pct"]) < float(merged["half_max_pct"]) < float(merged["overflow_pct"]) <= 100):
            return err("Thresholds must satisfy empty < half < overflow <= 100")
        for k, v in cleaned.items():
            conn().execute("UPDATE settings SET value=? WHERE key=?", (v, k))
        audit("settings_update", ", ".join(cleaned))
        conn().commit()
        g.pop("settings", None)
        return jsonify(ok=True)

    @app.get("/api/audit")
    @auth("admin")
    def audit_list():
        return jsonify([dict(r) for r in q("SELECT * FROM audit ORDER BY id DESC LIMIT 150")])

    # ------------------------------------------------------------------ reports
    @app.get("/api/reports/summary")
    @auth("admin")
    def report_summary():
        try:
            days = int(num(request.args.get("days", 7), "days", 1, 90))
        except ValueError as e:
            return err(str(e))
        S = settings()
        off = timedelta(minutes=S["tz_offset_min"])
        start = local_day_start_utc(days - 1)
        start_iso = db.iso(start)
        labels = [(start + off + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
        per_day = {d: {"collections": 0, "planned_km": 0.0, "baseline_km": 0.0} for d in labels}
        for r in q("SELECT collected_at FROM job_stops WHERE status='collected' AND collected_at>=?", (start_iso,)):
            d = (datetime.strptime(r["collected_at"], db.FMT) + off).strftime("%Y-%m-%d")
            if d in per_day:
                per_day[d]["collections"] += 1
        jobs = q("SELECT * FROM jobs WHERE status='completed' AND completed_at>=?", (start_iso,))
        for j in jobs:
            d = (datetime.strptime(j["completed_at"], db.FMT) + off).strftime("%Y-%m-%d")
            if d in per_day:
                per_day[d]["planned_km"] += j["planned_km"] or 0
                per_day[d]["baseline_km"] += j["baseline_km"] or 0
        planned = sum(j["planned_km"] or 0 for j in jobs)
        baseline = sum(j["baseline_km"] or 0 for j in jobs)
        saved = max(0.0, baseline - planned)
        litres = saved * S["fuel_l_per_km"]
        sched = scheduled_map()
        bins = [bin_dict(r, sched, with_forecast=False) for r in q("SELECT * FROM bins WHERE active=1")]
        dist = {k: sum(1 for b in bins if b["status"] == k) for k in ("empty", "half", "full", "overflow")}
        zones = {}
        for b in bins:
            zones.setdefault(b["zone"], []).append(b["fill"])
        top = q("""SELECT a.bin_id, b.location, COUNT(*) c FROM alerts a JOIN bins b ON b.id=a.bin_id
                   WHERE a.kind='overflow' AND a.created_at>=? GROUP BY a.bin_id ORDER BY c DESC LIMIT 6""", (start_iso,))
        veh = q("""SELECT j.vehicle_id, COUNT(DISTINCT j.id) jobs, COALESCE(SUM(j.planned_km),0) km, COALESCE(SUM(j.load_kg),0) kg,
                   (SELECT COUNT(*) FROM job_stops s JOIN jobs j2 ON j2.id=s.job_id WHERE j2.vehicle_id=j.vehicle_id AND s.status='collected' AND s.collected_at>=?) stops
                   FROM jobs j WHERE j.status='completed' AND j.completed_at>=? GROUP BY j.vehicle_id ORDER BY j.vehicle_id""", (start_iso, start_iso))
        res = q1("""SELECT COUNT(*) n, AVG((julianday(updated_at)-julianday(created_at))*24) h FROM complaints
                    WHERE status='resolved' AND created_at>=?""", (start_iso,))
        return jsonify(
            days=days, labels=labels,
            per_day=[{"date": d, **{k: round(v, 2) for k, v in per_day[d].items()}} for d in labels],
            totals={"collections": sum(v["collections"] for v in per_day.values()), "jobs": len(jobs),
                    "planned_km": round(planned, 1), "baseline_km": round(baseline, 1), "saved_km": round(saved, 1),
                    "saved_pct": round(saved / baseline * 100, 1) if baseline else 0,
                    "fuel_saved_l": round(litres, 1), "cost_saved": round(litres * S["fuel_price"]),
                    "co2_saved_kg": round(litres * S["co2_kg_per_l"], 1),
                    "load_kg": round(sum(j["load_kg"] or 0 for j in jobs))},
            status_distribution=dist,
            zones=[{"zone": z, "avg_fill": round(sum(v) / len(v), 1), "bins": len(v)} for z, v in sorted(zones.items())],
            top_overflow=[dict(r) for r in top], vehicles=[dict(r) for r in veh],
            complaints={"open": q1("SELECT COUNT(*) c FROM complaints WHERE status!='resolved'")["c"],
                        "resolved_in_period": res["n"], "avg_resolution_hours": round(res["h"], 1) if res["h"] else None})

    EXPORTS = {
        "bins": "SELECT id,location,zone,lat,lng,capacity_l,fill,temp_c,battery,last_reading_at,last_collected_at FROM bins WHERE active=1 ORDER BY id",
        "collections": """SELECT j.id job_id, j.vehicle_id, s.bin_id, s.seq, s.status, s.collected_at, s.fill_at_collection, j.planned_km, j.baseline_km
                          FROM job_stops s JOIN jobs j ON j.id=s.job_id ORDER BY j.id DESC, s.seq""",
        "alerts": "SELECT id,bin_id,kind,message,created_at,acknowledged_at,resolved_at FROM alerts ORDER BY id DESC",
        "complaints": "SELECT id,user_id,bin_id,kind,note,status,created_at,updated_at,resolution_note FROM complaints ORDER BY id DESC",
        "readings": "SELECT bin_id,fill,distance_cm,temp_c,battery,ts FROM readings ORDER BY ts DESC LIMIT 20000",
    }

    @app.get("/api/export/<what>.csv")
    @auth("admin")
    def export_csv(what):
        if what not in EXPORTS:
            return err("Unknown export", 404)
        cur = conn().execute(EXPORTS[what])
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([c[0] for c in cur.description])
        for row in cur:
            # neutralise spreadsheet formula injection in text cells
            w.writerow([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in row])
        audit("export", what)
        conn().commit()
        return Response(buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=wastegrid_{what}.csv"})

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    return app


if __name__ == "__main__":
    application = create_app()
    print("\n  WasteGrid running ->  http://127.0.0.1:5000")
    print(f"  Device API key    ->  {application.config['DEVICE_KEY']}  (header X-Device-Key)\n")
    application.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)), threaded=True)
