"""Hybrid Multi-Agent Coordinator managing system state, execution pipeline, and viva run logging."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Literal
from uuid import uuid4

from app.agents.message_bus import MessageBus
from app.agents.negotiation_agent import NegotiationAgent
from app.agents.resource_allocation_agent import ResourceAllocationAgent
from app.agents.risk_triage_agent import RiskTriageAgent
from app.config import (
    DISTRICT_POOLS_PATH,
    RUNS_LOG_PATH,
    get_gemini_api_key,
)
from app.models import (
    AllocationRecord,
    AssessedIncident,
    CentralReserveState,
    DistrictPoolState,
    NegotiationRound,
    PhaseTrace,
    ResourceBundle,
    SimulateRequest,
    SimulateResponse,
    SystemStateResponse,
    utc_now_iso,
)
from app.presets import PRESET_SCENARIOS


class HybridDisasterCoordinator:
    """Orchestrates Observe -> Think -> Act across the three cooperating agents."""

    def __init__(
        self,
        *,
        pools_path: Path = DISTRICT_POOLS_PATH,
        runs_log_path: Path = RUNS_LOG_PATH,
        llm_caller: Callable[[str], str] | None = None,
    ) -> None:
        self.pools_path = pools_path
        self.runs_log_path = runs_log_path
        self._llm_caller = llm_caller

        self.bus = MessageBus()
        self.policy: dict[str, Any] = {}
        self.districts: dict[str, DistrictPoolState] = {}
        self.central_reserve: CentralReserveState = CentralReserveState(
            name="DMC National Central Reserve",
            initial=ResourceBundle(),
            remaining=ResourceBundle(),
        )
        self.incidents: list[AssessedIncident] = []
        self.allocations: list[AllocationRecord] = []
        self.negotiations: list[NegotiationRound] = []
        self.mode: Literal["idle", "llm_gemini", "rule_fallback"] = "idle"
        self.fallback_reason: str | None = None
        self.last_run_id: str | None = None
        self.last_scenario_name: str | None = None
        self._run_seq: int = 0

        self._load_initial_pools()
        self._init_agents()

    def _load_initial_pools(self) -> None:
        raw = json.loads(self.pools_path.read_text(encoding="utf-8"))
        self.policy = raw.get("metadata", {}).get("negotiation_policy", {})

        self.districts = {}
        for name, cfg in raw["districts"].items():
            bundle = ResourceBundle(**cfg["resources"])
            self.districts[name] = DistrictPoolState(
                district=name,
                province=cfg["province"],
                sinhala_name=cfg["sinhala_name"],
                neighbors=list(cfg["neighbors"]),
                initial=bundle.model_copy(deep=True),
                remaining=bundle.model_copy(deep=True),
            )

        central_cfg = raw["central_reserve"]
        central_bundle = ResourceBundle(**central_cfg["resources"])
        self.central_reserve = CentralReserveState(
            name=central_cfg["name"],
            initial=central_bundle.model_copy(deep=True),
            remaining=central_bundle.model_copy(deep=True),
        )

    def _init_agents(self) -> None:
        self.triage_agent = RiskTriageAgent(self.bus, llm_caller=self._llm_caller)
        self.allocation_agent = ResourceAllocationAgent(self.bus)
        self.negotiation_agent = NegotiationAgent(self.bus, policy=self.policy)

    def reset(self, *, clear_history: bool = False) -> SystemStateResponse:
        """Restore initial district pools & central reserve and clear active logs."""
        self.bus.clear()
        self._load_initial_pools()
        self._init_agents()
        self.incidents = []
        self.allocations = []
        self.negotiations = []
        self.mode = "idle"
        self.fallback_reason = None
        self.last_run_id = None
        self.last_scenario_name = None
        self._run_seq = 0

        if clear_history:
            self._write_runs_log([])

        return self.get_state()

    def _read_runs_log(self) -> list[dict[str, Any]]:
        if not self.runs_log_path.exists():
            return []
        try:
            content = self.runs_log_path.read_text(encoding="utf-8").strip()
            if not content:
                return []
            data = json.loads(content)
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def _write_runs_log(self, entries: list[dict[str, Any]]) -> None:
        self.runs_log_path.parent.mkdir(parents=True, exist_ok=True)
        self.runs_log_path.write_text(
            json.dumps(entries, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def _append_run_log(self, entry: dict[str, Any]) -> None:
        entries = self._read_runs_log()
        entries.append(entry)
        # Keep the latest 100 runs so file stays readable for viva inspection
        self._write_runs_log(entries[-100:])

    def get_runs_history(self) -> list[dict[str, Any]]:
        return self._read_runs_log()

    def get_state(self) -> SystemStateResponse:
        return SystemStateResponse(
            districts={k: v.model_copy(deep=True) for k, v in self.districts.items()},
            central_reserve=self.central_reserve.model_copy(deep=True),
            incidents=[i.model_copy(deep=True) for i in self.incidents],
            allocations=[a.model_copy(deep=True) for a in self.allocations],
            negotiations=[n.model_copy(deep=True) for n in self.negotiations],
            message_bus=self.bus.get_messages(),
            mode=self.mode,
            fallback_reason=self.fallback_reason,
            llm_configured=bool(get_gemini_api_key()),
            last_run_id=self.last_run_id,
            last_scenario_name=self.last_scenario_name,
            runs_count=len(self._read_runs_log()),
            presets=PRESET_SCENARIOS,
        )

    def simulate(self, request: SimulateRequest) -> SimulateResponse:
        """Execute full Observe -> Think -> Act (Allocate + Negotiate) pipeline."""
        if not request.raw_alert and not request.incidents:
            raise ValueError("Provide either raw_alert text or a non-empty incidents list.")

        self._run_seq += 1
        run_id = f"RUN-{self._run_seq:03d}-{uuid4().hex[:6].upper()}"
        run_prefix = f"R{self._run_seq}I"
        scenario_name = request.scenario_name or (
            "Custom Raw Alert Simulation"
            if request.raw_alert
            else "Structured Multi-Incident Simulation"
        )
        phases: list[PhaseTrace] = []

        # 1. OBSERVE (RiskTriageAgent)
        observation = self.triage_agent.observe(
            raw_alert=request.raw_alert,
            structured_incidents=request.incidents,
            district_pools=self.districts,
        )
        phases.append(
            PhaseTrace(
                phase="OBSERVE",
                agent=self.triage_agent.AGENT_NAME,
                mode="sensor_ingest",
                summary=observation["summary"],
                details={
                    "input_type": observation["input_type"],
                    "district_pool_snapshot": observation["district_pool_snapshot"],
                },
            )
        )

        # 2. THINK (RiskTriageAgent: Gemini LLM or deterministic fallback)
        assessed_batch, triage_mode, fallback_reason = self.triage_agent.think(
            observation,
            use_llm=request.use_llm,
            run_prefix=run_prefix,
        )
        if not assessed_batch:
            raise ValueError("No valid disaster incidents could be parsed from the alert payload.")

        self.mode = triage_mode
        self.fallback_reason = fallback_reason
        phases.append(
            PhaseTrace(
                phase="THINK",
                agent=self.triage_agent.AGENT_NAME,
                mode=triage_mode,
                summary=(
                    f"Assessed {len(assessed_batch)} incident(s) using "
                    f"{'Gemini LLM' if triage_mode == 'llm_gemini' else 'Deterministic Rule Fallback'}."
                ),
                details={
                    "triage_mode": triage_mode,
                    "fallback_reason": fallback_reason,
                    "assessed_incidents": [
                        {
                            "incident_id": i.incident_id,
                            "location": i.location,
                            "district": i.district,
                            "disaster_type": i.disaster_type.value,
                            "risk_score": i.risk_score,
                            "priority_tier": i.priority_tier.value,
                            "reasoning_notes": i.reasoning_notes,
                        }
                        for i in assessed_batch
                    ],
                },
            )
        )

        # 3. ACT - DETERMINISTIC ALLOCATION (ResourceAllocationAgent)
        ranked_batch, batch_allocations = self.allocation_agent.allocate_local(
            assessed_batch,
            self.districts,
        )
        local_deficits_count = sum(
            1 for a in batch_allocations if a.initial_deficit.total_units() > 0
        )
        phases.append(
            PhaseTrace(
                phase="ACT_ALLOCATE",
                agent=self.allocation_agent.AGENT_NAME,
                mode="deterministic",
                summary=(
                    f"Ranked {len(ranked_batch)} incident(s) by risk_score descending and allocated "
                    f"from local district pools first ({local_deficits_count} incident(s) require negotiation)."
                ),
                details={
                    "ranking": [
                        {
                            "priority_rank": i.priority_rank,
                            "district_rank": i.district_rank,
                            "incident_id": i.incident_id,
                            "district": i.district,
                            "location": i.location,
                            "risk_score": i.risk_score,
                        }
                        for i in ranked_batch
                    ],
                    "initial_deficits": {
                        a.incident_id: a.initial_deficit.as_dict()
                        for a in batch_allocations
                    },
                },
            )
        )

        # 4. ACT - COOPERATION & NEGOTIATION (NegotiationAgent)
        starting_round_id = len(self.negotiations) + 1
        batch_rounds = self.negotiation_agent.negotiate(
            batch_allocations,
            self.districts,
            self.central_reserve,
            starting_round_id=starting_round_id,
        )
        granted_rounds = [r for r in batch_rounds if r.accepted_qty > 0]
        unmet_incidents = sum(1 for a in batch_allocations if a.final_deficit.total_units() > 0)
        phases.append(
            PhaseTrace(
                phase="ACT_NEGOTIATE",
                agent=self.negotiation_agent.AGENT_NAME,
                mode="cooperative_constrained",
                summary=(
                    f"Executed {len(batch_rounds)} negotiation round(s) ({len(granted_rounds)} transfer(s) accepted); "
                    f"{unmet_incidents} incident(s) have remaining unmet deficit."
                ),
                details={
                    "total_rounds": len(batch_rounds),
                    "accepted_transfers": len(granted_rounds),
                    "final_deficits": {
                        a.incident_id: a.final_deficit.as_dict()
                        for a in batch_allocations
                    },
                },
            )
        )

        # Update cumulative active state
        self.incidents.extend(ranked_batch)
        self.allocations.extend(batch_allocations)
        self.negotiations.extend(batch_rounds)
        self.last_run_id = run_id
        self.last_scenario_name = scenario_name

        timestamp = utc_now_iso()
        self._append_run_log(
            {
                "run_id": run_id,
                "timestamp": timestamp,
                "scenario_name": scenario_name,
                "mode": triage_mode,
                "fallback_reason": fallback_reason,
                "input": {
                    "raw_alert": request.raw_alert,
                    "incidents_count": len(ranked_batch),
                    "use_llm": request.use_llm,
                },
                "incidents": [i.model_dump() for i in ranked_batch],
                "allocations": [a.model_dump() for a in batch_allocations],
                "negotiations": [r.model_dump() for r in batch_rounds],
                "district_remaining": {
                    k: v.remaining.as_dict() for k, v in self.districts.items()
                },
                "central_reserve_remaining": self.central_reserve.remaining.as_dict(),
            }
        )

        return SimulateResponse(
            run_id=run_id,
            timestamp=timestamp,
            scenario_name=scenario_name,
            mode=triage_mode,
            fallback_reason=fallback_reason,
            phases=phases,
            state=self.get_state(),
        )
