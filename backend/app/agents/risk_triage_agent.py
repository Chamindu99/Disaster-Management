"""RiskTriageAgent (Observe -> Think): Gemini LLM extraction with strict deterministic fallback."""

from __future__ import annotations

import concurrent.futures
import json
import re
from typing import Any, Callable, Literal

from pydantic import ValidationError

from app.agents.message_bus import MessageBus
from app.config import (
    GEMINI_MODEL,
    LLM_TIMEOUT_SECONDS,
    SUPPORTED_DISTRICTS,
    get_gemini_api_key,
)
from app.models import (
    AssessedIncident,
    DisasterType,
    DistrictPoolState,
    EventType,
    LLMTriageResponse,
    PriorityTier,
    ScoreBreakdown,
    StructuredIncidentInput,
)

DISASTER_WEIGHTS: dict[DisasterType, int] = {
    DisasterType.TSUNAMI: 45,
    DisasterType.LANDSLIDE: 42,
    DisasterType.FLASH_FLOOD: 40,
    DisasterType.CYCLONE: 38,
    DisasterType.FLOOD: 35,
    DisasterType.COASTAL_EROSION: 26,
    DisasterType.DROUGHT: 20,
    DisasterType.OTHER: 25,
}

DISTRICT_ALIASES: dict[str, list[str]] = {
    "Colombo": [
        "colombo",
        "kolonnawa",
        "kaduwela",
        "wellampitiya",
        "dehiwala",
        "moratuwa",
        "kelani",
        "කොළඹ",
        "කොළොන්නාව",
        "කඩුවෙල",
    ],
    "Kalutara": [
        "kalutara",
        "bulathsinhala",
        "agalawatta",
        "matugama",
        "horana",
        "panadura",
        "kalu ganga",
        "කළුතර",
        "බුලත්සිංහල",
        "අගලවත්ත",
        "මතුගම",
        "කළු ගඟ",
    ],
    "Gampaha": [
        "gampaha",
        "kelaniya",
        "biyagama",
        "ja-ela",
        "negombo",
        "wattala",
        "minuwangoda",
        "ගම්පහ",
        "කැලණිය",
        "මීගමුව",
        "වත්තල",
    ],
    "Ratnapura": [
        "ratnapura",
        "pelmadulla",
        "nivithigala",
        "ehaliyagoda",
        "balangoda",
        "kuruwita",
        "රත්නපුර",
        "පැල්මඩුල්ල",
        "නිවිතිගල",
        "ඇහැළියගොඩ",
    ],
    "Galle": [
        "galle",
        "neluwa",
        "hiniduma",
        "baddegama",
        "gin ganga",
        "elpitiya",
        "ගාල්ල",
        "නෙළුව",
        "බද්දේගම",
        "ගිං ගඟ",
    ],
    "Kandy": [
        "kandy",
        "peradeniya",
        "gampola",
        "nawalapitiya",
        "katugastota",
        "mahaweli",
        "මහනුවර",
        "පේරාදෙණිය",
        "ගම්පොළ",
        "නාවලපිටිය",
    ],
}

LOCATION_HINTS: list[tuple[str, str, str]] = [
    ("bulathsinhala", "Bulathsinhala", "Kalutara"),
    ("බුලත්සිංහල", "Bulathsinhala (බුලත්සිංහල)", "Kalutara"),
    ("kalutara north", "Kalutara North", "Kalutara"),
    ("kalutara south", "Kalutara South", "Kalutara"),
    ("agalawatta", "Agalawatta", "Kalutara"),
    ("මතුගම", "Matugama (මතුගම)", "Kalutara"),
    ("matugama", "Matugama", "Kalutara"),
    ("pelmadulla", "Pelmadulla", "Ratnapura"),
    ("පැල්මඩුල්ල", "Pelmadulla (පැල්මඩුල්ල)", "Ratnapura"),
    ("nivithigala", "Nivithigala", "Ratnapura"),
    ("kolonnawa", "Kolonnawa", "Colombo"),
    ("කොළොන්නාව", "Kolonnawa (කොළොන්නාව)", "Colombo"),
    ("kaduwela", "Kaduwela", "Colombo"),
    ("kelaniya", "Kelaniya", "Gampaha"),
    ("කැලණිය", "Kelaniya (කැලණිය)", "Gampaha"),
    ("biyagama", "Biyagama", "Gampaha"),
    ("neluwa", "Neluwa", "Galle"),
    ("නෙළුව", "Neluwa (නෙළුව)", "Galle"),
    ("baddegama", "Baddegama", "Galle"),
    ("peradeniya", "Peradeniya", "Kandy"),
    ("පේරාදෙණිය", "Peradeniya (පේරාදෙණිය)", "Kandy"),
    ("gampola", "Gampola", "Kandy"),
    ("ගම්පොළ", "Gampola (ගම්පොළ)", "Kandy"),
]

DISASTER_PATTERNS: list[tuple[DisasterType, list[str]]] = [
    (DisasterType.TSUNAMI, ["tsunami", "සුනාමි"]),
    (
        DisasterType.LANDSLIDE,
        [
            "landslide",
            "earth slip",
            "earthslip",
            "mudslide",
            "slope failure",
            "hillside collapse",
            "නායයෑම",
            "නාය යෑම",
            "නාය",
        ],
    ),
    (
        DisasterType.FLASH_FLOOD,
        [
            "flash flood",
            "flash_flood",
            "bank breach",
            "severe flood",
            "rooftop",
            "ක්ෂණික ගංවතුර",
            "දැඩි ගංවතුර",
        ],
    ),
    (
        DisasterType.CYCLONE,
        ["cyclone", "gale", "storm surge", "high wind", "සුළි කුණාටු", "කුණාටු"],
    ),
    (
        DisasterType.FLOOD,
        ["flood", "inundat", "submerg", "overflow", "water level", "ගංවතුර", "ජලගැලීම්", "ජලයෙන් යට"],
    ),
    (DisasterType.COASTAL_EROSION, ["coastal erosion", "sea erosion", "වෙරළ ඛාදනය"]),
    (DisasterType.DROUGHT, ["drought", "water shortage", "නියඟය"]),
]

TRAPPED_KEYWORDS = [
    "trapped",
    "stranded",
    "isolated",
    "cut off",
    "rooftop",
    "blocked",
    "marooned",
    "සිරවී",
    "හුදෙකලා",
    "අවහිර",
]


def classify_priority_tier(risk_score: int) -> PriorityTier:
    if risk_score >= 80:
        return PriorityTier.CRITICAL
    if risk_score >= 60:
        return PriorityTier.HIGH
    if risk_score >= 40:
        return PriorityTier.MEDIUM
    return PriorityTier.LOW


def normalize_disaster_type(raw_type: str) -> DisasterType:
    cleaned = raw_type.strip().lower().replace("-", "_").replace(" ", "_")
    for dtype in DisasterType:
        if cleaned == dtype.value:
            return dtype
    for dtype, keywords in DISASTER_PATTERNS:
        for kw in keywords:
            if kw in raw_type.lower():
                return dtype
    return DisasterType.FLOOD


def normalize_district_name(raw_district: str) -> str:
    lowered = raw_district.strip().lower()
    for district in SUPPORTED_DISTRICTS:
        if lowered == district.lower():
            return district
    for district, aliases in DISTRICT_ALIASES.items():
        for alias in aliases:
            if alias in lowered:
                return district
    return "Colombo"


def detect_language(text: str) -> str:
    has_sinhala = bool(re.search(r"[\u0D80-\u0DFF]", text))
    has_latin = bool(re.search(r"[A-Za-z]", text))
    if has_sinhala and has_latin:
        return "si-en"
    if has_sinhala:
        return "si"
    return "en"


def compute_deterministic_score(
    disaster_type: DisasterType,
    displaced_count: int,
    delay_hours: float,
    injured_count: int = 0,
    trapped_or_isolated: bool = False,
) -> tuple[int, PriorityTier, ScoreBreakdown, str]:
    """Transparent deterministic risk triage formula (0-100)."""
    dtype_w = DISASTER_WEIGHTS.get(disaster_type, 25)
    displaced_w = min(35, round(max(0, displaced_count) / 20))
    delay_w = min(20, round(max(0.0, delay_hours) * 2.5))

    severity_bonus = 0
    if trapped_or_isolated:
        severity_bonus += 4
    if injured_count > 0:
        severity_bonus += min(6, (injured_count + 2) // 3)

    total = max(0, min(100, dtype_w + displaced_w + delay_w + severity_bonus))
    tier = classify_priority_tier(total)
    breakdown = ScoreBreakdown(
        disaster_type_weight=dtype_w,
        displaced_weight=displaced_w,
        delay_weight=delay_w,
        severity_bonus=severity_bonus,
        total_score=total,
    )
    notes = (
        f"Deterministic rule-based triage: {disaster_type.value} base ({dtype_w}) + "
        f"displaced={displaced_count} ({displaced_w}) + delay={delay_hours:.1f}h ({delay_w})"
        + (
            f" + severity bonus ({severity_bonus}: "
            f"injured={injured_count}, isolated={trapped_or_isolated})"
            if severity_bonus > 0
            else ""
        )
        + f" = {total}/100 [{tier.value}]."
    )
    return total, tier, breakdown, notes


class RiskTriageAgent:
    """Agent 1 (Observe -> Think): Ingests raw/structured alerts and produces ranked risk assessments."""

    AGENT_NAME = "RiskTriageAgent"

    def __init__(
        self,
        message_bus: MessageBus,
        *,
        timeout_seconds: float = LLM_TIMEOUT_SECONDS,
        llm_caller: Callable[[str], str] | None = None,
    ) -> None:
        self.bus = message_bus
        self.timeout_seconds = timeout_seconds
        self._custom_llm_caller = llm_caller

    def observe(
        self,
        raw_alert: str | None,
        structured_incidents: list[StructuredIncidentInput] | None,
        district_pools: dict[str, DistrictPoolState],
    ) -> dict[str, Any]:
        """Observe phase: capture incoming alerts and current district resource snapshot."""
        pool_snapshot = {
            name: pool.remaining.as_dict() for name, pool in district_pools.items()
        }
        input_type = "structured_incidents" if structured_incidents else "raw_alert"
        incident_count_hint = (
            len(structured_incidents)
            if structured_incidents
            else len(self._split_raw_alert(raw_alert or ""))
        )
        summary = (
            f"Observed {incident_count_hint} incoming alert item(s) via {input_type} "
            f"against {len(district_pools)} Sri Lankan district resource pools."
        )
        self.bus.publish(
            EventType.ALERT_RECEIVED,
            sender=self.AGENT_NAME,
            recipient="HybridCoordinator",
            summary=summary,
            payload={
                "input_type": input_type,
                "incident_count_hint": incident_count_hint,
                "raw_alert_preview": (raw_alert or "")[:240],
                "district_pool_snapshot": pool_snapshot,
            },
        )
        return {
            "input_type": input_type,
            "raw_alert": raw_alert,
            "structured_incidents": structured_incidents,
            "district_pool_snapshot": pool_snapshot,
            "summary": summary,
        }

    def think(
        self,
        observation: dict[str, Any],
        *,
        use_llm: bool = True,
        run_prefix: str = "INC",
    ) -> tuple[list[AssessedIncident], Literal["llm_gemini", "rule_fallback"], str | None]:
        """Think phase: extract & score incidents via optional Gemini API or deterministic fallback."""
        raw_alert: str | None = observation.get("raw_alert")
        structured: list[StructuredIncidentInput] | None = observation.get("structured_incidents")
        pool_snapshot: dict[str, dict[str, int]] = observation.get("district_pool_snapshot", {})

        api_key = get_gemini_api_key()
        should_attempt_llm = use_llm and (bool(api_key) or self._custom_llm_caller is not None)

        fallback_reason: str | None = None
        if should_attempt_llm:
            try:
                assessed = self._think_with_gemini(
                    raw_alert=raw_alert,
                    structured=structured,
                    pool_snapshot=pool_snapshot,
                    api_key=api_key,
                    run_prefix=run_prefix,
                )
                for inc in assessed:
                    self._publish_risk_assessed(inc)
                return assessed, "llm_gemini", None
            except Exception as exc:  # noqa: BLE001 - intentional resilient fallback
                fallback_reason = f"Gemini LLM failed or returned invalid JSON ({type(exc).__name__}: {exc})"
                self.bus.publish(
                    EventType.FALLBACK_USED,
                    sender=self.AGENT_NAME,
                    recipient="HybridCoordinator",
                    summary=f"LLM fallback triggered: {fallback_reason}",
                    payload={"reason": fallback_reason, "mode": "rule_fallback"},
                )
        else:
            fallback_reason = (
                "LLM disabled by user toggle; deterministic rule-based scoring selected."
                if not use_llm
                else "GEMINI_API_KEY not set in environment; using deterministic rule-based fallback."
            )
            self.bus.publish(
                EventType.FALLBACK_USED,
                sender=self.AGENT_NAME,
                recipient="HybridCoordinator",
                summary=fallback_reason,
                payload={"reason": fallback_reason, "mode": "rule_fallback"},
            )

        assessed = self._think_deterministic(
            raw_alert=raw_alert,
            structured=structured,
            run_prefix=run_prefix,
        )
        for inc in assessed:
            self._publish_risk_assessed(inc)
        return assessed, "rule_fallback", fallback_reason

    def _build_llm_prompt(
        self,
        raw_alert: str | None,
        structured: list[StructuredIncidentInput] | None,
        pool_snapshot: dict[str, dict[str, int]],
    ) -> str:
        input_payload = (
            json.dumps([item.model_dump() for item in structured], ensure_ascii=False)
            if structured
            else (raw_alert or "")
        )
        return (
            "You are RiskTriageAgent for the Sri Lanka Disaster Management Centre (DMC).\n"
            "Extract all distinct disaster incidents from the alert input (which may be English, Sinhala, or mixed).\n"
            f"Allowed districts ONLY: {', '.join(SUPPORTED_DISTRICTS)}.\n"
            "Allowed disaster_type values ONLY: flood, flash_flood, landslide, cyclone, tsunami, coastal_erosion, drought, other.\n"
            "Allowed priority_tier values ONLY: CRITICAL (80-100), HIGH (60-79), MEDIUM (40-59), LOW (0-39).\n"
            "Score risk_score from 0 to 100 based on disaster severity, displaced_count, delay_hours, injuries, and isolation.\n"
            "Return STRICT JSON matching this exact schema (no markdown fences, no commentary):\n"
            '{"incidents":[{"location":"string","district":"Kalutara","disaster_type":"landslide",'
            '"displaced_count":300,"delay_hours":4.5,"injured_count":10,"trapped_or_isolated":true,'
            '"risk_score":86,"priority_tier":"CRITICAL","language":"en","reasoning_notes":"concise clinical rationale"}]}\n'
            f"Current district pool snapshot: {json.dumps(pool_snapshot)}\n"
            f"Incoming alert input:\n{input_payload}"
        )

    def _call_gemini_sdk(self, prompt: str, api_key: str) -> str:
        if self._custom_llm_caller is not None:
            return self._custom_llm_caller(prompt)

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        text = getattr(response, "text", None)
        if not text:
            raise ValueError("Gemini API returned an empty response body")
        return text

    def _think_with_gemini(
        self,
        raw_alert: str | None,
        structured: list[StructuredIncidentInput] | None,
        pool_snapshot: dict[str, dict[str, int]],
        api_key: str,
        run_prefix: str,
    ) -> list[AssessedIncident]:
        prompt = self._build_llm_prompt(raw_alert, structured, pool_snapshot)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self._call_gemini_sdk, prompt, api_key)
            try:
                raw_json = future.result(timeout=self.timeout_seconds)
            except concurrent.futures.TimeoutError as exc:
                raise TimeoutError(
                    f"Gemini call exceeded {self.timeout_seconds:.1f}s timeout"
                ) from exc

        cleaned_json = raw_json.strip()
        if cleaned_json.startswith("```"):
            cleaned_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned_json, flags=re.DOTALL)

        try:
            validated = LLMTriageResponse.model_validate_json(cleaned_json)
        except ValidationError as exc:
            raise ValueError(f"Strict JSON schema validation failed: {exc.error_count()} error(s)") from exc

        assessed_list: list[AssessedIncident] = []
        for idx, item in enumerate(validated.incidents, start=1):
            district = item.district.strip()
            if district not in SUPPORTED_DISTRICTS:
                raise ValueError(f"LLM produced unsupported district '{district}'")

            requested_override = None
            if structured and idx - 1 < len(structured):
                requested_override = structured[idx - 1].requested_resources

            _, _, breakdown, _ = compute_deterministic_score(
                disaster_type=item.disaster_type,
                displaced_count=item.displaced_count,
                delay_hours=item.delay_hours,
                injured_count=item.injured_count,
                trapped_or_isolated=item.trapped_or_isolated,
            )
            assessed_list.append(
                AssessedIncident(
                    incident_id=f"{run_prefix}-{idx:02d}",
                    location=item.location.strip(),
                    district=district,
                    disaster_type=item.disaster_type,
                    displaced_count=item.displaced_count,
                    delay_hours=item.delay_hours,
                    injured_count=item.injured_count,
                    trapped_or_isolated=item.trapped_or_isolated,
                    language=item.language,
                    raw_excerpt=(raw_alert or item.reasoning_notes)[:180],
                    risk_score=item.risk_score,
                    priority_tier=classify_priority_tier(item.risk_score),
                    reasoning_notes=f"[Gemini LLM] {item.reasoning_notes.strip()}",
                    score_breakdown=breakdown,
                    triage_mode="llm_gemini",
                    requested_override=requested_override,
                )
            )
        return assessed_list

    def _split_raw_alert(self, raw_alert: str) -> list[str]:
        text = raw_alert.strip()
        if not text:
            return []
        lines = [line.strip(" -•*\t") for line in text.splitlines() if line.strip()]
        if len(lines) > 1:
            return lines
        parts = [p.strip() for p in re.split(r";|\|\|", text) if p.strip()]
        return parts if len(parts) > 1 else [text]

    def _parse_raw_clause(self, clause: str, index: int) -> StructuredIncidentInput:
        lower = clause.lower()
        language = detect_language(clause)

        district = "Colombo"
        location = f"Alert Sector {index}"

        # Prefer specific town/zone match first
        matched_hint = False
        for token, nice_loc, mapped_district in LOCATION_HINTS:
            if token in lower or token in clause:
                location = nice_loc
                district = mapped_district
                matched_hint = True
                break

        if not matched_hint:
            for d_name, aliases in DISTRICT_ALIASES.items():
                if any(alias in lower or alias in clause for alias in aliases):
                    district = d_name
                    location = f"{d_name} Affected Zone {index}"
                    break

        disaster_type = DisasterType.FLOOD
        for dtype, keywords in DISASTER_PATTERNS:
            if any(kw in lower or kw in clause for kw in keywords):
                disaster_type = dtype
                break

        displaced_count = self._extract_displaced(clause)
        delay_hours = self._extract_delay_hours(clause)
        injured_count = self._extract_injured(clause)
        trapped = any(kw in lower or kw in clause for kw in TRAPPED_KEYWORDS)

        return StructuredIncidentInput(
            location=location,
            district=district,
            disaster_type=disaster_type.value,
            displaced_count=displaced_count,
            delay_hours=delay_hours,
            injured_count=injured_count,
            trapped_or_isolated=trapped,
            description=clause,
            language=language,
        )

    def _extract_displaced(self, text: str) -> int:
        # Families -> multiply by 4 average household size in Sri Lanka
        fam_patterns = [
            r"(\d{1,5})\s*(?:families|households)",
            r"පවුල්\s*(\d{1,5})",
            r"(\d{1,5})\s*පවුල්",
        ]
        for pattern in fam_patterns:
            m = re.search(pattern, text, flags=re.IGNORECASE)
            if m:
                return int(m.group(1)) * 4

        person_patterns = [
            r"(\d{1,5})\s*(?:displaced|affected|people|persons|residents|civilians|evacuees|stranded|victims)",
            r"(?:displaced|affected|පුද්ගලයින්|ජනතාව|පුද්ගලයන්)[^\d]{0,12}(\d{1,5})",
            r"(\d{1,5})\s*(?:ක්\s*)?(?:අවතැන්|පුද්ගලයින්|පුද්ගලයන්)",
        ]
        for pattern in person_patterns:
            m = re.search(pattern, text, flags=re.IGNORECASE)
            if m:
                return int(m.group(1))

        # Fallback heuristic if alert mentions severe terms without explicit number
        return 180

    def _extract_delay_hours(self, text: str) -> float:
        patterns = [
            r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h\b)",
            r"පැය\s*(\d+(?:\.\d+)?)",
            r"delay(?:ed)?[^\d]{0,10}(\d+(?:\.\d+)?)",
        ]
        for pattern in patterns:
            m = re.search(pattern, text, flags=re.IGNORECASE)
            if m:
                return float(m.group(1))
        return 2.0

    def _extract_injured(self, text: str) -> int:
        patterns = [
            r"(\d{1,4})\s*(?:injured|casualties|wounded|hurt)",
            r"(?:injured|තුවාලකරුවන්|තුවාල)[^\d]{0,10}(\d{1,4})",
            r"(\d{1,4})\s*(?:දෙනෙකු|ක්)?\s*තුවාල",
        ]
        for pattern in patterns:
            m = re.search(pattern, text, flags=re.IGNORECASE)
            if m:
                return int(m.group(1))
        return 0

    def _think_deterministic(
        self,
        raw_alert: str | None,
        structured: list[StructuredIncidentInput] | None,
        run_prefix: str,
    ) -> list[AssessedIncident]:
        items: list[StructuredIncidentInput] = []
        if structured:
            items = list(structured)
        elif raw_alert:
            clauses = self._split_raw_alert(raw_alert)
            items = [self._parse_raw_clause(c, i) for i, c in enumerate(clauses, start=1)]

        assessed_list: list[AssessedIncident] = []
        for idx, item in enumerate(items, start=1):
            district = normalize_district_name(item.district)
            dtype = normalize_disaster_type(item.disaster_type)
            score, tier, breakdown, notes = compute_deterministic_score(
                disaster_type=dtype,
                displaced_count=item.displaced_count,
                delay_hours=item.delay_hours,
                injured_count=item.injured_count,
                trapped_or_isolated=item.trapped_or_isolated,
            )
            language = item.language or detect_language(f"{item.location} {item.description}")
            assessed_list.append(
                AssessedIncident(
                    incident_id=f"{run_prefix}-{idx:02d}",
                    location=item.location.strip(),
                    district=district,
                    disaster_type=dtype,
                    displaced_count=item.displaced_count,
                    delay_hours=item.delay_hours,
                    injured_count=item.injured_count,
                    trapped_or_isolated=item.trapped_or_isolated,
                    language=language,
                    raw_excerpt=(item.description or item.location)[:180],
                    risk_score=score,
                    priority_tier=tier,
                    reasoning_notes=notes,
                    score_breakdown=breakdown,
                    triage_mode="rule_fallback",
                    requested_override=item.requested_resources,
                )
            )
        return assessed_list

    def _publish_risk_assessed(self, incident: AssessedIncident) -> None:
        self.bus.publish(
            EventType.RISK_ASSESSED,
            sender=self.AGENT_NAME,
            recipient="ResourceAllocationAgent",
            incident_id=incident.incident_id,
            district=incident.district,
            summary=(
                f"{incident.incident_id} ({incident.location}, {incident.district}): "
                f"{incident.disaster_type.value} | Risk {incident.risk_score}/100 ({incident.priority_tier.value}) "
                f"[{incident.triage_mode}]"
            ),
            payload={
                "risk_score": incident.risk_score,
                "priority_tier": incident.priority_tier.value,
                "displaced_count": incident.displaced_count,
                "delay_hours": incident.delay_hours,
                "triage_mode": incident.triage_mode,
                "reasoning_notes": incident.reasoning_notes,
            },
        )
