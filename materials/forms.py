from django import forms

from submissions.validation import TEXT, validate_upload


class MaterialForm(forms.Form):
    file = forms.FileField(
        label="File",
        max_length=255,
        help_text="PDF or DOCX. Save slides as PDF first.",
        widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.docx"}),
    )
    assignment = forms.ModelChoiceField(
        queryset=None,
        required=False,
        label="Use it for",
        empty_label="Every assignment in this unit",
    )

    def __init__(self, *args, unit, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["assignment"].queryset = unit.assignments.all()

    def clean_file(self):
        file = self.cleaned_data["file"]
        _, self.extension = validate_upload(file, {TEXT})
        return file
