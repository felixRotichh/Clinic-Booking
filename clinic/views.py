from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.utils.dateparse import parse_date
from django.utils import timezone
from rest_framework.exceptions import NotFound
from rest_framework.decorators import api_view
from .services import BookingService, AvailabilityService
from .exceptions import UnprocessableEntityError
from .serializers import (
    BookAppointmentSerializer,
    CancelAppointmentSerializer,
    RescheduleAppointmentSerializer,
    AppointmentDetailSerializer,
)
from .models import Appointment, Patient


class AppointmentCreateView(APIView):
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
        return Response({"doctor_id": id, "date": date_param, "available_slots": slots})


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
    """Bonus Endpoint: Upcoming appointments for a patient sorted by date."""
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
        return Response(AppointmentDetailSerializer(upcoming, many=True).data)

@api_view(["GET"])
def api_root(request):
    """
    API Root landing page for evaluators.
    """
    return Response({
        "status": "online",
        "service": "Savannah Informatics Clinic Booking API",
        "quick_links": {
            "doctor_1_availability": request.build_absolute_uri("/doctors/1/availability/?date=2026-12-29"),
            "book_appointment_form": request.build_absolute_uri("/appointments/"),
            "patient_1_upcoming_appointments": request.build_absolute_uri("/patients/1/appointments/"),
            "admin_portal": request.build_absolute_uri("/admin/"),
        },
        "instructions": "Use POST on /appointments/ to book, PATCH on /appointments/{id}/cancel/ to cancel, and PATCH on /appointments/{id}/reschedule/ to reschedule."
    })