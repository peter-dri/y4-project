from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from units.models import Unit

from .forms import MaterialForm
from .models import CourseMaterial
from .services import add_material, remove_material


@require_http_methods(["GET", "HEAD", "POST"])
def material_list(request, unit_pk):
    unit = get_object_or_404(Unit.objects.visible_to(request.user), pk=unit_pk)
    if request.user.role != request.user.Role.LECTURER:
        raise PermissionDenied
    form = MaterialForm(request.POST or None, request.FILES or None, unit=unit)
    if request.method == "POST" and form.is_valid():
        _, created = add_material(
            unit,
            form.cleaned_data["assignment"],
            request.user,
            form.cleaned_data["file"],
            form.extension,
        )
        if created:
            messages.success(request, "The file has been added and will be read shortly.")
        else:
            messages.info(request, "This file had already been added.")
        return redirect("material_list", unit.pk)
    materials = CourseMaterial.objects.visible_to(request.user).filter(unit=unit, removed_at=None)
    context = {
        "unit": unit,
        "form": form,
        "materials": materials.defer("extracted_text").select_related("assignment"),
    }
    return render(request, "materials/material_list.html", context)


@require_safe
def material_file(request, pk):
    material = get_object_or_404(CourseMaterial.objects.visible_to(request.user), pk=pk)
    try:
        file = material.file.open("rb")
    except (FileNotFoundError, ValueError):
        raise Http404 from None
    return FileResponse(
        file,
        as_attachment=True,
        filename=material.original_filename,
        content_type="application/octet-stream",
    )


@require_POST
def material_remove(request, pk):
    material = get_object_or_404(CourseMaterial.objects.visible_to(request.user), pk=pk)
    remove_material(material, request.user)
    messages.success(request, "The material is no longer used for new or undecided work.")
    return redirect("material_list", material.unit_id)
