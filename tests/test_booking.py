import pytest
from datetime import time, timedelta
from django.utils import timezone
from rest_framework.test import APIClient
from clinic.models import Doctor, Patient, WorkingHours, Appointment

@pytest.fixture
def api_client():
    return APIClient()

@pytest.fixture
def clinic_setup(db):
    doc = Doctor.objects.create(name="Achieng Onyango", email="achieng@test.com")
    patient = Patient.objects.create(name="Jane Doe", email="jane@test.com", phone="+254700000000")

    # Mon-Fri, 08:00 - 17:00
    for day in range(5):
        WorkingHours.objects.create(
            doctor=doc,
            day_of_week=day,
            start_time=time(8, 0),
            end_time=time(17, 0),
        )
    return doc, patient

@pytest.mark.django_db
def test_valid_booking_success(api_client, clinic_setup):
    doc, patient = clinic_setup
    future_date = (timezone.now() + timedelta(days=7)).replace(hour=10, minute=0, second=0, microsecond=0)
    if future_date.weekday() >= 5:
        future_date += timedelta(days=2)

    res = api_client.post("/appointments/", {
        "doctor_id": doc.id,
        "patient_id": patient.id,
        "slot_start": future_date.isoformat(),
    }, format="json")

    assert res.status_code == 201
    assert res.data["status"] == "booked"

@pytest.mark.django_db
def test_double_booking_returns_409(api_client, clinic_setup):
    doc, patient = clinic_setup
    target_slot = (timezone.now() + timedelta(days=3)).replace(hour=11, minute=30, second=0, microsecond=0)
    if target_slot.weekday() >= 5:
        target_slot += timedelta(days=2)

    Appointment.objects.create(doctor=doc, patient=patient, slot_start=target_slot, status="booked")

    res = api_client.post("/appointments/", {
        "doctor_id": doc.id,
        "patient_id": patient.id,
        "slot_start": target_slot.isoformat(),
    }, format="json")

    assert res.status_code == 409

@pytest.mark.django_db
def test_booking_within_one_hour_fails(api_client, clinic_setup):
    doc, patient = clinic_setup
    target_slot = (timezone.now() + timedelta(minutes=20)).replace(second=0, microsecond=0)

    res = api_client.post("/appointments/", {
        "doctor_id": doc.id,
        "patient_id": patient.id,
        "slot_start": target_slot.isoformat(),
    }, format="json")

    assert res.status_code == 422

@pytest.mark.django_db
def test_cancel_frees_slot_and_double_cancel_fails(api_client, clinic_setup):
    doc, patient = clinic_setup
    target_slot = (timezone.now() + timedelta(days=4)).replace(hour=9, minute=0, second=0, microsecond=0)
    if target_slot.weekday() >= 5:
        target_slot += timedelta(days=2)

    appt = Appointment.objects.create(doctor=doc, patient=patient, slot_start=target_slot, status="booked")

    # Cancel
    cancel_res = api_client.patch(f"/appointments/{appt.id}/cancel/", {"reason": "Schedule clash"}, format="json")
    assert cancel_res.status_code == 200
    assert cancel_res.data["status"] == "cancelled"

    # Repeated cancel must fail with 409
    repeat_res = api_client.patch(f"/appointments/{appt.id}/cancel/", {"reason": "Again"}, format="json")
    assert repeat_res.status_code == 409

    # Rebook same slot now succeeds
    rebook_res = api_client.post("/appointments/", {
        "doctor_id": doc.id,
        "patient_id": patient.id,
        "slot_start": target_slot.isoformat(),
    }, format="json")
    assert rebook_res.status_code == 201

@pytest.mark.django_db
def test_reschedule_appointment(api_client, clinic_setup):
    doc, patient = clinic_setup
    # slot_1: 09:00 UTC (12:00 EAT)
    slot_1 = (timezone.now() + timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)
    # slot_2: 11:00 UTC (14:00 EAT) - safely within 08:00 - 17:00 EAT
    slot_2 = (timezone.now() + timedelta(days=3)).replace(hour=11, minute=0, second=0, microsecond=0)
    
    if slot_1.weekday() >= 5:
        slot_1 += timedelta(days=2)
        slot_2 += timedelta(days=2)

    appt = Appointment.objects.create(doctor=doc, patient=patient, slot_start=slot_1, status="booked")

    res = api_client.patch(f"/appointments/{appt.id}/reschedule/", {
        "new_slot_start": slot_2.isoformat(),
    }, format="json")

    assert res.status_code == 200
    assert res.data["slot_start"].startswith(slot_2.strftime("%Y-%m-%d"))

@pytest.mark.django_db
def test_get_doctor_availability(api_client, clinic_setup):
    doc, patient = clinic_setup
    future_date = (timezone.now() + timedelta(days=5)).date()
    if future_date.weekday() >= 5:
        future_date += timedelta(days=2)

    date_str = future_date.strftime("%Y-%m-%d")
    res = api_client.get(f"/doctors/{doc.id}/availability/?date={date_str}")
    assert res.status_code == 200
    assert "available_slots" in res.data
    assert len(res.data["available_slots"]) > 0