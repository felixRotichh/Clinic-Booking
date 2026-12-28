from django.contrib import admin
from .models import Doctor, WorkingHours, Patient, Appointment

@admin.register(Doctor)
class DoctorAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "email", "specialty")
    search_fields = ("name", "email", "specialty")

@admin.register(WorkingHours)
class WorkingHoursAdmin(admin.ModelAdmin):
    list_display = ("doctor", "day_of_week", "start_time", "end_time")
    list_filter = ("day_of_week", "doctor")

@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("id", "name", "email", "phone")
    search_fields = ("name", "email", "phone")

@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ("id", "doctor", "patient", "slot_start", "status", "created_at")
    list_filter = ("status", "doctor")
    search_fields = ("doctor__name", "patient__name", "cancel_reason")