"""Preset Sri Lankan disaster scenarios (English, Sinhala, and multi-incident Kalutara)."""

from __future__ import annotations

from app.models import PresetScenario, StructuredIncidentInput

PRESET_SCENARIOS: list[PresetScenario] = [
    PresetScenario(
        id="kalutara_dual_crisis",
        title="Kalutara Dual High-Risk Crisis (Flood + Landslide)",
        subtitle="Two simultaneous critical incidents inside Kalutara testing same-district priority ranking & neighbor negotiation.",
        language_tag="EN",
        highlights=[
            "2 simultaneous locations inside Kalutara (Bulathsinhala & Kalutara North)",
            "Exhausts Kalutara local pool without negative balances",
            "Triggers multi-round borrowing from Colombo, Ratnapura, Galle & DMC Central",
        ],
        incidents=[
            StructuredIncidentInput(
                location="Bulathsinhala Landslide Zone",
                district="Kalutara",
                disaster_type="landslide",
                displaced_count=340,
                delay_hours=5.0,
                injured_count=18,
                trapped_or_isolated=True,
                description="Major slope failure along Bulathsinhala-Horana road isolating 340 residents; 18 injured awaiting medical evacuation.",
                language="en",
            ),
            StructuredIncidentInput(
                location="Kalutara North (Kalu Ganga Basin)",
                district="Kalutara",
                disaster_type="flash_flood",
                displaced_count=480,
                delay_hours=3.5,
                injured_count=6,
                trapped_or_isolated=True,
                description="Kalu Ganga river bank breach submerging Kalutara North; 480 civilians stranded on rooftops needing boats and relief.",
                language="en",
            ),
        ],
    ),
    PresetScenario(
        id="sinhala_bilingual_alert",
        title="Sinhala / Bilingual Monsoon Alert (රත්නපුර & මහනුවර)",
        subtitle="Raw Sinhala & English emergency text processed by RiskTriageAgent (Gemini or deterministic Sinhala rule-fallback).",
        language_tag="SI / EN",
        highlights=[
            "Sinhala Unicode disaster & district extraction",
            "Multi-line raw text alert parsing",
            "Landslide in Ratnapura + Kandy Peradeniya flood",
        ],
        raw_alert=(
            "හදිසි අනතුරු ඇඟවීම: රත්නපුර පැල්මඩුල්ල ප්‍රදේශයේ දැඩි නායයෑමක් සිදුවී ඇත. "
            "පුද්ගලයින් 420 ක් අවතැන් වී ඇති අතර පැය 6 ක් පමණ ප්‍රමාද වී ඇත. තුවාලකරුවන් 14 දෙනෙකු සිරවී ඇත.\n"
            "URGENT: මහනුවර Peradeniya Mahaweli river flood affecting 260 displaced residents, "
            "4 hours delay, 5 injured, access road cut off."
        ),
    ),
    PresetScenario(
        id="western_province_flood_surge",
        title="Western Province Multi-District Flood Surge",
        subtitle="Simultaneous floods in Colombo (Kolonnawa), Gampaha (Kelaniya), and Kalutara (Agalawatta).",
        language_tag="EN",
        highlights=[
            "Cross-district priority ranking across 3 districts",
            "Active-incident donor reserve protection (60% floor)",
            "Demonstrates reserve-protected declines & secondary borrowing",
        ],
        incidents=[
            StructuredIncidentInput(
                location="Kolonnawa Low-Lying Basin",
                district="Colombo",
                disaster_type="flash_flood",
                displaced_count=520,
                delay_hours=4.0,
                injured_count=8,
                trapped_or_isolated=True,
                description="Kelani river overflow flooding Kolonnawa residential blocks.",
                language="en",
            ),
            StructuredIncidentInput(
                location="Kelaniya & Biyagama Floodplain",
                district="Gampaha",
                disaster_type="flood",
                displaced_count=390,
                delay_hours=3.0,
                injured_count=4,
                trapped_or_isolated=False,
                description="Rising floodwaters across Kelaniya forcing evacuations.",
                language="en",
            ),
            StructuredIncidentInput(
                location="Agalawatta Valley",
                district="Kalutara",
                disaster_type="landslide",
                displaced_count=280,
                delay_hours=5.5,
                injured_count=12,
                trapped_or_isolated=True,
                description="Hillside collapse blocking Agalawatta access routes.",
                language="en",
            ),
        ],
    ),
    PresetScenario(
        id="islandwide_monsoon_stress",
        title="Southwest Monsoon Severe Stress Test (Central Fallback)",
        subtitle="Five heavy multi-district alerts pushing district reserves to their limits and engaging DMC National Central Reserve.",
        language_tag="SI / EN",
        highlights=[
            "5 simultaneous high-risk incidents across 4 districts",
            "Tests Neighbor -> Secondary -> DMC Central Reserve cascade",
            "Verifies strict zero-negative-stock invariant under extreme demand",
        ],
        incidents=[
            StructuredIncidentInput(
                location="Kalutara South Coastal Ward",
                district="Kalutara",
                disaster_type="flash_flood",
                displaced_count=620,
                delay_hours=6.0,
                injured_count=15,
                trapped_or_isolated=True,
                description="Severe estuarine surge and Kalu Ganga flooding.",
                language="en",
            ),
            StructuredIncidentInput(
                location="Matugama Hill Slope",
                district="Kalutara",
                disaster_type="landslide",
                displaced_count=310,
                delay_hours=5.0,
                injured_count=14,
                trapped_or_isolated=True,
                description="Secondary earth slip cutting off Matugama township.",
                language="en",
            ),
            StructuredIncidentInput(
                location="Neluwa Gin Ganga Basin",
                district="Galle",
                disaster_type="flash_flood",
                displaced_count=540,
                delay_hours=5.0,
                injured_count=9,
                trapped_or_isolated=True,
                description="Gin Ganga flash flood submerging Neluwa bridge.",
                language="en",
            ),
            StructuredIncidentInput(
                location="Ratnapura Town Center (කළු ගඟ)",
                district="Ratnapura",
                disaster_type="flood",
                displaced_count=580,
                delay_hours=4.5,
                injured_count=10,
                trapped_or_isolated=True,
                description="රත්නපුර නගරය ජලයෙන් යටවී ඇත. 580 displaced residents.",
                language="si-en",
            ),
            StructuredIncidentInput(
                location="Gampola Valley",
                district="Kandy",
                disaster_type="landslide",
                displaced_count=300,
                delay_hours=4.0,
                injured_count=11,
                trapped_or_isolated=True,
                description="Landslide blocking Gampola-Nawalapitiya highway.",
                language="en",
            ),
        ],
    ),
]
