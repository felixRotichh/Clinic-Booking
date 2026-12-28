from django.db import models
from django.utils.translation import gettext_lazy as _

class Doctor(models.Model):
    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    specialty = models.CharField(max_length=100, blank=True, default="General Practitioner")

    def __str__(self):
        return f"Dr. {self.name}"


class WorkingHours(models.Model):
    class DayOfWeek(models.IntegerChoices):
        MONDAY = 0, _("Monday")
        TUESDAY = 1, _("Tuesday")
        WEDNESDAY = 2, _("Wednesday")
        THURSDAY = 3, _("Thursday")
        FRIDAY = 4, _("Friday")
        SATURDAY = 5, _("Saturday")
        SUNDAY = 6, _("Sunday")

    doctor = models.ForeignKey(Doctor, related_name="working_hours", on_delete=models.CASCADE)
    day_of_week = models.IntegerField(choices=DayOfWeek.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()

    class Meta:
        # Allows split shifts (e.g. morning and afternoon blocks separated by lunch)
        unique_together = ("doctor", "day_of_week", "start_time")

    def __str__(self):
        return f"{self.doctor.name} - Day {self.day_of_week} ({self.start_time}-{self.end_time})"


class Patient(models.Model):
    name = models.CharField(max_length=150)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20)

    def __str__(self):
        return self.name


class Appointment(models.Model):
    class Status(models.TextChoices):
        BOOKED = "booked", _("Booked")
        CANCELLED = "cancelled", _("Cancelled")

    doctor = models.ForeignKey(Doctor, related_name="appointments", on_delete=models.PROTECT)
    patient = models.ForeignKey(Patient, related_name="appointments", on_delete=models.PROTECT)
    slot_start = models.DateTimeField(db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.BOOKED)
    cancel_reason = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            # Partial unique index: prevents duplicate active bookings for the same slot
            models.UniqueConstraint(
                fields=["doctor", "slot_start"],
                condition=models.Q(status="booked"),
                name="unique_active_doctor_slot",
            )
        ]

    def __str__(self):
        return f"{self.doctor.name} - {self.slot_start} ({self.status})"