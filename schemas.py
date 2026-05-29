"""
MedNoteAI — Pydantic request / response schemas (v2)
"""
from datetime import datetime, date
from typing import Optional, List, Any
from uuid import UUID

from pydantic import BaseModel, EmailStr, field_validator, ConfigDict

from models import UserRole, ConsultationStatus, Gender


# ─────────────────────────── Auth ─────────────────────────────────────────────

class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# ─────────────────────────── User ─────────────────────────────────────────────

class UserCreate(BaseModel):
    email: EmailStr
    password: str
    full_name: str
    role: UserRole = UserRole.DOCTOR
    specialty: Optional[str] = None
    license_number: Optional[str] = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    full_name: str
    role: UserRole
    specialty: Optional[str]
    is_active: bool
    created_at: datetime


# ─────────────────────────── Patient ──────────────────────────────────────────

class PatientCreate(BaseModel):
    first_name: str
    last_name: str
    date_of_birth: date
    gender: Gender
    phone: Optional[str] = None
    email: Optional[EmailStr] = None
    address: Optional[str] = None
    blood_type: Optional[str] = None
    allergies: List[str] = []
    chronic_conditions: List[str] = []
    current_medications: List[str] = []
    emergency_contact: Optional[dict] = None
    insurance_info: Optional[dict] = None


class PatientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    mrn: Optional[str]
    first_name: str
    last_name: str
    date_of_birth: date
    gender: Gender
    phone: Optional[str]
    email: Optional[str]
    blood_type: Optional[str]
    allergies: List[str]
    chronic_conditions: List[str]
    current_medications: List[str]
    created_at: datetime


# ─────────────────────────── Consultation ─────────────────────────────────────

class ConsultationCreate(BaseModel):
    patient_id: UUID
    chief_complaint: Optional[str] = None
    scheduled_at: Optional[datetime] = None


class ConsultationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    patient_id: UUID
    doctor_id: UUID
    status: ConsultationStatus
    chief_complaint: Optional[str]
    audio_duration_seconds: Optional[float]
    ai_processing_time_ms: Optional[int]
    confidence_score: Optional[float]
    created_at: datetime


# ─────────────────────────── Clinical Note ────────────────────────────────────

class IcdCode(BaseModel):
    code: str
    description: str
    confidence: float = 1.0


class MedicationOrder(BaseModel):
    name: str
    dosage: str
    frequency: str
    duration: Optional[str] = None
    instructions: Optional[str] = None


class ClinicalNoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    consultation_id: UUID
    subjective: Optional[str]
    objective: Optional[str]
    assessment: Optional[str]
    plan: Optional[str]
    icd_codes: List[IcdCode]
    medications_prescribed: List[MedicationOrder]
    lab_orders: List[str]
    referrals: List[str]
    follow_up_instructions: Optional[str]
    red_flags: List[str]
    is_finalized: bool
    finalized_at: Optional[datetime]
    created_at: datetime


class ClinicalNoteAmend(BaseModel):
    doctor_amendments: str
    finalize: bool = False


# ─────────────────────────── Pipeline status ──────────────────────────────────

class PipelineStatusResponse(BaseModel):
    consultation_id: UUID
    status: ConsultationStatus
    message: str
    task_id: Optional[str] = None   # Celery task ID for polling


# ─────────────────────────── Generic ──────────────────────────────────────────

class MessageResponse(BaseModel):
    message: str
    detail: Optional[Any] = None


class PaginatedResponse(BaseModel):
    items: List[Any]
    total: int
    page: int
    size: int
    pages: int
