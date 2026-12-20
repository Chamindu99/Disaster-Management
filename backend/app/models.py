"""Pydantic v2 domain models for the Hybrid Multi-Agent Disaster Response System."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EventType(str, Enum):
    ALERT_RECEIVED = "ALERT_RECEIVED"
    RISK_ASSESSED = "RISK_ASSESSED"
    ALLOCATION_PROPOSED = "ALLOCATION_PROPOSED"
    NEGOTIATION_REQUEST = "NEGOTIATION_REQUEST"
    ALLOCATION_FINALIZED = "ALLOCATION_FINALIZED"
    FALLBACK_USED = "FALLBACK_USED"


class PriorityTier(str, Enum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class DisasterType(str, Enum):
    FLOOD = "flood"
    FLASH_FLOOD = "flash_flood"
    LANDSLIDE = "landslide"
    CYCLONE = "cyclone"
    TSUNAMI = "tsunami"
    COASTAL_EROSION = "coastal_erosion"
    DROUGHT = "drought"
    OTHER = "other"


class ResourceBundle(BaseModel):
    boats: int = Field(default=0, ge=0)
    ambulances: int = Field(default=0, ge=0)
    helicopters: int = Field(default=0, ge=0)
    shelters: int = Field(default=0, ge=0)
    relief_packs: int = Field(default=0, ge=0)

    def get(self, key: str) -> int:
        return int(getattr(self, key))

    def set_value(self, key: str, value: int) -> None:
        if value < 0:
            raise ValueError(f"Negative stock prohibited for {key}: {value}")
        setattr(self, key, int(value))

    def total_units(self) -> int:
        return (
            self.boats
            + self.ambulances
            + self.helicopters
            + self.shelters
            + self.relief_packs
        )

    def as_dict(self) -> dict[str, int]:
        return {
            "boats": self.boats,
            "ambulances": self.ambulances,
            "helicopters": self.helicopters,
            "shelters": self.shelters,
            "relief_packs": self.relief_packs,
        }


class DistrictPoolState(BaseModel):
    district: str
    province: str
    sinhala_name: str
    neighbors: list[str]
    initial: ResourceBundle
    remaining: ResourceBundle
    allocated_local: ResourceBundle = Field(default_factory=ResourceBundle)
    lent_out: ResourceBundle = Field(default_factory=ResourceBundle)
    borrowed_in: ResourceBundle = Field(default_factory=ResourceBundle)


class CentralReserveState(BaseModel):
    name: str
    initial: ResourceBundle
    remaining: ResourceBundle
    dispatched: ResourceBundle = Field(default_factory=ResourceBundle)


class StructuredIncidentInput(BaseModel):
    location: str = Field(..., min_length=1)
    district: str = Field(..., min_length=1)
    disaster_type: str = Field(default="flood")
    displaced_count: int = Field(default=100, ge=0)
    delay_hours: float = Field(default=1.0, ge=0.0)
    injured_count: int = Field(default=0, ge=0)
    trapped_or_isolated: bool = Field(default=False)
    description: str = Field(default="")
    language: str = Field(default="en")
    requested_resources: ResourceBundle | None = Field(default=None)

    @field_validator("district")
    @classmethod
    def normalize_district(cls, value: str) -> str:
        return value.strip()


class SimulateRequest(BaseModel):
    raw_alert: str | None = Field(default=None)
    incidents: list[StructuredIncidentInput] | None = Field(default=None)
    use_llm: bool = Field(default=True)
    scenario_name: str | None = Field(default=None)


class LLMIncidentExtraction(BaseModel):
    """Strict schema validated against Gemini JSON output."""

    location: str = Field(..., min_length=1)
    district: str = Field(..., min_length=1)
    disaster_type: DisasterType
    displaced_count: int = Field(..., ge=0, le=500000)
    delay_hours: float = Field(..., ge=0.0, le=240.0)
    injured_count: int = Field(default=0, ge=0, le=50000)
    trapped_or_isolated: bool = Field(default=False)
    risk_score: int = Field(..., ge=0, le=100)
    priority_tier: PriorityTier
    language: str = Field(default="en")
    reasoning_notes: str = Field(..., min_length=5)


class LLMTriageResponse(BaseModel):
    incidents: list[LLMIncidentExtraction] = Field(..., min_length=1)


class ScoreBreakdown(BaseModel):
    disaster_type_weight: int
    displaced_weight: int
    delay_weight: int
    severity_bonus: int = 0
    total_score: int


class AssessedIncident(BaseModel):
    incident_id: str
    location: str
    district: str
    disaster_type: DisasterType
    displaced_count: int
    delay_hours: float
    injured_count: int = 0
    trapped_or_isolated: bool = False
    language: str = "en"
    raw_excerpt: str = ""
    risk_score: int = Field(..., ge=0, le=100)
    priority_tier: PriorityTier
    priority_rank: int = 0
    district_rank: int = 0
    reasoning_notes: str
    score_breakdown: ScoreBreakdown | None = None
    triage_mode: Literal["llm_gemini", "rule_fallback"] = "rule_fallback"
    requested_override: ResourceBundle | None = None


class AllocationRecord(BaseModel):
    incident_id: str
    location: str
    district: str
    disaster_type: DisasterType
    risk_score: int
    priority_tier: PriorityTier
    priority_rank: int
    district_rank: int
    requested: ResourceBundle
    allocated_local: ResourceBundle
    allocated_negotiated: ResourceBundle = Field(default_factory=ResourceBundle)
    allocated_total: ResourceBundle
    initial_deficit: ResourceBundle
    final_deficit: ResourceBundle
    fulfillment_pct: float
    negotiation_sources: list[str] = Field(default_factory=list)


class NegotiationRound(BaseModel):
    round_id: int
    timestamp: str = Field(default_factory=utc_now_iso)
    incident_id: str
    location: str
    requesting_district: str
    donor_source: str
    donor_tier: Literal["neighbor_district", "secondary_district", "central_reserve"]
    resource_type: str
    requested_qty: int
    donor_available_before: int
    donor_reserve_floor: int
    offered_qty: int
    accepted_qty: int
    donor_remaining_after: int
    status: Literal[
        "GRANTED",
        "PARTIAL",
        "DECLINED_RESERVE_PROTECTED",
        "DECLINED_NO_STOCK",
    ]
    reason: str


class AgentMessage(BaseModel):
    id: int
    timestamp: str = Field(default_factory=utc_now_iso)
    event_type: EventType
    sender: str
    recipient: str
    incident_id: str | None = None
    district: str | None = None
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)


class PhaseTrace(BaseModel):
    phase: Literal["OBSERVE", "THINK", "ACT_ALLOCATE", "ACT_NEGOTIATE"]
    agent: str
    mode: str
    timestamp: str = Field(default_factory=utc_now_iso)
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class PresetScenario(BaseModel):
    id: str
    title: str
    subtitle: str
    language_tag: str
    highlights: list[str]
    raw_alert: str | None = None
    incidents: list[StructuredIncidentInput] | None = None


class SystemStateResponse(BaseModel):
    districts: dict[str, DistrictPoolState]
    central_reserve: CentralReserveState
    incidents: list[AssessedIncident]
    allocations: list[AllocationRecord]
    negotiations: list[NegotiationRound]
    message_bus: list[AgentMessage]
    mode: Literal["idle", "llm_gemini", "rule_fallback"]
    fallback_reason: str | None = None
    llm_configured: bool
    last_run_id: str | None = None
    last_scenario_name: str | None = None
    runs_count: int = 0
    presets: list[PresetScenario] = Field(default_factory=list)


class SimulateResponse(BaseModel):
    run_id: str
    timestamp: str
    scenario_name: str
    mode: Literal["llm_gemini", "rule_fallback"]
    fallback_reason: str | None = None
    phases: list[PhaseTrace]
    state: SystemStateResponse
