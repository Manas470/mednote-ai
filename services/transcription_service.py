"""
MedNoteAI — Audio Transcription Service
Uses OpenAI Whisper (local) for medical-grade speech-to-text.
Post-processes output for medical terminology and formatting.
"""
import os
import re
import logging
import tempfile
from pathlib import Path
from typing import Optional

import aiofiles
from tenacity import retry, stop_after_attempt, wait_fixed

from config import settings

logger = logging.getLogger(__name__)

# Lazily loaded — Whisper is heavy, only import when needed
_whisper_model = None


def _get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        import whisper
        logger.info("Loading Whisper model: %s", settings.WHISPER_MODEL)
        _whisper_model = whisper.load_model(settings.WHISPER_MODEL)
    return _whisper_model


# ─────────────────────────── Medical vocabulary boost ─────────────────────────
# Common words Whisper mis-transcribes in medical contexts
MEDICAL_CORRECTIONS = {
    r"\bhyper tension\b": "hypertension",
    r"\bdia betes\b": "diabetes",
    r"\bmy o cardial\b": "myocardial",
    r"\bstetho scope\b": "stethoscope",
    r"\bprescrip tion\b": "prescription",
    r"\band gio gram\b": "angiogram",
    r"\becho cardiogram\b": "echocardiogram",
    r"\bchemo therapy\b": "chemotherapy",
    r"\bpneu monia\b": "pneumonia",
    r"\bap pen dix\b": "appendix",
}

MEDICAL_ABBREVIATIONS = {
    "bp": "blood pressure",
    "hr": "heart rate",
    "rr": "respiratory rate",
    "temp": "temperature",
    "spo2": "oxygen saturation",
    "bmi": "body mass index",
    "hx": "history",
    "sx": "symptoms",
    "dx": "diagnosis",
    "rx": "prescription",
    "fx": "fracture",
    "sob": "shortness of breath",
    "cp": "chest pain",
    "n/v": "nausea and vomiting",
    "htn": "hypertension",
    "dm": "diabetes mellitus",
    "cad": "coronary artery disease",
    "uti": "urinary tract infection",
    "uri": "upper respiratory infection",
}


def _clean_medical_text(text: str) -> str:
    """Apply medical-specific post-processing to raw Whisper output."""
    # Normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()

    # Fix common Whisper medical mis-transcriptions
    for pattern, replacement in MEDICAL_CORRECTIONS.items():
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)

    # Capitalize sentence starts
    text = ". ".join(s.strip().capitalize() for s in text.split(". "))

    # Ensure periods end sentences before line breaks
    text = re.sub(r"([a-z])\n", r"\1.\n", text)

    return text


def _segment_transcript(raw_text: str) -> str:
    """
    Try to add speaker labels (Doctor / Patient) based on conversational patterns.
    Simple heuristic: questions → doctor, symptom descriptions → patient.
    For production, use diarization (e.g. pyannote.audio).
    """
    lines = []
    for sentence in raw_text.split(". "):
        sentence = sentence.strip()
        if not sentence:
            continue
        # Heuristic: question → likely doctor
        if sentence.endswith("?") or sentence.lower().startswith(("do you", "how long", "when did", "where does", "are you", "have you", "can you")):
            lines.append(f"[Doctor]: {sentence}")
        else:
            lines.append(f"[Patient]: {sentence}")
    return "\n".join(lines)


class TranscriptionService:

    async def save_audio_file(self, audio_bytes: bytes, filename: str) -> str:
        """Persist uploaded audio to disk, return the saved path."""
        os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
        safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", filename)
        path = Path(settings.UPLOAD_DIR) / safe_name

        async with aiofiles.open(path, "wb") as f:
            await f.write(audio_bytes)

        logger.info("Audio saved: %s (%d bytes)", path, len(audio_bytes))
        return str(path)

    @retry(stop=stop_after_attempt(2), wait=wait_fixed(3), reraise=True)
    def transcribe_file(self, file_path: str) -> dict:
        """
        Run Whisper transcription on a saved audio file.
        Returns dict with: text, segments, language, duration.
        Runs synchronously — call from a thread pool or Celery worker.
        """
        model = _get_whisper_model()
        logger.info("Transcribing: %s", file_path)

        result = model.transcribe(
            file_path,
            language="en",
            task="transcribe",
            verbose=False,
            initial_prompt=(
                "Medical consultation between a doctor and patient. "
                "Medical terminology: diagnosis, prescription, symptoms, vitals."
            ),
        )

        raw_text = result.get("text", "")
        duration = result.get("segments", [{}])[-1].get("end", 0) if result.get("segments") else 0

        cleaned = _clean_medical_text(raw_text)
        segmented = _segment_transcript(cleaned)

        return {
            "raw_transcript": raw_text,
            "cleaned_transcript": cleaned,
            "segmented_transcript": segmented,
            "language": result.get("language", "en"),
            "duration_seconds": round(duration, 2),
            "word_count": len(raw_text.split()),
        }

    async def transcribe_text_input(self, text: str) -> dict:
        """
        Handle plain-text input (no audio).
        Useful when the doctor types notes directly.
        """
        cleaned = _clean_medical_text(text)
        return {
            "raw_transcript": text,
            "cleaned_transcript": cleaned,
            "segmented_transcript": text,
            "language": "en",
            "duration_seconds": 0,
            "word_count": len(text.split()),
        }


transcription_service = TranscriptionService()
