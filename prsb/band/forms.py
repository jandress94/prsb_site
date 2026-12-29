from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.db import transaction

from .linking import link_member
from .models import Band, BandMember

MEMBER_FIELDS = [
    "phone_number",
    "emergency_contact_name",
    "emergency_contact_phone",
    "bio",
    "birthday",
    "dietary_restrictions",
    "tshirt_size",
]


def _member_field(name):
    return BandMember._meta.get_field(name).formfield(required=False)


class BandMemberCreateForm(UserCreationForm):
    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    email = forms.EmailField(required=False)
    phone_number = _member_field("phone_number")
    emergency_contact_name = _member_field("emergency_contact_name")
    emergency_contact_phone = _member_field("emergency_contact_phone")
    bio = _member_field("bio")
    birthday = _member_field("birthday")
    dietary_restrictions = _member_field("dietary_restrictions")
    tshirt_size = _member_field("tshirt_size")
    bands = forms.ModelMultipleChoiceField(
        queryset=Band.objects.filter(is_active=True),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_active = True
        user.is_staff = False
        user.is_superuser = False
        if not commit:
            return user
        with transaction.atomic():
            user.save()
            member = user.bandmember
            for name in MEMBER_FIELDS:
                setattr(member, name, self.cleaned_data[name])
            member.save()
            for band in self.cleaned_data["bands"]:
                link_member(band, member)
        return user
