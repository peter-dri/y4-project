import signal
import threading

from django.core.management.base import BaseCommand
from django.db import DatabaseError, close_old_connections, connection

from screening.queue import recover_abandoned
from screening.worker import run_one


class Command(BaseCommand):
    help = "Screen waiting submissions. Runs until stopped."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="stop when nothing is waiting")
        parser.add_argument("--poll", type=float, default=2.0, help="seconds between checks")

    def handle(self, *, once, poll, **options):
        stop = threading.Event()
        if not once:
            for name in (signal.SIGINT, signal.SIGTERM):
                signal.signal(name, lambda *args: stop.set())
            self.stdout.write("Worker started. Press Ctrl+C to stop after the current file.")
        while not stop.is_set():
            job = None
            try:
                if not once:
                    close_old_connections()
                recover_abandoned()
                job = run_one()
            except DatabaseError as error:
                if once:
                    raise
                self.stderr.write(f"Database problem, trying again: {type(error).__name__}")
                connection.close()
                stop.wait(max(poll, 5))
                continue
            if job:
                self.stdout.write(f"Submission {job.submission_id}: {job.status}")
            elif once:
                break
            else:
                stop.wait(poll)
        self.stdout.write("Worker stopped.")
