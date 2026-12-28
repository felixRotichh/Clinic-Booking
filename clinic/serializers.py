import zoneinfo
from rest_framework import serializers
from .models import Appointment

NAIROBI_TZ = zoneinfo.ZoneInfo("Africa/Nairobi")


class BookAppointmentSerializer(serializers.Serializer):
    doctor_id = serializers.IntegerField(required=True)
    patient_id = serializers.IntegerField(required=True)
    slot_start = serializers.DateTimeField(required=True, default_timezone=NAIROBI_TZ)


class CancelAppointmentSerializer(serializers.Serializer):
    reason = serializers.CharField(required=True, min_length=3, allow_blank=False)


class RescheduleAppointmentSerializer(serializers.Serializer):
    new_slot_start = serializers.DateTimeField(required=True, default_timezone=NAIROBI_TZ)


class AppointmentDetailSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source="doctor.name", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)

    class Meta:
        model = Appointment
        fields = [
            "id",
            "doctor_id",
            "doctor_name",
            "patient_id",
            "patient_name",
            "slot_start",
            "status",
            "cancel_reason",
            "created_at",
            "updated_at",
        ]