from django import forms

from apps.familylink.models import GuardianRelationship

from .models import Application, Student

DATE = forms.DateInput(attrs={"type": "date"})


class StudentForm(forms.ModelForm):
    picture = forms.FileField(required=False, label="Photo",
                              widget=forms.ClearableFileInput(attrs={"accept": "image/*"}),
                              help_text="Optional. A clear head-and-shoulders photo (JPG, PNG or WebP).")

    class Meta:
        model = Student
        fields = ["first_name", "middle_name", "last_name", "gender", "date_of_birth",
                  "admission_year", "address", "state_of_origin", "previous_school"]
        widgets = {"date_of_birth": DATE,
                   "admission_year": forms.NumberInput(attrs={"min": 1950, "max": 2100, "step": 1, "placeholder": "e.g. 2024"})}
        labels = {"admission_year": "Admission year"}

    def clean_admission_year(self):
        import datetime
        y = self.cleaned_data.get("admission_year")
        if y and not (1950 <= y <= datetime.date.today().year + 1):
            raise forms.ValidationError("Enter a year like 2024.")
        return y


class RegisterStudentForm(StudentForm):
    admission_number = forms.CharField(required=False, max_length=40,
                                       help_text="Leave blank to generate the next number automatically.")
    school_class = forms.ModelChoiceField(queryset=None, required=False, label="Class",
                                          help_text="Enrols the student in this class for the current academic year.")
    # Optional first guardian. If a guardian with this phone or email already exists
    # in the school, that record is reused and the child joins their family.
    guardian_name = forms.CharField(required=False, max_length=150, label="Parent/guardian name")
    guardian_relationship = forms.ChoiceField(choices=GuardianRelationship.RELATIONSHIP_CHOICES, initial="mother",
                                              label="Relationship to student", required=False)
    guardian_phone = forms.CharField(required=False, max_length=30, label="Parent/guardian phone",
                                     help_text="The emergency contact number on most admission forms.")
    guardian_phone_2 = forms.CharField(required=False, max_length=30, label="Other phone (optional)")
    guardian_email = forms.EmailField(required=False, label="Parent/guardian email")

    class Meta(StudentForm.Meta):
        fields = ["admission_number"] + StudentForm.Meta.fields

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        from apps.academics.models import SchoolClass
        self.fields["school_class"].queryset = SchoolClass.objects.filter(school=school, is_active=True)
        self.order_fields(["admission_number", "first_name", "middle_name", "last_name", "gender", "school_class"])

    def clean(self):
        d = super().clean()
        if d.get("guardian_name") and not (d.get("guardian_phone") or d.get("guardian_email")):
            self.add_error("guardian_phone", "Give a phone number or email so the school can reach this guardian.")
        if (d.get("guardian_phone") or d.get("guardian_email")) and not d.get("guardian_name"):
            self.add_error("guardian_name", "Enter the guardian's name.")
        return d


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=Student.STATUS_CHOICES)


class ApplicationForm(forms.ModelForm):
    guardian_relationship = forms.ChoiceField(choices=GuardianRelationship.RELATIONSHIP_CHOICES, initial="mother")

    class Meta:
        model = Application
        fields = ["first_name", "middle_name", "last_name", "gender", "date_of_birth", "class_applied_for",
                  "previous_school", "guardian_name", "guardian_relationship", "guardian_phone", "guardian_email",
                  "notes"]
        widgets = {"date_of_birth": DATE, "notes": forms.Textarea(attrs={"rows": 3})}


class AcceptForm(forms.Form):
    admission_number = forms.CharField(required=False, max_length=40,
                                       help_text="Leave blank to generate the next number automatically.")


class RejectForm(forms.Form):
    note = forms.CharField(max_length=255, label="Reason (internal)")


class PortalInviteForm(forms.Form):
    email = forms.EmailField()
