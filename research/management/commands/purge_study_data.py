from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import User, normalise_email, normalise_id_number
from research.purge import PurgeRefused, find_scope, purge
from units.models import Unit


class Command(BaseCommand):
    help = (
        "Permanently delete students' work, results, decisions and responses, keeping "
        "anonymised results. Only shows what would happen unless --confirm is given."
    )

    def add_arguments(self, parser):
        scope = parser.add_mutually_exclusive_group(required=True)
        scope.add_argument("--student", metavar="ID", help="one student and their account")
        scope.add_argument("--unit", metavar="CODE", help="all work in one unit, not accounts")
        scope.add_argument("--all", action="store_true", help="all work and student accounts")
        parser.add_argument("--admin", required=True, metavar="EMAIL", help="who is doing this")
        parser.add_argument("--reason", required=True, help="kept forever: do not name anyone")
        parser.add_argument("--confirm", metavar="CODE", help="the code shown by the dry run")

    def handle(self, *, student, unit, admin, reason, confirm, **options):
        admin = User.objects.filter(
            email=normalise_email(admin), role=User.Role.ADMIN, is_active=True
        ).first()
        if admin is None:
            raise CommandError("--admin must be the email of an active admin account.")
        if not reason.strip():
            raise CommandError("Give a reason.")
        if student:
            person = User.objects.filter(
                id_number=normalise_id_number(student), role=User.Role.STUDENT
            ).first()
            if person is None:
                raise CommandError("No student has that registration number.")
            details = (person.name, person.email, person.id_number)
            if any(detail.lower() in reason.lower() for detail in details):
                raise CommandError("The reason is kept forever, so it must not name the student.")
        if unit:
            unit = Unit.objects.filter(code=unit.strip().upper()).first()
            if unit is None:
                raise CommandError("No unit has that code.")

        def find():
            person = student and User.objects.get(id_number=normalise_id_number(student))
            return find_scope(student=person, unit=unit, everyone=options["all"])

        scope = find()
        undecided = scope.submissions.filter(reviews=None).count()
        self.stdout.write(
            f"Submissions to delete: {scope.submissions.count()} ({undecided} without a decision)\n"
            f"Student accounts to anonymise: {len(scope.students)}"
        )
        if not scope.submissions.exists() and not scope.students:
            self.stdout.write("There is nothing to delete.")
            return
        if confirm is None:
            self.stdout.write(
                "DRY RUN: nothing was deleted. This cannot be undone, and backups are not "
                f"touched.\nTo go ahead, run the same command with --confirm {scope.code}"
            )
            return
        stamp = timezone.now().strftime("%Y%m%d-%H%M%S-%f")
        path = Path(settings.RESEARCH_DIR) / f"anonymised-results-{stamp}.csv"
        try:
            failed = purge(find, confirm, admin, reason.strip(), path)
        except PurgeRefused as error:
            raise CommandError(str(error)) from None
        if path.exists():
            self.stdout.write(f"Anonymised results: {path}")
        if failed:
            names = "\n".join(failed)
            raise CommandError(
                f"The database is done, but delete these files in {settings.MEDIA_ROOT} "
                f"by hand:\n{names}"
            )
        self.stdout.write(
            "Deleted. Now delete old backups too, or the data can come back from them."
        )
