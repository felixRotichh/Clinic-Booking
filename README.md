# Clinic Booking System

A robust, production-ready REST API for a multi-doctor clinic booking system built using **Django REST Framework (DRF)**, **PostgreSQL**, and **Docker/Render**. Designed for concurrency safety, dynamic slot allocation, and auditability.

- **Deployed Live Application:** [https://clinic-booking-v0fd.onrender.com/](https://clinic-booking-v0fd.onrender.com/)
- **Live Availability Endpoint Example:** [https://clinic-booking-v0fd.onrender.com/doctors/1/availability/?date=2026-12-29](https://clinic-booking-v0fd.onrender.com/doctors/1/availability/?date=2026-12-29)

---

# Section 1: System Design and Architecture

## 1. Scenario Recap
A small clinic with 5 doctors needs online appointment booking. Each doctor has set working hours and works in 30-minute slots. Patients need to see free slots for a given doctor on a given day, book one, and cancel or reschedule as needed. Once booked, a slot must not be available to others. The clinic is starting small but expects to scale horizontally.

---

## 2. Core Entities & Data Modeling

### Entity Definitions

#### **Doctor**
- `id`: BigInt (Primary Key)
- `name`: String (Doctor full name)
- `email`: String (Unique)
- `specialty`: String (Optional, e.g., "General Practitioner")

#### **DoctorWorkingHours** (Weekly Recurring Schedule)
- `id`: BigInt (Primary Key)
- `doctor_id`: Foreign Key $\rightarrow$ `Doctor.id`
- `day_of_week`: SmallInt (`0 = Monday`, `6 = Sunday`)
- `start_time`: Time (e.g., `08:00:00`)
- `end_time`: Time (e.g., `17:00:00`)
- *Constraint:* Unique on `(doctor_id, day_of_week, start_time)` to support split shifts (e.g., morning and afternoon blocks separated by lunch).

#### **Patient**
- `id`: BigInt (Primary Key)
- `name`: String
- `email`: String (Unique)
- `phone`: String

#### **Appointment**
- `id`: BigInt (Primary Key)
- `doctor_id`: Foreign Key $\rightarrow$ `Doctor.id`
- `patient_id`: Foreign Key $\rightarrow$ `Patient.id`
- `slot_start`: DateTime (Timezone-aware UTC timestamp, indexed)
- `status`: Enum / Varchar (`booked`, `cancelled`)
- `cancel_reason`: Text (Nullable, captured when cancelling)
- `created_at`: DateTime (Audit timestamp)
- `updated_at`: DateTime (Audit timestamp)

```mermaid
erDiagram
    DOCTOR ||--o{ WORKING_HOURS : "configures"
    DOCTOR ||--o{ APPOINTMENT : "attends"
    PATIENT ||--o{ APPOINTMENT : "books"

    DOCTOR {
        bigint id PK
        varchar(150) name
        varchar(254) email UK
        varchar(100) specialty
    }

    WORKING_HOURS {
        bigint id PK
        bigint doctor_id FK
        smallint day_of_week "0=Mon, 6=Sun"
        time start_time
        time end_time
    }

    PATIENT {
        bigint id PK
        varchar(150) name
        varchar(254) email UK
        varchar(20) phone
    }

    APPOINTMENT {
        bigint id PK
        bigint doctor_id FK
        bigint patient_id FK
        timestamptz slot_start "Index"
        varchar(20) status "booked | cancelled"
        text cancel_reason "Nullable"
        timestamptz created_at
        timestamptz updated_at
    }
```

### Why This Data Model Shape
- **`DoctorWorkingHours` over Static Slot Rows:** Working hours are modeled as recurring weekly rules rather than pre-generated calendar rows. This prevents database table bloat and allows schedules to be adjusted dynamically without running batch backfill migrations.
- **Implicit 30-Minute Duration:** A slot is uniquely identified by `(doctor_id, slot_start)`. Storing `end_time` is intentionally avoided because consultation duration is fixed (30 minutes), removing redundant columns that could fall out of sync.
- **Soft Cancellation:** Appointments transition to `status = 'cancelled'` rather than undergoing hard SQL `DELETE`. This preserves complete audit trails, records cancellation reasons, and enables the API to reliably return `409 Conflict` if a client attempts to cancel an already-cancelled booking.

---

## 3. High-Level Architecture & Components

```mermaid
graph TD
    Client([Web / Mobile Client]) -->|HTTPS / REST JSON| Ingress[Reverse Proxy / Cloud Ingress]
    
    subgraph API_Layer [Django REST Framework API]
        Ingress --> Views[API Views / ViewSets]
        Views --> Serializers[Request Validation Serializers]
        Serializers --> Services[Domain Service Layer]
    end

    subgraph Service_Layer [Business Logic]
        Services --> BS[BookingService]
        Services --> AS[AvailabilityService]
    end

    subgraph Data_Layer [PostgreSQL 15+]
        BS -->|Atomic Transaction + Partial Index| DB[(PostgreSQL)]
        AS -->|Read-only Query| DB
    end
```

### Why a Dedicated Service Layer?
API views remain strictly responsible for HTTP parsing, status code serialization, and response formatting. Core domain rules—such as enforcing working hour boundaries, preventing duplicate slots, and atomic slot swaps during rescheduling—reside entirely inside `BookingService` and `AvailabilityService`. This structure ensures business logic is testable in isolation without mocking HTTP request/response lifecycles.

---

## 4. Key Architectural Decisions & Concurrency Controls

### Decision 1: Preventing Double-Booking (Concurrency Control)
**The Problem:** Two patients attempt to book the exact same slot simultaneously. Both requests pass an initial `"is slot free?"` application check before either commits to the database, resulting in a double-booking race condition.

**Evaluation of Approaches:**
1. *Application-level checks (`if not exists`):* Vulnerable to race conditions under concurrent load.
2. *Pessimistic Row Locking (`Doctor.select_for_update()`):* Over-locks the entire `Doctor` record, blocking parallel bookings across unrelated days and months.
3. **Chosen Strategy:** **PostgreSQL Partial Unique Constraint + Atomic Transactions.**

```sql
CREATE UNIQUE INDEX unique_active_doctor_slot 
ON clinic_appointment (doctor_id, slot_start) 
WHERE status = 'booked';
```

- **Why this works:** PostgreSQL enforces uniqueness at the database engine level. If two concurrent requests attempt to reserve the same doctor and timestamp, one commits successfully and the second immediately triggers an `IntegrityError`, which the service maps to an `HTTP 409 Conflict`.
- When an appointment is cancelled (`status = 'cancelled'`), it drops out of the partial index automatically, making the slot bookable again without manual cleanup.

### Decision 2: Dynamic Slot Generation vs. Stored Slots
- `GET /doctors/{id}/availability/?date=YYYY-MM-DD` computes available slots on-the-fly.
- The service retrieves the doctor's `WorkingHours` for that day of the week, creates candidate 30-minute intervals, and removes any slots matching active appointments (`status = 'booked'`).
- **Advance Booking Buffer (Bonus Feature):** Slots strictly less than 60 minutes from current time (`slot_start < now + 1 hour`) are filtered out dynamically to prevent walk-in scheduling collisions.

### Decision 3: Timezone Localization
- All timestamps are stored in UTC (`USE_TZ = True`).
- Date evaluation, working hour matching, and past-time checks operate against **`Africa/Nairobi` (EAT / UTC+3)** to guarantee that a 08:00 AM slot reflects the clinic's local operational time.

### Decision 4: What We Deliberately Did Not Build (Scope Management)
- **Authentication & Authorization (RBAC):** Omitted per take-home scope specifications. In production, JWT bearer tokens would secure patient and doctor endpoints.
- **Payment Processing & SMS Gateways:** Notifications and billing hooks are deferred to event-driven consumers (e.g., Celery/RabbitMQ) once core appointment consistency is established.
- **Pre-generated Calendar Tables:** Avoided storing empty calendar slots for future years to keep database I/O lean and maintenance zero.

---

## 5. Decision Flowchart: Slot Booking Logic (`POST /appointments/`)

```mermaid
flowchart TD
    Start([POST /appointments Request]) --> V_Syntax{Valid payload structure?}
    V_Syntax -- No --> E_400[400 Bad Request]
    V_Syntax -- Yes --> V_Entity{Doctor & Patient Exist?}
    
    V_Entity -- No --> E_404[404 Not Found]
    V_Entity -- Yes --> V_Boundary{Slot on :00 or :30 & sec=0?}
    
    V_Boundary -- No --> E_422_Boundary[422 Unprocessable Entity: Slot not aligned]
    V_Boundary -- Yes --> V_LeadTime{Slot >= now + 1 hour?}
    
    V_LeadTime -- No --> E_422_Past[422 Unprocessable Entity: Past or within 1h buffer]
    V_LeadTime -- Yes --> V_Hours{Within Doctor Working Hours?}
    
    V_Hours -- No --> E_422_Hours[422 Unprocessable Entity: Outside working hours]
    V_Hours -- Yes --> DB_Tx[Begin transaction.atomic]
    
    DB_Tx --> DB_Insert[INSERT INTO clinic_appointment]
    DB_Insert --> DB_Conflict{Unique Constraint Collision?}
    
    DB_Conflict -- Yes --> Rollback[Rollback: Caught IntegrityError] --> E_409[409 Conflict: Slot already taken]
    DB_Conflict -- No --> Commit[Commit Transaction] --> Success[201 Created: Appointment Confirmed]
```

---

## 6. Sequence Diagram: Dynamic Availability Engine (`GET /doctors/{id}/availability/`)

```mermaid
sequenceDiagram
    autonumber
    actor User as Patient / Frontend
    participant API as DoctorAvailabilityView
    participant Svc as AvailabilityService
    participant DB as PostgreSQL Database

    User->>API: GET /doctors/1/availability/?date=2026-12-28
    API->>API: parse_date("2026-12-28")
    alt Invalid Date Format
        API-->>User: 422 Unprocessable Entity
    end

    API->>Svc: get_available_slots(doctor_id=1, target_date)
    Svc->>DB: Check Doctor exists
    alt Doctor does not exist
        DB-->>Svc: DoesNotExist
        Svc-->>API: raise NotFound
        API-->>User: 404 Doctor Not Found
    end

    Svc->>DB: SELECT * FROM working_hours WHERE doctor_id=1 AND day_of_week=0
    alt No working hours configured for Monday
        DB-->>Svc: None
        Svc-->>API: Return empty list []
        API-->>User: 200 OK { "available_slots": [] }
    end

    Svc->>Svc: Generate 30-min candidate intervals [08:00, 08:30, ... 16:30]
    Svc->>Svc: Filter out slots where time < (NOW + 1 Hour)
    
    Svc->>DB: SELECT slot_start FROM clinic_appointment WHERE doctor_id=1 AND slot_start >= day_start AND slot_start < day_end AND status='booked'
    DB-->>Svc: Return booked timestamps
    
    Svc->>Svc: Candidate intervals minus booked slots
    Svc-->>API: Return list of formatted times ["08:00", "11:30", "14:00"]
    API-->>User: 200 OK { "doctor_id": 1, "date": "2026-12-28", "available_slots": [...] }
```

---

## 7. Sequence Diagram: Reschedule Flow (`PATCH /appointments/{id}/reschedule/`)

```mermaid
sequenceDiagram
    autonumber
    actor Patient as Client
    participant API as Reschedule Endpoint
    participant Svc as BookingService
    participant DB as PostgreSQL Database

    Patient->>API: PATCH /appointments/{id}/reschedule/ {new_slot_start}
    API->>Svc: reschedule_appointment(id, new_slot_start)
    
    Svc->>DB: SELECT * FROM clinic_appointment WHERE id = {id}
    alt Appointment Not Found
        DB-->>Svc: null
        Svc-->>API: raise NotFound
        API-->>Patient: 404 Not Found
    else Appointment Cancelled
        DB-->>Svc: Appointment(status='cancelled')
        Svc-->>API: raise APIConflictError
        API-->>Patient: 409 Conflict ("Cannot reschedule cancelled appointment")
    end

    Svc->>Svc: validate_slot_rules(doctor, new_slot_start)
    alt Validation Fails (Within 1h / Boundary mismatch / Off-hours)
        Svc-->>API: raise APIUnprocessableEntity
        API-->>Patient: 422 Unprocessable Entity
    end

    critical Atomic Slot Swap
        Svc->>DB: BEGIN transaction.atomic
        Svc->>DB: UPDATE clinic_appointment SET slot_start = new_slot_start WHERE id = {id}
        alt Collision with Partial Unique Index
            DB-->>Svc: Raise IntegrityError
            Svc->>DB: ROLLBACK
            Svc-->>API: raise APIConflictError
            API-->>Patient: 409 Conflict ("New slot is already booked")
        else Success
            DB-->>Svc: Commit Slot Update
            Svc->>DB: COMMIT
        end
    end

    Svc-->>API: Return updated Appointment
    API-->>Patient: 200 OK (Rescheduled)
```

---

## 8. Trade-offs Summary Table

| Architectural Decision | Chosen Strategy | Alternative Considered | Reasoning |
| :--- | :--- | :--- | :--- |
| **Slot Storage** | **Dynamic Calculation** | Pre-generated `Slot` rows | Dynamic calculation keeps the database lean, eliminates stale slots when hours change, and requires no periodic generation cron jobs. |
| **Concurrency Lock** | **Postgres Partial Unique Index** | Coarse `Doctor.select_for_update()` | The partial index prevents double bookings at the database engine level without creating bottlenecks across unrelated dates. |
| **Cancellations** | **Soft Cancellation (`status = 'cancelled'`)** | Hard `DELETE` | Retains full audit history, tracks cancellation reasons, and allows the same slot to be rebooked immediately. |
| **Timezone Logic** | **UTC Storage + `Africa/Nairobi` checks** | System Local Time | Prevents server migration or container timezone drift from miscalculating booking boundaries. |

---
# Section 2: API Specification & Implementation

### API Contract Reference

| Method | Endpoint | Description | Expected Status Codes |
| :--- | :--- | :--- | :--- |
| **GET** | `/` | API discovery root with live links & schema samples | `200 OK` |
| **GET** | `/appointments/` | Interactive documentation & sample payload | `200 OK` |
| **POST** | `/appointments/` | Book a consultation slot | `201 Created`, `400 Bad Request`, `404 Not Found`, `409 Conflict`, `422 Unprocessable` |
| **GET** | `/doctors/{id}/availability/?date=YYYY-MM-DD` | Fetch all available 30-min slots | `200 OK`, `404 Not Found`, `422 Unprocessable` |
| **PATCH** | `/appointments/{id}/cancel/` | Cancel an active appointment | `200 OK`, `404 Not Found`, `409 Conflict` (if already cancelled) |
| **PATCH** | `/appointments/{id}/reschedule/` | Atomic swap to new slot | `200 OK`, `404 Not Found`, `409 Conflict`, `422 Unprocessable` |
| **GET** | `/patients/{id}/appointments/` *(Bonus)* | Upcoming appointments sorted chronologically | `200 OK`, `404 Not Found` |

---

## Sample Payloads & API Testing Guide

Evaluators can test endpoints directly using the **Django REST Framework browsable UI** at the deployed URLs or via **cURL** / Postman:

- **Base URL:** `https://clinic-booking-v0fd.onrender.com`

---

### 1. Check Doctor Availability (GET)
Returns all open 30-minute consultation slots for a doctor on a specific date (automatically excluding past slots, slots within the 1-hour advance buffer, and active bookings).

- **Endpoint:** `GET /doctors/1/availability/?date=2026-12-30`
- **cURL Command:**
  ```bash
  curl -X GET "https://clinic-booking-v0fd.onrender.com/doctors/1/availability/?date=2026-12-30"
  ```
- **Sample Response (`200 OK`):**
  ```json
  {
    "doctor_id": 1,
    "date": "2026-12-30",
    "available_slots": [
      "08:00",
      "08:30",
      "09:00",
      "09:30",
      "10:00",
      "10:30",
      "11:00",
      "11:30",
      "12:00",
      "12:30",
      "13:00",
      "13:30",
      "14:00",
      "14:30",
      "15:00",
      "15:30",
      "16:00",
      "16:30"
    ]
  }
  ```

---

### 2. Book an Appointment (POST)
Validates working hours, boundary alignment (:00 or :30), minimum 1-hour lead time, and leverages the PostgreSQL partial unique constraint to prevent double-booking.

- **Endpoint:** `POST /appointments/`
- **Headers:** `Content-Type: application/json`
- **Sample Request Payload:**
  ```json
  {
    "doctor_id": 1,
    "patient_id": 1,
    "slot_start": "2026-12-30T09:00:00Z"
  }
  ```
- **cURL Command:**
  ```bash
  curl -X POST "https://clinic-booking-v0fd.onrender.com/appointments/" \
    -H "Content-Type: application/json" \
    -d '{
      "doctor_id": 1,
      "patient_id": 1,
      "slot_start": "2026-12-30T09:00:00Z"
    }'
  ```
- **Success Response (`201 Created`):**
  ```json
  {
    "id": 1,
    "doctor_id": 1,
    "doctor_name": "Dr. Achieng Onyango",
    "patient_id": 1,
    "patient_name": "Kamau Njoroge",
    "slot_start": "2026-12-30T09:00:00Z",
    "status": "booked",
    "cancel_reason": null,
    "created_at": "2026-12-29T08:00:00.000000Z",
    "updated_at": "2026-12-29T08:00:00.000000Z"
  }
  ```
- **Conflict Handling (`409 Conflict`):**
  Submitting the exact same slot again returns:
  ```json
  {
    "slot_start": [
      "This slot is already booked."
    ]
  }
  ```

---

### 3. Cancel an Appointment (PATCH)
Cancels an active appointment with a reason. The slot becomes immediately bookable again by other patients.

- **Endpoint:** `PATCH /appointments/{id}/cancel/`
- **Headers:** `Content-Type: application/json`
- **Sample Request Payload:**
  ```json
  {
    "reason": "Patient has an emergency travel conflict"
  }
  ```
- **cURL Command:**
  ```bash
  curl -X PATCH "https://clinic-booking-v0fd.onrender.com/appointments/1/cancel/" \
    -H "Content-Type: application/json" \
    -d '{"reason": "Patient has an emergency travel conflict"}'
  ```
- **Success Response (`200 OK`):**
  ```json
  {
    "id": 1,
    "doctor_id": 1,
    "doctor_name": "Dr. Achieng Onyango",
    "patient_id": 1,
    "patient_name": "Kamau Njoroge",
    "slot_start": "2026-12-30T09:00:00Z",
    "status": "cancelled",
    "cancel_reason": "Patient has an emergency travel conflict"
  }
  ```
- **Double Cancellation Guard (`409 Conflict`):**
  Calling cancel again on an already-cancelled appointment returns:
  ```json
  {
    "detail": "Appointment is already cancelled."
  }
  ```

---

### 4. Reschedule an Appointment (PATCH)
Atomically frees the prior appointment slot and reserves the new slot within a single transaction.

- **Endpoint:** `PATCH /appointments/{id}/reschedule/`
- **Headers:** `Content-Type: application/json`
- **Sample Request Payload:**
  ```json
  {
    "new_slot_start": "2026-12-30T11:30:00Z"
  }
  ```
- **cURL Command:**
  ```bash
  curl -X PATCH "https://clinic-booking-v0fd.onrender.com/appointments/1/reschedule/" \
    -H "Content-Type: application/json" \
    -d '{"new_slot_start": "2026-12-30T11:30:00Z"}'
  ```
- **Success Response (`200 OK`):**
  ```json
  {
    "id": 1,
    "doctor_id": 1,
    "doctor_name": "Dr. Achieng Onyango",
    "patient_id": 1,
    "patient_name": "Kamau Njoroge",
    "slot_start": "2026-12-30T11:30:00Z",
    "status": "booked",
    "cancel_reason": null
  }
  ```

---

### 5. Get Upcoming Appointments for Patient (Bonus GET)
Fetches all active (`booked`) appointments for a patient from the current timestamp onwards, sorted in ascending chronological order.

- **Endpoint:** `GET /patients/1/appointments/`
- **cURL Command:**
  ```bash
  curl -X GET "https://clinic-booking-v0fd.onrender.com/patients/1/appointments/"
  ```
- **Sample Response (`200 OK`):**
  ```json
  [
    {
      "id": 1,
      "doctor_id": 1,
      "doctor_name": "Dr. Achieng Onyango",
      "patient_id": 1,
      "patient_name": "Kamau Njoroge",
      "slot_start": "2026-12-30T11:30:00Z",
      "status": "booked"
    }
  ]
  ```

---

# Section 3: Deployment & CI/CD Runbook

- **Live Application URL:** [https://clinic-booking-v0fd.onrender.com/](https://clinic-booking-v0fd.onrender.com/)
- **Target Cloud Environment:** Render Web Service (Standard Python 3.11 runtime) backed by Render Managed PostgreSQL.
- **Continuous Deployment Trigger:** Merges or direct pushes to the `main` branch.

### CI/CD Pipeline Architecture (`.github/workflows/ci-cd.yml`)
The automated pipeline is implemented using GitHub Actions:
1. **Pull Request Validation:** Every pull request opened or updated against `main` triggers the `test` job. It provisions Ubuntu, installs cached Python dependencies, and runs the entire `pytest` test suite against the SQLite test database. PR merges are blocked if any test fails.
2. **Auto-Deploy on Merge:** When code is merged into `main`, GitHub Actions executes the test runner first. Upon passing, the `deploy` step fires an authenticated POST request to Render's Deploy Hook (`RENDER_DEPLOY_HOOK` configured in repository secrets).
3. **Build & Release Protocol on Cloud:**
   - **Build Command:**
     ```bash
     pip install -r requirements.txt && python manage.py collectstatic --no-input
     ```
   - **Start Command:**
     ```bash
     python manage.py migrate && python manage.py seed_data && gunicorn clinic_project.wsgi:application --bind 0.0.0.0:$PORT
     ```
   - Database migrations and the idempotent `seed_data` command execute at start time inside Render's internal network to ensure all 5 doctors and working schedules are immediately available for evaluators.

### Environment Variables Configuration

| Variable | Local Development | Render Cloud Production | Purpose |
| :--- | :--- | :--- | :--- |
| `DEBUG` | `True` | `False` | Disables verbose tracebacks in production |
| `SECRET_KEY` | Development fallback | Cryptographically secure key | Secures cryptographic signatures |
| `DATABASE_URL` | `sqlite:///db.sqlite3` | Internal PostgreSQL Connection String | Database abstraction via `dj-database-url` |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | `.onrender.com,localhost,127.0.0.1` | Host header validation |
| `CSRF_TRUSTED_ORIGINS` | `http://localhost:8000` | `https://*.onrender.com` | Secures cross-site request verification |

### How to Run Locally

1. **Clone the repository:**
   ```bash
   git clone https://github.com/<YOUR_GITHUB_USERNAME>/<YOUR_REPO_NAME>.git
   cd <YOUR_REPO_NAME>
   ```

2. **Create and activate virtual environment:**
   ```bash
   # On macOS/Linux:
   python3 -m venv venv
   source venv/bin/activate

   # On Windows PowerShell:
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Run migrations and seed baseline data:**
   ```bash
   python manage.py migrate
   python manage.py seed_data
   ```

5. **Run automated test suite:**
   ```bash
   pytest -v
   ```

6. **Start local development server:**
   ```bash
   python manage.py runserver
   ```
   Access the interactive browsable API at `http://127.0.0.1:8000/`.

---

# Section 4: AI Reflection

### 1. What did you use AI for across the four sections?
- **Section 1 (System Design):** Brainstorming database concurrency primitives and converting domain models, appointment states, and operational flows into Mermaid.js ER, flowchart, and sequence diagrams.
- **Section 2 (API Implementation):** Generating initial boilerplate for Django REST Framework serializers, creating baseline timezone translation helper functions, and scaffolding unit test structures for `pytest`.
- **Section 3 (Deployment & CI/CD):** Writing the GitHub Actions YAML pipeline workflow, configuring WhiteNoise static asset settings, and debugging Render build vs. start execution ordering.

---

### 2. Give one example where an AI suggestion improved your work. What did you prompt it with?
- **Prompt:** *"How do I enforce that a doctor cannot be double-booked at the same slot in Django without creating table locks, while still allowing cancelled appointments to remain in the database for auditing?"*
- **Outcome:** The AI proposed utilizing a PostgreSQL **Partial Unique Constraint** (`UniqueConstraint` with `condition=models.Q(status='booked')`). Initially, I had considered an application-level existence check or a separate `Slot` availability table. The partial unique index recommendation provided an engine-level race-safe solution that automatically frees cancelled slots without requiring soft-delete workarounds or row-level table locks.

---

### 3. Give one example where AI output was wrong or incomplete and how you caught it.
- **The Issue:** The AI generated a test fixture that attempted to schedule a test appointment at `14:00 UTC`, asserting that it should succeed with `201 Created`. However, running `pytest` failed with an `HTTP 422 Unprocessable Entity`.
- **How I Caught It:** Inspecting the failure logs revealed that the application code was actually functioning correctly, but the AI-generated test assumption was flawed. Because Nairobi operates on `EAT` (UTC+3), `14:00 UTC` is `17:00 EAT`. Since the doctor's shift ends at 17:00, a 30-minute consultation starting at 17:00 finishes at 17:30—violating working hours. The validation was working as specified; the AI had written an invalid test case by conflating UTC and local business hours. I corrected the test fixture to use `11:00 UTC` (`14:00 EAT`), bringing all tests green.

---

### 4. Name two decisions you made without AI. Why did you trust your own judgment there?
1. **Dynamic Slot Calculation over Stored Slots:** AI initial scaffolding frequently defaults to pre-populating database tables with static rows for every 30-minute interval weeks in advance. I decided to compute availability dynamically from weekly recurring `WorkingHours` rules because storing static slots for 5 doctors across multiple years causes table bloat and data synchronization issues whenever schedules change.
2. **Rejection of Coarse `Doctor.select_for_update()` Locking:** A standard AI suggestion for booking race conditions is locking the entire `Doctor` table row during the transaction. I trusted my judgment to reject this because locking the doctor serializes every booking for that doctor across the entire year, creating an unnecessary bottleneck for appointments on different days. Delegating conflict detection to the partial unique index allows non-colliding appointments to book concurrently with zero head-of-line blocking.