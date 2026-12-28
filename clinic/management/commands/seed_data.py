from datetime import time
from django.core.management.base import BaseCommand
from clinic.models import Doctor, Patient, WorkingHours

class Command(BaseCommand):
    help = "Seed database with 5 doctors, schedules, and sample patient"

    def handle(self, *args, **kwargs):
        doctors_data = [
            ("Dr. Achieng Onyango", "achieng@savannahclinic.com", "Pediatrics"),
            ("Dr. Mwangi Kariuki", "mwangi@savannahclinic.com", "General Practice"),
            ("Dr. Fatuma Hassan", "fatuma@savannahclinic.com", "Dermatology"),
            ("Dr. Brian Kiprop", "brian@savannahclinic.com", "Cardiology"),
            ("Dr. Njeri Waweru", "njeri@savannahclinic.com", "Internal Medicine"),
        ]

        for name, email, spec in doctors_data:
            doctor, _ = Doctor.objects.get_or_create(email=email, defaults={"name": name, "specialty": spec})
            # Monday to Friday: 08:00 - 17:00
            for day in range(5):
                WorkingHours.objects.get_or_create(
                    doctor=doctor,
                    day_of_week=day,
                    start_time=time(8, 0),
                    defaults={"end_time": time(17, 0)},
                )

        Patient.objects.get_or_create(
            email="patient.kamau@example.com",
            defaults={"name": "Kamau Njoroge", "phone": "+254712345678"},
        )
        self.stdout.write(self.style.SUCCESS("Successfully seeded 5 doctors and sample patient!"))