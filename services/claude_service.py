"""
MedNoteAI — Claude AI Service
Handles all interactions with the Anthropic API:
  • Symptom analysis
  • SOAP note generation
  • ICD-10 code suggestion
  • Medication / prescription drafting
  • Red-flag detection
"""
import json
import time
import logging
from typing import Optional

import anthropic
from tenacity import retry, stop_after_attempt, wait_exponential

from config import settings

logger = logging.getLogger(__name__)

# ─────────────────────────── Prompts ──────────────────────────────────────────

SYSTEM_PROMPT = """You are MedNoteAI, a clinical documentation assistant for licensed physicians.
Your role is to transform patient-doctor consultation transcripts into structured clinical notes.

RULES:
1. Never fabricate clinical findings not mentioned in the transcript.
2. Flag any statements that are ambiguous or require doctor verification.
3. Always include a "red_flags" list for urgent/life-threatening findings.
4. ICD-10 codes must be accurate; prefer specificity over generality.
5. Medication dosages must follow standard clinical guidelines; flag anything unusual.
6. Format output as valid JSON only — no markdown, no prose outside JSON.
7. Use professional medical terminology while keeping the Plan section actionable.
8. This is a DRAFT for doctor review — make that explicit in your reasoning.
"""

SOAP_GENERATION_PROMPT = """
Given the following consultation data, generate a comprehensive SOAP clinical note.

## Patient Context
- Age: {age}
- Gender: {gender}
- Chief Complaint: {chief_complaint}
- Known Allergies: {allergies}
- Chronic Conditions: {chronic_conditions}
- Current Medications: {current_medications}

## Consultation Transcript
{transcript}

## Required JSON Output Structure
{{
  "subjective": "Patient-reported symptoms, history of present illness, review of systems",
  "objective": "Physical exam findings, vitals, observable data mentioned in transcript",
  "assessment": "Clinical reasoning, differential diagnoses ranked by likelihood",
  "plan": "Step-by-step treatment plan with clear actions",
  "icd_codes": [
    {{"code": "X00.0", "description": "Condition name", "confidence": 0.95}}
  ],
  "medications_prescribed": [
    {{
      "name": "Drug name",
      "dosage": "500mg",
      "frequency": "twice daily",
      "duration": "7 days",
      "instructions": "Take with food"
    }}
  ],
  "lab_orders": ["CBC", "BMP"],
  "referrals": ["Cardiology referral for further evaluation"],
  "follow_up_instructions": "Return in 2 weeks or sooner if symptoms worsen",
  "red_flags": ["Chest pain - rule out ACS urgently"],
  "confidence_score": 0.87,
  "doctor_review_notes": "Points requiring physician attention before finalizing"
}}
"""

SYMPTOM_ANALYSIS_PROMPT = """
A patient describes the following symptoms. Provide a structured preliminary analysis
to help the doctor prepare for the consultation.

Patient Input: {symptoms}
Patient Age: {age}
Patient Gender: {gender}

Output as JSON:
{{
  "primary_symptom_cluster": "Brief clinical summary",
  "likely_systems_involved": ["System 1", "System 2"],
  "differential_considerations": [
    {{"condition": "Name", "likelihood": "high|medium|low", "rationale": "..."}}
  ],
  "recommended_history_questions": ["Question 1", "Question 2"],
  "recommended_exam_components": ["Exam 1", "Exam 2"],
  "urgency_level": "routine|urgent|emergent",
  "red_flags_to_screen": ["Red flag 1"]
}}
"""


# ─────────────────────────── Client wrapper ───────────────────────────────────

class ClaudeService:
    def __init__(self):
        self.client = anthropic.AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        self.model = settings.CLAUDE_MODEL
        self.max_tokens = settings.CLAUDE_MAX_TOKENS

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        reraise=True,
    )
    async def _call(self, user_prompt: str, system: str = SYSTEM_PROMPT) -> str:
        """Low-level Claude call with retry logic."""
        response = await self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=settings.CLAUDE_TEMPERATURE,
            system=system,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return response.content[0].text

    async def generate_soap_note(
        self,
        transcript: str,
        chief_complaint: str,
        patient_age: int,
        patient_gender: str,
        allergies: list[str],
        chronic_conditions: list[str],
        current_medications: list[str],
    ) -> dict:
        """
        Generate a full SOAP note from a consultation transcript.
        Returns a dict with all SOAP fields plus ICD codes, medications, etc.
        """
        start = time.monotonic()

        prompt = SOAP_GENERATION_PROMPT.format(
            age=patient_age,
            gender=patient_gender,
            chief_complaint=chief_complaint or "Not specified",
            allergies=", ".join(allergies) if allergies else "NKDA",
            chronic_conditions=", ".join(chronic_conditions) if chronic_conditions else "None",
            current_medications=", ".join(current_medications) if current_medications else "None",
            transcript=transcript,
        )

        raw = await self._call(prompt)
        elapsed_ms = int((time.monotonic() - start) * 1000)

        try:
            result = json.loads(raw)
        except json.JSONDecodeError:
            # Attempt to extract JSON block if Claude added surrounding text
            import re
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match:
                result = json.loads(match.group())
            else:
                logger.error("Claude returned non-JSON response: %s", raw[:200])
                raise ValueError("AI service returned malformed response")

        result["_processing_time_ms"] = elapsed_ms
        result["_model"] = self.model
        return result

    async def analyze_symptoms(
        self,
        symptoms: str,
        patient_age: int,
        patient_gender: str,
    ) -> dict:
        """
        Preliminary symptom analysis before or without a full transcript.
        Useful for intake forms and pre-consultation prep.
        """
        prompt = SYMPTOM_ANALYSIS_PROMPT.format(
            symptoms=symptoms,
            age=patient_age,
            gender=patient_gender,
        )
        raw = await self._call(prompt)

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {"error": "Could not parse AI response", "raw": raw[:500]}

    async def suggest_follow_up(self, clinical_note_summary: str) -> str:
        """Generate plain-text patient-friendly follow-up instructions."""
        prompt = (
            f"Based on this clinical assessment:\n{clinical_note_summary}\n\n"
            "Write clear, patient-friendly follow-up instructions in plain English. "
            "Avoid jargon. Be specific about warning signs to watch for."
        )
        return await self._call(prompt, system="You are a helpful medical communication assistant.")


# Singleton
claude_service = ClaudeService()
