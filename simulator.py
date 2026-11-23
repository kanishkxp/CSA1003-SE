"""IoT + GPS simulator.

Behaves like the hardware would: it only talks to the public HTTP API
(X-Device-Key header). Bins push ultrasonic distance readings, trucks push GPS
pings. Swap this for real ESP32 / GPS-tracker firmware later - the API is the same.

  python simulator.py                      # defaults: fast demo speed
  python simulator.py --interval 5 --fill-speed 1 --truck-km 0.15
"""
import argparse
import math
import random
import sys
import time

import requests

ap = argparse.ArgumentParser()
ap.add_argument("--server", default="http://127.0.0.1:5000")
ap.add_argument("--key", default="dev-device-key")
ap.add_argument("--interval", type=float, default=2.0, help="seconds between ticks")
ap.add_argument("--fill-speed", type=float, default=30.0, help="time-lapse factor for bin filling (1 = realistic 1-3.5 %%/h, 30 = demo)")
ap.add_argument("--truck-km", type=float, default=0.30, help="km a truck moves per tick (demo speed)")
ap.add_argument("--no-trucks", action="store_true")
ap.add_argument("--manual-driver", action="store_true", help="do not auto-start jobs / auto-collect; let the driver app do it")
ap.add_argument("--faults", action="store_true", help="occasionally send broken sensor readings")
args = ap.parse_args()

H = {"X-Device-Key": args.key}
S = requests.Session()
rng = random.Random()


def call(method, path, **kw):
    try:
        r = S.request(method, args.server + path, headers=H, timeout=8, **kw)
        return r
    except requests.RequestException as e:
        print(f"  ! server unreachable: {e}")
        return None


def hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(d))


bin_state = {}      # id -> {"fill": %, "rate": real-time % per hour, "temp": C, "batt": %}
truck_pos = {}      # vehicle id -> (lat, lng)
dwell = {}          # vehicle id -> ticks left at current stop


def tick_bins(cfg):
    for b in cfg["bins"]:
        st = bin_state.get(b["id"])
        if st is None:
            st = bin_state[b["id"]] = {"fill": b["fill"], "rate": rng.uniform(1.2, 3.4), "temp": rng.uniform(27, 33), "batt": b["battery"]}
        if b["fill"] < st["fill"] - 15:          # server says it was emptied
            st["fill"] = b["fill"]
        st["fill"] = min(99.0, st["fill"] + st["rate"] * args.fill_speed * args.interval / 3600 * rng.uniform(0.7, 1.3))
        st["temp"] += rng.uniform(-0.4, 0.4)
        st["batt"] = max(5.0, st["batt"] - rng.uniform(0, 0.02))
        dist = b["depth_cm"] * (1 - st["fill"] / 100) * 0.95 + 5 + rng.gauss(0, 0.8)   # what the ultrasonic sensor would see
        if args.faults and rng.random() < 0.01:
            dist = 900
        payload = {"bin_id": b["id"], "distance_cm": round(max(dist, 0), 1), "temp_c": round(st["temp"], 1), "battery": round(st["batt"], 1)}
        r = call("POST", "/api/ingest", json=payload)
        if r is not None and r.status_code not in (200, 202):
            print(f"  ! ingest {b['id']} -> {r.status_code} {r.text[:80]}")


def tick_trucks(cfg):
    for v in cfg["vehicles"]:
        vid = v["id"]
        pos = truck_pos.get(vid) or (v["lat"], v["lng"])
        truck_pos[vid] = pos
        job = v["job"]
        target = None
        if job and job["status"] == "planned" and not args.manual_driver:
            call("POST", f"/api/jobs/{job['id']}/start")
            print(f"  > {vid} starts job {job['id']} ({len(job['stops'])} stops)")
            job["status"] = "in_progress"
        if job and job["status"] == "in_progress":
            pend = [s for s in job["stops"] if s["status"] == "pending"]
            if pend:
                target = (pend[0]["lat"], pend[0]["lng"])
        elif not job:
            target = tuple(v["depot"]) if hav(pos, v["depot"]) > 0.05 else None
        speed = 0.0
        if target:
            d = hav(pos, target)
            if d <= args.truck_km:
                pos = target
                if job and job["status"] == "in_progress":
                    dwell[vid] = dwell.get(vid, 2) - 1
                    if dwell[vid] <= 0 and not args.manual_driver:
                        s = [x for x in job["stops"] if x["status"] == "pending"][0]
                        r = call("POST", f"/api/jobs/{job['id']}/stops/{s['id']}/collect")
                        print(f"  > {vid} collected {s['bin_id']} ({r.status_code if r is not None else '?'})")
                        dwell.pop(vid, None)
            else:
                f = args.truck_km / d
                pos = (pos[0] + (target[0] - pos[0]) * f, pos[1] + (target[1] - pos[1]) * f)
                speed = args.truck_km / args.interval * 3600 / 8   # looks like ~20-40 km/h in demo scale
        truck_pos[vid] = pos
        call("POST", f"/api/vehicles/{vid}/gps", json={"lat": round(pos[0], 6), "lng": round(pos[1], 6), "speed": round(min(speed, 45), 1)})


def main():
    print(f"WasteGrid simulator -> {args.server}  (every {args.interval}s). Ctrl+C to stop.")
    n = 0
    while True:
        r = call("GET", "/api/devices/config")
        if r is None or r.status_code != 200:
            print("  ! cannot read device config (is the server running? is the key right?)")
            time.sleep(3)
            continue
        cfg = r.json()
        tick_bins(cfg)
        if not args.no_trucks:
            tick_trucks(cfg)
        n += 1
        if n % 10 == 1:
            avg = sum(s["fill"] for s in bin_state.values()) / max(1, len(bin_state))
            print(f"tick {n}: {len(bin_state)} bins reporting, avg fill {avg:.1f}%")
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
