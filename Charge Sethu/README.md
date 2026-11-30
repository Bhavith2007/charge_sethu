# Charge Sethu — Community EV Charging Marketplace

Drivers, residential & commercial charger hosts, and platform admins in one application. An interactive voice & text copilot plans battery-feasible road trips with charging stops, verifies connector compatibility, compares prices, checks live slot availability, assists in low-battery emergencies, and prepares bookings with explicit user confirmation.

## Technology Stack

- **Frontend:** React 18, React Router 6, Vite 5, Tailwind CSS 3, MapLibre GL 4 (OpenStreetMap raster tiles + custom animated markers/routes), Web Speech API (`SpeechRecognition` + `speechSynthesis`)
- **Backend:** FastAPI, Uvicorn, Pydantic, HTTPX, SQLite (`sqlite3`)
- **AI & External Integrations (all optional with built-in fallbacks):**
  - **Gemini API** (`gemini-2.5-flash` via REST function calling) — falls back to the built-in rule-based demo copilot
  - **OSRM** (`router.project-osrm.org` by default) — real road geometry, distance, and duration; falls back to straight-line estimation if unreachable
  - **Open Charge Map (OCM)** — optional public charger listings alongside Charge Sethu network chargers
  - **Google Calendar API** (Service Account) — optional host calendar free/busy & event creation; `.ics` calendar invites always work

## Folder Structure

```text
Community_EV_Charging_Marketplace/
├── README.md
├── .gitignore
├── run.bat
├── run.sh
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── test_smoke.py
│   └── app/
│       ├── __init__.py
│       ├── calendar_sync.py
│       ├── config.py
│       ├── copilot.py
│       ├── db.py
│       ├── ev.py
│       └── main.py
└── frontend/
    ├── index.html
    ├── package.json
    ├── package-lock.json
    ├── postcss.config.js
    ├── tailwind.config.js
    ├── vite.config.js
    └── src/
        ├── App.jsx
        ├── api.js
        ├── index.css
        ├── main.jsx
        ├── store.jsx
        ├── components/
        │   ├── ChargerSheet.jsx
        │   ├── Copilot.jsx
        │   ├── MapView.jsx
        │   └── Shell.jsx
        └── pages/
            ├── Admin.jsx
            ├── Drive.jsx
            ├── Host.jsx
            ├── Landing.jsx
            └── Login.jsx
```

## Prerequisites (Windows 11)

- **Python 3.10+** (verified on Python 3.13)
- **Node.js 18+** and **npm 9+** (verified on Node.js v20.18.0 / npm 10.8.2)
- **Microsoft Edge or Google Chrome** (recommended for Web Speech API voice input & spoken audio replies; text input works in any modern browser)

## Backend Installation (Windows 11 PowerShell)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Frontend Installation (Windows 11 PowerShell)

```powershell
cd frontend
npm install
```

To create the production static bundle served by FastAPI (`frontend/dist/`):

```powershell
cd frontend
npm run build
```

## Environment Variable Configuration

Copy `backend\.env.example` to `backend\.env` and fill in any optional API keys you want to use:

```powershell
Copy-Item backend\.env.example backend\.env
```

| Variable | Where to get it | Behaviour when omitted |
|---|---|---|
| `GEMINI_API_KEY` | Google AI Studio (`aistudio.google.com/apikey`) | Copilot uses the built-in rule-based demo brain (still executes all 8 backend tools) |
| `GEMINI_MODEL` | Defaults to `gemini-2.5-flash` | Uses default Gemini model |
| `OCM_API_KEY` | Open Charge Map (`openchargemap.org/site/develop/api`) | Open Charge Map external public directory is skipped |
| `GOOGLE_ROUTES_API_KEY` | Google Cloud Routes API (optional) | Uses OSRM (`OSRM_URL`) for navigable road routes |
| `OSRM_URL` | Defaults to `https://router.project-osrm.org` | Explicitly flags straight-line fallback if routing fails |
| `OVERPASS_ENABLED` | Defaults to `true` | Enables/disables OpenStreetMap Overpass external EV station lookup |
| `DEFAULT_CORRIDOR_KM` | Defaults to `15` | Route corridor discovery width in km on each side |
| `DEFAULT_RESERVE_PCT` | Defaults to `10` | Minimum battery safety reserve percentage |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Cloud Console Service Account JSON (file path or inline JSON) | Bookings stay saved; drivers download `.ics` calendar invites instead |
| `APP_SECRET` | Random secret string for token signing | Uses `dev-secret-change-me` |

> Never commit `backend\.env` or real API credentials. `GET /api/health` and the header status bar report which live integrations are active.

## Database Setup

No manual migration or external database server is needed. When the backend starts, `backend/app/db.py` (`db.init()`) automatically:

1. Creates `backend/namplug.db` (SQLite) with `users`, `chargers`, and `bookings` tables.
2. Seeds non-sensitive demo accounts:
   - Drivers: **Priya Raman** (`u_priya`), **Arun Kumar** (`u_arun`)
   - Hosts: **Kavitha Subramaniam** (`h_kavitha`), **Senthil Murugan** (`h_senthil`), **Ravi Thomas** (`h_ravi`)
   - Admin: **Bhavith Kiran** (`a_root`)
3. Seeds approved and pending Tamil Nadu chargers (both residential community hosts and commercial DC hubs) plus sample bookings.

To reset the database cleanly, stop the backend and delete `backend\namplug.db`; it will be re-created and re-seeded on next startup.

## Running the Application (Windows 11 PowerShell)

### Option A — Single Server (Production Frontend + API on Port 8000)

Make sure `frontend\dist` is built (`cd frontend; npm run build`), or run `.\run.bat` which automates `.env` creation, `npm install`, `npm run build`, `pip install`, and starting Uvicorn:

```powershell
.\run.bat
```

Or manually from PowerShell:

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`.

### Option B — Development Mode (Hot-Reload Backend + Vite Dev Server)

Terminal 1 (Backend on `http://127.0.0.1:8000`):

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --port 8000
```

Terminal 2 (Frontend on `http://localhost:5173`, proxies `/api` to port `8000`):

```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173`.

## API Integration Instructions

- **Gemini Function Calling (`backend/app/copilot.py`):** Exposes 8 driver tools (`extract_locations`, `search_chargers`, `plan_route`, `check_compatibility`, `compare_prices`, `check_slots`, `prepare_booking`, `emergency_assist`) and 2 host tools (`host_summary`, `set_price`). Live facts always come from backend tool execution rather than model generation.
- **Google Calendar Sync (`backend/app/calendar_sync.py`):** Share a host's Google Calendar with the service account email (`Make changes to events`), then paste that calendar ID into the host's charger card in the Host portal.
- **Open Charge Map:** Add `OCM_API_KEY` in `backend\.env` to include unverified public charging POIs (`source: "ocm"`) on the map and along routes.

## Using the Voice Assistant

1. Sign in as a Driver (for example, **Priya Raman**).
2. Click **Ask Copilot** in the bottom-right corner and ensure **Voice on** is enabled.
3. Tap the microphone button and speak in English, or type in the text box fallback:
   - Full trip + compatibility query: `"I am travelling from Coimbatore to Ooty. My battery is at 20%. Find a compatible charging station."`
   - Voice-controlled locations: `"Start from Coimbatore and go to Ooty"`
   - Partial follow-up updates: `"Start from Mettupalayam"` or `"Go to Coonoor instead"`
   - Compatibility & price comparison: `"Compare charger prices in Coimbatore"` or `"Is Kavitha's Courtyard compatible with my car?"`
   - Low-battery emergency assist: `"Emergency! My battery is at 8 percent in Coimbatore, where can I charge right now?"`
4. Watch the **Listening…**, **Thinking…**, and **Speaking…** status indicators. You can interrupt speech anytime using **Stop** / **Interrupt**, by tapping the mic, or by typing. Each assistant message also has a **Speak** replay button.

## Using Route Planning & the Interactive Map

- Setting locations in the **Trip** form or via **Copilot** updates the shared store (`origin`, `destination`, `battery`, `vehicleId`) and renders the road route on the MapLibre map.
- The map displays:
  - Pulsing green origin marker (`A`) and animated red destination marker (`B`)
  - Smoothly drawn OSRM road route and an animated EV vehicle marker (`Demo EV` toggle in the map HUD)
  - Distance (`km`), driving + charging time, and arrival battery `%` in the top-left HUD
  - Distinct pins for **Residential** hosts, **Public DC/AC** hubs, **OCM** public listings, and pulsing **Recommended** charging stops

## Testing Booking Workflows

### Interactive End-to-End Check

1. Sign in as **Priya Raman** (`Nexon EV`).
2. Ask Copilot: `"I am travelling from Coimbatore to Ooty. My battery is at 20%. Find a compatible charging station."`
   - Origin updates to `Coimbatore`, destination to `Ooty`, battery to `20%`.
   - Map draws the OSRM road route (~101 km) and highlights the recommended compatible stop (**Gandhipuram Fast Hub**).
   - Copilot speaks the recommendation aloud.
3. Say or type `"Book Gandhipuram Fast Hub tomorrow at 5 pm"`, then confirm with `"yes"` or the **Confirm booking** button.
4. Try `"Book Kavitha's Courtyard tomorrow at 5 pm"` — the pre-seeded booking conflict is detected and nearby free slots are offered.
5. Switch to **Kavitha** (Host portal) to view bookings/earnings or add a charger on the map, and **Bhavith Kiran** (Admin portal) to approve pending chargers.

### Automated Backend Smoke Suite

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python test_smoke.py
```

Runs 26 automated API, booking conflict, role-guard, ICS, and copilot checks.
