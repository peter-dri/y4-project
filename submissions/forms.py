from django import forms

from .models import Assignment
from .validation import validate_upload


class AssignmentForm(forms.ModelForm):
    class Meta:
        model = Assignment
        fields = ["title", "instructions", "due_at", "accepts_text", "accepts_video"]
        widgets = {
            "due_at": forms.DateTimeInput(
                attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
            ),
            "instructions": forms.Textarea(attrs={"rows": 6}),
        }


class SubmissionForm(forms.Form):
    file = forms.FileField(label="Your file", max_length=255)

    def __init__(self, *args, assignment, **kwargs):
        super().__init__(*args, **kwargs)
        self.assignment = assignment

    def clean_file(self):
        file = self.cleaned_data["file"]
        self.kind, self.extension = validate_upload(file, self.assignment.accepted_kinds)
        return file
