from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST, require_safe

from audit.models import AuditEvent, record
from screening.features import FEATURES
from screening.models import VideoFrame
from screening.scoring import TITLES, is_flagged, show_rate
from submissions.models import Submission
from submissions.verification import check_submission

from . import rules
from .forms import ResponseForm, ReviewForm
from .models import Reopening


def get_submission(request, pk, role=None):
    queryset = Submission.objects.visible_to(request.user).select_related(
        "assignment__unit",
        "student",
        "job",
        "text_result__model_version",
        "video_result__model_version",
    )
    submission = get_object_or_404(queryset, pk=pk)
    if role and request.user.role != role:
        raise PermissionDenied
    return submission


def describe_score(result):
    """Everything needed to explain a score, or None. A score never appears without it."""
    if result is None or result.risk_score is None:
        return None
    model = result.model_version
    try:
        artifact = model.load()
    except ValueError:
        return None
    return {
        "value": result.risk_score,
        "threshold": artifact["model"]["threshold"],
        "flagged": is_flagged(artifact["model"], result.risk_score),
        "base": artifact["model"]["intercept"],
        "version": model.version,
        "ranges": artifact["ranges"],
        "synthetic": model.is_synthetic,
        "accuracy": [
            {
                "title": TITLES[name],
                "false_positives": show_rate(model.metrics[name]["model"]["false_positive_rate"]),
                "false_negatives": show_rate(model.metrics[name]["model"]["false_negative_rate"]),
            }
            for name in TITLES
            if name in model.metrics
        ],
    }


def feature_rows(result, score):
    if result is None or not result.features:
        return []
    rows = []
    for feature in FEATURES:
        value = result.features.get(feature.key)
        row = {"feature": feature, "value": value}
        if score:
            low, high = score["ranges"][feature.key]
            contribution = result.contributions[feature.key]
            row |= {
                "low": low,
                "high": high,
                "outside": not low <= value <= high,
                "contribution": contribution,
                "raises": contribution > 0,
                "negligible": abs(contribution) < 0.005,  # Shown as 0.00.
            }
        rows.append(row)
    return rows


def course_matches(result):
    if result is None:
        return []
    matches = result.matches.select_related("chunk__material")
    return matches.defer("chunk__embedding", "chunk__material__extracted_text")


PREVIEW_FRAMES = 12


def describe_video(result):
    """The frames to show and, if a model was used, what it counted."""
    if result is None:
        return None
    frames = list(result.frames.all())
    context = {"result": result, "frames": frames, "scored": False}
    if result.mode == result.Mode.MODEL:
        for frame in frames:
            frame.flagged = frame.score is not None and frame.score >= result.threshold
        context |= {"scored": True, "version": result.model_version}
        if result.frames_scored:
            context["share"] = 100 * result.frames_flagged / result.frames_scored
    step = max(len(frames) / PREVIEW_FRAMES, 1)
    preview = [frames[int(i * step)] for i in range(min(len(frames), PREVIEW_FRAMES))]
    if context["scored"] and result.frames_flagged:
        flagged = sorted((f for f in frames if f.flagged), key=lambda f: -f.score)
        preview = sorted(flagged[:PREVIEW_FRAMES], key=lambda f: f.number)
    return context | {"preview": preview}


def render_report(request, submission, review_form=None, response_form=None, status=200):
    user = request.user
    result = getattr(submission, "text_result", None)
    score = describe_score(result)
    newer = submission.assignment.submissions.filter(
        student=submission.student, version__gt=submission.version
    )
    context = {
        "submission": submission,
        "record": submission.record,
        "record_problems": check_submission(submission),
        "finished": rules.screening_finished(submission),
        "result": result,
        "score": score,
        "features": feature_rows(result, score),
        "video": describe_video(getattr(submission, "video_result", None)),
        "matches": course_matches(result),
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


@require_safe
def frame(request, pk, number):
    """One still from a video. The rules are exactly those of the report it belongs to."""
    submission = get_submission(request, pk)
    if not rules.can_open_report(request.user, submission):
        raise PermissionDenied
    row = get_object_or_404(VideoFrame, result__submission=submission, number=number)
    try:
        file = row.image.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404 from None
    response = FileResponse(file, content_type="image/jpeg")
    response["Cache-Control"] = "private, no-store"  # Students often share lab computers.
    return response


@require_POST
def decide(request, pk):
    submission = get_submission(request, pk, role=request.user.Role.LECTURER)
    unread = "Read the finished evidence report before recording a decision."
    if not rules.has_opened_report(request.user, submission):
        messages.error(request, unread)
        return redirect("report", pk)
    form = ReviewForm(request.POST)
    if not form.is_valid():
        return render_report(request, submission, review_form=form, status=422)
    with transaction.atomic():
        # One decision at a time. Check again, in case the score changed since the first check.
        locked = Submission.objects.select_for_update().get(pk=pk)
        if not rules.has_opened_report(request.user, locked):
            messages.error(request, unread)
            return redirect("report", pk)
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
