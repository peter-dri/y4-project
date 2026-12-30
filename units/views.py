from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .models import Unit


@require_safe
def dashboard(request):
    return render(request, "units/dashboard.html", {"units": Unit.objects.visible_to(request.user)})


@require_safe
def unit_detail(request, pk):
    # 404 rather than 403, so the response does not reveal that the unit exists.
    unit = get_object_or_404(Unit.objects.visible_to(request.user), pk=pk)
    context = {
        "unit": unit,
        "lecturers": unit.lecturers.order_by("name"),
        "assignments": unit.assignments.all(),
    }
    if request.user.role != request.user.Role.STUDENT:
        context["students"] = unit.students.order_by("name")
    return render(request, "units/unit_detail.html", context)
