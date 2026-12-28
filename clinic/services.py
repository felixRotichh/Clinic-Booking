from datetime import datetime, timedelta, time, timezone as dt_timezone
import zoneinfo
from django.db import transaction, IntegrityError
from django.utils import timezone
from rest_framework.exceptions import NotFound

from .models import Doctor, Patient, Appointment, WorkingHours
from .exceptions import ConflictError, UnprocessableEntityError

NAIROBI_TZ = zoneinfo.ZoneInfo("Africa/Nairobi")
SLOT_DURATION = timedelta(minutes=30)


class BookingService:
    @classmethod
    def validate_slot_rules(cls, doctor: Doctor, slot_start: datetime):
        if timezone.is_naive(slot_start):
            slot_start = timezone.make_aware(slot_start, dt_timezone.utc)

        local_slot = slot_start.astimezone(NAIROBI_TZ)
        now_local = timezone.now().astimezone(NAIROBI_TZ)

        # 1. 30-minute boundary alignment check (:00 or :30, 00 sec)
        if local_slot.minute not in (0, 30) or local_slot.second != 0 or local_slot.microsecond != 0:
            raise UnprocessableEntityError({"slot_start": "Appointments must start precisely on the hour or half-hour."})

        # 2. Past check
        if local_slot <= now_local:
            raise UnprocessableEntityError({"slot_start": "Cannot book a slot in the past."})

        # 3. Bonus rule: 1-hour advance buffer
        if local_slot < now_local + timedelta(hours=1):
            raise UnprocessableEntityError({"slot_start": "Appointments must be booked at least 1 hour in advance."})

        # 4. Doctor working hours verification
        weekday = local_slot.weekday()
        schedules = WorkingHours.objects.filter(doctor=doctor, day_of_week=weekday)
        if not schedules.exists():
            raise UnprocessableEntityError({"slot_start": f"Dr. {doctor.name} does not work on {local_slot.strftime('%A')}s."})

        slot_time = local_slot.time()
        slot_end_time = (local_slot + SLOT_DURATION).time()

        fits_schedule = any(
            s.start_time <= slot_time and slot_end_time <= s.end_time 
            for s in schedules
        )
        if not fits_schedule:
            raise UnprocessableEntityError({"slot_start": "Slot falls outside doctor's working hours."})

    @classmethod
    def book_slot(cls, doctor_id: int, patient_id: int, slot_start: datetime) -> Appointment:
        try:
            doctor = Doctor.objects.get(pk=doctor_id)
        except Doctor.DoesNotExist:
            raise NotFound({"doctor_id": "Doctor not found."})

        try:
            patient = Patient.objects.get(pk=patient_id)
        except Patient.DoesNotExist:
            raise NotFound({"patient_id": "Patient not found."})

        cls.validate_slot_rules(doctor, slot_start)

        try:
            with transaction.atomic():
                return Appointment.objects.create(
                    doctor=doctor,
                    patient=patient,
                    slot_start=slot_start,
                    status=Appointment.Status.BOOKED,
                )
        except IntegrityError as exc:
            raise ConflictError({"slot_start": "This slot is already booked."}) from exc

    @classmethod
    def cancel_appointment(cls, appointment_id: int, reason: str) -> Appointment:
        try:
            appointment = Appointment.objects.get(pk=appointment_id)
        except Appointment.DoesNotExist:
            raise NotFound({"detail": "Appointment not found."})

        if appointment.status == Appointment.Status.CANCELLED:
            raise ConflictError({"detail": "Appointment is already cancelled."})

        appointment.status = Appointment.Status.CANCELLED
        appointment.cancel_reason = reason
        appointment.save(update_fields=["status", "cancel_reason", "updated_at"])
        return appointment

    @classmethod
    def reschedule_appointment(cls, appointment_id: int, new_slot_start: datetime) -> Appointment:
        try:
            appointment = Appointment.objects.get(pk=appointment_id)
        except Appointment.DoesNotExist:
            raise NotFound({"detail": "Appointment not found."})

        if appointment.status == Appointment.Status.CANCELLED:
            raise ConflictError({"detail": "Cannot reschedule an appointment that has been cancelled."})

        cls.validate_slot_rules(appointment.doctor, new_slot_start)

        try:
            with transaction.atomic():
                # Lock row during reschedule transition to serialize concurrent updates
                locked_appointment = Appointment.objects.select_for_update().get(pk=appointment_id)
                locked_appointment.slot_start = new_slot_start
                locked_appointment.save(update_fields=["slot_start", "updated_at"])
                return locked_appointment
        except IntegrityError as exc:
            raise ConflictError({"new_slot_start": "The target slot is already booked."}) from exc


class AvailabilityService:
    @classmethod
    def get_available_slots(cls, doctor_id: int, target_date) -> list[str]:
        try:
            doctor = Doctor.objects.get(pk=doctor_id)
        except Doctor.DoesNotExist:
            raise NotFound({"detail": "Doctor not found."})

        weekday = target_date.weekday()
        schedules = WorkingHours.objects.filter(doctor=doctor, day_of_week=weekday)
        if not schedules.exists():
            return []

        # Timezone-safe start and end timestamps for the requested day in Nairobi
        day_start = datetime.combine(target_date, time.min, tzinfo=NAIROBI_TZ)
        day_end = day_start + timedelta(days=1)

        now_local = timezone.now().astimezone(NAIROBI_TZ)
        min_allowed_time = now_local + timedelta(hours=1)

        # Query booked slots using explicit timestamp range
        booked_appointments = Appointment.objects.filter(
            doctor=doctor,
            slot_start__gte=day_start,
            slot_start__lt=day_end,
            status=Appointment.Status.BOOKED,
        ).values_list("slot_start", flat=True)

        booked_local_times = {
            dt.astimezone(NAIROBI_TZ).strftime("%H:%M") for dt in booked_appointments
        }

        available = []
        for schedule in schedules:
            cursor = datetime.combine(target_date, schedule.start_time, tzinfo=NAIROBI_TZ)
            schedule_end = datetime.combine(target_date, schedule.end_time, tzinfo=NAIROBI_TZ)

            while cursor + SLOT_DURATION <= schedule_end:
                slot_time_str = cursor.strftime("%H:%M")
                if cursor >= min_allowed_time and slot_time_str not in booked_local_times:
                    available.append(slot_time_str)
                cursor += SLOT_DURATION

        return sorted(available)