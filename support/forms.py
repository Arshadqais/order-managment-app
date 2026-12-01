import re
from io import BytesIO

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, UserCreationForm
from django.utils.crypto import constant_time_compare
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Ticket


class GmailField(forms.EmailField):
    def __init__(self, **kwargs):
        super().__init__(
            label="Gmail address",
            max_length=150,
            widget=forms.EmailInput(attrs={"autocomplete": "username"}),
            **kwargs,
        )

    def clean(self, value):
        address = super().clean(value).lower()
        if not re.fullmatch(r"[a-z0-9.]+@gmail\.com", address):
            raise forms.ValidationError("Enter your Gmail address ending in @gmail.com.")
        return address


class GmailLoginForm(AuthenticationForm):
    username = GmailField()


class AdminSignupForm(UserCreationForm):
    username = GmailField()
    setup_code = forms.CharField(max_length=256, strip=False, widget=forms.PasswordInput)
    field_order = ("username", "setup_code", "password1", "password2")

    def clean(self):
        data = super().clean()
        if (
            data.get("username") != settings.ADMIN_SETUP_EMAIL
            or not constant_time_compare(data.get("setup_code", ""), settings.ADMIN_SETUP_SECRET)
        ):
            raise forms.ValidationError("The Gmail address or setup code is incorrect.")
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = user.username
        user.is_staff = True
        user.is_superuser = True
        if commit:
            user.save()
        return user


class StaffPasswordResetForm(PasswordResetForm):
    email = GmailField()

    def get_users(self, email):
        # Only preapproved accounts can claim a password, including accounts
        # created with no password yet.
        return get_user_model().objects.filter(username=email, email=email, is_active=True)


class PhotoInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class ComplaintPhotosField(forms.FileField):
    def clean(self, data, initial=None):
        uploads = data or []
        if len(uploads) > 5:
            raise forms.ValidationError("Choose up to 5 photos.")
        clean_file = super().clean
        return [self.clean_photo(clean_file(upload)) for upload in uploads]

    @staticmethod
    def clean_photo(upload):
        if upload.size > 5 * 1024 * 1024:
            raise forms.ValidationError("Choose a photo that is 5 MB or smaller.")

        try:
            with Image.open(upload, formats=("JPEG", "PNG", "WEBP")) as source:
                if source.width * source.height > 25_000_000:
                    raise forms.ValidationError("Choose a photo with fewer than 25 megapixels.")
                source.load()
                photo = ImageOps.exif_transpose(source).convert("RGB")
                photo.thumbnail((2400, 2400))
                result = BytesIO()
                photo.save(result, format="JPEG", quality=88)
                return result.getvalue()
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
            raise forms.ValidationError("Upload a valid JPEG, PNG or WebP image.") from None


class ComplaintForm(forms.ModelForm):
    email = forms.EmailField(
        label="Email address",
        max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email", "placeholder": "you@example.com"}),
    )

    def clean_phone(self):
        number = re.sub(r"[\s().-]", "", self.cleaned_data["phone"])
        if number.startswith("00971"):
            number = "+" + number[2:]
        elif number.startswith("0"):
            number = "+971" + number[1:]
        elif number and not number.startswith("+"):
            number = "+971" + number

        if not re.fullmatch(r"\+971[1-9][0-9]{7,8}", number):
            raise forms.ValidationError("Enter a UAE phone number, for example +971 50 123 4567.")
        return number

    photo = ComplaintPhotosField(
        required=False,
        label="Photos or screenshots (optional)",
        help_text="Up to 5 JPEG, PNG or WebP files, 5 MB each. You can select them together.",
        widget=PhotoInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    class Meta:
        model = Ticket
        fields = ["customer", "phone", "email", "address", "description", "photo"]
        widgets = {
            "customer": forms.TextInput(attrs={"autocomplete": "name", "placeholder": "e.g. Ali Khan"}),
            "phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "placeholder": "e.g. +971 50 123 4567"}),
            "address": forms.TextInput(attrs={"placeholder": "e.g. Tower B, Office 204"}),
            "description": forms.Textarea(attrs={"rows": 4, "placeholder": "Tell us what happened and when it started."}),
        }


class ModeForm(forms.Form):
    mode = forms.ChoiceField(choices=Ticket.Mode.choices, label="Service type")


class CompletionForm(forms.Form):
    resolution = forms.CharField(
        max_length=2000, label="Work performed", widget=forms.Textarea(attrs={"rows": 4})
    )


class HistoryFilter(forms.Form):
    employee = forms.CharField(max_length=150, required=False)
    start = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
