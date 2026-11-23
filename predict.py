"""Fill-level forecasting: least-squares line over the last few hours of readings
(one averaged point per minute), restarting after the bin was last emptied. Gives fill rate (% per hour) and hours until the
overflow threshold is reached. Deliberately simple and explainable."""
from datetime import datetime, timezone


def epoch(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def forecast(points, threshold=85.0, min_span_h=0.25):
    """points: [(epoch_seconds, fill_pct)] ascending."""
    seg = []
    for p in points:
        if seg and p[1] < seg[-1][1] - 15:  # a drop means the bin was emptied
            seg = []
        seg.append(p)
    if len(seg) < 3 or (seg[-1][0] - seg[0][0]) / 3600.0 < min_span_h:
        return {"rate_per_hour": None, "hours_to_full": None}   # not enough history since last emptying
    n = len(seg)
    xs = [(t - seg[0][0]) / 3600.0 for t, _ in seg]
    ys = [f for _, f in seg]
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return {"rate_per_hour": None, "hours_to_full": None}
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    cur = seg[-1][1]
    if slope < 0.05:
        return {"rate_per_hour": round(slope, 2), "hours_to_full": None}
    hrs = 0.0 if cur >= threshold else (threshold - cur) / slope
    return {"rate_per_hour": round(slope, 2), "hours_to_full": round(hrs, 2)}
