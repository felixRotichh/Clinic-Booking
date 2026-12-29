from django.urls import path
from .views import (
    api_root,
    AppointmentCreateView,
    DoctorAvailabilityView,
    AppointmentCancelView,
    AppointmentRescheduleView,
    PatientUpcomingAppointmentsView,
)

urlpatterns = [
    path("", api_root, name="api-root"),  # Solves the 404 on the root domain
    path("appointments/", AppointmentCreateView.as_view(), name="appointment-create"),
    path("doctors/<int:id>/availability/", DoctorAvailabilityView.as_view(), name="doctor-availability"),
    path("appointments/<int:id>/cancel/", AppointmentCancelView.as_view(), name="appointment-cancel"),
    path("appointments/<int:id>/reschedule/", AppointmentRescheduleView.as_view(), name="appointment-reschedule"),
    path("patients/<int:id>/appointments/", PatientUpcomingAppointmentsView.as_view(), name="patient-appointments"),
]