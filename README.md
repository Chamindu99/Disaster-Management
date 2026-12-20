<<<<<<< HEAD
# Intelligent Disaster Response & Emergency Coordination System

**OUSL EEI6320 / EES6320 Mini Project (Project 2)** — Complete runnable Hybrid Multi-Agent prototype for Sri Lankan district-level disaster triage, deterministic resource allocation, and multi-round inter-district / central reserve negotiation.

---

## Architecture Overview

The system follows an **Observe → Think → Act** Hybrid Multi-Agent architecture combining optional LLM intelligence (`google-genai`) with strictly deterministic, auditable resource math:

```text
Incoming Alerts (Raw EN/SI Text or Structured Multi-Incident Payload)
        │
        ▼
┌────────────────────────────────────────────────────────┐
│ 1. RiskTriageAgent  (Observe → Think)                  │
│   • Observe: ingests alert + district pool snapshot    │
│   • Think: optional Gemini LLM (strict Pydantic JSON,  │
│     8s timeout) OR automatic deterministic rule score  │
│     (disaster_type + displaced + delay_hours + bonus)  │
└───────────────────────────┬────────────────────────────┘
                            │  MessageBus: ALERT_RECEIVED, FALLBACK_USED, RISK_ASSESSED
                            ▼
┌────────────────────────────────────────────────────────┐
│ 2. ResourceAllocationAgent  (Act — Deterministic)      │
│   • Ranks incidents by risk_score DESC (globally and   │
│     within the same district, e.g., Kalutara #1 & #2)  │
│   • Allocates strictly from target district pool first │
│   • Computes exact remaining stock & initial deficits  │
└───────────────────────────┬────────────────────────────┘
                            │  MessageBus: ALLOCATION_PROPOSED
                            ▼
┌────────────────────────────────────────────────────────┐
│ 3. NegotiationAgent  (Act — Cooperation & Fallback)    │
│   • Triggered when deficit > 0 in priority order       │
│   • Tier 1: Neighboring districts (respecting reserve) │
│   • Tier 2: Secondary districts (surplus above floor)  │
│   • Tier 3: DMC National Central Reserve fallback      │
│   • Hard invariant: ZERO negative balances anywhere    │
└───────────────────────────┬────────────────────────────┘
                            │  MessageBus: NEGOTIATION_REQUEST, ALLOCATION_FINALIZED
                            ▼
        FastAPI REST API + Angular/Tailwind Dashboard + data/runs_log.json
```

### Negotiation & Conservation Constraints
- **Donor Safety Reserve**: Idle districts retain at least `max(ceil(25% × initial), minimum_retained_units)`. Districts currently facing their own active incidents retain at least `max(ceil(60% × initial), minimum_retained_units)`.
- **Zero Negative Balances**: Every transfer strictly satisfies `0 <= transfer <= donor_remaining - reserve_floor`. Central Reserve may deploy down to `0` but never negative.
- **Exact Pool Conservation**: For every district and resource (`boats`, `ambulances`, `helicopters`, `shelters`, `relief_packs`):
  `initial == remaining + allocated_local + lent_out`
  and for every incident:
  `requested == allocated_local + allocated_negotiated + final_deficit`.

---

## Project Structure

```text
.
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   ├── message_bus.py               # Timestamped event bus (6 event types)
│   │   │   ├── risk_triage_agent.py         # Observe -> Think (Gemini + deterministic EN/SI fallback)
│   │   │   ├── resource_allocation_agent.py # Act (Deterministic ranking & local-first allocation)
│   │   │   └── negotiation_agent.py         # Act (Neighbor -> Secondary -> Central Reserve borrowing)
│   │   ├── config.py                        # Paths & environment settings
│   │   ├── coordinator.py                   # Pipeline orchestration & runs_log.json persistence
│   │   ├── main.py                          # FastAPI app & REST endpoints
│   │   ├── models.py                        # Pydantic v2 domain & API schemas
│   │   └── presets.py                       # Preset scenarios (Kalutara dual crisis, Sinhala, stress test)
│   ├── tests/
│   │   └── test_agents.py                   # Pytest unit & FastAPI integration suite
│   ├── .env.example
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/                                # Angular 21 + Tailwind CSS v4 command dashboard
│   ├── proxy.conf.json                      # Proxies /api -> http://127.0.0.1:8000
│   └── src/app/
│       ├── models/disaster.models.ts
│       ├── services/disaster-api.service.ts # API client + JSON/CSV appendix exporters
│       └── app.ts / app.html / app.css
├── data/
│   ├── district_pools.json                  # Seed pools for 6 Sri Lankan districts + Central Reserve
│   └── runs_log.json                        # Persisted run history for viva inspection
└── README.md
```

---

## Quick Start Commands

### 1. Start the Backend (FastAPI + Uvicorn)

From the project root (`d:\MyWorks\Disaster Management`):

```powershell
# Create virtual environment (first time only)
python -m venv backend\.venv

# Install dependencies (first time only)
backend\.venv\Scripts\pip.exe install -r backend\requirements.txt

# Optional: enable Gemini LLM mode (leave unset to use deterministic rule_fallback)
# $env:GEMINI_API_KEY="your-gemini-api-key"

# Start FastAPI server on http://127.0.0.1:8000
Set-Location backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

FastAPI Swagger UI will be available at `http://127.0.0.1:8000/docs`.

### 2. Start the Frontend (Angular + Tailwind CSS)

Open a **second terminal** from the project root:

```powershell
Set-Location frontend

# Install dependencies (first time only)
npm install --legacy-peer-deps

# Start Angular dev server with /api proxy to port 8000
npm start
```

Open the dashboard at `http://localhost:4200`.

---

## Running Automated Tests

### Backend Unit & API Tests (`pytest`)
From the project root:
```powershell
Set-Location backend
.\.venv\Scripts\pytest.exe -v
```

Verifies:
1. Deterministic pool math & exact conservation across all districts and incidents.
2. Zero negative balances under extreme national exhaustion.
3. Same-district priority ordering (two simultaneous incidents in Kalutara).
4. Seamless LLM fallback when `GEMINI_API_KEY` is unset, malformed JSON is returned, or schema validation fails (plus valid Gemini JSON path).
5. Donor reserve-floor protection (`DECLINED_RESERVE_PROTECTED`) and DMC Central Reserve fallback.
6. FastAPI endpoints (`GET /api/state`, `POST /api/incidents/simulate`, `POST /api/reset`) and `data/runs_log.json` persistence.

### Frontend Build Verification
```powershell
Set-Location frontend
npm run build
```

---

## REST API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Health check and current triage mode |
| `GET` | `/api/state` | Returns districts, central_reserve, incidents, allocations, negotiations, message_bus, mode, presets |
| `POST` | `/api/incidents/simulate` | Runs Observe → Think → Act for `raw_alert` or structured `incidents`, persists to `data/runs_log.json` |
| `POST` | `/api/reset` | Restores initial district pools & central reserve and clears active logs (`?clear_history=true` optional) |
| `GET` | `/api/runs` | Returns persisted viva run history from `data/runs_log.json` |

---

## End-to-End Viva Demo Checklist

1. Start both backend (`:8000`) and frontend (`:4200`) and verify the header displays all 6 Sri Lankan districts (`Colombo`, `Kalutara`, `Gampaha`, `Ratnapura`, `Galle`, `Kandy`) at 100% capacity.
2. Click **Run Now** on **Kalutara Dual High-Risk Crisis (Flood + Landslide)**:
   - Confirm the **Observe → Think → Act Visualizer** shows all 4 phases and whether `llm_gemini` or `rule_fallback` ran.
   - Confirm in **Final Allocation & Deficit Summary** that Bulathsinhala (`Kalutara #1`) is served strictly before Kalutara North (`Kalutara #2`).
   - Confirm Kalutara drops to `0` (never negative) and **Negotiation Rounds** logs borrowing from neighbors (`Colombo`, `Ratnapura`, `Galle`) and `DMC Central Reserve`.
3. Click **Reset Pools**, then run **Sinhala / Bilingual Monsoon Alert (රත්නපුර & මහනුවර)** to demonstrate Sinhala Unicode text extraction in `rule_fallback` or Gemini mode.
4. Inspect **MessageBus Audit Log** filtered by `ALERT_RECEIVED`, `RISK_ASSESSED`, `ALLOCATION_PROPOSED`, `NEGOTIATION_REQUEST`, `ALLOCATION_FINALIZED`, and `FALLBACK_USED`.
5. Click **Export JSON** and **Export CSV** to download clean appendix tables for the 5-page report, and open `data/runs_log.json` to inspect persisted viva history.
=======
# Disaster-Management
>>>>>>> b80243660c28430906081aecdf52c738f622393e
