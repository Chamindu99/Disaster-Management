"""Pytest suite verifying deterministic pool math, zero negative balances, same-district priority,
negotiation constraints, LLM fallback behavior, and FastAPI endpoints."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import DISTRICT_POOLS_PATH, RESOURCE_TYPES
from app.coordinator import HybridDisasterCoordinator
from app.main import app, coordinator as app_coordinator
from app.models import (
    EventType,
    ResourceBundle,
    SimulateRequest,
    StructuredIncidentInput,
)


def make_coordinator(tmp_path: Path, llm_caller=None) -> HybridDisasterCoordinator:
    return HybridDisasterCoordinator(
        pools_path=DISTRICT_POOLS_PATH,
        runs_log_path=tmp_path / "runs_log.json",
        llm_caller=llm_caller,
    )


def test_deterministic_pool_math_and_conservation(tmp_path: Path) -> None:
    """Verify exact arithmetic: initial == remaining + allocated_local + lent_out for every district,
    and requested == allocated_local + allocated_negotiated + final_deficit for every incident."""
    coord = make_coordinator(tmp_path)
    req = SimulateRequest(
        scenario_name="Exact Math Verification",
        use_llm=False,
        incidents=[
            StructuredIncidentInput(
                location="Kalutara North",
                district="Kalutara",
                disaster_type="flash_flood",
                displaced_count=300,
                delay_hours=4.0,
                requested_resources=ResourceBundle(
                    boats=10, ambulances=5, helicopters=2, shelters=4, relief_packs=500
                ),
            )
        ],
    )
    res = coord.simulate(req)
    state = res.state
    assert len(state.allocations) == 1
    alloc = state.allocations[0]

    # Kalutara starts with: boats=6, ambulances=7, helicopters=1, shelters=6, relief_packs=450
    assert alloc.allocated_local.boats == 6
    assert alloc.initial_deficit.boats == 4
    assert alloc.allocated_local.ambulances == 5
    assert alloc.initial_deficit.ambulances == 0
    assert alloc.allocated_local.helicopters == 1
    assert alloc.initial_deficit.helicopters == 1
    assert alloc.allocated_local.shelters == 4
    assert alloc.initial_deficit.shelters == 0
    assert alloc.allocated_local.relief_packs == 450
    assert alloc.initial_deficit.relief_packs == 50

    # Conservation law per incident
    for r in RESOURCE_TYPES:
        assert (
            alloc.allocated_local.get(r)
            + alloc.allocated_negotiated.get(r)
            + alloc.final_deficit.get(r)
            == alloc.requested.get(r)
        )
        assert alloc.allocated_total.get(r) == (
            alloc.allocated_local.get(r) + alloc.allocated_negotiated.get(r)
        )

    # Conservation law per district pool
    for d_name, pool in state.districts.items():
        for r in RESOURCE_TYPES:
            assert (
                pool.remaining.get(r) + pool.allocated_local.get(r) + pool.lent_out.get(r)
                == pool.initial.get(r)
            ), f"Conservation mismatch in {d_name}.{r}"

    # Conservation law for central reserve
    for r in RESOURCE_TYPES:
        assert (
            state.central_reserve.remaining.get(r) + state.central_reserve.dispatched.get(r)
            == state.central_reserve.initial.get(r)
        )


def test_zero_negative_balances_under_extreme_demand(tmp_path: Path) -> None:
    """Even when demand vastly exceeds total national stock, no pool ever goes below zero."""
    coord = make_coordinator(tmp_path)
    req = SimulateRequest(
        scenario_name="Extreme National Exhaustion",
        use_llm=False,
        incidents=[
            StructuredIncidentInput(
                location=f"Extreme Zone {idx}",
                district=district,
                disaster_type="tsunami",
                displaced_count=5000,
                delay_hours=10.0,
                injured_count=200,
                trapped_or_isolated=True,
                requested_resources=ResourceBundle(
                    boats=100, ambulances=100, helicopters=25, shelters=80, relief_packs=10000
                ),
            )
            for idx, district in enumerate(
                ["Kalutara", "Colombo", "Gampaha", "Ratnapura", "Galle", "Kandy"], start=1
            )
        ],
    )
    res = coord.simulate(req)
    state = res.state

    for d_name, pool in state.districts.items():
        for r in RESOURCE_TYPES:
            assert pool.remaining.get(r) >= 0, f"Negative balance in {d_name}.{r}"

    for r in RESOURCE_TYPES:
        assert state.central_reserve.remaining.get(r) >= 0, f"Negative central balance in {r}"

    # Unmet deficits must be accurately recorded (> 0)
    total_final_deficit = sum(a.final_deficit.total_units() for a in state.allocations)
    assert total_final_deficit > 0


def test_same_district_priority_ordering_kalutara(tmp_path: Path) -> None:
    """When two incidents occur inside Kalutara, the higher risk_score incident MUST get local
    pool priority first, regardless of input order."""
    coord = make_coordinator(tmp_path)
    # Intentionally place LOWER risk incident FIRST in input list
    low_risk_inc = StructuredIncidentInput(
        location="Kalutara Low-Risk Flood",
        district="Kalutara",
        disaster_type="flood",
        displaced_count=120,
        delay_hours=1.0,
        injured_count=0,
        trapped_or_isolated=False,
        requested_resources=ResourceBundle(
            boats=5, ambulances=5, helicopters=1, shelters=4, relief_packs=300
        ),
    )
    high_risk_inc = StructuredIncidentInput(
        location="Bulathsinhala Critical Landslide",
        district="Kalutara",
        disaster_type="landslide",
        displaced_count=400,
        delay_hours=6.0,
        injured_count=20,
        trapped_or_isolated=True,
        requested_resources=ResourceBundle(
            boats=4, ambulances=6, helicopters=1, shelters=5, relief_packs=400
        ),
    )

    res = coord.simulate(
        SimulateRequest(
            scenario_name="Same-District Priority Check",
            use_llm=False,
            incidents=[low_risk_inc, high_risk_inc],
        )
    )
    allocs = res.state.allocations
    assert len(allocs) == 2

    # First ranked allocation MUST be Bulathsinhala Critical Landslide
    assert allocs[0].location == "Bulathsinhala Critical Landslide"
    assert allocs[0].priority_rank == 1
    assert allocs[0].district_rank == 1
    assert allocs[0].risk_score > allocs[1].risk_score

    # Second ranked allocation is Kalutara Low-Risk Flood
    assert allocs[1].location == "Kalutara Low-Risk Flood"
    assert allocs[1].priority_rank == 2
    assert allocs[1].district_rank == 2

    # Kalutara starts with 1 helicopter, 7 ambulances, 6 boats, 6 shelters, 450 relief_packs.
    # Rank #1 (Bulathsinhala) must receive the 1 local helicopter and 6 local ambulances first!
    assert allocs[0].allocated_local.helicopters == 1
    assert allocs[0].allocated_local.ambulances == 6
    assert allocs[0].allocated_local.boats == 4
    assert allocs[0].allocated_local.relief_packs == 400

    # Rank #2 only gets Kalutara's leftover local stock (0 helicopters, 1 ambulance, 2 boats, 50 packs)
    assert allocs[1].allocated_local.helicopters == 0
    assert allocs[1].allocated_local.ambulances == 1
    assert allocs[1].allocated_local.boats == 2
    assert allocs[1].allocated_local.relief_packs == 50

    # And NegotiationAgent should step in to borrow the deficits for Rank #2
    assert allocs[1].allocated_negotiated.total_units() > 0
    assert len(res.state.negotiations) > 0


def test_llm_fallback_when_key_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """When GEMINI_API_KEY is unset, RiskTriageAgent seamlessly switches to rule_fallback."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    coord = make_coordinator(tmp_path)

    res = coord.simulate(
        SimulateRequest(
            raw_alert="රත්නපුර පැල්මඩුල්ල නායයෑම: පුද්ගලයින් 350 ක් අවතැන්, පැය 5 ප්‍රමාදයි, තුවාලකරුවන් 10.",
            use_llm=True,
        )
    )
    assert res.mode == "rule_fallback"
    assert res.fallback_reason is not None
    assert "GEMINI_API_KEY" in res.fallback_reason
    assert len(res.state.incidents) == 1
    inc = res.state.incidents[0]
    assert inc.district == "Ratnapura"
    assert inc.disaster_type.value == "landslide"
    assert inc.displaced_count == 350
    assert inc.delay_hours == 5.0
    assert inc.injured_count == 10

    event_types = [m.event_type for m in res.state.message_bus]
    assert EventType.ALERT_RECEIVED in event_types
    assert EventType.FALLBACK_USED in event_types
    assert EventType.RISK_ASSESSED in event_types
    assert EventType.ALLOCATION_PROPOSED in event_types
    assert EventType.ALLOCATION_FINALIZED in event_types


def test_llm_fallback_on_invalid_json_and_api_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When Gemini returns malformed JSON or raises an error, strict validation triggers rule_fallback."""
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")

    # 1) Malformed JSON
    coord_bad_json = make_coordinator(tmp_path, llm_caller=lambda _prompt: "{not valid json!!")
    res_bad = coord_bad_json.simulate(
        SimulateRequest(
            raw_alert="Severe flash flood in Kolonnawa Colombo affecting 400 residents, 3 hours delay.",
            use_llm=True,
        )
    )
    assert res_bad.mode == "rule_fallback"
    assert res_bad.fallback_reason is not None
    assert any(m.event_type == EventType.FALLBACK_USED for m in res_bad.state.message_bus)

    # 2) Schema violation (risk_score > 100)
    bad_schema = json.dumps(
        {
            "incidents": [
                {
                    "location": "Kolonnawa",
                    "district": "Colombo",
                    "disaster_type": "flood",
                    "displaced_count": 400,
                    "delay_hours": 3.0,
                    "risk_score": 150,  # invalid (> 100)
                    "priority_tier": "CRITICAL",
                    "reasoning_notes": "Invalid score test",
                }
            ]
        }
    )
    coord_bad_schema = make_coordinator(tmp_path, llm_caller=lambda _prompt: bad_schema)
    res_schema = coord_bad_schema.simulate(
        SimulateRequest(
            raw_alert="Flood in Colombo affecting 400 residents.",
            use_llm=True,
        )
    )
    assert res_schema.mode == "rule_fallback"

    # 3) Valid LLM JSON succeeds with mode="llm_gemini"
    valid_json = json.dumps(
        {
            "incidents": [
                {
                    "location": "Bulathsinhala",
                    "district": "Kalutara",
                    "disaster_type": "landslide",
                    "displaced_count": 320,
                    "delay_hours": 4.5,
                    "injured_count": 12,
                    "trapped_or_isolated": True,
                    "risk_score": 88,
                    "priority_tier": "CRITICAL",
                    "language": "en",
                    "reasoning_notes": "Severe slope failure isolating 320 civilians with casualties.",
                }
            ]
        }
    )
    coord_ok = make_coordinator(tmp_path, llm_caller=lambda _prompt: valid_json)
    res_ok = coord_ok.simulate(
        SimulateRequest(
            raw_alert="Bulathsinhala landslide in Kalutara.",
            use_llm=True,
        )
    )
    assert res_ok.mode == "llm_gemini"
    assert res_ok.fallback_reason is None
    assert res_ok.state.incidents[0].risk_score == 88
    assert res_ok.state.incidents[0].triage_mode == "llm_gemini"


def test_negotiation_respects_donor_reserve_floor_and_uses_central_fallback(
    tmp_path: Path,
) -> None:
    """Donors never drop below their mandatory safety reserve; excess deficits fall back to DMC Central."""
    coord = make_coordinator(tmp_path)
    req = SimulateRequest(
        scenario_name="Helicopter Deficit Central Fallback",
        use_llm=False,
        incidents=[
            StructuredIncidentInput(
                location="Bulathsinhala Ridge",
                district="Kalutara",
                disaster_type="landslide",
                displaced_count=300,
                delay_hours=5.0,
                requested_resources=ResourceBundle(
                    boats=0, ambulances=0, helicopters=9, shelters=0, relief_packs=0
                ),
            )
        ],
    )
    res = coord.simulate(req)
    alloc = res.state.allocations[0]

    # Kalutara has 1 heli locally -> 8 deficit.
    # Neighbors (Colombo: 3 initial, floor ceil(0.75)=1 -> lend 2; Ratnapura: 1, floor 1 -> lend 0;
    # Galle: 1, floor 1 -> lend 0). Secondary (Kandy: 2, floor 1 -> lend 1; Gampaha: 1, floor 1 -> lend 0).
    # Central Reserve has 4 -> dispatches 4!
    assert alloc.allocated_local.helicopters == 1
    assert "DMC Central Reserve" in alloc.negotiation_sources
    assert res.state.central_reserve.dispatched.helicopters > 0

    # Verify reserve-protected declines were explicitly logged
    statuses = {r.status for r in res.state.negotiations}
    assert "DECLINED_RESERVE_PROTECTED" in statuses
    assert any(r.donor_tier == "central_reserve" for r in res.state.negotiations)


def test_fastapi_endpoints_and_runs_log_persistence(tmp_path: Path) -> None:
    """End-to-end API contract check for /api/state, /api/incidents/simulate, /api/reset."""
    app_coordinator.runs_log_path = tmp_path / "api_runs_log.json"
    app_coordinator.reset(clear_history=True)

    client = TestClient(app)

    # 1. GET /api/state
    r_state = client.get("/api/state")
    assert r_state.status_code == 200
    body = r_state.json()
    assert set(body["districts"].keys()) == {
        "Colombo",
        "Kalutara",
        "Gampaha",
        "Ratnapura",
        "Galle",
        "Kandy",
    }
    assert body["mode"] == "idle"
    assert len(body["presets"]) >= 3

    # 2. POST /api/incidents/simulate
    r_sim = client.post(
        "/api/incidents/simulate",
        json={
            "raw_alert": "Flash flood in Kalutara North affecting 450 residents, 4 hours delay.\nLandslide in Bulathsinhala Kalutara 300 displaced, 5 hours delay, 15 injured.",
            "use_llm": False,
            "scenario_name": "API Viva Demo",
        },
    )
    assert r_sim.status_code == 200
    sim_data = r_sim.json()
    assert sim_data["mode"] == "rule_fallback"
    assert len(sim_data["phases"]) == 4
    assert len(sim_data["state"]["incidents"]) == 2
    assert sim_data["state"]["runs_count"] == 1

    # Verify persisted runs_log.json
    saved_runs = json.loads((tmp_path / "api_runs_log.json").read_text(encoding="utf-8"))
    assert len(saved_runs) == 1
    assert saved_runs[0]["scenario_name"] == "API Viva Demo"

    # 3. POST /api/reset restores initial pools and clears active logs
    r_reset = client.post("/api/reset")
    assert r_reset.status_code == 200
    reset_body = r_reset.json()
    assert reset_body["mode"] == "idle"
    assert reset_body["incidents"] == []
    assert reset_body["allocations"] == []
    assert reset_body["negotiations"] == []
    assert reset_body["message_bus"] == []
    assert (
        reset_body["districts"]["Kalutara"]["remaining"]
        == reset_body["districts"]["Kalutara"]["initial"]
    )
