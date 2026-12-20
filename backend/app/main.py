"""FastAPI application entrypoint for the Hybrid Multi-Agent Disaster Response System."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.coordinator import HybridDisasterCoordinator
from app.models import SimulateRequest, SimulateResponse, SystemStateResponse

app = FastAPI(
    title="OUSL EEI6320/EES6320 — Intelligent Disaster Response & Emergency Coordination System",
    description=(
        "Hybrid Multi-Agent prototype (RiskTriageAgent, ResourceAllocationAgent, NegotiationAgent + MessageBus) "
        "for Sri Lankan district-level disaster coordination."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4200",
        "http://127.0.0.1:4200",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

coordinator = HybridDisasterCoordinator()


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "hybrid-disaster-response-coordinator",
        "mode": coordinator.mode,
    }


@app.get("/api/state", response_model=SystemStateResponse)
def get_state() -> SystemStateResponse:
    return coordinator.get_state()


@app.post("/api/incidents/simulate", response_model=SimulateResponse)
def simulate_incidents(payload: SimulateRequest) -> SimulateResponse:
    try:
        return coordinator.simulate(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/reset", response_model=SystemStateResponse)
def reset_system(
    clear_history: bool = Query(
        default=False,
        description="Set true to also clear persisted data/runs_log.json viva history.",
    ),
) -> SystemStateResponse:
    return coordinator.reset(clear_history=clear_history)


@app.get("/api/runs")
def get_runs_history() -> dict[str, Any]:
    runs = coordinator.get_runs_history()
    return {"count": len(runs), "runs": runs}
