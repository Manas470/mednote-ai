"""
MedNoteAI — SQLAlchemy ORM models
Tables: users, patients, consultations, clinical_notes, audit_logs
"""
import enum
import uuid
from datetime import datetime, date

from sqlalchemy import (
    Boolean, Column, Date, DateTime, Enum, Float, ForeignKey,
    Integer, String, Text, JSON, func
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from database import Base


# ─────────────────────────── Enums ────────────────────────────────────────────

class UserRole(str, enum.Enum):
    ADMIN = "admin"
    DOCTOR = "doctor"
    NURSE = "nurse"
    RECEPTIONIST = "receptionist"


class ConsultationStatus(str, enum.Enum):
    PENDING = "pending"
    TRANSCRIBING = "transcribing"
    ANALYZING = "analyzing"
    DRAFT = "draft"
    REVIEWED = "reviewed"
    FINALIZED = "finalized"


class Gender(str, enum.Enum):
    MALE = "male"
    FEMALE = "female"
    OTHER = "other"
    PREFER_NOT_TO_SAY = "prefer_not_to_say"


# ─────────────────────────── Mixins ───────────────────────────────────────────

class TimestampMixin:
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=False)


# ─────────────────────────── Models ───────────────────────────────────────────

class User(TimestampMixin, Base):
    """Healthcare provider account."""
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255), nullable=False)
    role = Column(Enum(UserRole), nullable=False, default=UserRole.DOCTOR)
    specialty = Column(String(100))          # e.g. Cardiology, General Practice
    license_number = Column(String(100))
    is_active = Column(Boolean, default=True)
    last_login = Column(DateTime(timezone=True))

    consultations = relationship("Consultation", back_populates="doctor")


class Patient(TimestampMixin, Base):
    """Patient demographic and medical history record."""
    __tablename__ = "patients"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mrn = Column(String(50), unique=True, index=True)   # Medical Record Number
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    date_of_birth = Column(Date, nullable=False)
    gender = Column(Enum(Gender), nullable=False)
    phone = Column(String(20))
    email = Column(String(255))
    address = Column(Text)
    emergency_contact = Column(JSON)          # {name, phone, relationship}

    # Medical history
    blood_type = Column(String(5))
    allergies = Column(JSON, default=list)   # ["Penicillin", "Aspirin"]
    chronic_conditions = Column(JSON, default=list)
    current_medications = Column(JSON, default=list)
    family_history = Column(JSON, default=dict)
    insurance_info = Column(JSON, default=dict)

    consultations = relationship("Consultation", back_populates="patient")


class Consultation(TimestampMixin, Base):
    """A single patient-doctor encounter."""
    __tablename__ = "consultations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    patient_id = Column(UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False)
    doctor_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    status = Column(Enum(ConsultationStatus), default=ConsultationStatus.PENDING, index=True)
    scheduled_at = Column(DateTime(timezone=True))
    started_at = Column(DateTime(timezone=True))
    ended_at = Column(DateTime(timezone=True))

    # Input
    chief_complaint = Column(Text)           # Patient's primary concern in their words
    raw_transcript = Column(Text)            # Raw Whisper output
    cleaned_transcript = Column(Text)        # Post-processed transcript
    audio_file_path = Column(String(500))
    audio_duration_seconds = Column(Float)

    # AI metadata
    ai_processing_time_ms = Column(Integer)
    ai_model_used = Column(String(100))
    confidence_score = Column(Float)

    patient = relationship("Patient", back_populates="consultations")
    doctor = relationship("User", back_populates="consultations")
    clinical_note = relationship("ClinicalNote", back_populates="consultation", uselist=False)


class ClinicalNote(TimestampMixin, Base):
    """
    AI-generated SOAP note (Subjective / Objective / Assessment / Plan).
    Doctors review and finalize before it becomes part of the permanent record.
    """
    __tablename__ = "clinical_notes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    consultation_id = Column(UUID(as_uuid=True), ForeignKey("consultations.id"),
                              unique=True, nullable=False)

    # SOAP sections
    subjective = Column(Text)     # Patient's reported symptoms, history
    objective = Column(Text)      # Vitals, exam findings, test results
    assessment = Column(Text)     # Differential diagnoses, clinical reasoning
    plan = Column(Text)           # Treatment plan, medications, follow-up

    # Structured AI outputs
    icd_codes = Column(JSON, default=list)        # [{"code": "J06.9", "description": "..."}, ...]
    medications_prescribed = Column(JSON, default=list)
    lab_orders = Column(JSON, default=list)
    referrals = Column(JSON, default=list)
    follow_up_instructions = Column(Text)
    red_flags = Column(JSON, default=list)        # Urgent findings the doctor must review

    # Doctor review
    is_finalized = Column(Boolean, default=False)
    finalized_at = Column(DateTime(timezone=True))
    doctor_amendments = Column(Text)              # Free-text edits by the reviewing doctor
    raw_ai_response = Column(JSON)                # Full Claude response for audit trail

    consultation = relationship("Consultation", back_populates="clinical_note")


class AuditLog(Base):
    """Immutable audit trail for HIPAA compliance."""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    action = Column(String(100), nullable=False)   # e.g. "note.finalize", "patient.view"
    resource_type = Column(String(50))
    resource_id = Column(String(50))
    ip_address = Column(String(45))
    user_agent = Column(String(500))
    details = Column(JSON, default=dict)
