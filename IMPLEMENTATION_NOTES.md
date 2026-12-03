# Campus infrastructure and IoT implementation notes

## Campus infrastructure registration

Sign in with an Administrator account, open the selected college from the dashboard, and choose **Register infrastructure for this college**. On the college page, use the forms to add buildings, floors, rooms, and equipment. The registration API stores these records in MongoDB with `data_classification=admin_registered` and `verification_status=Admin Registered` (unless the selected campus is the isolated demo campus, whose records remain `DEMO / SIMULATED`).

The college page now reloads and displays the registered building, floor, room, and equipment inventory after each successful save. The inventory is rendered using DOM text nodes, not HTML injection.

## Real device data

No physical sensors or external device source were supplied for this project. Therefore the application must not show generated or demo readings as real live campus telemetry. The device integration is prepared but remains disconnected until an authorized source is connected.

The existing IoT pipeline supports:

- Administrator-only sensor registration at `POST /api/sensors/register`.
- Bearer-token protected real telemetry at `POST /api/sensors/ingest`.
- Optional MQTT ingestion when MQTT environment variables are configured.
- Freshness checks so stale/offline sensors are not counted as live.

Real sensor registration/ingestion intentionally requires a verified college, building, and room association. Administrator-entered infrastructure remains labelled `Admin Registered`; it is not silently treated as independently verified. This is a data-integrity safeguard. Verify the institution and its building/room source before attaching real sensors.

Set a strong `SENSOR_INGEST_TOKEN` in the server environment before enabling HTTP ingestion. Never put this token in browser JavaScript or commit it to source control. MQTT credentials should likewise be configured only in the server environment.

## Run on Windows PowerShell

```powershell
cd "C:\path\to\digital twin for smart campus"
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Keep MongoDB running and ensure `MONGODB_URI` / `MONGODB_DB` point to the intended database. Then open the local URL printed by Flask (commonly `http://127.0.0.1:5000`).

## Validation performed for this update

- Python source compilation passed (`python -m compileall`).
- JavaScript syntax check passed (`node --check static/js/campus-infrastructure.js`).
- Full Python unit tests could not be executed in the packaging environment because Flask, PyMongo, and Werkzeug are not installed there. Run `python -m unittest discover -s tests -v` in the project's activated environment to execute them locally.
