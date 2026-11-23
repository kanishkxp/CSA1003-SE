"""Route planning for WasteGrid.

Algorithm (simplified capacitated vehicle routing, CVRP):
  1. Assignment  - bins are taken in priority order and given to the vehicle whose
                   existing cluster (or depot) is closest, if it still has capacity.
  2. Sequencing  - for each vehicle: nearest-neighbour construction, then 2-opt
                   improvement. Route = depot -> stops -> dump site.
  3. Baseline    - the fixed-schedule alternative (visit EVERY bin in the zone in a
                   fixed order) so the dashboard can show real distance savings.

Distances are great-circle (haversine) x ROAD_FACTOR, an estimate of road distance.
"""
import math

ROAD_FACTOR = 1.3


def haversine_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(d))


def dist(a, b):
    return haversine_km(a, b) * ROAD_FACTOR


def route_length(start, stops, end=None):
    pts = [start] + list(stops) + ([end] if end else [])
    return sum(dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def nearest_neighbour(start, pts):
    """pts: list of (lat, lng). Returns visiting order as list of indexes."""
    left = list(range(len(pts)))
    order, cur = [], start
    while left:
        nxt = min(left, key=lambda i: dist(cur, pts[i]))
        order.append(nxt)
        left.remove(nxt)
        cur = pts[nxt]
    return order


def two_opt(start, pts, order, end=None):
    """Classic 2-opt: reverse segments while it shortens the route."""
    best = order[:]
    best_len = route_length(start, [pts[i] for i in best], end)
    improved = True
    while improved:
        improved = False
        for i in range(len(best) - 1):
            for j in range(i + 1, len(best)):
                cand = best[:i] + best[i:j + 1][::-1] + best[j + 1:]
                cl = route_length(start, [pts[k] for k in cand], end)
                if cl + 1e-9 < best_len:
                    best, best_len, improved = cand, cl, True
    return best


def optimise(start, pts, end=None):
    if len(pts) <= 1:
        return list(range(len(pts)))
    return two_opt(start, pts, nearest_neighbour(start, pts), end)


def plan(candidates, vehicles, dump):
    """candidates: [{id, lat, lng, load_kg, priority, zone}]
       vehicles:   [{id, zone, depot:(lat,lng), capacity_kg}]
       dump:       (lat, lng)
       Returns (routes, unassigned) where routes = [{vehicle_id, bin_ids, planned_km, load_kg}]"""
    state = {v["id"]: {"v": v, "bins": [], "load": 0.0} for v in vehicles}
    unassigned = []
    for b in sorted(candidates, key=lambda x: -x["priority"]):
        best, best_cost = None, None
        for s in state.values():
            if s["load"] + b["load_kg"] > s["v"]["capacity_kg"]:
                continue
            anchors = [s["v"]["depot"]] + [(x["lat"], x["lng"]) for x in s["bins"]]
            cost = min(dist(a, (b["lat"], b["lng"])) for a in anchors)
            if b.get("zone") == s["v"].get("zone"):
                cost *= 0.6  # prefer the vehicle that owns the zone
            if best is None or cost < best_cost:
                best, best_cost = s, cost
        if best is None:
            unassigned.append(b["id"])
        else:
            best["bins"].append(b)
            best["load"] += b["load_kg"]
    routes = []
    for s in state.values():
        if not s["bins"]:
            continue
        pts = [(b["lat"], b["lng"]) for b in s["bins"]]
        order = optimise(s["v"]["depot"], pts, dump)
        ordered = [s["bins"][i] for i in order]
        routes.append({
            "vehicle_id": s["v"]["id"],
            "bin_ids": [b["id"] for b in ordered],
            "planned_km": round(route_length(s["v"]["depot"], [(b["lat"], b["lng"]) for b in ordered], dump), 2),
            "load_kg": round(s["load"], 1),
        })
    return routes, unassigned
