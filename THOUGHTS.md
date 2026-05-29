# My Thoughts on MedNoteAI

*by Manas Mourya*

---

## Why I Built This

Every time I thought about the healthcare system, one thing stood out — doctors are drowning in paperwork. A physician spends an average of 2 hours on documentation for every 1 hour of actual patient care. That's not a statistic; that's a crisis. It means a doctor sitting across from a patient is mentally split — half present, half thinking about what they need to type into the EHR before the next appointment.

I built MedNoteAI because I believe the doctor's full attention should belong to the patient. Every word typed into a form is a word not spoken to the person who needs help.

The problem isn't just time — it's cognitive load. After 10 consultations, a doctor's ability to recall precise details from the first conversation is diminished. AI doesn't get tired. It doesn't forget. It captures everything and turns it into a structured, reviewable note that the doctor just needs to confirm, not compose.

---

## The Problem I'm Solving

Patients often struggle to articulate their symptoms in clinical language. Doctors struggle to document everything while staying engaged. The gap between "what happened in the room" and "what ends up in the record" is where errors live, where malpractice claims originate, and where continuity of care breaks down.

MedNoteAI closes that gap:
- Patients speak freely; the system understands
- Doctors consult without a keyboard between them and the patient
- Notes are structured, coded (ICD-10), and ready for review in seconds

---

## Technical Decisions — And Why

**Why FastAPI over Django/Flask?**
Modern async from the ground up. Medical pipelines involve waiting — for audio uploads, for AI responses, for DB writes. Blocking any of those is unacceptable in a production clinical setting. FastAPI's native async support and Pydantic validation made it the obvious choice.

**Why Celery + Redis instead of just async tasks?**
Audio transcription via Whisper can take 30–90 seconds for longer recordings. You can't hold an HTTP connection open that long. Celery lets us accept the job, return a task ID immediately, and let the client poll for status. This is the correct pattern for any pipeline that involves ML inference.

**Why local Whisper instead of an external transcription API?**
HIPAA. Patient audio is protected health information. Sending it to a third-party API (even a good one) creates compliance surface area. Running Whisper locally means audio never leaves the infrastructure you control. The accuracy tradeoff is minimal for medical English at the `base` or `small` model size.

**Why Claude for note generation?**
I evaluated several models. Claude's instruction-following on structured JSON output is more reliable than alternatives, which matters because a malformed SOAP note is worse than no note — it could mislead a doctor. Claude also handles nuanced medical reasoning better than smaller models when the transcript is ambiguous. The low temperature (0.2) setting keeps outputs conservative and reproducible.

**Why PostgreSQL over a document store?**
Medical records have relationships — patients have consultations, consultations have notes, notes have ICD codes. A relational model enforces integrity. Audit logs, which are critical for HIPAA, are much cleaner in a relational DB. JSON columns give us the flexibility of documents where we need it (allergies, medications lists) without sacrificing the structure where it matters.

---

## What I'd Do Differently

**Speaker diarization from day one.** The current transcription uses a heuristic (question → doctor, statement → patient) which is naive. I'd integrate `pyannote.audio` for proper speaker diarization from the start. The transcript quality directly affects note quality.

**Streaming note generation.** Right now the full SOAP note arrives in one shot. For longer consultations, streaming the response via SSE would make the interface feel alive rather than frozen for 10 seconds.

**Fine-tuned Whisper.** General Whisper struggles with specialty terminology (cardiology, oncology, rare conditions). A fine-tuned model on medical audio would meaningfully improve accuracy. This is a productionization task worth prioritizing early.

**Multi-tenant architecture sooner.** The current model has a single schema. For a real SaaS deployment serving multiple hospitals or clinics, schema-per-tenant or row-level security would need to be in place before any serious data accumulates.

---

## What's Next

The pipeline is the foundation, not the product. Here's what I want to build on top of it:

1. **Patient-facing intake** — a simple web form or WhatsApp bot where patients describe symptoms in their own language before the appointment. The doctor walks in already briefed.

2. **Longitudinal health tracking** — connect the dots across consultations. If a patient mentions fatigue in 3 separate visits, the system should surface that pattern even if no single note flagged it.

3. **Drug interaction checking** — before a prescription is finalized, cross-reference against the patient's current medication list. This is table-stakes safety and fully automatable.

4. **Voice-first interface** — the doctor should be able to dictate amendments to the note verbally. The entire review flow should be possible without touching a keyboard.

5. **EHR integration** — HL7 FHIR connectors to push finalized notes directly into Epic, Cerner, or Meditech. The note that exists only in MedNoteAI is a note that doesn't improve continuity of care.

---

## Final Thought

Healthcare AI gets a lot of skepticism, and rightfully so. The stakes are high and the hype often outpaces the reality. My conviction is that AI should augment doctors, not replace them. Every output from MedNoteAI is a *draft* — the doctor is always the final author. The system earns trust by being consistently useful, consistently humble about its limitations, and never pretending to know more than it does.

The goal is simple: give doctors their time back, so they can give patients their full attention.

— Manas
