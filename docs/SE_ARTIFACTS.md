# Software Engineering artefacts — what the code gives you

## Functional requirements → implementation → test
| ID | Requirement | Code | Test (tests/test_wastegrid.py) |
|---|---|---|---|
| FR1 | Users register/login with roles | `/api/auth/*` | test_login_*, test_register_*, test_role_based_access |
| FR2 | Bins send fill readings; status classified | `/api/ingest`, `status_of` | test_ingest_* |
| FR3 | Alerts on overflow/fire/battery/sensor fault | `raise_alert` | test_ingest_converts…, test_fire_and_battery_alerts |
| FR4 | Forecast when a bin will overflow | `predict.py` | test_forecast_* |
| FR5 | Prioritised, capacity-aware route plan | `routing.py`, `/api/dispatch/plan` | test_plan_respects_capacity, test_two_opt…, test_preview… |
| FR6 | Driver executes job, marks collected/skipped | `/api/jobs/*` | test_full_collection_lifecycle, test_skip_requires_reason |
| FR7 | Vehicle GPS tracking | `/api/vehicles/<id>/gps` | test_gps_updates_vehicle_and_validates |
| FR8 | Residents report problems, get notified | `/api/complaints`, notifications | test_complaint_flow, test_collection_resolves_complaint… |
| FR9 | Reports and export | `/api/reports/summary`, `/api/export` | test_reports_and_export |
## Non-functional
Security (hashing, RBAC, CSRF header, lockout, CSV injection guard, input validation, audit log) · Maintainability (small modules, 29 tests) · Usability (role-specific UI, responsive) · Performance (per-minute downsampling for forecasts).
## Suggested next features (not built)
SMS/WhatsApp alerts · per-device keys + MQTT · real road routing (OSRM) · waste-type segregation & recycling stats · citizen reward points · ML demand prediction · time windows & shift planning · solar-powered/LoRa nodes.
