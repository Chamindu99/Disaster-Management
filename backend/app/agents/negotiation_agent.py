"""NegotiationAgent (Act - Cooperation & Fallback): Multi-round inter-district & central borrowing."""

from __future__ import annotations

import math
from typing import Any

from app.agents.message_bus import MessageBus
from app.config import RESOURCE_TYPES
from app.models import (
    AllocationRecord,
    CentralReserveState,
    DistrictPoolState,
    EventType,
    NegotiationRound,
)


class NegotiationAgent:
    """Agent 3 (Act - Cooperation): Resolves local deficits via neighbor surplus and central fallback."""

    AGENT_NAME = "NegotiationAgent"

    def __init__(
        self,
        message_bus: MessageBus,
        policy: dict[str, Any] | None = None,
    ) -> None:
        self.bus = message_bus
        self.policy = policy or {}
        self.idle_reserve_ratio: float = float(
            self.policy.get("donor_reserve_ratio_idle", 0.25)
        )
        self.active_reserve_ratio: float = float(
            self.policy.get("donor_reserve_ratio_active_incident", 0.60)
        )
        self.min_retained_units: dict[str, int] = dict(
            self.policy.get(
                "minimum_retained_units",
                {
                    "boats": 1,
                    "ambulances": 1,
                    "helicopters": 0,
                    "shelters": 1,
                    "relief_packs": 50,
                },
            )
        )

    def _compute_reserve_floor(
        self,
        donor_pool: DistrictPoolState,
        resource: str,
        active_districts: set[str],
    ) -> int:
        initial_qty = donor_pool.initial.get(resource)
        ratio = (
            self.active_reserve_ratio
            if donor_pool.district in active_districts
            else self.idle_reserve_ratio
        )
        ratio_floor = math.ceil(initial_qty * ratio)
        min_floor = int(self.min_retained_units.get(resource, 0))
        return min(initial_qty, max(ratio_floor, min_floor))

    def negotiate(
        self,
        allocations: list[AllocationRecord],
        districts: dict[str, DistrictPoolState],
        central_reserve: CentralReserveState,
        starting_round_id: int = 1,
    ) -> list[NegotiationRound]:
        """Run explicit multi-round borrowing for every incident with deficit > 0 in priority order."""
        rounds: list[NegotiationRound] = []
        round_counter = starting_round_id
        active_districts = {alloc.district for alloc in allocations}

        # Process strictly in priority_rank ascending order
        ordered_allocations = sorted(allocations, key=lambda a: a.priority_rank)

        for alloc in ordered_allocations:
            req_district = alloc.district
            req_pool = districts[req_district]
            neighbors = [n for n in req_pool.neighbors if n in districts and n != req_district]
            secondary = [
                d
                for d in districts
                if d != req_district and d not in neighbors
            ]
            sources_used: set[str] = set(alloc.negotiation_sources)

            for res in RESOURCE_TYPES:
                deficit = alloc.final_deficit.get(res)
                if deficit <= 0:
                    continue

                # Tier 1: Neighboring districts sorted by lendable surplus descending
                neighbor_candidates = sorted(
                    neighbors,
                    key=lambda d: max(
                        0,
                        districts[d].remaining.get(res)
                        - self._compute_reserve_floor(districts[d], res, active_districts),
                    ),
                    reverse=True,
                )

                for donor_name in neighbor_candidates:
                    if deficit <= 0:
                        break
                    donor_pool = districts[donor_name]
                    avail = donor_pool.remaining.get(res)
                    floor = self._compute_reserve_floor(donor_pool, res, active_districts)
                    lendable = max(0, avail - floor)

                    if avail == 0:
                        round_rec = NegotiationRound(
                            round_id=round_counter,
                            incident_id=alloc.incident_id,
                            location=alloc.location,
                            requesting_district=req_district,
                            donor_source=donor_name,
                            donor_tier="neighbor_district",
                            resource_type=res,
                            requested_qty=deficit,
                            donor_available_before=0,
                            donor_reserve_floor=floor,
                            offered_qty=0,
                            accepted_qty=0,
                            donor_remaining_after=0,
                            status="DECLINED_NO_STOCK",
                            reason=f"Neighbor {donor_name} has 0 {res} remaining.",
                        )
                        round_counter += 1
                        rounds.append(round_rec)
                        self._publish_round(round_rec)
                        continue

                    if lendable == 0:
                        round_rec = NegotiationRound(
                            round_id=round_counter,
                            incident_id=alloc.incident_id,
                            location=alloc.location,
                            requesting_district=req_district,
                            donor_source=donor_name,
                            donor_tier="neighbor_district",
                            resource_type=res,
                            requested_qty=deficit,
                            donor_available_before=avail,
                            donor_reserve_floor=floor,
                            offered_qty=0,
                            accepted_qty=0,
                            donor_remaining_after=avail,
                            status="DECLINED_RESERVE_PROTECTED",
                            reason=(
                                f"Neighbor {donor_name} declined to protect mandatory safety reserve "
                                f"(available={avail} <= reserve_floor={floor})."
                            ),
                        )
                        round_counter += 1
                        rounds.append(round_rec)
                        self._publish_round(round_rec)
                        continue

                    transfer = min(deficit, lendable)
                    new_avail = avail - transfer
                    donor_pool.remaining.set_value(res, new_avail)
                    donor_pool.lent_out.set_value(res, donor_pool.lent_out.get(res) + transfer)
                    req_pool.borrowed_in.set_value(res, req_pool.borrowed_in.get(res) + transfer)

                    alloc.allocated_negotiated.set_value(
                        res, alloc.allocated_negotiated.get(res) + transfer
                    )
                    alloc.allocated_total.set_value(
                        res, alloc.allocated_total.get(res) + transfer
                    )
                    status = "GRANTED" if transfer == deficit else "PARTIAL"
                    req_qty_before = deficit
                    deficit -= transfer
                    alloc.final_deficit.set_value(res, deficit)
                    sources_used.add(f"{donor_name} (Neighbor)")

                    round_rec = NegotiationRound(
                        round_id=round_counter,
                        incident_id=alloc.incident_id,
                        location=alloc.location,
                        requesting_district=req_district,
                        donor_source=donor_name,
                        donor_tier="neighbor_district",
                        resource_type=res,
                        requested_qty=req_qty_before,
                        donor_available_before=avail,
                        donor_reserve_floor=floor,
                        offered_qty=lendable,
                        accepted_qty=transfer,
                        donor_remaining_after=new_avail,
                        status=status,
                        reason=(
                            f"Neighbor {donor_name} lent {transfer} {res} from surplus "
                            f"(retained {new_avail} >= reserve floor {floor})."
                        ),
                    )
                    round_counter += 1
                    rounds.append(round_rec)
                    self._publish_round(round_rec)

                # Tier 2: Secondary non-neighbor districts if deficit persists
                if deficit > 0:
                    secondary_candidates = sorted(
                        secondary,
                        key=lambda d: max(
                            0,
                            districts[d].remaining.get(res)
                            - self._compute_reserve_floor(districts[d], res, active_districts),
                        ),
                        reverse=True,
                    )
                    for donor_name in secondary_candidates:
                        if deficit <= 0:
                            break
                        donor_pool = districts[donor_name]
                        avail = donor_pool.remaining.get(res)
                        floor = self._compute_reserve_floor(donor_pool, res, active_districts)
                        lendable = max(0, avail - floor)
                        if lendable <= 0:
                            continue

                        transfer = min(deficit, lendable)
                        new_avail = avail - transfer
                        donor_pool.remaining.set_value(res, new_avail)
                        donor_pool.lent_out.set_value(res, donor_pool.lent_out.get(res) + transfer)
                        req_pool.borrowed_in.set_value(res, req_pool.borrowed_in.get(res) + transfer)

                        alloc.allocated_negotiated.set_value(
                            res, alloc.allocated_negotiated.get(res) + transfer
                        )
                        alloc.allocated_total.set_value(
                            res, alloc.allocated_total.get(res) + transfer
                        )
                        status = "GRANTED" if transfer == deficit else "PARTIAL"
                        req_qty_before = deficit
                        deficit -= transfer
                        alloc.final_deficit.set_value(res, deficit)
                        sources_used.add(f"{donor_name} (Secondary)")

                        round_rec = NegotiationRound(
                            round_id=round_counter,
                            incident_id=alloc.incident_id,
                            location=alloc.location,
                            requesting_district=req_district,
                            donor_source=donor_name,
                            donor_tier="secondary_district",
                            resource_type=res,
                            requested_qty=req_qty_before,
                            donor_available_before=avail,
                            donor_reserve_floor=floor,
                            offered_qty=lendable,
                            accepted_qty=transfer,
                            donor_remaining_after=new_avail,
                            status=status,
                            reason=(
                                f"Secondary mutual-aid district {donor_name} lent {transfer} {res} "
                                f"(retained {new_avail} >= reserve floor {floor})."
                            ),
                        )
                        round_counter += 1
                        rounds.append(round_rec)
                        self._publish_round(round_rec)

                # Tier 3: Central DMC National Reserve fallback
                if deficit > 0:
                    avail = central_reserve.remaining.get(res)
                    if avail > 0:
                        transfer = min(deficit, avail)
                        new_avail = avail - transfer
                        central_reserve.remaining.set_value(res, new_avail)
                        central_reserve.dispatched.set_value(
                            res, central_reserve.dispatched.get(res) + transfer
                        )
                        req_pool.borrowed_in.set_value(res, req_pool.borrowed_in.get(res) + transfer)

                        alloc.allocated_negotiated.set_value(
                            res, alloc.allocated_negotiated.get(res) + transfer
                        )
                        alloc.allocated_total.set_value(
                            res, alloc.allocated_total.get(res) + transfer
                        )
                        status = "GRANTED" if transfer == deficit else "PARTIAL"
                        req_qty_before = deficit
                        deficit -= transfer
                        alloc.final_deficit.set_value(res, deficit)
                        sources_used.add("DMC Central Reserve")

                        round_rec = NegotiationRound(
                            round_id=round_counter,
                            incident_id=alloc.incident_id,
                            location=alloc.location,
                            requesting_district=req_district,
                            donor_source="DMC Central Reserve",
                            donor_tier="central_reserve",
                            resource_type=res,
                            requested_qty=req_qty_before,
                            donor_available_before=avail,
                            donor_reserve_floor=0,
                            offered_qty=avail,
                            accepted_qty=transfer,
                            donor_remaining_after=new_avail,
                            status=status,
                            reason=(
                                f"Central fallback dispatched {transfer} {res} from DMC National Reserve "
                                f"(remaining={new_avail})."
                            ),
                        )
                        round_counter += 1
                        rounds.append(round_rec)
                        self._publish_round(round_rec)
                    else:
                        round_rec = NegotiationRound(
                            round_id=round_counter,
                            incident_id=alloc.incident_id,
                            location=alloc.location,
                            requesting_district=req_district,
                            donor_source="DMC Central Reserve",
                            donor_tier="central_reserve",
                            resource_type=res,
                            requested_qty=deficit,
                            donor_available_before=0,
                            donor_reserve_floor=0,
                            offered_qty=0,
                            accepted_qty=0,
                            donor_remaining_after=0,
                            status="DECLINED_NO_STOCK",
                            reason=(
                                f"DMC Central Reserve depleted for {res}; "
                                f"unmet deficit of {deficit} logged without allowing negative balance."
                            ),
                        )
                        round_counter += 1
                        rounds.append(round_rec)
                        self._publish_round(round_rec)

            # Finalize incident metrics and broadcast ALLOCATION_FINALIZED
            alloc.negotiation_sources = sorted(sources_used)
            req_total = alloc.requested.total_units()
            alloc_total = alloc.allocated_total.total_units()
            alloc.fulfillment_pct = (
                round((alloc_total / req_total) * 100.0, 1) if req_total > 0 else 100.0
            )
            self.bus.publish(
                EventType.ALLOCATION_FINALIZED,
                sender=self.AGENT_NAME,
                recipient="HybridCoordinator",
                incident_id=alloc.incident_id,
                district=alloc.district,
                summary=(
                    f"Finalized {alloc.incident_id} ({alloc.location}, {alloc.district}): "
                    f"{alloc.fulfillment_pct:.1f}% fulfilled "
                    f"(local={alloc.allocated_local.total_units()}, "
                    f"negotiated={alloc.allocated_negotiated.total_units()}, "
                    f"remaining_deficit={alloc.final_deficit.total_units()})."
                ),
                payload={
                    "requested": alloc.requested.as_dict(),
                    "allocated_local": alloc.allocated_local.as_dict(),
                    "allocated_negotiated": alloc.allocated_negotiated.as_dict(),
                    "allocated_total": alloc.allocated_total.as_dict(),
                    "final_deficit": alloc.final_deficit.as_dict(),
                    "negotiation_sources": alloc.negotiation_sources,
                    "fulfillment_pct": alloc.fulfillment_pct,
                },
            )

        # Enforce strict non-negative stock invariant across all pools
        self._assert_zero_negative_stock(districts, central_reserve)
        return rounds

    def _publish_round(self, round_rec: NegotiationRound) -> None:
        self.bus.publish(
            EventType.NEGOTIATION_REQUEST,
            sender=self.AGENT_NAME,
            recipient=round_rec.donor_source,
            incident_id=round_rec.incident_id,
            district=round_rec.requesting_district,
            summary=(
                f"Round #{round_rec.round_id} [{round_rec.status}]: {round_rec.requesting_district} "
                f"requested {round_rec.requested_qty} {round_rec.resource_type} from "
                f"{round_rec.donor_source} -> accepted {round_rec.accepted_qty} "
                f"(donor left: {round_rec.donor_remaining_after})."
            ),
            payload=round_rec.model_dump(),
        )

    @staticmethod
    def _assert_zero_negative_stock(
        districts: dict[str, DistrictPoolState],
        central_reserve: CentralReserveState,
    ) -> None:
        for name, pool in districts.items():
            for res in RESOURCE_TYPES:
                if pool.remaining.get(res) < 0:
                    raise RuntimeError(f"Negative stock invariant violated in {name}.{res}")
        for res in RESOURCE_TYPES:
            if central_reserve.remaining.get(res) < 0:
                raise RuntimeError(f"Negative stock invariant violated in central_reserve.{res}")
