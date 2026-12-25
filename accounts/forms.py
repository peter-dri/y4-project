from django import forms
from django.contrib.auth.forms import AuthenticationForm

from .models import normalise_email

MAX_IMPORT_BYTES = 1024 * 1024


class EmailLoginForm(AuthenticationForm):
    def clean_username(self):
        # Also stops changes of letter case from dodging the login limit.
        return normalise_email(self.cleaned_data["username"])


class UserImportForm(forms.Form):
    file = forms.FileField(label="CSV file")

    def clean_file(self):
        file = self.cleaned_data["file"]
        if file.size > MAX_IMPORT_BYTES:
            raise forms.ValidationError("The file is larger than 1 MB.")
        return file
