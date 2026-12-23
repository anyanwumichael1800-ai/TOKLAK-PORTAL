from django import forms

from .models import Family, Guardian, GuardianRelationship


class FamilyForm(forms.ModelForm):
    class Meta:
        model = Family
        fields = ["name", "address", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class GuardianForm(forms.ModelForm):
    class Meta:
        model = Guardian
        fields = ["full_name", "phone", "phone_2", "email", "occupation", "address"]


class GuardianChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, g):
        contact = g.phone or g.email or "no contact"
        return f"{g.full_name} — {contact}"


class LinkGuardianForm(forms.Form):
    """Link an existing guardian, or create a new one, to a student."""

    existing = GuardianChoiceField(queryset=Guardian.objects.none(), required=False,
                                   label="Existing guardian", empty_label="— Add a new guardian instead —")
    full_name = forms.CharField(required=False, max_length=150, label="New guardian's name")
    phone = forms.CharField(required=False, max_length=30)
    email = forms.EmailField(required=False)
    relationship = forms.ChoiceField(choices=GuardianRelationship.RELATIONSHIP_CHOICES)
    is_primary = forms.BooleanField(required=False, label="Primary contact")

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["existing"].queryset = Guardian.objects.filter(school=school)

    def clean(self):
        d = super().clean()
        if not d.get("existing"):
            if not d.get("full_name"):
                self.add_error("full_name", "Choose an existing guardian or enter a new guardian's name.")
            elif not (d.get("phone") or d.get("email")):
                self.add_error("phone", "Give a phone number or email.")
        return d


class LinkSettingsForm(forms.ModelForm):
    class Meta:
        model = GuardianRelationship
        fields = ["relationship", "is_primary", "is_emergency_contact", "can_pick_up", "can_view_results",
                  "can_view_fees", "can_view_attendance", "custody_restricted", "restriction_note"]
        labels = {"custody_restricted": "Custody restriction: block ALL portal access to this child"}


class VerifyForm(forms.Form):
    method = forms.ChoiceField(choices=Guardian.METHOD_CHOICES, label="How did you verify this person?")
    note = forms.CharField(required=False, max_length=255)


class AddChildForm(forms.Form):
    student = forms.ModelChoiceField(queryset=None, label="Existing student")
    relationship = forms.ChoiceField(choices=GuardianRelationship.RELATIONSHIP_CHOICES)

    def __init__(self, *args, school, guardian, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.students.models import Student
        linked = guardian.relationships.filter(status=GuardianRelationship.ACTIVE).values_list("student_id", flat=True)
        self.fields["student"].queryset = Student.objects.filter(school=school).exclude(pk__in=linked)
        self.fields["student"].label_from_instance = lambda s: f"{s.full_name} ({s.admission_number})"
