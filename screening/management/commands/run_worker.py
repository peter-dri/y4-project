import signal
import threading

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections, connection

from materials.embedding import available
from materials.processing import compare_next_result, prepare_next_material
from screening.queue import recover_abandoned
from screening.worker import run_one


class Command(BaseCommand):
    help = "Screen waiting submissions. Runs until stopped."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="stop when nothing is waiting")
        parser.add_argument("--poll", type=float, default=2.0, help="seconds between checks")

    def next_step(self):
        """Do one piece of work and describe it, or return None if nothing is waiting."""
        if material := prepare_next_material():
            return f"Course material {material.pk}: {material.status}"
        if result := compare_next_result():
            return f"Submission {result.submission_id}: compared with course materials"
        if job := run_one():
            return f"Submission {job.submission_id}: {job.status}"
        return None

    def handle(self, *, once, poll, **options):
        stop = threading.Event()
        if not once:
            for name in (signal.SIGINT, signal.SIGTERM):
                signal.signal(name, lambda *args: stop.set())
            self.stdout.write("Worker started. Press Ctrl+C to stop after the current file.")
        if not available():
            self.stdout.write(
                "Course materials will wait: the matching model is not installed. See the README."
            )
        while not stop.is_set():
            done = None
            try:
                if not once:
                    close_old_connections()
                recover_abandoned()
                done = self.next_step()
            except DatabaseError as error:
                if once:
                    raise
                self.stderr.write(f"Database problem, trying again: {type(error).__name__}")
                connection.close()
                stop.wait(max(poll, 5))
                continue
            if done:
                self.stdout.write(done)
            elif once:
                break
            else:
                stop.wait(poll)
        self.stdout.write("Worker stopped.")
