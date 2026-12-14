from django import forms
from django.contrib.auth import password_validation

from apps.tenants.models import School

from .models import Role, User


class LoginForm(forms.Form):
    email = forms.EmailField()
    password = forms.CharField(widget=forms.PasswordInput)


class AccountFieldsForm(forms.Form):
    """New-account fields, used by every sign-up path when the person is not
    already logged in."""

    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    password = forms.CharField(widget=forms.PasswordInput, help_text="At least 10 characters.")
    password_confirm = forms.CharField(widget=forms.PasswordInput, label="Confirm password")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists. Log in first, then join.")
        return email

    def clean(self):
        data = super().clean()
        if data.get("password") and data.get("password") != data.get("password_confirm"):
            self.add_error("password_confirm", "Passwords do not match.")
        elif data.get("password"):
            try:
                password_validation.validate_password(
                    data["password"], User(email=data.get("email", ""), full_name=data.get("full_name", ""))
                )
            except forms.ValidationError as exc:
                self.add_error("password", exc)
        return data

    def create_user(self):
        d = self.cleaned_data
        return User.objects.create_user(email=d["email"], password=d["password"], full_name=d["full_name"])


class SchoolRegistrationForm(forms.Form):
    school_name = forms.CharField(max_length=200)
    school_email = forms.EmailField(required=False)
    school_phone = forms.CharField(max_length=30, required=False)
    state = forms.CharField(max_length=60, required=False)


class TeacherCodeForm(forms.Form):
    teacher_code = forms.CharField(max_length=20)


class StaffCodeForm(forms.Form):
    code = forms.CharField(max_length=20, label="Your join code",
                           help_text="It looks like DRV-7K2P.",
                           widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "characters",
                                                         "spellcheck": "false", "placeholder": "DRV-7K2P"}))


class SchoolProfileForm(forms.ModelForm):
    class Meta:
        model = School
        fields = ["name", "motto", "email", "phone", "address", "state", "country", "primary_color", "timezone",
                  "admission_number_prefix", "attendance_edit_days", "require_money_2fa"]
        widgets = {"primary_color": forms.TextInput(attrs={"type": "color"})}
        help_texts = {"admission_number_prefix": 'Optional, e.g. "KMC/" gives KMC/2026/0001. Affects new students only.'}


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["full_name", "phone", "language"]


class RoleChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.name


class InvitationForm(forms.Form):
    email = forms.EmailField(required=False)
    phone = forms.CharField(required=False, max_length=30, label="…or phone number",
                            help_text="For people without email: the invitation goes by WhatsApp or SMS.")
    role = RoleChoiceField(queryset=Role.objects.none())

    def clean(self):
        data = super().clean()
        if not data.get("email") and not data.get("phone", "").strip():
            raise forms.ValidationError("Give an email address or a phone number.")
        return data

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].queryset = Role.objects.filter(school=school).exclude(key__in=["head_admin", "admin"])


class ChangeRoleForm(forms.Form):
    role = RoleChoiceField(queryset=Role.objects.none())

    def __init__(self, *args, school, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].queryset = Role.objects.filter(school=school).exclude(key="head_admin")
