# Digital Twin Smart Campus

Flask, MongoDB, vanilla JavaScript, Socket.IO and Three.js power this role-based Smart Campus Digital Twin. It includes Administrator and Faculty dashboards, campus inventory and academic workflows, persistent IoT telemetry, and a clearly isolated synthetic campus. Student accounts and Student dashboard access are disabled. Synthetic records and readings are never presented as verified institution data or physical sensor telemetry.

## Data integrity and current limitations

- **Bengaluru Colleges** reads the 24 requested colleges from the persistent `college_directory` collection. Search and category filters cover Engineering, University/Degree, and PU College; the PU category is available for administrator additions. User- and administrator-provided records remain **Unverified** until supported by official sources.
- Directory records link to their matching `campuses` record by `campus_id`; buildings, floors, rooms, equipment, and facilities continue to use that campus ID. A one-time migration archives out-of-list entries in `college_directory` (rather than deleting records), hides them from the active directory, and retains campuses and all linked infrastructure. OpenStreetMap records remain available in `campuses` for source-backed map updates, but are not added to the 24-college directory unless an administrator registers them.
- College location details are shown only when source-backed. A directory name/location does not imply that physical buildings, laboratories, devices, or sensors are verified or connected.
- The Bengaluru map uses MapLibre with an OpenStreetMap-based OpenFreeMap style. It supports panning, zoom, pitch/rotation, college selection and source-linked details. 3D city footprints come from the map tiles; a campus-specific building marker is shown only when the building has verified coordinates. It does not invent campus building geometry.
- The included Three.js campus view remains a clearly labeled illustrative development demo. It is not an exact campus map or architectural replica. Use only independently verified campus/building/room records for institution-specific details.
- A separate **Smart Campus Sandbox** contains synthetic buildings, rooms, devices, academic profiles, security records, maintenance requests and simulator readings. These records are marked `DEMO / SIMULATED` and remain excluded from verified institution metrics and real-sensor alerts.
- The Administrator dashboard advances the sandbox simulator every 30 seconds. Each generated reading is persisted with a timestamp and source label; device connectivity, room occupancy and threshold alerts are updated in MongoDB. This simulation does not imply physical devices are connected.
- Administrators can manage registered campus inventory or switch the inventory pages to the explicitly labeled sandbox. Sandbox edits remain simulated and do not authorize a real sensor or promote records to verified.
- Faculty dashboards and APIs are role-scoped to linked classes and permitted academic records. Student accounts, Student dashboards, Student Management, and Student enrollment APIs are disabled.
- `/api/dashboard/metrics` returns all eight counts for the selected college. The dashboard reloads them on a timer and after maintenance or infrastructure events; it shows an explicit error instead of substituting zero when the API fails.
- Counts include Admin-registered or source-verified infrastructure records and exclude demo/unclassified records. Admins can open a college's **Manage** page from the directory and register buildings, floors, rooms and equipment. These entries are persisted as `admin_registered`; registration is not represented as independent official verification and does not authorize live sensors.
- The Administrator dashboard's **Register infrastructure for this college** shortcut opens the selected campus registration workspace. The same action is available from an unverified building detail page; saved campus/building/floor/room/equipment records use MongoDB and retain their Admin Registered classification.
- Connected devices count distinct devices represented by authorized, verified, recent `Real` sensor records. The project currently has no separate `devices` collection; the live integration registry is `sensors`.
- A value is treated as live only when its sensor is explicitly marked `Real`, its college/building/room relationships are verified and sourced, its status is `Online`, it has a numeric reading, and its timestamp is within the configured freshness interval.
- No authorized physical campus gateway is configured by default. Without a verified and authorized real source, institution live metrics display **No Live Data Available**. Simulated readings are kept separate from these metrics, and simulated actuator responses are never generated.
- Actuator control is not configured. Requests are rejected rather than changing the virtual model and claiming that physical equipment was controlled.
- Maintenance requests are stored in MongoDB with assignment, status-transition events, Faculty completion remarks, Admin verification, and protected evidence downloads. Uploaded evidence is stored under the local Flask `instance` directory; production deployments need a persistent private storage volume or authorized object-storage integration.

## Existing MongoDB model

The project preserves its established collection names and uses these relationships:

| Purpose | Existing collection |
| --- | --- |
| College | `campuses` |
| Bengaluru college directory | `college_directory` (unique normalized college keys, category, verification metadata, and `campus_id`) |
| Campus identity and infrastructure parent | `campuses` (linked by the directory `campus_id`; retained for existing campus and infrastructure relationships) |
| Buildings | `buildings` |
| Floors | `floors` (new empty collection; no floor records are invented) |
| Classrooms/facilities | `rooms` |
| Equipment | `equipment` |
| Authorized sources | `data_sources` (new empty collection; credentials remain in environment variables) |
| Device/sensor registry | `sensors` (there is no separate `devices` collection) |
| Sensor history / equipment readings | `sensor_readings` |
| Alerts and in-app notifications | `alerts` |
| Legacy issue records | `facility_issues` |
| Maintenance workflow and audit trail | `maintenance_requests`, `maintenance_events` |
| Academic profiles and classes | `departments`, `students`, `faculty`, `academic_classes`, `class_enrollments` |
| Academic activity | `attendance`, `assignments`, `assignment_submissions`, `exam_results`, `timetables`, `academic_suggestions` |
| Campus facilities and security | `campus_facilities`, `security_devices`, `security_events`, `security_incidents` |

Identifiers link each sensor to its college, building and room. An administrator must register a sensor key before ingestion; live records are rejected unless the linked campus, building and room exist, are marked verified, and have HTTPS source URLs. Operator verification and sensor authorization are required; the application does not verify a college merely because it appears in the directory.

## Run locally in VS Code on Windows

Prerequisites: Python 3.11+ (3.14 is supported by the core app dependencies), MongoDB running locally, and Google Chrome with WebGL 2 enabled.

From the project directory in a PowerShell terminal:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:MONGODB_URI = "mongodb://127.0.0.1:27017"
$env:MONGODB_DB = "smart_campus"
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:INITIAL_ADMIN_USERNAME = "Admin"
$adminPassword = Read-Host "Initial administrator password" -AsSecureString
$env:INITIAL_ADMIN_PASSWORD = [System.Net.NetworkCredential]::new("", $adminPassword).Password
python app.py
```

Open `http://localhost:5000` in Chrome. MongoDB must be available before Flask starts. On first startup, existing legacy SQLite data may be imported into an empty MongoDB database; otherwise the application creates explicitly unverified development records. Existing MongoDB data is not deleted.

Production mode enables secure session cookies by default. If you intentionally run with `FLASK_ENV=production` over local HTTP, set `$env:SESSION_COOKIE_SECURE = "false"` for that local session; keep it enabled when serving over HTTPS.

The application creates an initial Administrator if both `INITIAL_ADMIN_USERNAME` and `INITIAL_ADMIN_PASSWORD` are set and the username does not already exist; the password must contain at least 12 characters. Choose unique values and keep them out of source control. Additional accounts can be created by an Administrator. If neither variable is set, no initial account is created. Production startup requires an explicitly configured `SECRET_KEY`; local development generates a temporary key when it is omitted.

Existing databases are not reset. If you previously used development accounts, change or remove those passwords before exposing that database to a network.

### Seed the isolated demo campus

The application idempotently ensures the sandbox records at startup. To create or repair the dataset explicitly without deleting existing records:

```powershell
.\.venv\Scripts\python.exe -m scripts.seed_demo_data
```

The seed command can be run repeatedly. It creates no real institution data and does not overwrite existing user accounts or verified records.

## Configure authorized sensor ingestion

No live source is configured by default. The administrator-only **Data integration** page reports the current connection state without exposing secret values.

### HTTPS/API gateway

First, an administrator must register the sensor using `POST /api/sensors/register` with its unique key, college ID, building ID, room ID and sensor type. Registration creates an offline record and does not create a reading. Then set a high-entropy token in the Flask server environment (not in browser JavaScript or source control):

```powershell
$env:SENSOR_INGEST_TOKEN = "set-a-private-token-here"
```

Restart Flask after changing environment variables. A gateway sends JSON with an `Authorization: Bearer <token>` header to `POST /api/sensors/ingest`. Example payload shape (replace every identifier and value with authorized, real records):

```json
{
  "sensor_key": "institution-assigned-unique-id",
  "college_entity_id": "Q12345",
  "building_id": 123,
  "room_id": 456,
  "sensor_type": "Temperature",
  "value": 24.7,
  "unit": "C",
  "status": "Online",
  "observed_at": "2025-01-01T10:00:00Z"
}
```

The example is a schema illustration, not a sensor or verified campus record. Supported sensor types and range checks are implemented in `services/iot_pipeline.py`. Offline registration does not create a reading or placeholder value.

### MQTT

Install the optional MQTT dependency if it is not already present, and configure the broker in the server environment:

```powershell
python -m pip install paho-mqtt
$env:MQTT_ENABLED = "true"
$env:MQTT_HOST = "broker.example.edu"
$env:MQTT_PORT = "8883"
$env:MQTT_TLS = "true"
$env:MQTT_TOPIC = "smart-campus/+/+/telemetry"
```

Configure broker credentials as environment variables when required. MQTT messages must use the same validated sensor payload and verified location relationships as HTTP ingestion. Connection errors are logged and exposed in the integration status.

The configurable stale-reading interval defaults to 90 seconds (`SENSOR_STALE_AFTER_SECONDS`). Alert thresholds are in `config/sensor-rules.json`.

### Email alerts

Set `SMTP_HOST`, `SMTP_PORT`, and `SMTP_FROM`, plus optional `SMTP_USERNAME`, `SMTP_PASSWORD`, and `SMTP_STARTTLS`, in the server environment. Email delivery is reported per notification; in-app alerts do not require SMTP.

## 3D and live behavior

The Administrator **Campus 3D Model** opens the synthetic sandbox; geometry is illustrative and simulator readings are labeled `DEMO / SIMULATED`. Other campus map views continue to keep verified institution data separate. The Three.js view uses WebGL 2, interactive building selection, camera controls, and responsive canvas sizing.

Flask-SocketIO sends twin snapshots and notifications when sensor ingestion or a real sensor event occurs. When Socket.IO is unavailable, the browser polls the read-only twin API. Only the Administrator dashboard advances the sandbox simulator; its demo readings are stored in MongoDB and old simulator readings are pruned above 5,000 records. External CDN access is required for the existing Three.js, Socket.IO, and chart libraries.

## Bengaluru directory and map

Sign in as an Administrator, open **Bengaluru Colleges**, and use **Sync OpenStreetMap** to fetch source-attributed directory candidates. The sync is explicit (not an automatic background crawl), and candidates are stored in MongoDB with `verification_status: Unverified`. Admins can also add a college with a source URL or edit/archive an existing listing. Setting an institution to `Verified` requires a Wikidata entity ID and an HTTPS official source URL.

Select **3D Campus Map** to open the live geographic map. It renders only colleges with stored coordinates, reports records lacking coordinates, and links each marker back to its saved source. The registered Sir M. Visvesvaraya Institute of Technology entry has official institution provenance; campus buildings, rooms, live devices, alerts, and maintenance records remain unavailable unless they are registered and verified.

The directory requests OpenStreetMap data only after an administrator clicks the sync button. The implementation uses a descriptive User-Agent and serializes requests to respect Nominatim's one-request-per-second policy.

## Maintenance workflow

Users can create requests only for verified buildings. Administrators can assign a request to a Faculty account and set its priority. Assigned Faculty can record progress, attach a repair note and evidence, and request resolution. An Administrator must add a verification note before closing a resolved request. Each status/assignment/evidence change is recorded in `maintenance_events`.

## Validation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m py_compile app.py database.py services\*.py models\*.py
```

`GET /health` reports whether fresh authorized sensor data is connected. It does not claim that a real sensor is connected simply because MongoDB or the Flask process is healthy.
