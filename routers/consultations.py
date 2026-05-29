"""
MedNoteAI — Consultations router

POST /consultations                        — start a consultation
POST /consultations/{id}/upload-audio      — upload audio → triggers transcription + AI pipeline
POST /consultations/{id}/submit-text       — submit typed transcript directly
GET  /consultations/{id}/status            — poll pipeline status
GET  /consultations/{id}/note              — get generated clinical note
PATCH /consultations/{id}/note             — doctor amends / finalizes note
GET  /consultations/{id}/analyze-symptoms  — quick symptom pre-analysis
"""
import asyncio
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from config import settings
from database import get_db
from dependencies import get_current_user
from models import Consultation, ClinicalNote, Patient, User, ConsultationStatus
from schemas import (
    ConsultationCreate, ConsultationResponse,
    ClinicalNoteResponse, ClinicalNoteAmend,
    PipelineStatusResponse, MessageResponse,
)
from tasks import process_consultation_pipeline
from services.transcription_service import transcription_service

router = APIRouter(prefix="/consultations", tags=["Consultations"])


# ─────────────────────────── Start consultation ───────────────────────────────

@router.post("", response_model=ConsultationResponse, status_code=201)
async def create_consultation(
    body: ConsultationCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    # Verify patient exists
    result = await db.execute(select(Patient).where(Patient.id == body.patient_id))
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail="Patient not found")

    consultation = Consultation(
        patient_id=body.patient_id,
        doctor_id=current_user.id,
        chief_complaint=body.chief_complaint,
        scheduled_at=body.scheduled_at,
        started_at=datetime.now(timezone.utc),
        status=ConsultationStatus.PENDING,
    )
    db.add(consultation)
    await db.flush()
    return consultation


# ─────────────────────────── Upload audio ─────────────────────────────────────

@router.post("/{consultation_id}/upload-audio", response_model=PipelineStatusResponse)
async def upload_audio(
    consultation_id: uuid.UUID,
    audio: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload an audio file. Triggers async transcription + SOAP note generation."""
    # Validate format
    ext = (audio.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in settings.SUPPORTED_AUDIO_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Allowed: {settings.SUPPORTED_AUDIO_FORMATS}",
        )

    result = await db.execute(
        select(Consultation).where(
            Consultation.id == consultation_id,
            Consultation.doctor_id == current_user.id,
        )
    )
    consultation = result.scalar_one_or_none()
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")

    # Read + validate size
    audio_bytes = await audio.read()
    if len(audio_bytes) > settings.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="Audio file too large (max 25 MB)")

    # Save to disk
    file_path = await transcription_service.save_audio_file(
        audio_bytes, f"{consultation_id}_{audio.filename}"
    )

    # Mark as transcribing and persist path
    consultation.audio_file_path = file_path
    consultation.status = ConsultationStatus.TRANSCRIBING
    await db.flush()

    # Fire async Celery pipeline
    task = process_consultation_pipeline.delay(str(consultation_id))

    return PipelineStatusResponse(
        consultation_id=consultation_id,
        status=ConsultationStatus.TRANSCRIBING,
        message="Audio received. Transcription and note generation in progress.",
        task_id=task.id,
    )


# ─────────────────────────── Submit typed text ────────────────────────────────

@router.post("/{consultation_id}/submit-text", response_model=PipelineStatusResponse)
async def submit_text(
    consultation_id: uuid.UUID,
    transcript: str = Form(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Submit a typed transcript (no audio). Triggers AI note generation only."""
    result = await db.execute(
        select(Consultation).where(
            Consultation.id == consultation_id,
            Consultation.doctor_id == current_user.id,
        )
    )
    consultation = result.scalar_one_or_none()
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")

    consultation.raw_transcript = transcript
    consultation.cleaned_transcript = transcript
    consultation.status = ConsultationStatus.ANALYZING
    await db.flush()

    task = process_consultation_pipeline.delay(str(consultation_id), skip_transcription=True)

    return PipelineStatusResponse(
        consultation_id=consultation_id,
        status=ConsultationStatus.ANALYZING,
        message="Transcript received. AI note generation in progress.",
        task_id=task.id,
    )


# ─────────────────────────── Status polling ───────────────────────────────────

@router.get("/{consultation_id}/status", response_model=PipelineStatusResponse)
async def get_status(
    consultation_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[User, Depends(get_current_user)],
):
    result = await db.execute(
        select(Consultation).where(Consultation.id == consultation_id)
    )
    consultation = result.scalar_one_or_none()
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")

    messages = {
        ConsultationStatus.PENDING: "Waiting for audio or text input.",
        ConsultationStatus.TRANSCRIBING: "Transcribing audio...",
        ConsultationStatus.ANALYZING: "Generating clinical note with AI...",
        ConsultationStatus.DRAFT: "Draft note ready for doctor review.",
        ConsultationStatus.REVIEWED: "Doctor has reviewed the note.",
        ConsultationStatus.FINALIZED: "Note finalized and locked.",
    }

    return PipelineStatusResponse(
        consultation_id=consultation_id,
        status=consultation.status,
        message=messages.get(consultation.status, ""),
    )


# ─────────────────────────── Retrieve note ────────────────────────────────────

@router.get("/{consultation_id}/note", response_model=ClinicalNoteResponse)
async def get_note(
    consultation_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[User, Depends(get_current_user)],
):
    result = await db.execute(
        select(Consultation)
        .options(selectinload(Consultation.clinical_note))
        .where(Consultation.id == consultation_id)
    )
    consultation = result.scalar_one_or_none()
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")
    if not consultation.clinical_note:
        raise HTTPException(status_code=404, detail="Note not yet generated")

    return consultation.clinical_note


# ─────────────────────────── Amend / finalize note ───────────────────────────

@router.patch("/{consultation_id}/note", response_model=ClinicalNoteResponse)
async def amend_note(
    consultation_id: uuid.UUID,
    body: ClinicalNoteAmend,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
):
    result = await db.execute(
        select(Consultation)
        .options(selectinload(Consultation.clinical_note))
        .where(Consultation.id == consultation_id, Consultation.doctor_id == current_user.id)
    )
    consultation = result.scalar_one_or_none()
    if not consultation or not consultation.clinical_note:
        raise HTTPException(status_code=404, detail="Consultation or note not found")

    note = consultation.clinical_note
    if note.is_finalized:
        raise HTTPException(status_code=409, detail="Note already finalized and locked")

    note.doctor_amendments = body.doctor_amendments
    if body.finalize:
        note.is_finalized = True
        note.finalized_at = datetime.now(timezone.utc)
        consultation.status = ConsultationStatus.FINALIZED
    else:
        consultation.status = ConsultationStatus.REVIEWED

    await db.flush()
    return note


# ─────────────────────────── Quick symptom analysis ──────────────────────────

@router.post("/{consultation_id}/analyze-symptoms", response_model=dict)
async def analyze_symptoms(
    consultation_id: uuid.UUID,
    symptoms: str = Form(...),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Run a quick pre-consultation symptom analysis.
    Useful for intake forms before the actual recording.
    """
    result = await db.execute(
        select(Consultation)
        .options(selectinload(Consultation.patient))
        .where(Consultation.id == consultation_id)
    )
    consultation = result.scalar_one_or_none()
    if not consultation:
        raise HTTPException(status_code=404, detail="Consultation not found")

    from services.claude_service import claude_service
    from datetime import date

    patient = consultation.patient
    age = (date.today() - patient.date_of_birth).days // 365

    analysis = await claude_service.analyze_symptoms(
        symptoms=symptoms,
        patient_age=age,
        patient_gender=patient.gender.value,
    )
    return analysis
