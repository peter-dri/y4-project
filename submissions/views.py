from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import OuterRef, Subquery
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from audit.models import AuditEvent, record
from reviews import rules
from reviews.models import Review
from units.models import Unit

from .forms import AssignmentForm, SubmissionForm
from .models import Assignment, Submission
from .services import SubmissionsClosed, TooManyVersions, submit
from .verification import verify_chain

get_or_post = require_http_methods(["GET", "HEAD", "POST"])


def require_role(user, role):
    if user.role != role:
        raise PermissionDenied


def save_assignment(request, assignment, action, heading):
    form = AssignmentForm(request.POST or None, instance=assignment)
    if request.method == "POST" and form.is_valid():
        assignment = form.save()
        record(request.user, action, assignment, fields=form.changed_data)
        messages.success(request, "The assignment has been saved.")
        return redirect("assignment_detail", assignment.pk)
    context = {"form": form, "unit": assignment.unit, "heading": heading}
    return render(request, "submissions/assignment_form.html", context)


@get_or_post
def assignment_create(request, unit_pk):
    unit = get_object_or_404(Unit.objects.visible_to(request.user), pk=unit_pk)
    require_role(request.user, request.user.Role.LECTURER)
    return save_assignment(
        request, Assignment(unit=unit), AuditEvent.Action.ASSIGNMENT_ADD, "Add an assignment"
    )


@get_or_post
def assignment_edit(request, pk):
    assignment = get_object_or_404(Assignment.objects.visible_to(request.user), pk=pk)
    require_role(request.user, request.user.Role.LECTURER)
    return save_assignment(
        request, assignment, AuditEvent.Action.ASSIGNMENT_CHANGE, "Edit the assignment"
    )


@get_or_post
def assignment_detail(request, pk):
    user = request.user
    assignment = get_object_or_404(
        Assignment.objects.visible_to(user).select_related("unit"), pk=pk
    )
    submissions = Submission.objects.visible_to(user).filter(assignment=assignment)
    context = {"assignment": assignment}
    if user.role == user.Role.STUDENT:
        form = SubmissionForm(request.POST or None, request.FILES or None, assignment=assignment)
        if request.method == "POST" and form.is_valid():
            try:
                submission, created = submit(
                    assignment, user, form.cleaned_data["file"], form.kind, form.extension
                )
            except SubmissionsClosed:
                messages.error(request, "Your lecturer has recorded a decision, so this is closed.")
                return redirect("assignment_detail", pk)
            except TooManyVersions:
                messages.error(request, "You have submitted this many times today. Try tomorrow.")
                return redirect("assignment_detail", pk)
            if created:
                messages.success(request, "Your work has been received. This is your receipt.")
            else:
                messages.info(request, "You had already submitted this exact file.")
            return redirect("submission_detail", submission.pk)
        context["form"] = form
        context["closed"] = rules.is_closed(assignment, user)
    elif request.method == "POST":
        raise PermissionDenied
    else:
        # By name, never by any screening result.
        submissions = submissions.order_by("student__name", "student_id", "-version")
    latest_decision = Review.objects.filter(submission=OuterRef("pk")).values("decision")[:1]
    submissions = submissions.annotate(decision=Subquery(latest_decision))
    context["submissions"] = submissions.select_related("student", "assignment")
    return render(request, "submissions/assignment_detail.html", context)


@require_safe
def submission_detail(request, pk):
    submission = get_object_or_404(
        Submission.objects.visible_to(request.user).select_related(
            "assignment__unit", "student", "job", "text_result"
        ),
        pk=pk,
    )
    context = {
        "submission": submission,
        "record": submission.record,
        "can_open_report": rules.can_open_report(request.user, submission),
    }
    return render(request, "submissions/submission_detail.html", context)


@require_safe
def submission_file(request, pk):
    submission = get_object_or_404(Submission.objects.visible_to(request.user), pk=pk)
    try:
        file = submission.file.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404 from None
    if request.method == "GET":
        record(request.user, AuditEvent.Action.DOWNLOAD, submission)
    # Always a download with a neutral type, so the browser never runs student content.
    return FileResponse(
        file,
        as_attachment=True,
        filename=submission.original_filename,
        content_type="application/octet-stream",
    )


@get_or_post
def verify(request):
    require_role(request.user, request.user.Role.ADMIN)
    context = {}
    if request.method == "POST":
        report = verify_chain()
        record(
            request.user,
            AuditEvent.Action.VERIFY,
            records=report.records,
            problems=len(report.problems),
        )
        context["report"] = report
    return render(request, "submissions/verify.html", context)
