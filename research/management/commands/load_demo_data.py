import io
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path

import cv2
import numpy as np
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from docx import Document

from accounts.models import User
from audit.models import AuditEvent, record
from materials.services import add_material
from reviews.models import Review, StudentResponse
from submissions.models import Assignment
from submissions.services import submit
from units.models import Enrolment, Unit, UnitLecturer

CODE = "DEMO 101"
PEOPLE = [
    ("admin", "Demo Admin", "admin"),
    ("lecturer", "Demo Lecturer", "lecturer"),
    ("student1", "Demo Student One", "student"),
    ("student2", "Demo Student Two", "student"),
    ("student3", "Demo Student Three", "student"),
]
NOTES = [
    "DEMO DATA: made-up lecture notes on soil and water",
    "Surface runoff detaches soil particles and carries the fertile topsoil downhill, which "
    "lowers crop yields over time.",
    "Agroforestry places trees on field boundaries. Their roots bind the soil and their leaves "
    "soften the force of heavy rain.",
    "Bench terraces shorten a slope and slow the water, but building them takes a great deal of "
    "labour.",
    "A farm pond stores water from the rainy season. It must be lined or the water will seep "
    "away before the dry months.",
]
ESSAY_ONE = [
    "DEMO DATA. This essay was made up to show how the platform works.",
    "Every rainy season our village loses soil. The water runs down the slope behind the school, "
    "turns brown, and leaves small channels across the fields. By the time the rain stops, the "
    "best soil is in the river. What is left is pale and hard, and maize grows badly in it.",
    "Farmers have several ways to slow this down. Some plant trees along the edges of their "
    "land. The roots hold the ground together, and the leaves break the fall of the rain. My "
    "neighbour planted a row of grevillea six years ago; today the channel beside it is almost "
    "gone. Trees take time, though, and a family that rents its land may not want to wait.",
    "Terraces work faster. They cut a long slope into short steps, so the water never gathers "
    "speed. Building them is heavy work. In our area people solve this by helping each other: "
    "ten households spend one Saturday on each farm until all ten are finished.",
    "Which method is better? I do not think there is one answer. A steep farm may need terraces "
    "this year and trees for the next twenty. What matters most is starting before the soil is "
    "gone, because it returns very slowly. The county could help by lending tools, and by "
    "training one person in each village to show the others how to measure a slope.",
]
ESSAY_TWO = [
    "DEMO DATA. This essay was made up to show how the platform works.",
    "Water is the main problem for farmers in dry areas. It rains heavily for a few weeks and "
    "then hardly at all. A pond can keep some of that rain for the dry months. If it has no "
    "lining, most of the water sinks into the ground before anyone can use it.",
    "Plastic lining costs money. Clay is cheaper, but it cracks when the pond dries out. Several "
    "farmers can share one large pond, and share the cost as well. They then have to agree on "
    "who takes water, when, and how much. My uncle says the digging was easier than the meetings!",
    "Smaller steps help too. Mulch keeps the soil damp; so does planting in shallow pits. These "
    "cost almost nothing except time. I would begin with them, save for two seasons, and then "
    "build the pond with other families who have shown that they can work together.",
    "In the end the best plan depends on the people as much as on the land. A pond that nobody "
    "looks after becomes a hole full of weeds. A small idea that everyone follows can carry a "
    "whole village through a bad year, and it can be repeated in the next village without "
    "waiting for a grant or a machine to arrive from the city.",
]


def document(blocks, name):
    file = Document()
    for block in blocks:
        file.add_paragraph(block)
    buffer = io.BytesIO()
    file.save(buffer)
    return SimpleUploadedFile(name, buffer.getvalue())


def video(name):
    """Six seconds of a drawn scene. There is no person in it."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (640, 360))
        for number in range(60):
            image = np.full((360, 640, 3), (235, 225, 205), "u1")
            cv2.rectangle(image, (0, 260), (640, 360), (70, 130, 90), -1)
            cv2.circle(image, (60 + number * 8, 80), 30, (60, 200, 240), -1)
            cv2.putText(image, "DEMO DATA", (200, 200), 0, 1.4, (60, 60, 60), 3)
            writer.write(image)
        writer.release()
        return SimpleUploadedFile(name, path.read_bytes())


class Command(BaseCommand):
    help = "Create a made-up unit with accounts, work, a decision and a response. Development only."

    def handle(self, **options):
        if not settings.DEBUG:
            raise CommandError("Demo accounts are only for development (DJANGO_DEBUG=true).")
        people, passwords = {}, {}
        for key, name, role in PEOPLE:
            email = f"demo-{key}@example.org"
            person, _ = User.objects.get_or_create(
                email=email, defaults={"name": name, "id_number": f"DEMO/{key}", "role": role}
            )
            passwords[email] = secrets.token_urlsafe(9)
            person.set_password(passwords[email])
            person.save()
            people[key] = person
        if not Unit.objects.filter(code=CODE).exists():
            self.create_work(people)
            call_command("run_worker", "--once", stdout=self.stdout)
            self.create_decision(people)
        self.stdout.write("\nEverything here is made up. Sign in with:")
        for email, password in passwords.items():
            self.stdout.write(f"  {email}  {password}")
        self.stdout.write("Run this again to get new passwords.")

    def create_work(self, people):
        unit = Unit.objects.create(code=CODE, title="Demo unit (made-up data)")
        UnitLecturer.objects.create(unit=unit, lecturer=people["lecturer"])
        for key in ("student1", "student2", "student3"):
            Enrolment.objects.create(unit=unit, student=people[key])
        due = timezone.now() + timedelta(days=30)
        essay = Assignment.objects.create(
            unit=unit,
            title="Demo essay: looking after soil and water",
            instructions="Describe one problem that farmers face and how it could be solved.",
            due_at=due,
        )
        talk = Assignment.objects.create(
            unit=unit, title="Demo video talk", due_at=due, accepts_text=False, accepts_video=True
        )
        add_material(
            unit, None, people["lecturer"], document(NOTES, "Demo lecture notes.docx"), ".docx"
        )
        for key, blocks in (("student1", ESSAY_ONE), ("student2", ESSAY_TWO)):
            submit(essay, people[key], document(blocks, f"demo-{key}.docx"), "text", ".docx")
        submit(talk, people["student1"], video("demo-talk.mp4"), "video", ".mp4")

    def create_decision(self, people):
        """The first essay shows a finished review. The others wait for the lecturer."""
        submission = people["student1"].submissions.filter(kind="text").get()
        record(people["lecturer"], AuditEvent.Action.REPORT_VIEW, submission, demo=True)
        Review.objects.create(
            submission=submission,
            lecturer=people["lecturer"],
            decision=Review.Decision.DISCUSS,
            notes="Demo note: please bring your plan and first draft to our next meeting.",
        )
        record(people["lecturer"], AuditEvent.Action.DECISION, submission, decision="discuss")
        StudentResponse.objects.create(
            submission=submission, text="Demo response: thank you, I will bring both."
        )
        record(people["student1"], AuditEvent.Action.RESPONSE, submission)
