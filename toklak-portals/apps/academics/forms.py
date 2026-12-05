from django import forms
from django.contrib.auth import get_user_model

from apps.accounts.models import Membership

from .models import SchoolClass, Subject

DATE = forms.DateInput(attrs={"type": "date"})


def staff_users(school):
    """Members who can teach: anyone whose role may take registers or manage academics."""
    ids = (Membership.objects.filter(school=school, status=Membership.ACTIVE,
                                     role__permissions__code__in=["attendance.take", "attendance.manage",
                                                                  "academics.manage"])
           .values_list("user_id", flat=True))
    return get_user_model().objects.filter(pk__in=ids).order_by("full_name")


class StaffChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, u):
        return f"{u.full_name} ({u.email})"


class YearForm(forms.Form):
    name = forms.CharField(max_length=40, help_text='e.g. "2026/2027"')
    start_date = forms.DateField(widget=DATE)
    end_date = forms.DateField(widget=DATE)
    make_current = forms.BooleanField(required=False, initial=True, label="Make this the current year")


class TermForm(forms.Form):
    name = forms.CharField(max_length=40, help_text='e.g. "First Term" or "Semester 1"')
    order = forms.IntegerField(min_value=1, max_value=12, initial=1)
    start_date = forms.DateField(widget=DATE)
    end_date = forms.DateField(widget=DATE)
    make_current = forms.BooleanField(required=False, label="Make this the current term")


class ClassForm(forms.ModelForm):
    class_teacher = StaffChoiceField(queryset=None, required=False)

    class Meta:
        model = SchoolClass
        fields = ["name", "level", "level_order", "class_teacher", "capacity", "is_active"]

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["class_teacher"].queryset = staff_users(school)


class SubjectForm(forms.Form):
    name = forms.CharField(max_length=80)
    code = forms.CharField(max_length=12, required=False)


class AssignSubjectForm(forms.Form):
    subject = forms.ModelChoiceField(queryset=None)
    teacher = StaffChoiceField(queryset=None, required=False)

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["subject"].queryset = Subject.objects.filter(school=school)
        self.fields["teacher"].queryset = staff_users(school)
