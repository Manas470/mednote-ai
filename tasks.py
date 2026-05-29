"""
MedNoteAI — Celery async workers
All heavy / long-running operations happen here so the API stays fast.

Workers:
  process_consultation_pipeline  — transcribe audio + generate SOAP note
  retry_failed_pipeline          — retry errored consultations
  cleanup_old_audio_files        — HIPAA-compliant file retention
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional
import asyncio

from celery import Celery
from celery.utils.log import get_task_logger

from config import settings

# ── Celery app ─────────────────────────────────────────────────────────────────
celery_app = Celery(
    "mednote",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,              # Only ack after success (safe for medical data)
    worker_prefetch_multiplier=1,     # Process one task at a time per worker
    task_soft_time_limit=300,         # 5 min soft limit
    task_time_limit=600,              # 10 min hard limit
    beat_schedule={
        "cleanup-audio-daily": {
            "task": "tasks.cleanup_old_audio_files",
            "schedule": 86400,        # every 24 hours
        }
    },
)

logger = get_task_logger(__name__)


def _run_async(coro):
    """Run an async coroutine from a sync Celery task."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ─────────────────────────── Main pipeline task ───────────────────────────────

@celery_app.task(
    bind=True,
    max_retries=3,
    default_retry_delay=30,
    name="tasks.process_consultation_pipeline",
)
def process_consultation_pipeline(
    self,
    consultation_id: str,
    skip_transcription: bool = False,
):
    """
    Full pipeline:
    1. Load consultation + patient from DB
    2. (Optional) Transcribe audio via Whisper
    3. Generate SOAP note via Claude
    4. Save ClinicalNote to DB
    5. Update consultation status → DRAFT
    """
    logger.info("Pipeline start: consultation=%s", consultation_id)

    try:
        _run_async(_pipeline(consultation_id, skip_transcription))
    except Exception as exc:
        logger.error("Pipeline failed for %s: %s", consultation_id, exc)
        # Retry with exponential back-off
        raise self.retry(exc=exc, countdown=2 ** self.request.retries * 30)


async def _pipeline(consultation_id: str, skip_transcription: bool):
    """Async implementation of the pipeline (called from the sync Celery task)."""
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from database import AsyncSessionLocal
    from models import Consultation, ClinicalNote, Patient, ConsultationStatus
    from services.transcription_service import transcription_service
    from services.claude_service import claude_service
    from datetime import date

    async with AsyncSessionLocal() as db:
        # ── 1. Load consultation ────────────────────────────────────────────
        result = await db.execute(
            select(Consultation)
            .options(selectinload(Consultation.patient))
            .where(Consultation.id == consultation_id)
        )
        consultation = result.scalar_one_or_none()
        if not consultation:
            raise ValueError(f"Consultation {consultation_id} not found")

        patient: Patient = consultation.patient

        # ── 2. Transcribe ───────────────────────────────────────────────────
        if not skip_transcription and consultation.audio_file_path:
            consultation.status = ConsultationStatus.TRANSCRIBING
            await db.commit()

            import concurrent.futures
            loop = __import__("asyncio").get_event_loop()
            with concurrent.futures.ThreadPoolExecutor() as pool:
                transcription = await loop.run_in_executor(
                    pool,
                    transcription_service.transcribe_file,
                    consultation.audio_file_path,
                )

            consultation.raw_transcript = transcription["raw_transcript"]
            consultation.cleaned_transcript = transcription["cleaned_transcript"]
            consultation.audio_duration_seconds = transcription["duration_seconds"]
            await db.commit()

        transcript = consultation.cleaned_transcript or consultation.raw_transcript
        if not transcript:
            raise ValueError("No transcript available for note generation")

        # ── 3. Generate SOAP note via Claude ────────────────────────────────
        consultation.status = ConsultationStatus.ANALYZING
        await db.commit()

        patient_age = (date.today() - patient.date_of_birth).days // 365

        ai_result = await claude_service.generate_soap_note(
            transcript=transcript,
            chief_complaint=consultation.chief_complaint or "",
            patient_age=patient_age,
            patient_gender=patient.gender.value,
            allergies=patient.allergies or [],
            chronic_conditions=patient.chronic_conditions or [],
            current_medications=patient.current_medications or [],
        )

        # ── 4. Persist ClinicalNote ─────────────────────────────────────────
        note = ClinicalNote(
            consultation_id=consultation.id,
            subjective=ai_result.get("subjective"),
            objective=ai_result.get("objective"),
            assessment=ai_result.get("assessment"),
            plan=ai_result.get("plan"),
            icd_codes=ai_result.get("icd_codes", []),
            medications_prescribed=ai_result.get("medications_prescribed", []),
            lab_orders=ai_result.get("lab_orders", []),
            referrals=ai_result.get("referrals", []),
            follow_up_instructions=ai_result.get("follow_up_instructions"),
            red_flags=ai_result.get("red_flags", []),
            raw_ai_response=ai_result,
        )
        db.add(note)

        # ── 5. Update consultation ──────────────────────────────────────────
        consultation.status = ConsultationStatus.DRAFT
        consultation.ai_processing_time_ms = ai_result.get("_processing_time_ms")
        consultation.ai_model_used = ai_result.get("_model")
        consultation.confidence_score = ai_result.get("confidence_score")
        consultation.ended_at = datetime.now(timezone.utc)

        await db.commit()
        logger.info("Pipeline complete: consultation=%s, status=DRAFT", consultation_id)


# ─────────────────────────── Maintenance tasks ────────────────────────────────

@celery_app.task(name="tasks.cleanup_old_audio_files")
def cleanup_old_audio_files(retention_days: int = 30):
    """
    Delete audio files older than `retention_days`.
    HIPAA requires a defined data retention policy.
    """
    import os
    import glob
    from pathlib import Path

    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    upload_dir = Path(settings.UPLOAD_DIR)

    if not upload_dir.exists():
        return

    deleted = 0
    for audio_file in upload_dir.iterdir():
        if audio_file.is_file():
            mtime = datetime.fromtimestamp(audio_file.stat().st_mtime, tz=timezone.utc)
            if mtime < cutoff:
                audio_file.unlink()
                deleted += 1

    logger.info("Cleanup: deleted %d old audio files", deleted)
    return {"deleted": deleted}
