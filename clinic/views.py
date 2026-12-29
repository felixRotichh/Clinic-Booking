from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.decorators import api_view
from django.utils.dateparse import parse_date
from django.utils import timezone
from rest_framework.exceptions import NotFound

from .services import BookingService, AvailabilityService
from .exceptions import UnprocessableEntityError
from .serializers import (
    BookAppointmentSerializer,
    CancelAppointmentSerializer,
    RescheduleAppointmentSerializer,
    AppointmentDetailSerializer,
)
from .models import Appointment, Patient


@api_view(["GET"])
def api_root(request):
    """
    API Root landing page for evaluators.
    """
    return Response({
        "service": "Clinic Booking API",
        "status": "online",
        "quick_test_links": {
            "doctor_1_availability": request.build_absolute_uri("/doctors/1/availability/?date=2026-12-30"),
            "patient_1_upcoming_appointments": request.build_absolute_uri("/patients/1/appointments/"),
            "book_appointment_ui": request.build_absolute_uri("/appointments/"),
            "admin_portal": request.build_absolute_uri("/admin/"),
        },
        "sample_payloads": {
            "POST /appointments/": {
                "doctor_id": 1,
                "patient_id": 1,
                "slot_start": "2026-12-30T09:00:00Z"
            },
            "PATCH /appointments/{id}/cancel/": {
                "reason": "Patient schedule clash"
            },
            "PATCH /appointments/{id}/reschedule/": {
                "new_slot_start": "2026-12-30T11:30:00Z"
            }
        }
    })


class AppointmentCreateView(APIView):
    """
    POST /appointments/ - Book an appointment.
    GET  /appointments/ - Display documentation & sample booking payload.
    """
    def get(self, request):
        return Response({
            "message": "Send a POST request with the JSON body below to book a consultation slot.",
            "sample_payload": {
                "doctor_id": 1,
                "patient_id": 1,
                "slot_start": "2026-12-30T09:00:00Z"
            },
            "validation_rules": [
                "Must align to :00 or :30 minute boundaries",
                "Must be at least 1 hour in advance of current time",
                "Must fall within doctor's working hours (Mon-Fri 08:00 - 17:00 EAT)",
                "Slot must not be already booked (enforced by DB partial unique index)"
            ]
        }, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = BookAppointmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        appointment = BookingService.book_slot(
            doctor_id=serializer.validated_data["doctor_id"],
            patient_id=serializer.validated_data["patient_id"],
            slot_start=serializer.validated_data["slot_start"],
        )
        return Response(AppointmentDetailSerializer(appointment).data, status=status.HTTP_201_CREATED)


class DoctorAvailabilityView(APIView):
    def get(self, request, id):
        date_param = request.query_params.get("date")
        if not date_param:
            raise UnprocessableEntityError({"date": "The 'date' query parameter is required (YYYY-MM-DD)."})

        parsed_date = parse_date(date_param)
        if not parsed_date:
            raise UnprocessableEntityError({"date": "Invalid date format. Expected YYYY-MM-DD."})

        slots = AvailabilityService.get_available_slots(doctor_id=id, target_date=parsed_date)
        return Response({
            "doctor_id": id,
            "date": date_param,
            "available_slots": slots
        }, status=status.HTTP_200_OK)


class AppointmentCancelView(APIView):
    def patch(self, request, id):
        serializer = CancelAppointmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        appointment = BookingService.cancel_appointment(
            appointment_id=id,
            reason=serializer.validated_data["reason"],
        )
        return Response(AppointmentDetailSerializer(appointment).data, status=status.HTTP_200_OK)


class AppointmentRescheduleView(APIView):
    def patch(self, request, id):
        serializer = RescheduleAppointmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        appointment = BookingService.reschedule_appointment(
            appointment_id=id,
            new_slot_start=serializer.validated_data["new_slot_start"],
        )
        return Response(AppointmentDetailSerializer(appointment).data, status=status.HTTP_200_OK)


class PatientUpcomingAppointmentsView(APIView):
    def get(self, request, id):
        if not Patient.objects.filter(pk=id).exists():
            raise NotFound({"patient_id": "Patient not found."})

        now = timezone.now()
        upcoming = (
            Appointment.objects.filter(
                patient_id=id,
                status=Appointment.Status.BOOKED,
                slot_start__gte=now,
            )
            .select_related("doctor", "patient")
            .order_by("slot_start")
        )
        return Response(AppointmentDetailSerializer(upcoming, many=True).data, status=status.HTTP_200_OK)