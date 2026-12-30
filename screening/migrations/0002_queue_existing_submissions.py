from django.db import migrations


def queue_existing(apps, schema_editor):
    """Submissions made before the queue existed still need screening."""
    Submission = apps.get_model("submissions", "Submission")
    ScreeningJob = apps.get_model("screening", "ScreeningJob")
    ScreeningJob.objects.bulk_create(
        ScreeningJob(submission=submission) for submission in Submission.objects.order_by("pk")
    )


class Migration(migrations.Migration):
    dependencies = [("screening", "0001_initial")]
    operations = [migrations.RunPython(queue_existing, migrations.RunPython.noop)]
