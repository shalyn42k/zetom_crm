# Django imports
from django import forms
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _
# Other imports
from phonenumber_field.formfields import PhoneNumberField

# Client module import
from crm.clients.fields import ClientField
# claude
from crm.clients.validators import normalize_nip, validate_nip
# Zetom app imports
from crm.zetom.models import (
    Department, Oferta, RequestMain, RequestNull, RequestSource, Wniosek, Zlecenie,
    department_choices,
)

User = get_user_model()


# claude — Oferta/Zlecenie/Wniosek list "departments" in their ModelAdmin.fields
# without declaring it on the form (unlike price/notes/etc below), so Django
# auto-generates it from ArrayField.formfield() — that default is
# SimpleArrayField, a plain textarea expecting hand-typed comma-separated
# codes, with no indication of which codes are valid. Declared explicitly
# here (same pattern as elsewhere in this file) so it's a real multi-select
# instead; TypedMultipleChoiceField.clean() returns a plain list of strings,
# which is exactly what ArrayField stores — no widget/data-shape mismatch.
def _departments_field():
    return forms.TypedMultipleChoiceField(
        label=_("Departments"),
        choices=department_choices,
        required=False,
        coerce=str,
        widget=forms.SelectMultiple,
    )


class _MemberChoice(forms.ModelMultipleChoiceField):
    # claude — usernames alone ("1", "3", …) said nothing; show the name,
    # the login and the role so the right person can be ticked.
    def label_from_instance(self, user):
        name = user.get_full_name() or user.username
        profile = getattr(user, "profile", None)
        role = getattr(profile, "role", None)
        extra = user.username if name != user.username else ""
        if role is not None:
            extra = f"{extra} · {role}" if extra else str(role)
        return f"{name} ({extra})" if extra else name


# claude — people the editor may see but not move are shown locked.
class _MemberCheckboxes(forms.CheckboxSelectMultiple):
    locked = frozenset()

    def create_option(self, name, value, *args, **kwargs):
        option = super().create_option(name, value, *args, **kwargs)
        if getattr(value, "value", value) in self.locked:
            option["attrs"]["disabled"] = True
        return option


class DepartmentForm(forms.ModelForm):
    # Membership lives on UserProfile.departments, not on Department, so this
    # field is not a model field: DepartmentAdmin.save_model writes it back.
    # claude — checkboxes instead of a ctrl-click list; DepartmentAdmin.get_form
    # narrows the people to the editor's step of the ladder and below.
    users = _MemberChoice(
        queryset=User.objects.filter(profile__isnull=False)
        .select_related("profile__role")
        .order_by("first_name", "last_name", "username"),
        required=False,
        label=_("Users"),
        widget=_MemberCheckboxes(attrs={"class": "dept-members"}),
    )

    # set by DepartmentAdmin.get_form
    editor = None

    class Meta:
        model = Department
        fields = ["name"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.editor is not None and "users" in self.fields:
            from crm.users.services.hierarchy import can_set_departments, visible_users_for

            field = self.fields["users"]
            field.queryset = visible_users_for(self.editor, field.queryset)
            field.widget.locked = {
                user.pk for user in field.queryset if not can_set_departments(self.editor, user)
            }
        # Pre-tick the people already in this department.
        if self.instance.pk:
            self.fields["users"].initial = User.objects.filter(
                profile__departments__contains=[self.instance.code],
            )


class TemplateForm(forms.ModelForm):
    # NEW FIELD
    client = ClientField()

    phone = PhoneNumberField(
        label=_("Phone"),
        region="PL",
        required=False,  # see clean(): a phone number or an email address
        widget=forms.TextInput(attrs={"placeholder": "+48 501 600 300"}),
    )

    company_name = forms.CharField(
        label=_("Company name"),
        required=False, widget=forms.TextInput(attrs={"placeholder": "Zetom"})
    )

    email = forms.EmailField(
        label=_("Email"),
        required=False, widget=forms.TextInput(attrs={"placeholder": "email@gmail.com"})
    )

    # claude
    company_nip = forms.CharField(
        label=_("Company NIP"),
        required=False,
        max_length=20,
        validators=[validate_nip],
        widget=forms.TextInput(attrs={"placeholder": "7322215365"}),
    )

    # claude
    def clean_company_nip(self):
        value = self.cleaned_data.get("company_nip")
        if not value:
            return value
        return normalize_nip(value)

    # claude — one way to reach the client is enough. A form that shows only
    # one of the two fields (or none) can't judge, so it doesn't.
    def clean(self):
        cleaned = super().clean()
        contacts = ("phone", "email")
        if all(name in self.fields and name not in self.errors and not cleaned.get(name) for name in contacts):
            self.add_error("phone", _("Give a phone number or an email address."))
        return cleaned

    message = forms.CharField(
        label=_("Message"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "placeholder": _("Additional information or notes about the request")
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control"})


class AddRequestFormNull(TemplateForm):
    class Meta:
        model = RequestNull
        fields = (
            "client",          # NEW
            "first_name",
            "last_name",
           "phone",
            "email",
            "company_name",
            "message",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields.pop("company_nip", None)
        # claude — Django admin drops editable fields from self.fields for a
        # view-only user (no change permission), so these keys don't always
        # exist; unconditional access 500'd for e.g. the read-only auditor role.
        if "first_name" in self.fields:
            self.fields["first_name"].required = True
            self.fields["first_name"].widget.attrs.setdefault("placeholder", "Jan")
        if "last_name" in self.fields:
            self.fields["last_name"].required = True
            self.fields["last_name"].widget.attrs.setdefault("placeholder", "Kowalski")


class AddRequestFormMain(TemplateForm):
    address = forms.CharField(
        label=_("Address"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "placeholder": "ulica Gen. Jozefa Hallera 76/49",
                "rows": 2,
            }
        ),
    )

    class Meta:
        model = RequestMain
        fields = (
            "client",          # NEW
            "first_name",
            "last_name",
            "phone",
            "company_name",
            "email",
            "company_nip",
            "address",
            "message",
            "source",
        )

    # claude — the admin adds "departments" to this form as a free text list;
    # only codes from the department list are accepted.
    def clean_departments(self):
        codes = self.cleaned_data.get("departments") or []
        known = set(Department.objects.values_list("code", flat=True))
        unknown = [code for code in codes if code not in known]
        if unknown:
            raise forms.ValidationError(
                _("Unknown department: %(codes)s"),
                params={"codes": ", ".join(unknown)},
            )
        return codes

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "first_name" in self.fields:
            self.fields["first_name"].widget.attrs.setdefault("placeholder", "Jan")
        if "last_name" in self.fields:
            self.fields["last_name"].widget.attrs.setdefault("placeholder", "Kowalski")
        # claude — a message from the website is the client's own words; the
        # others were typed in by the staff and can be corrected
        if self.instance.pk and self.instance.source == RequestSource.SITE and "message" in self.fields:
            self.fields["message"].disabled = True


class AddOferta(TemplateForm):
    departments = _departments_field()
    # claude — price is computed from the offer items now (OfertaAdmin.save_related);
    # kept declared for any other form use, not shown on the document window.
    price = forms.DecimalField(
        label=_("Price"),
        required=False, widget=forms.NumberInput(attrs={"placeholder": "0"})
    )
    notes = forms.CharField(
        label=_("Notes"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "placeholder": _("Additional information or notes about the request"),
            }
        ),
    )

    class Meta:
        model = Oferta
        fields = (
            "client",          # NEW
            "from_main",
            "phone",
            "departments",
            "email",
            "company_name",
            "company_nip",
            "price",
            "notes",
            "source",
        )


class AddZlecenie(TemplateForm):
    departments = _departments_field()
    price = forms.DecimalField(
        label=_("Price"),
        required=False, widget=forms.NumberInput(attrs={"placeholder": "0"})
    )
    notes = forms.CharField(
        label=_("Notes"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "placeholder": _("Additional information or notes about the request"),
            }
        ),
    )

    class Meta:
        model = Zlecenie
        fields = (
            "client",          # NEW
            "from_main",
            "phone",
            "departments",
            "email",
            "company_name",
            "company_nip",
            "price",
            "notes",
            "source",
        )


class AddWniosek(TemplateForm):
    departments = _departments_field()
    notes = forms.CharField(
        label=_("Notes"),
        required=False,
        widget=forms.Textarea(
            attrs={
                "placeholder": _("Additional information or notes about the request"),
            }
        ),
    )

    class Meta:
        model = Wniosek
        fields = (
            "client",          # NEW
            "from_main",
            "phone",
            "departments",
            "email",
            "company_name",
            "company_nip",
            "notes",
            "source",
        )
