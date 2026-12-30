from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_safe

from audit.models import AuditEvent, record
from screening.features import FEATURES
from submissions.models import Submission
from submissions.verification import check_submission

from . import rules
from .forms import ResponseForm, ReviewForm
from .models import Reopening


def get_submission(request, pk, role=None):
    queryset = Submission.objects.visible_to(request.user).select_related(
        "assignment__unit", "student", "job", "text_result"
    )
    submission = get_object_or_404(queryset, pk=pk)
    if role and request.user.role != role:
        raise PermissionDenied
    return submission


def render_report(request, submission, review_form=None, response_form=None, status=200):
    user = request.user
    result = getattr(submission, "text_result", None)
    newer = submission.assignment.submissions.filter(
        student=submission.student, version__gt=submission.version
    )
    context = {
        "submission": submission,
        "record": submission.record,
        "record_problems": check_submission(submission),
        "finished": rules.screening_finished(submission),
        "result": result,
        "features": [(f, result.features.get(f.key)) for f in FEATURES]
        if result and result.features
        else [],
        "reviews": submission.reviews.select_related("lecturer"),
        "responses": submission.responses.all(),
        "newer_exists": newer.exists(),
        "closed": rules.is_closed(submission.assignment, submission.student),
    }
    if user.role == user.Role.LECTURER:
        context["review_form"] = review_form or ReviewForm()
    else:
        context["response_form"] = response_form or ResponseForm()
    return render(request, "reviews/report.html", context, status=status)


@require_safe
def report(request, pk):
    submission = get_submission(request, pk)
    if not rules.can_open_report(request.user, submission):
        raise PermissionDenied
    response = render_report(request, submission)
    # Recorded after rendering, so a page that failed to load does not count as read.
    if request.method == "GET":
        record(request.user, AuditEvent.Action.REPORT_VIEW, submission)
    return response


@require_POST
def decide(request, pk):
    submission = get_submission(request, pk, role=request.user.Role.LECTURER)
    if not rules.has_opened_report(request.user, submission):
        messages.error(request, "Read the finished evidence report before recording a decision.")
        return redirect("report", pk)
    form = ReviewForm(request.POST)
    if not form.is_valid():
        return render_report(request, submission, review_form=form, status=422)
    with transaction.atomic():
        Submission.objects.select_for_update().get(pk=pk)  # One decision at a time.
        latest = submission.reviews.first()
        new = (request.user.pk, form.cleaned_data["decision"], form.cleaned_data["notes"])
        # Pressing the button twice must not record the same decision twice.
        if latest is None or (latest.lecturer_id, latest.decision, latest.notes) != new:
            form.instance.submission = submission
            form.instance.lecturer = request.user
            form.save()
            record(
                request.user,
                AuditEvent.Action.DECISION,
                submission,
                decision=form.instance.decision,
            )
    messages.success(
        request, "Your decision has been recorded. The student can now see this report."
    )
    return redirect("report", pk)


@require_POST
def reopen(request, pk):
    submission = get_submission(request, pk, role=request.user.Role.LECTURER)
    if rules.is_closed(submission.assignment, submission.student):
        with transaction.atomic():
            Reopening.objects.create(submission=submission, lecturer=request.user)
            record(request.user, AuditEvent.Action.REOPEN, submission)
        messages.success(request, "The student can now submit a new version.")
    return redirect("report", pk)


@require_POST
def respond(request, pk):
    submission = get_submission(request, pk, role=request.user.Role.STUDENT)
    if not rules.can_open_report(request.user, submission):
        raise PermissionDenied
    form = ResponseForm(request.POST)
    if not form.is_valid():
        return render_report(request, submission, response_form=form, status=422)
    with transaction.atomic():
        Submission.objects.select_for_update().get(pk=pk)
        latest = submission.responses.last()
        if latest is None or latest.text != form.cleaned_data["text"]:
            form.instance.submission = submission
            form.save()
            record(request.user, AuditEvent.Action.RESPONSE, submission)
    messages.success(request, "Your response has been sent to your lecturer.")
    return redirect("report", pk)
