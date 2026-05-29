"""
MedNoteAI — Patients router
GET    /patients          — list
POST   /patients          — create
GET    /patients/{id}     — retrieve
PATCH  /patients/{id}     — update
DELETE /patients/{id}     — soft delete (admin only)
"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from database import get_db
from dependencies import get_current_user, Pagination
from models import Patient, User
from schemas import PatientCreate, PatientResponse, PaginatedResponse

router = APIRouter(prefix="/patients", tags=["Patients"])


def _generate_mrn() -> str:
    return f"MRN-{str(uuid.uuid4())[:8].upper()}"


@router.get("", response_model=PaginatedResponse)
async def list_patients(
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[User, Depends(get_current_user)],
    pagination: Annotated[Pagination, Depends()],
):
    total_result = await db.execute(select(func.count(Patient.id)))
    total = total_result.scalar()

    result = await db.execute(
        select(Patient).offset(pagination.offset).limit(pagination.size)
    )
    patients = result.scalars().all()
    pages = (total + pagination.size - 1) // pagination.size

    return PaginatedResponse(
        items=[PatientResponse.model_validate(p) for p in patients],
        total=total,
        page=pagination.page,
        size=pagination.size,
        pages=pages,
    )


@router.post("", response_model=PatientResponse, status_code=201)
async def create_patient(
    body: PatientCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[User, Depends(get_current_user)],
):
    patient = Patient(
        mrn=_generate_mrn(),
        **body.model_dump(),
    )
    db.add(patient)
    await db.flush()
    return patient


@router.get("/{patient_id}", response_model=PatientResponse)
async def get_patient(
    patient_id: uuid.UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[User, Depends(get_current_user)],
):
    result = await db.execute(select(Patient).where(Patient.id == patient_id))
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


@router.patch("/{patient_id}", response_model=PatientResponse)
async def update_patient(
    patient_id: uuid.UUID,
    body: PatientCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    _: Annotated[User, Depends(get_current_user)],
):
    result = await db.execute(select(Patient).where(Patient.id == patient_id))
    patient = result.scalar_one_or_none()
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(patient, field, value)

    await db.flush()
    return patient
