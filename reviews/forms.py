from django import forms

from .models import Review, StudentResponse


class ReviewForm(forms.ModelForm):
    # Nothing is chosen in advance: the lecturer has to make the decision.
    decision = forms.ChoiceField(choices=Review.Decision, widget=forms.RadioSelect)

    class Meta:
        model = Review
        fields = ["decision", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 5})}
        help_texts = {
            "notes": "Required for “Request discussion” and “Record concern”. "
            "The student will be able to read these notes."
        }

    def clean(self):
        data = super().clean()
        decision = data.get("decision")
        if decision and decision != Review.Decision.NO_ACTION and not data.get("notes"):
            self.add_error("notes", "Explain the reason for this decision.")
        return data


class ResponseForm(forms.ModelForm):
    class Meta:
        model = StudentResponse
        fields = ["text"]
        labels = {"text": "Your response"}
        widgets = {"text": forms.Textarea(attrs={"rows": 5})}
