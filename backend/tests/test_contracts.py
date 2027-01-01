"""The files the frontend builds on must match the API."""

from pathlib import Path

import pytest

from proofpath import contracts as c
from scripts.export_contracts import TARGET, render

MOCKS = Path(__file__).parents[2] / "contracts" / "mocks"
MODELS = {
    "journey-created": c.JourneyCreated,
    "journey": c.Journey,
    "profile": c.ProfileResult,
    "gaps": c.GapResult,
    "plan": c.Plan,
    "quiz": c.Quiz,
    "grade": c.GradeResponse,
    "rescan": c.RescanResult,
    "chat": c.ChatAnswer,
    "report": c.Report,
    "error": c.ErrorResponse,
}


def test_openapi_file_is_up_to_date():
    assert TARGET.read_text() == render(), "Run: uv run python scripts/export_contracts.py"


@pytest.mark.parametrize("name", MODELS)
def test_mock_matches_its_contract(name):
    MODELS[name].model_validate_json((MOCKS / f"{name}.json").read_text())


def test_every_mock_has_a_contract():
    assert {p.stem for p in MOCKS.glob("*.json")} == set(MODELS)
