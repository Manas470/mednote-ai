# MedNoteAI — Production Pipeline

AI-powered medical documentation system. Converts doctor-patient consultations (audio or text) into structured SOAP clinical notes using Claude.

---

## Architecture

```
Patient/Doctor → FastAPI → Celery Worker → Claude AI → PostgreSQL
                    ↑           ↑
                  Redis      Whisper (local)
                (broker)   (transcription)
```

**Services**
- `api` — FastAPI REST API (4 workers, uvicorn)
- `worker` — Celery worker (transcription + AI note generation)
- `beat` — Celery beat (scheduled cleanup jobs)
- `postgres` — Patient records, consultations, clinical notes
- `redis` — Task queue broker + result backend
- `nginx` — Reverse proxy with upload size limits

---

## Pipeline Flow

1. Doctor creates a consultation (`POST /api/v1/consultations`)
2. Upload audio (`POST /consultations/{id}/upload-audio`) or submit text
3. Worker transcribes audio via Whisper (local, no external API)
4. Worker sends transcript + patient context to Claude
5. Claude returns structured SOAP note with ICD codes, medications, red flags
6. Doctor reviews draft note → amends → finalizes
7. Finalized note locked in DB for audit trail

---

## Quick Start

```bash
# 1. Copy and fill in secrets
cp .env.example .env
# Edit .env → set ANTHROPIC_API_KEY and SECRET_KEY

# 2. Start all services
docker-compose up -d

# 3. API docs (development mode)
# Set DEBUG=true in .env, then:
open http://localhost:8000/docs
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/auth/register` | Register healthcare provider |
| POST | `/api/v1/auth/login` | Get JWT token |
| GET | `/api/v1/auth/me` | Current user profile |
| POST | `/api/v1/patients` | Add patient |
| GET | `/api/v1/patients` | List patients (paginated) |
| GET | `/api/v1/patients/{id}` | Patient details |
| POST | `/api/v1/consultations` | Start consultation |
| POST | `/api/v1/consultations/{id}/upload-audio` | Upload audio → triggers pipeline |
| POST | `/api/v1/consultations/{id}/submit-text` | Submit typed transcript |
| GET | `/api/v1/consultations/{id}/status` | Poll pipeline status |
| GET | `/api/v1/consultations/{id}/note` | Get generated SOAP note |
| PATCH | `/api/v1/consultations/{id}/note` | Doctor review / finalize |
| POST | `/api/v1/consultations/{id}/analyze-symptoms` | Pre-consultation symptom analysis |

---

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

---

## File Structure

```
mednote/
├── main.py                    # FastAPI app, middleware, startup
├── config.py                  # All settings via pydantic-settings
├── database.py                # Async SQLAlchemy engine + session
├── models.py                  # ORM: User, Patient, Consultation, ClinicalNote, AuditLog
├── schemas.py                 # Pydantic request/response schemas
├── dependencies.py            # Auth guards, pagination
├── tasks.py                   # Celery workers (pipeline, cleanup)
├── services/
│   ├── claude_service.py      # Claude API integration (SOAP, symptoms, follow-up)
│   ├── transcription_service.py  # Whisper audio transcription
│   └── auth_service.py        # JWT + bcrypt
├── routers/
│   ├── auth.py                # /auth routes
│   ├── patients.py            # /patients routes
│   └── consultations.py       # /consultations routes
├── tests/
│   └── test_pipeline.py       # Unit + integration tests
├── alembic/                   # DB migrations
├── Dockerfile                 # Multi-stage build
├── docker-compose.yml         # Full production stack
└── nginx.conf                 # Reverse proxy config
```
