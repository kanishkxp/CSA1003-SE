"""SQLite schema, helpers and demo seed data."""
import math
import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from werkzeug.security import generate_password_hash

import routing

DEFAULT_DB = os.environ.get("WASTEGRID_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "wastegrid.db"))
FMT = "%Y-%m-%dT%H:%M:%SZ"


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def iso(dt):
    return dt.strftime(FMT)


def utcnow():
    return iso(now())


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','driver','resident')), phone TEXT,
  home_bin_id TEXT, active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bins(
  id TEXT PRIMARY KEY, location TEXT NOT NULL, zone TEXT NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL,
  capacity_l INTEGER NOT NULL DEFAULT 660, depth_cm REAL NOT NULL DEFAULT 100, fill REAL NOT NULL DEFAULT 0,
  temp_c REAL, battery REAL NOT NULL DEFAULT 100, last_reading_at TEXT, last_collected_at TEXT,
  active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS readings(
  id INTEGER PRIMARY KEY, bin_id TEXT NOT NULL REFERENCES bins(id) ON DELETE CASCADE,
  fill REAL NOT NULL, distance_cm REAL, temp_c REAL, battery REAL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_readings_bin_ts ON readings(bin_id, ts);
CREATE TABLE IF NOT EXISTS vehicles(
  id TEXT PRIMARY KEY, zone TEXT NOT NULL, driver_id INTEGER REFERENCES users(id),
  capacity_kg REAL NOT NULL DEFAULT 600, depot_lat REAL NOT NULL, depot_lng REAL NOT NULL,
  lat REAL, lng REAL, speed_kmph REAL DEFAULT 0, last_ping_at TEXT, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS gps_points(
  id INTEGER PRIMARY KEY, vehicle_id TEXT NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
  lat REAL NOT NULL, lng REAL NOT NULL, speed REAL, ts TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_gps_v_ts ON gps_points(vehicle_id, ts);
CREATE TABLE IF NOT EXISTS jobs(
  id INTEGER PRIMARY KEY, vehicle_id TEXT NOT NULL REFERENCES vehicles(id),
  status TEXT NOT NULL CHECK(status IN ('planned','in_progress','completed','cancelled')),
  created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
  planned_km REAL, baseline_km REAL, load_kg REAL, created_by INTEGER);
CREATE TABLE IF NOT EXISTS job_stops(
  id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  bin_id TEXT NOT NULL, seq INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','collected','skipped')),
  collected_at TEXT, fill_at_collection REAL, note TEXT);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY, bin_id TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL,
  created_at TEXT NOT NULL, acknowledged_by INTEGER, acknowledged_at TEXT, resolved_at TEXT);
CREATE TABLE IF NOT EXISTS complaints(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), bin_id TEXT NOT NULL,
  kind TEXT NOT NULL, note TEXT, status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, resolution_note TEXT);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), message TEXT NOT NULL,
  created_at TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, user_id INTEGER, actor TEXT, action TEXT NOT NULL, detail TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

DEFAULT_SETTINGS = {
    "empty_max_pct": "25", "half_max_pct": "60", "overflow_pct": "85",
    "fire_temp_c": "60", "low_battery_pct": "20",
    "plan_threshold_pct": "60", "plan_predict_hours": "2",
    "density_kg_per_l": "0.12", "avg_speed_kmph": "20", "minutes_per_stop": "3",
    "tz_offset_min": "330", "fuel_l_per_km": "0.35", "fuel_price": "95", "co2_kg_per_l": "2.68",
    "dump_name": "Perungudi Transfer Station", "dump_lat": "12.9650", "dump_lng": "80.2450",
}


def connect(path=None):
    conn = sqlite3.connect(path or DEFAULT_DB, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(path=None, seed_demo=True):
    conn = connect(path)
    conn.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings VALUES (?,?)", (k, v))
    conn.commit()
    if seed_demo and conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        seed(conn)
    return conn


# id, location, zone, lat, lng, capacity_l, current fill, base fill rate (%/h)
BINS = [
    ("BIN-014", "MG Road Junction", "Central", 13.0732, 80.2609, 1100, 92, 3.2),
    ("BIN-009", "Central Bus Depot", "Central", 13.0780, 80.2560, 1100, 71, 2.6),
    ("BIN-033", "Lakeview Park Gate", "Central", 13.0605, 80.2540, 660, 65, 2.0),
    ("BIN-011", "Old Town Square", "Central", 13.0940, 80.2870, 660, 18, 1.4),
    ("BIN-027", "Anna Nagar Market", "North", 13.0850, 80.2101, 1100, 88, 3.4),
    ("BIN-022", "Tech Park Gate 2", "North", 13.1050, 80.2200, 1100, 38, 2.2),
    ("BIN-005", "Municipal School", "North", 13.1130, 80.2450, 660, 29, 1.5),
    ("BIN-018", "Sunrise Apartments", "North", 13.0960, 80.2300, 660, 47, 1.9),
    ("BIN-039", "Harbor Front Rd", "East", 13.0990, 80.2960, 1100, 12, 1.8),
    ("BIN-060", "Marina Promenade", "East", 13.0500, 80.2820, 1100, 76, 2.8),
    ("BIN-061", "Beach Road Stalls", "East", 13.0330, 80.2760, 660, 58, 2.4),
    ("BIN-062", "Fishing Harbour", "East", 13.1000, 80.2990, 660, 83, 3.0),
    ("BIN-052", "Railway Colony", "South", 13.0010, 80.2570, 1100, 81, 2.7),
    ("BIN-041", "Riverside Colony", "South", 13.0190, 80.2250, 1100, 54, 2.1),
    ("BIN-045", "Greenfield Layout", "South", 12.9900, 80.2200, 660, 6, 1.2),
    ("BIN-063", "Temple Street", "South", 13.0300, 80.2400, 660, 44, 1.8),
]
VEHICLES = [  # id, zone, driver name, email, depot lat, lng
    ("TN-04", "Central", "R. Kumar", "kumar@wastegrid.city", 13.0820, 80.2750),
    ("TN-11", "North", "S. Meena", "meena@wastegrid.city", 13.1180, 80.2600),
    ("TN-07", "East", "A. Vel", "vel@wastegrid.city", 13.0600, 80.2950),
    ("TN-16", "South", "P. Raj", "raj@wastegrid.city", 13.0100, 80.2350),
]
DEMO_PW = {"admin": "Admin@123", "driver": "Driver@123", "resident": "Resident@123"}


def seed(conn):
    rng = random.Random(42)
    end = now()
    ts_now = iso(end)
    conn.execute("INSERT INTO users(name,email,pw_hash,role,created_at) VALUES (?,?,?,?,?)",
                 ("Admin", "admin@wastegrid.city", generate_password_hash(DEMO_PW["admin"]), "admin", ts_now))
    driver_ids = {}
    for vid, zone, dname, email, dlat, dlng in VEHICLES:
        cur = conn.execute("INSERT INTO users(name,email,pw_hash,role,phone,created_at) VALUES (?,?,?,?,?,?)",
                           (dname, email, generate_password_hash(DEMO_PW["driver"]), "driver", None, ts_now))
        driver_ids[vid] = cur.lastrowid
        conn.execute("INSERT INTO vehicles(id,zone,driver_id,capacity_kg,depot_lat,depot_lng,lat,lng,last_ping_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (vid, zone, cur.lastrowid, 600, dlat, dlng, dlat, dlng, ts_now))
    residents = {}
    for name, email, home in [("Priya", "priya@example.com", "BIN-041"), ("Arun", "arun@example.com", "BIN-014")]:
        cur = conn.execute("INSERT INTO users(name,email,pw_hash,role,home_bin_id,created_at) VALUES (?,?,?,?,?,?)",
                           (name, email, generate_password_hash(DEMO_PW["resident"]), "resident", home, ts_now))
        residents[name] = cur.lastrowid

    zone_vehicle = {z: (vid, dlat, dlng) for vid, z, _, _, dlat, dlng in VEHICLES}
    settings = {k: float(v) if v.replace(".", "").isdigit() else v for k, v in DEFAULT_SETTINGS.items()}
    dump = (settings["dump_lat"], settings["dump_lng"])
    events = []  # (bin, zone, ts, fill_before)
    for bid, loc, zone, lat, lng, cap, target, rate in BINS:
        depth = 100.0
        f, pts = float(target), [(end - timedelta(minutes=2), float(target))]
        for h in range(1, 7 * 24 + 1):
            t = end - timedelta(hours=h)
            hour = (t + timedelta(hours=5.5)).hour
            diurnal = 0.4 + 1.2 * math.exp(-((hour - 10) ** 2) / 18) + 0.8 * math.exp(-((hour - 19) ** 2) / 10)
            prev = f - rate * diurnal / 1.1 + rng.gauss(0, 0.3)
            if prev < 3:
                events.append((bid, zone, t + timedelta(minutes=40), rng.uniform(80, 97)))
                f = events[-1][3]
            else:
                f = prev
            pts.append((t, max(0.0, min(100.0, f))))
        pts.sort()
        last_coll = max((e[2] for e in events if e[0] == bid), default=None)
        conn.execute("INSERT INTO bins(id,location,zone,lat,lng,capacity_l,depth_cm,fill,temp_c,battery,last_reading_at,last_collected_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (bid, loc, zone, lat, lng, cap, depth, target, round(rng.uniform(27, 33), 1),
                      round(rng.uniform(55, 98), 0), iso(pts[-1][0]), iso(last_coll) if last_coll else None))
        conn.executemany("INSERT INTO readings(bin_id,fill,distance_cm,temp_c,battery,ts) VALUES (?,?,?,?,?,?)",
                         [(bid, round(p[1], 1), round(depth * (1 - p[1] / 100), 1), round(rng.uniform(26, 34), 1), 90, iso(p[0])) for p in pts])

    # history jobs: group collection events by zone + local date
    bin_by_id = {b[0]: b for b in BINS}
    groups = {}
    for ev in events:
        key = (ev[1], (ev[2] + timedelta(hours=5.5)).date())
        groups.setdefault(key, []).append(ev)
    for (zone, _), evs in sorted(groups.items(), key=lambda kv: min(e[2] for e in kv[1])):
        vid, dlat, dlng = zone_vehicle[zone]
        depot = (dlat, dlng)
        coords = [(bin_by_id[e[0]][3], bin_by_id[e[0]][4]) for e in evs]
        order = routing.optimise(depot, coords, dump)
        evs = [evs[i] for i in order]
        coords = [coords[i] for i in order]
        planned = routing.route_length(depot, coords, dump)
        zone_bins = sorted([b for b in BINS if b[2] == zone], key=lambda b: b[0])
        baseline = routing.route_length(depot, [(b[3], b[4]) for b in zone_bins], dump)
        t0 = min(e[2] for e in evs) - timedelta(minutes=15)
        t1 = max(e[2] for e in evs) + timedelta(minutes=12)
        load = sum(e[3] / 100 * bin_by_id[e[0]][5] * 0.12 for e in evs)
        jid = conn.execute("INSERT INTO jobs(vehicle_id,status,created_at,started_at,completed_at,planned_km,baseline_km,load_kg) VALUES (?,?,?,?,?,?,?,?)",
                           (vid, "completed", iso(t0 - timedelta(minutes=20)), iso(t0), iso(t1), round(planned, 2), round(baseline, 2), round(load, 1))).lastrowid
        for i, e in enumerate(evs, 1):
            conn.execute("INSERT INTO job_stops(job_id,bin_id,seq,status,collected_at,fill_at_collection) VALUES (?,?,?,?,?,?)",
                         (jid, e[0], i, "collected", iso(e[2]), round(e[3], 1)))
    for bid, _, ts, fb in events:
        if fb >= 85:
            conn.execute("INSERT INTO alerts(bin_id,kind,message,created_at,resolved_at) VALUES (?,?,?,?,?)",
                         (bid, "overflow", f"{bid} reached {fb:.0f}% (overflow threshold)", iso(ts - timedelta(minutes=95)), iso(ts)))
    for b in BINS:
        if b[6] >= 85:
            conn.execute("INSERT INTO alerts(bin_id,kind,message,created_at) VALUES (?,?,?,?)",
                         (b[0], "overflow", f"{b[0]} reached {b[6]}% (overflow threshold)", iso(end - timedelta(minutes=rng.randint(4, 20)))))
    conn.execute("INSERT INTO complaints(user_id,bin_id,kind,note,status,created_at,updated_at,resolution_note) VALUES (?,?,?,?,?,?,?,?)",
                 (residents["Priya"], "BIN-041", "missed", "Truck did not stop on our lane yesterday.", "resolved",
                  iso(end - timedelta(days=2)), iso(end - timedelta(days=1, hours=20)), "Bin collected in next cycle."))
    conn.execute("INSERT INTO complaints(user_id,bin_id,kind,note,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                 (residents["Arun"], "BIN-014", "overflow", "Waste spilling onto the road, smell is bad.", "open",
                  iso(end - timedelta(hours=3)), iso(end - timedelta(hours=3))))
    conn.commit()
