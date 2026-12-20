"""Configuration and file paths for the Disaster Response system."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

# Resolve repository root cleanly regardless of current working directory
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = PROJECT_ROOT / "data"

load_dotenv(PROJECT_ROOT / ".env")
load_dotenv(BACKEND_DIR / ".env")

DISTRICT_POOLS_PATH = DATA_DIR / "district_pools.json"
RUNS_LOG_PATH = DATA_DIR / "runs_log.json"

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "8.0"))

RESOURCE_TYPES = ("boats", "ambulances", "helicopters", "shelters", "relief_packs")
SUPPORTED_DISTRICTS = ("Colombo", "Kalutara", "Gampaha", "Ratnapura", "Galle", "Kandy")


def get_gemini_api_key() -> str:
    """Read GEMINI_API_KEY dynamically so tests/runtime env changes take effect immediately."""
    return os.getenv("GEMINI_API_KEY", "").strip()
