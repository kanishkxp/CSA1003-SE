# WasteGrid — Smart Waste Collection Management System (working prototype)

Flask + SQLite backend, vanilla-JS web UI with Leaflet maps, and an IoT/GPS simulator that talks to the real HTTP API.

## Run it (3 commands)
```
pip install -r requirements.txt
starts server + simulator  ->  http://127.0.0.1:5000
python -m pytest -q           # 29 automated tests
```
Run separately instead: `python app.py` and `python simulator.py`. Reset data: `python run_demo.py --reset`.
Map tiles need internet (Leaflet itself is bundled in `static/vendor`).

## Demo accounts (seeded)
| Role | Email | Password |
|---|---|---|
| Administrator | admin@wastegrid.city | Admin@123 |
| Driver (TN-04) | kumar@wastegrid.city | Driver@123 (also meena / vel / raj @wastegrid.city) |
| Resident | priya@example.com | Resident@123 (or self-register) |

## 2-minute demo script
1. Admin → Dashboard: bins fill live, alerts appear. Open **Bin Monitoring** → click a bin for its history chart and overflow forecast.
2. **Dispatch & Routes** → *Preview plan* (see stops, reasons, km vs fixed schedule) → *Dispatch routes*.
3. Simulator trucks start moving; watch **Vehicle Tracking**. Or run `python simulator.py --manual-driver` and do it yourself as the driver (My Route → Start → Collected).
4. Resident → sees "collected" notification and ETA; files a report; admin updates it under **Resident Reports**.
5. **Reports** → savings, charts, CSV export, Print/PDF.

## New features vs. the OOAD version
| Feature | Where |
|---|---|
| Real auth: hashed passwords, sessions, 3 roles, lockout after 5 bad logins, CSRF header, password policy | `app.py` |
| Device ingest API (`POST /api/ingest`, `X-Device-Key`) with validation, sensor-fault detection | `app.py`, `simulator.py`, `firmware/` |
| Alerts: overflow, fire-risk (temperature), low battery, sensor fault; ack/resolve; auto-resolve | `app.py` |
| Fill-level **forecast** (linear regression) → "overflow in X h", used by the planner | `predict.py` |
| **Route optimisation**: priority + capacity-aware assignment, nearest-neighbour + 2-opt, vs fixed-schedule baseline | `routing.py` |
| Job lifecycle (planned → in progress → completed/cancelled), skip with reason, delay detection | `app.py` |
| Driver app: stop list, navigate link, optional phone-GPS sharing | `static/field.js` |
| Resident portal: bin status, truck ETA, notifications, complaint tracking | `static/field.js` |
| Complaints raise a bin's dispatch priority; collection auto-resolves them | `app.py` |
| Bin CRUD with map picker; user management; configurable thresholds & cost model; audit log | `static/admin.js` |
| Reports: fuel/CO₂/₹ savings, per-day charts, vehicle performance, CSV export (formula-injection safe) | `app.py`, `admin.js` |

## Architecture (matches the OOAD deployment diagram)
`Sensor (ESP32/simulator) → HTTP /api/ingest → Flask app → SQLite → Web dashboard / polling every 3 s`
Layers: `static/` presentation · `app.py` application · `db.py` data · `simulator.py` + `firmware/` IoT.

## Honest limitations (say these in your viva)
* Seeded history (7 days of readings/jobs) is **synthetic**; the "savings" are computed against a baseline of *visiting every bin in the zone* and road distance is haversine × 1.3, not real road routing.
* Route planner is a heuristic (NN + 2-opt), not an optimal VRP solver. No time windows.
* Single shared device key (not per-device keys); polling instead of WebSockets; SQLite (not for multi-server deployment).
* Firmware sketch is untested on hardware. Phone GPS needs HTTPS (or localhost).
* ETA = remaining distance ÷ average speed + minutes per stop.

## Run with Docker
```
docker compose up --build        # web app + simulator, http://localhost:5000
docker compose down -v           # stop and delete the database volume
```
(Dockerfile/compose were written but not built in the authoring sandbox — if a step fails, send the error.)
