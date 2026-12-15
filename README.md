# GridGuard

GridGuard is a rural electricity monitoring demo. Phase 1 provides a FastAPI
backend, a SQLite database seeded with two feeders / six poles / ten consumers,
simulated live meter readings, and a browser-based monitoring dashboard.

## Project layout

- `Backend\` contains the FastAPI application, simulator, and Python dependencies.
- `..\Frontend\Frontend\` contains the static dashboard (`index.html`, `styles.css`, and `app.js`).
- `README.md` documents how to run the complete project.

The backend serves the frontend at `http://localhost:8000/`; no separate frontend
server or JavaScript package installation is required.

## Run the project (PowerShell)

```powershell
cd "C:\Users\ADMIN\Desktop\Works and Assignment\Electrical circuits and electrical fundamentals\Final Project\automated-real-time-electric-meter\Backend"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The simulator starts with the API and writes readings every second. SQLite is
stored in `Backend\gridguard.db`. The live WebSocket is `ws://localhost:8000/ws/live`.
Open `http://localhost:8000/` for the live dashboard. Interactive API
documentation is available at `http://localhost:8000/docs`.
Use the dashboard's **Add meter** button to register a consumer meter in a zone;
the simulator will include it in subsequent live readings. Search for a meter
by its meter number in the Live meter panel. Meter registration is committed to
the SQLite database (`Backend\gridguard.db`) before the dashboard reports success.
The meter readings table and selected-meter panel show an estimated month-to-date
cost for each consumer. The estimate converts recorded one-second power samples
to kWh and applies the current tariff (default ₹8.50/kWh); it is not a utility
invoice and missing telemetry is not counted. Costs refresh every minute, and
the month-to-date period follows India Standard Time.
The map uses OpenStreetMap tiles and needs an internet connection; the tile
provider receives the map area being viewed. Meter coordinates are loaded from
the local API. Seeded locations are clustered around Barkhedi Sehore village in
Madhya Pradesh as illustrative demo points, not verified installations. Meters
added in the dashboard inherit their zone endpoint pole's coordinates until
accurate locations are saved in the database.

## Check Phase 1

In another PowerShell window:

```powershell
Invoke-RestMethod http://localhost:8000/api/health
Invoke-RestMethod http://localhost:8000/api/feeders
Invoke-RestMethod "http://localhost:8000/api/readings/latest?limit=10"
Invoke-RestMethod http://localhost:8000/api/settings
```

Open `/docs` to inspect the REST endpoints and connect a WebSocket client to
`/ws/live`; it sends a readings batch every second. Update the tariff with
`PUT /api/settings/tariff` and a JSON body such as `{"tariff_per_kwh": 9.25}`.
The theft-event table and read endpoint are present for later detection work;
the application does not currently detect real electrical threats. A clearly
labeled demo threat is stored for one meter so the map popup, red threat marker,
and event register can be previewed. Use **Create demo threat** on a meter to
exercise the alert flow; the saved email address for that meter is the recipient.
The initially seeded demo alert does not send an email. Demo alerts are not
safety warnings and must not be treated as evidence of a real electrical fault.

Meter alert email addresses and demo threat records are stored in the local
SQLite database. To send email when creating a demo threat, set SMTP credentials
as environment variables in the same PowerShell window before starting the API:

```powershell
$env:GRIDGUARD_SMTP_HOST = "smtp.example.com"
$env:GRIDGUARD_SMTP_PORT = "587"
$env:GRIDGUARD_SMTP_USERNAME = "your-smtp-username"
$env:GRIDGUARD_SMTP_PASSWORD = "your-smtp-password"
$env:GRIDGUARD_SMTP_FROM = "alerts@example.com"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Keep SMTP credentials out of source control. The dashboard reports whether a
notification was sent, could not be configured, or failed. Without SMTP settings,
the threat record is still saved and the dashboard explains that no email was
sent. Actual automatic threat detection and notification are not implemented.