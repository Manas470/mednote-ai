"""
MedNoteAI — Pipeline tests
Tests the core AI pipeline, auth flow, and API endpoints.
Run with: pytest tests/ -v
"""
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import date

import pytest_asyncio
from httpx import AsyncClient, ASGITransport


# ─────────────────────────── Fixtures ─────────────────────────────────────────

@pytest.fixture
def mock_claude_response():
    return {
        "subjective": "Patient reports persistent headache for 3 days, rated 7/10 intensity.",
        "objective": "Vitals: BP 130/85, HR 88, Temp 98.6°F. Alert and oriented.",
        "assessment": "Tension headache vs. migraine. Rule out hypertensive headache.",
        "plan": "1. Ibuprofen 400mg TID x5 days\n2. Rest and hydration\n3. Return if worsens",
        "icd_codes": [
            {"code": "G44.309", "description": "Post-traumatic headache, unspecified", "confidence": 0.82},
            {"code": "G43.909", "description": "Migraine, unspecified", "confidence": 0.65},
        ],
        "medications_prescribed": [
            {
                "name": "Ibuprofen",
                "dosage": "400mg",
                "frequency": "three times daily",
                "duration": "5 days",
                "instructions": "Take with food",
            }
        ],
        "lab_orders": [],
        "referrals": [],
        "follow_up_instructions": "Return in 1 week or sooner if headache worsens or new symptoms appear.",
        "red_flags": [],
        "confidence_score": 0.88,
        "doctor_review_notes": "Verify blood pressure trend over past 3 visits.",
        "_processing_time_ms": 1234,
        "_model": "claude-sonnet-4-6",
    }


# ─────────────────────────── Unit: Claude Service ─────────────────────────────

@pytest.mark.asyncio
async def test_claude_service_generates_soap_note(mock_claude_response):
    """Claude service returns a valid SOAP dict from a transcript."""
    with patch("services.claude_service.ClaudeService._call",
               new_callable=AsyncMock,
               return_value=json.dumps(mock_claude_response)):

        from services.claude_service import ClaudeService
        svc = ClaudeService()
        result = await svc.generate_soap_note(
            transcript="Doctor: How long have you had this headache? Patient: About 3 days.",
            chief_complaint="Headache",
            patient_age=35,
            patient_gender="female",
            allergies=[],
            chronic_conditions=[],
            current_medications=[],
        )

    assert result["subjective"] is not None
    assert result["icd_codes"][0]["code"] == "G44.309"
    assert result["confidence_score"] == 0.88
    assert result["_processing_time_ms"] == 1234


@pytest.mark.asyncio
async def test_claude_service_retries_on_failure():
    """Claude service retries up to 3 times on API errors."""
    call_count = 0

    async def flaky_call(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise Exception("API timeout")
        return json.dumps({"subjective": "ok", "objective": "", "assessment": "",
                           "plan": "", "icd_codes": [], "medications_prescribed": [],
                           "lab_orders": [], "referrals": [], "follow_up_instructions": "",
                           "red_flags": [], "confidence_score": 0.5,
                           "_processing_time_ms": 100, "_model": "test"})

    with patch("services.claude_service.ClaudeService._call", side_effect=flaky_call):
        from services.claude_service import ClaudeService
        svc = ClaudeService()
        result = await svc.generate_soap_note(
            transcript="test", chief_complaint="test",
            patient_age=30, patient_gender="male",
            allergies=[], chronic_conditions=[], current_medications=[],
        )
    assert result["subjective"] == "ok"
    assert call_count == 3


# ─────────────────────────── Unit: Transcription ──────────────────────────────

def test_medical_text_cleaning():
    """Medical correction regex cleans known mis-transcriptions."""
    from services.transcription_service import _clean_medical_text
    raw = "Patient has hyper tension and dia betes."
    cleaned = _clean_medical_text(raw)
    assert "hypertension" in cleaned
    assert "diabetes" in cleaned


@pytest.mark.asyncio
async def test_text_input_transcription():
    """Text input returns cleaned transcript without calling Whisper."""
    from services.transcription_service import TranscriptionService
    svc = TranscriptionService()
    result = await svc.transcribe_text_input("Patient reports chest pain.")
    assert result["raw_transcript"] == "Patient reports chest pain."
    assert result["duration_seconds"] == 0


# ─────────────────────────── Unit: Auth ───────────────────────────────────────

def test_password_hashing_and_verification():
    from services.auth_service import hash_password, verify_password
    plain = "SecureP@ssw0rd!"
    hashed = hash_password(plain)
    assert hashed != plain
    assert verify_password(plain, hashed)
    assert not verify_password("wrong", hashed)


def test_jwt_create_and_decode():
    import uuid
    from services.auth_service import create_access_token, decode_token
    user_id = uuid.uuid4()
    token, expires_in = create_access_token(user_id, "doctor")
    assert expires_in > 0
    payload = decode_token(token)
    assert payload["sub"] == str(user_id)
    assert payload["role"] == "doctor"


def test_invalid_jwt_returns_none():
    from services.auth_service import decode_token
    assert decode_token("not.a.valid.token") is None


# ─────────────────────────── Integration: API ─────────────────────────────────

@pytest.mark.asyncio
async def test_health_endpoint():
    """Health endpoint returns 200 without auth."""
    from main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_protected_endpoint_requires_auth():
    """Accessing /patients without a token returns 401/403."""
    from main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/patients")
    assert resp.status_code in (401, 403)
