"""ResourceAllocationAgent (Act - Deterministic): Priority ranking and strict local-first allocation."""

from __future__ import annotations

import math

from app.agents.message_bus import MessageBus
from app.config import RESOURCE_TYPES
from app.models import (
    AllocationRecord,
    AssessedIncident,
    DisasterType,
    DistrictPoolState,
    EventType,
    ResourceBundle,
)


def compute_resource_demand(incident: AssessedIncident) -> ResourceBundle:
    """Deterministic resource demand calculation based on disaster type, displaced count, and risk."""
    if incident.requested_override is not None:
        return incident.requested_override.model_copy(deep=True)

    displaced = max(0, incident.displaced_count)
    injured = max(0, incident.injured_count)
    risk = incident.risk_score
    dtype = incident.disaster_type

    if dtype in (DisasterType.FLOOD, DisasterType.FLASH_FLOOD, DisasterType.TSUNAMI):
        boats = max(2, math.ceil(displaced / 65)) + (2 if risk >= 80 else 0)
    elif dtype == DisasterType.CYCLONE:
        boats = max(1, math.ceil(displaced / 120))
    else:
        boats = 0

    ambulances = max(
        1,
        math.ceil(displaced / 90)
        + (math.ceil(injured / 6) if injured > 0 else 0)
        + (2 if dtype == DisasterType.LANDSLIDE else 0)
        + (1 if risk >= 80 else 0),
    )

    if risk >= 85 or (dtype == DisasterType.LANDSLIDE and incident.delay_hours >= 4.0) or displaced >= 500:
        helicopters = 2
    elif risk >= 65 or incident.delay_hours >= 3.0 or dtype in (DisasterType.LANDSLIDE, DisasterType.FLASH_FLOOD):
        helicopters = 1
    else:
        helicopters = 0

    shelters = max(1, math.ceil(displaced / 90))
    relief_packs = max(30, math.ceil((displaced * 1.25) / 10) * 10)

    return ResourceBundle(
        boats=boats,
        ambulances=ambulances,
        helicopters=helicopters,
        shelters=shelters,
        relief_packs=relief_packs,
    )


class ResourceAllocationAgent:
    """Agent 2 (Act - Deterministic): Ranks incidents and allocates strictly from local district pool first."""

    AGENT_NAME = "ResourceAllocationAgent"

    def __init__(self, message_bus: MessageBus) -> None:
        self.bus = message_bus

    def rank_incidents(self, incidents: list[AssessedIncident]) -> list[AssessedIncident]:
        """Rank incidents by risk_score descending (deterministic tie-breakers) globally and per district."""
        ranked = sorted(
            incidents,
            key=lambda inc: (
                -inc.risk_score,
                -inc.displaced_count,
                -inc.delay_hours,
                inc.incident_id,
            ),
        )
        district_counts: dict[str, int] = {}
        for global_rank, inc in enumerate(ranked, start=1):
            inc.priority_rank = global_rank
            district_counts[inc.district] = district_counts.get(inc.district, 0) + 1
            inc.district_rank = district_counts[inc.district]
        return ranked

    def allocate_local(
        self,
        incidents: list[AssessedIncident],
        districts: dict[str, DistrictPoolState],
    ) -> tuple[list[AssessedIncident], list[AllocationRecord]]:
        """Allocate strictly from each incident's target district pool first without allowing negative stock."""
        ranked_incidents = self.rank_incidents(incidents)
        allocations: list[AllocationRecord] = []

        for inc in ranked_incidents:
            pool = districts[inc.district]
            requested = compute_resource_demand(inc)
            allocated_local = ResourceBundle()
            deficit = ResourceBundle()

            for res in RESOURCE_TYPES:
                req_qty = requested.get(res)
                avail_qty = pool.remaining.get(res)
                granted = min(req_qty, avail_qty)
                shortfall = req_qty - granted

                pool.remaining.set_value(res, avail_qty - granted)
                pool.allocated_local.set_value(res, pool.allocated_local.get(res) + granted)

                allocated_local.set_value(res, granted)
                deficit.set_value(res, shortfall)

            req_total = requested.total_units()
            alloc_total = allocated_local.total_units()
            fulfillment = round((alloc_total / req_total) * 100.0, 1) if req_total > 0 else 100.0

            record = AllocationRecord(
                incident_id=inc.incident_id,
                location=inc.location,
                district=inc.district,
                disaster_type=inc.disaster_type,
                risk_score=inc.risk_score,
                priority_tier=inc.priority_tier,
                priority_rank=inc.priority_rank,
                district_rank=inc.district_rank,
                requested=requested,
                allocated_local=allocated_local,
                allocated_negotiated=ResourceBundle(),
                allocated_total=allocated_local.model_copy(deep=True),
                initial_deficit=deficit.model_copy(deep=True),
                final_deficit=deficit.model_copy(deep=True),
                fulfillment_pct=fulfillment,
                negotiation_sources=[],
            )
            allocations.append(record)

            has_deficit = deficit.total_units() > 0
            recipient = "NegotiationAgent" if has_deficit else "HybridCoordinator"
            self.bus.publish(
                EventType.ALLOCATION_PROPOSED,
                sender=self.AGENT_NAME,
                recipient=recipient,
                incident_id=inc.incident_id,
                district=inc.district,
                summary=(
                    f"Rank #{inc.priority_rank} ({inc.district} #{inc.district_rank}) {inc.location}: "
                    f"local allocation {fulfillment:.1f}% fulfilled; "
                    + (
                        f"deficit detected ({deficit.as_dict()}) -> escalating to NegotiationAgent."
                        if has_deficit
                        else "100% covered locally."
                    )
                ),
                payload={
                    "priority_rank": inc.priority_rank,
                    "district_rank": inc.district_rank,
                    "requested": requested.as_dict(),
                    "allocated_local": allocated_local.as_dict(),
                    "initial_deficit": deficit.as_dict(),
                    "district_remaining_after_local": pool.remaining.as_dict(),
                },
            )

        return ranked_incidents, allocations
